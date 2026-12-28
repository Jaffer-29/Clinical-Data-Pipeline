"""Stage 3: remove repeats and write every value in one standard way."""
import duckdb

from pipeline.audit import Audit
from pipeline.drugs import REFERENCE, UNKNOWN, generic_name
from pipeline.load import COLUMNS

AFTER_DEATH = "coalesce(real_day({day}) > death_date, false) AS after_death"
JOIN_DEATH = "LEFT JOIN clean_patients p ON p.patient = e.PATIENT"

CLEAN_SQL = {
    # Names, address and ID numbers stay only until stage 4 replaces them. All of this is in memory.
    "patients": """
        SELECT Id AS patient, real_day(BIRTHDATE) AS birth_date, real_day(DEATHDATE) AS death_date,
               CASE WHEN GENDER IN ('M', 'F') THEN GENDER ELSE 'unknown' END AS gender,
               SSN, DRIVERS, PASSPORT, FIRST, LAST, MAIDEN, ADDRESS
        FROM unique_rows""",
    "conditions": """
        SELECT PATIENT AS patient, ENCOUNTER AS encounter, real_day(START) AS start_date,
               real_day(STOP) AS stop_date, CODE AS code, DESCRIPTION AS description
        FROM unique_rows""",
    "medications": f"""
        SELECT e.PATIENT AS patient, ENCOUNTER AS encounter, PAYER AS payer,
               real_day(START) AS start_date, real_day(STOP) AS stop_date, CODE AS code,
               d.generic AS drug, REASONCODE AS reason_code, {AFTER_DEATH.format(day='START')}
        FROM unique_rows e LEFT JOIN drug_names d USING (DESCRIPTION) {JOIN_DEATH}""",
    "observations": f"""
        SELECT record, e.PATIENT AS patient, ENCOUNTER AS encounter, real_day(DATE) AS date,
               e.CODE AS code,
               -- A value is kept only for a test on our lists. Any other could be an ID or free text.
               CASE WHEN is_numeric AND u.code IS NOT NULL
                    THEN round(try_cast(e.VALUE AS DOUBLE) * coalesce(f.multiply_by, 1), 6)
                    END AS value_number,
               t.value AS value_text,
               u.unit,
               u.code IS NOT NULL OR e.CODE IN (SELECT code FROM text_values) AS listed,
               f.multiply_by, {AFTER_DEATH.format(day='DATE')}
        FROM unique_rows e {JOIN_DEATH}
        LEFT JOIN units u ON u.code = e.CODE
        LEFT JOIN text_values t ON t.code = e.CODE AND t.value = e.VALUE AND NOT is_numeric
        LEFT JOIN unit_fixes f ON f.code = e.CODE AND f.written_unit = e.UNITS
             AND try_cast(e.VALUE AS DOUBLE) >= coalesce(f.from_value, '-inf'::DOUBLE)
             AND try_cast(e.VALUE AS DOUBLE) < coalesce(f.below_value, 'inf'::DOUBLE)""",
}

# Rows kept but altered or marked: (file, rule, action, table to look in, condition)
NOTES = [
    ("patients", "gender_to_unknown", "changed", "clean_patients", "gender = 'unknown'"),
    ("medications", "timestamp_to_date", "changed", "unique_rows", "length(START) > 10"),
    ("medications", "drug_to_generic_name", "changed", "clean_medications",
     f"drug NOT LIKE '%{UNKNOWN}%'"),
    ("medications", "drug_not_recognised", "flagged", "clean_medications",
     f"drug LIKE '%{UNKNOWN}%'"),
    ("medications", "after_death", "flagged", "clean_medications", "after_death"),
    ("observations", "timestamp_to_date", "changed", "unique_rows", "length(DATE) > 10"),
    ("observations", "unit_label_fixed", "changed", "clean_observations", "multiply_by = 1"),
    ("observations", "value_converted", "changed", "clean_observations", "multiply_by <> 1"),
    ("observations", "text_not_approved", "changed", "clean_observations",
     "listed AND value_number IS NULL AND value_text IS NULL"),
    ("observations", "lab_not_in_reference", "changed", "clean_observations", "NOT listed"),
    ("observations", "after_death", "flagged", "clean_observations", "after_death"),
]


def remove_repeats(con: duckdb.DuckDBPyConnection, audit: Audit, file: str) -> int:
    """Keep the first copy of each fully identical row, compared on the original columns."""
    original_columns = ", ".join(f'"{name}"' for name in COLUMNS[file])
    con.execute(f"""CREATE OR REPLACE TEMP TABLE unique_rows AS
                    SELECT * FROM valid_{file}
                    QUALIFY row_number() OVER (PARTITION BY {original_columns} ORDER BY record) = 1""")
    return audit.remove(file, f"""SELECT 'record ' || record AS position, 'exact_duplicate' AS rule
                                  FROM valid_{file} ANTI JOIN unique_rows USING (record)""")


def clean(con: duckdb.DuckDBPyConnection, audit: Audit) -> dict[str, int]:
    """Create clean_<file> tables and return the number of rows in each."""
    con.execute("CREATE TABLE drug_names (DESCRIPTION TEXT, generic TEXT)")
    names = con.execute("SELECT DISTINCT DESCRIPTION FROM valid_medications").fetchall()
    if names:
        con.executemany("INSERT INTO drug_names VALUES (?, ?)",
                        [(name, generic_name(name)) for (name,) in names])
    con.execute("CREATE TABLE text_values AS SELECT * FROM read_csv($path, header = true, "
                "columns = {code: 'VARCHAR', value: 'VARCHAR'})",
                {"path": str(REFERENCE / "text_values.csv")})
    kept = {}
    for file, sql in CLEAN_SQL.items():  # patients come first because events need the death date
        removed = remove_repeats(con, audit, file)
        kept[file] = con.execute(f"CREATE TABLE clean_{file} AS {sql}").fetchone()[0]
        audit.check_balance(f"valid_{file}", f"clean_{file}", removed)
        for note_file, rule, action, table, condition in NOTES:
            if note_file == file:
                audit.note(file, rule, action, con.execute(
                    f"SELECT count(*) FROM {table} WHERE {condition}").fetchone()[0])
        if file == "medications":  # kept: these cannot change a count of patients
            audit.note(file, "differs_only_in_cost", "flagged", con.execute(
                """SELECT count(*) - count(DISTINCT (START, STOP, PATIENT, PAYER, ENCOUNTER, CODE,
                                                     DESCRIPTION, DISPENSES, REASONCODE))
                   FROM unique_rows""").fetchone()[0])
    con.execute("ALTER TABLE clean_observations DROP COLUMN multiply_by")
    con.execute("ALTER TABLE clean_observations DROP COLUMN listed")
    return kept
