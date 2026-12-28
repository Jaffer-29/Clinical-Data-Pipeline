"""Stage 2: remove rows that cannot be trusted, and log why.

To add a rule, add one (name, SQL condition) line to RULES. The first condition that is true wins,
so each bad row is logged exactly once.
"""
from datetime import date
from pathlib import Path

import duckdb

from pipeline.audit import Audit

REFERENCE = Path(__file__).parent.parent / "reference"
EARLIEST = date(1900, 1, 1)  # anything earlier is treated as a typing error

SNOMED = r"[1-9]\d{5,17}"
RXNORM = r"[1-9]\d{0,7}"
LOINC = r"\d{1,6}-\d"
SIMULATOR_SCORES = "DALY|QALY|QOLS"  # not LOINC, but the source data uses them as lab codes
OBSERVATION = f"{LOINC}|{SNOMED}|{SIMULATOR_SCORES}"  # a few observations carry SNOMED codes

Rules = list[tuple[str, str]]


def event_rules(day: str, code_format: str) -> Rules:
    return [
        ("missing_patient", "PATIENT IS NULL"),
        ("missing_code", "CODE IS NULL"),
        ("bad_code", f"NOT regexp_full_match(CODE, '{code_format}')"),
        ("missing_date", f"{day} IS NULL"),
        ("unknown_patient", "PATIENT NOT IN (SELECT Id FROM raw_patients WHERE Id IS NOT NULL)"),
        ("patient_was_removed", "birth IS NULL"),
        ("impossible_date", f"real_day({day}) IS NULL"),
        ("before_birth", f"real_day({day}) < birth"),
    ]


RULES: dict[str, Rules] = {
    "patients": [
        ("missing_patient", "Id IS NULL"),
        ("conflicting_patient", """Id IN (SELECT Id FROM (SELECT DISTINCT * EXCLUDE (record)
                                   FROM raw_patients) GROUP BY Id HAVING count(*) > 1)"""),
        ("missing_date", "BIRTHDATE IS NULL"),
        ("impossible_date", "real_day(BIRTHDATE) IS NULL"),
    ],
    "conditions": event_rules("START", SNOMED),
    "medications": event_rules("START", RXNORM) + [("missing_drug_name", "DESCRIPTION IS NULL")],
    "observations": event_rules("DATE", OBSERVATION) + [
        ("missing_value", "VALUE IS NULL"),
        # NaN and infinity count as numbers in SQL, and NaN > 5.7 is true, so exclude them.
        ("not_a_number", "is_numeric AND NOT coalesce(isfinite(try_cast(VALUE AS DOUBLE)), false)"),
        ("wrong_unit", "unit IS NOT NULL AND UNITS IS DISTINCT FROM unit AND NOT unit_is_fixable"),
        ("impossible_value", "try_cast(VALUE AS DOUBLE) NOT BETWEEN lowest AND highest"),
    ],
}

# What each rule can see. The birth date comes only from patients that passed validation.
BIRTHS = ("LEFT JOIN (SELECT Id, min(real_day(BIRTHDATE)) AS birth FROM valid_patients GROUP BY Id) "
          "ON Id = PATIENT")
SOURCES: dict[str, str] = {
    "patients": "SELECT * FROM raw_patients",
    "conditions": f"SELECT * EXCLUDE (Id) FROM raw_conditions {BIRTHS}",
    "medications": f"SELECT * EXCLUDE (Id) FROM raw_medications {BIRTHS}",
    "observations": f"""
        SELECT o.*, birth, unit, lowest, highest,
               lower(TYPE) = 'numeric' OR unit IS NOT NULL AS is_numeric,
               (o.CODE, UNITS) IN (SELECT (code, written_unit) FROM unit_fixes) AS unit_is_fixable
        FROM raw_observations o {BIRTHS} LEFT JOIN units ON units.code = o.CODE""",
}

# These dates are not needed to keep a row, so a bad one is blanked instead of losing the row.
BLANKED: dict[str, tuple[str, str, str]] = {
    "patients": ("DEATHDATE", "BIRTHDATE", "bad_death_date"),
    "conditions": ("STOP", "START", "bad_stop_date"),
    "medications": ("STOP", "START", "bad_stop_date"),
}


def load_reference(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """CREATE TABLE units AS SELECT * FROM read_csv($path, header = true, columns = {
           code: 'VARCHAR', test: 'VARCHAR', unit: 'VARCHAR', lowest: 'DOUBLE', highest: 'DOUBLE'})""",
        {"path": str(REFERENCE / "units.csv")})
    con.execute(
        """CREATE TABLE unit_fixes AS SELECT * FROM read_csv($path, header = true, columns = {
           code: 'VARCHAR', written_unit: 'VARCHAR', from_value: 'DOUBLE', below_value: 'DOUBLE',
           multiply_by: 'DOUBLE', why: 'VARCHAR'})""",
        {"path": str(REFERENCE / "unit_fixes.csv")})


def create_real_day(con: duckdb.DuckDBPyConnection, today: date) -> None:
    """real_day(text) returns the calendar day as written, or NULL if it is not a possible day.

    Only YYYY-MM-DD, with an optional time after it, is accepted. The time zone is ignored on
    purpose: the brief says to use calendar dates as written.
    """
    con.execute(f"""
        CREATE MACRO real_day(t) AS CASE
            WHEN regexp_full_match(t, '\\d{{4}}-\\d{{2}}-\\d{{2}}([T ]\\d{{2}}:\\d{{2}}.*)?')
             AND try_cast(t[:10] AS DATE) BETWEEN DATE '{EARLIEST}' AND DATE '{today}'
            THEN try_cast(t[:10] AS DATE) END""")


def validate(con: duckdb.DuckDBPyConnection, audit: Audit, today: date | None = None) -> dict[str, int]:
    """Create valid_<file> tables and return the number of rows left in each."""
    load_reference(con)
    create_real_day(con, today or date.today())
    kept = {}
    for file, rules in RULES.items():
        reason = " ".join(f"WHEN {condition} THEN '{name}'" for name, condition in rules)
        con.execute(f"CREATE TEMP TABLE checked AS "
                    f"SELECT *, CASE {reason} END AS rule FROM ({SOURCES[file]})")
        removed = audit.remove(
            file, "SELECT 'record ' || record AS position, rule FROM checked WHERE rule IS NOT NULL")

        columns = "*"
        if file in BLANKED:
            end, start, name = BLANKED[file]
            is_bad = f"({end} IS NOT NULL AND coalesce(real_day({end}) < real_day({start}), true))"
            audit.note(file, name, "changed", con.execute(
                f"SELECT count(*) FROM checked WHERE rule IS NULL AND {is_bad}").fetchone()[0])
            columns = f"* REPLACE (CASE WHEN NOT {is_bad} THEN {end} END AS {end})"
        kept[file] = con.execute(
            f"CREATE TABLE valid_{file} AS SELECT {columns} FROM checked WHERE rule IS NULL"
        ).fetchone()[0]
        con.execute("DROP TABLE checked")
        audit.check_balance(f"raw_{file}", f"valid_{file}", removed)
    return kept
