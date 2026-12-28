"""Stage 4: replace identifiers, shift dates, and save the only file researchers can query."""
import hashlib
import hmac
import os
import secrets
from pathlib import Path

import duckdb

from pipeline.audit import Audit
from pipeline.drugs import GENERICS, UNKNOWN

KEY_FILE = Path.home() / ".clinical_pipeline" / "secret.key"  # outside the repo on purpose
SMALLEST_GROUP = 10
OLDEST_AGE = 90  # older ages are saved as 90 because very old people are easy to single out
LARGEST_SHIFT = 365

# Added together these give the patient's age to within about a year, undoing the hidden birth date
REVEALS_AGE = ("QALY", "DALY")

# Birth date, location, race, ethnicity, payer and free-text descriptions are left out on purpose.
# ORDER BY the made-up ID, because the original row order would link back to the raw files.
SAVE_SQL = {
    "patients": """
        SELECT o.patient_id, gender, death_date + shift AS death_date,
               stable_id('name', FIRST || ' ' || LAST) AS name_id, stable_id('maiden', MAIDEN) AS maiden_id,
               stable_id('ssn', SSN) AS ssn_id, stable_id('drivers', DRIVERS) AS drivers_id,
               stable_id('passport', PASSPORT) AS passport_id, stable_id('address', ADDRESS) AS address_id
        FROM clean_patients JOIN offsets o USING (patient)""",
    "conditions": """
        SELECT o.patient_id, stable_id('encounter', encounter) AS encounter_id,
               start_date + shift AS start_date, stop_date + shift AS stop_date,
               age_on(birth_date, start_date) AS age, code
        FROM clean_conditions JOIN offsets o USING (patient)""",
    "medications": """
        SELECT o.patient_id, stable_id('encounter', encounter) AS encounter_id,
               start_date + shift AS start_date, stop_date + shift AS stop_date,
               age_on(birth_date, start_date) AS age, code, drug, after_death
        FROM clean_medications JOIN offsets o USING (patient)""",
    "observations": """
        SELECT o.patient_id, stable_id('encounter', encounter) AS encounter_id,
               date + shift AS date, age_on(birth_date, date) AS age, code, value_number, value_text,
               unit, after_death
        FROM clean_observations JOIN offsets o USING (patient)""",
}


class KeyProblem(Exception):
    """The secret key is unusable. The message never includes the key."""


def get_key(path: Path = KEY_FILE) -> bytes:
    """Use CLINICAL_KEY if it is set, otherwise a key file that is created on the first run."""
    key = os.environ.get("CLINICAL_KEY", "").encode()
    if not key:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600), "w") as handle:
                handle.write(secrets.token_hex(32))
        key = path.read_bytes().strip()
    if len(key) < 32:
        raise KeyProblem("The secret key is too short. Use at least 32 characters.")
    return key


def digest(key: bytes, kind: str, value: str) -> bytes:
    """HMAC, not a plain hash: without the key nobody can test guesses such as every possible SSN."""
    return hmac.new(key, f"{kind}:{value}".encode(), hashlib.sha256).digest()


def stable_id(key: bytes, kind: str, value: str) -> str:
    return digest(key, kind, value).hex()[:20]


def date_offset(key: bytes, patient: str) -> int:
    """Between -365 and 365 days, never 0, always the same for one patient and key."""
    number = int.from_bytes(digest(key, "offset", patient)) % (2 * LARGEST_SHIFT) - LARGEST_SHIFT
    return number if number < 0 else number + 1


def hide_rare_new_drugs(con: duckdb.DuckDBPyConnection, audit: Audit) -> None:
    """A drug name that is not on our list came from file text, so save it only if it is common."""
    rare = [(drug,) for drug, patients in con.execute(
                "SELECT drug, count(DISTINCT patient) FROM clean_medications GROUP BY drug").fetchall()
            if patients < SMALLEST_GROUP and not set(drug.split(" / ")) <= {*GENERICS, UNKNOWN}]
    rows = sum(con.execute(f"UPDATE clean_medications SET drug = '{UNKNOWN}' WHERE drug = ?", name
                           ).fetchone()[0] for name in rare)
    audit.note("medications", "rare_new_drug_hidden", "changed", rows)


# Which raw columns become which kind of made-up ID
ID_SOURCES = {
    "patient": "SELECT patient FROM clean_patients",
    "name": "SELECT FIRST || ' ' || LAST FROM clean_patients",
    "maiden": "SELECT MAIDEN FROM clean_patients",
    "ssn": "SELECT SSN FROM clean_patients",
    "drivers": "SELECT DRIVERS FROM clean_patients",
    "passport": "SELECT PASSPORT FROM clean_patients",
    "address": "SELECT ADDRESS FROM clean_patients",
    "encounter": """SELECT encounter FROM clean_conditions UNION SELECT encounter FROM clean_medications
                    UNION SELECT encounter FROM clean_observations""",
}


def create_ids(con: duckdb.DuckDBPyConnection, key: bytes) -> None:
    """Work out every made-up ID and date offset in Python, and let SQL look them up."""
    con.execute("CREATE TEMP TABLE made_up (id_kind TEXT, original TEXT, made_up_id TEXT)")
    for kind, source in ID_SOURCES.items():
        found = con.execute(f"SELECT DISTINCT v FROM ({source}) AS t(v) WHERE v IS NOT NULL").fetchall()
        originals = [value for (value,) in found]
        con.execute("INSERT INTO made_up SELECT ?, unnest(?::TEXT[]), unnest(?::TEXT[])",
                    [kind, originals, [stable_id(key, kind, value) for value in originals]])
    con.execute("""CREATE MACRO stable_id(k, v) AS
                   (SELECT made_up_id FROM made_up WHERE id_kind = k AND original = v)""")

    patients = [value for (value,) in con.execute("SELECT patient FROM clean_patients").fetchall()]
    con.execute("CREATE TEMP TABLE shifts AS SELECT unnest(?::TEXT[]) AS patient, unnest(?::INTEGER[]) AS shift",
                [patients, [date_offset(key, patient) for patient in patients]])
    con.execute("""CREATE TEMP TABLE offsets AS
                   SELECT patient, birth_date, shift, stable_id('patient', patient) AS patient_id
                   FROM clean_patients JOIN shifts USING (patient)""")


def pseudonymise(con: duckdb.DuckDBPyConnection, audit: Audit, key: bytes, database: Path) -> dict[str, int]:
    """Write the private database and return the number of rows in each table."""
    create_ids(con, key)
    # Age is worked out here from the real dates. After shifting it could be wrong by one around a
    # birthday, because 18 years is 6,574 or 6,575 days depending on the leap years inside it.
    con.execute(f"""CREATE MACRO age_on(birth, day) AS least({OLDEST_AGE}, year(day) - year(birth)
                    - CASE WHEN (month(day), day(day)) < (month(birth), day(birth)) THEN 1 ELSE 0 END)""")
    hide_rare_new_drugs(con, audit)
    audit.remove("observations", f"""SELECT 'record ' || record AS position, 'reveals_age' AS rule
                                     FROM clean_observations WHERE code IN {REVEALS_AGE}""")
    con.execute(f"DELETE FROM clean_observations WHERE code IN {REVEALS_AGE}")

    # Build under a temporary name, so a failed run never leaves a half-written database behind.
    unfinished = database.with_suffix(".unfinished")
    unfinished.unlink(missing_ok=True)
    con.execute("ATTACH '{}' AS safe".format(str(unfinished).replace("'", "''")))
    saved = {}
    for file, sql in SAVE_SQL.items():
        saved[file] = con.execute(f"CREATE TABLE safe.{file} AS {sql} ORDER BY ALL").fetchone()[0]
        audit.check_balance(f"clean_{file}", f"safe.{file}", 0)
    con.execute("DETACH safe")
    unfinished.replace(database)
    return saved
