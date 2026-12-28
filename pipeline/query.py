"""Stage 5: count patients in the private database. This is the only way out for the data."""
import os
from pathlib import Path

import duckdb

from pipeline.pseudonymise import SMALLEST_GROUP


class TooFew(Exception):
    """Fewer than SMALLEST_GROUP patients match. It never says how many, not even zero."""


def open_database() -> duckdb.DuckDBPyConnection:
    path = Path(os.environ.get("CLINICAL_DB", "out/clinical.duckdb"))
    if not path.is_file():
        raise FileNotFoundError("Private database not found")
    return duckdb.connect(str(path), read_only=True)


def refuse_small(patients: int) -> int:
    """Every count must pass through here before anyone sees it."""
    if patients < SMALLEST_GROUP:
        raise TooFew()
    return patients


def count_patients(
    con: duckdb.DuckDBPyConnection,
    diagnosis: str | None = None,
    drug: str | None = None,
    lab: str | None = None,
    lab_above: float | None = None,
    lab_below: float | None = None,
) -> int:
    """Count distinct patients who match every filter that is given.

    The SQL text is fixed. User input is only ever passed as a parameter, never joined into the SQL.
    """
    conditions, values = [], []
    if diagnosis is not None:
        conditions.append("patient_id IN (SELECT patient_id FROM conditions WHERE code = ?)")
        values += [diagnosis]
    if drug is not None:  # matches one ingredient, so "metformin" also finds "glipizide / metformin"
        conditions.append("patient_id IN (SELECT patient_id FROM medications "
                          "WHERE list_contains(string_split(drug, ' / '), ?))")
        values += [drug.lower()]
    if lab is not None:
        conditions.append("patient_id IN (SELECT patient_id FROM observations WHERE code = ? "
                          "AND (?::DOUBLE IS NULL OR value_number > ?) "
                          "AND (?::DOUBLE IS NULL OR value_number < ?))")
        values += [lab, lab_above, lab_above, lab_below, lab_below]
    if not conditions:
        raise ValueError("At least one filter is needed")
    sql = "SELECT count(*) FROM patients WHERE " + " AND ".join(conditions)
    return refuse_small(con.execute(sql, values).fetchone()[0])


# The question in the brief. It is fixed text with no inputs, so it cannot be varied to find someone.
# 'age' was calculated from the real dates before shifting. Dates are compared as whole days.
RESEARCH_SQL = """
    WITH first_metformin AS (
        SELECT patient_id, min(start_date) AS started, arg_min(age, start_date) AS age
        FROM medications
        WHERE list_contains(string_split(drug, ' / '), 'metformin')
        GROUP BY patient_id
    )
    SELECT count(*)
    FROM first_metformin AS m
    WHERE m.age >= 18
      AND EXISTS (SELECT 1 FROM conditions AS c
                  WHERE c.patient_id = m.patient_id AND c.code = '44054006')
      AND EXISTS (SELECT 1 FROM observations AS o
                  WHERE o.patient_id = m.patient_id AND o.code = '4548-4'
                    AND o.value_number > 5.7 AND o.date > m.started)
"""


def research_count(con: duckdb.DuckDBPyConnection) -> int:
    """Patients with type 2 diabetes, 18 or over at first metformin, with a later HbA1c above 5.7%."""
    return refuse_small(con.execute(RESEARCH_SQL).fetchone()[0])
