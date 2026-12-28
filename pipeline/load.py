"""Stage 1: read the four CSV files into memory as plain text.

Everything stays text so that a bad date or number becomes a logged reject in stage 2
instead of crashing the load. Raw rows are never written to disk.
"""
import csv
from pathlib import Path

import duckdb

from pipeline.audit import Audit

COLUMNS: dict[str, list[str]] = {
    "patients": (
        "Id BIRTHDATE DEATHDATE SSN DRIVERS PASSPORT PREFIX FIRST LAST SUFFIX MAIDEN MARITAL RACE "
        "ETHNICITY GENDER BIRTHPLACE ADDRESS CITY STATE COUNTY ZIP LAT LON HEALTHCARE_EXPENSES "
        "HEALTHCARE_COVERAGE").split(),
    "conditions": "START STOP PATIENT ENCOUNTER CODE DESCRIPTION".split(),
    "medications": (
        "START STOP PATIENT PAYER ENCOUNTER CODE DESCRIPTION BASE_COST PAYER_COVERAGE DISPENSES "
        "TOTALCOST REASONCODE REASONDESCRIPTION").split(),
    "observations": "DATE PATIENT ENCOUNTER CODE DESCRIPTION VALUE UNITS TYPE".split(),
}


class LoadError(Exception):
    """A problem with the folder. Its message never includes file contents."""


def read_header(path: Path, required: list[str]) -> list[str]:
    if not path.is_file():
        raise LoadError(f"Missing file: {path.name}")
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            header = next(csv.reader(handle), [])
    except UnicodeDecodeError:
        raise LoadError(f"{path.name} is not UTF-8 text") from None
    missing = [name for name in required if name not in header]
    if missing:
        raise LoadError(f"{path.name} is missing columns: {', '.join(missing)}")
    if len(set(header)) != len(header):
        raise LoadError(f"{path.name} has a repeated column name")
    return header


def count_lines(path: Path) -> int:
    with open(path, "rb") as handle:
        return sum(1 for line in handle if line.strip())


def load(con: duckdb.DuckDBPyConnection, folder: Path, audit: Audit) -> dict[str, int]:
    """Create raw_<file> tables and return the number of rows loaded into each."""
    loaded = {}
    for file, required in COLUMNS.items():
        path = Path(folder) / f"{file}.csv"
        header = read_header(path, required)
        # Blank and spaces-only cells both become NULL. 'record' is the row's place among the
        # readable rows, so someone who holds the raw file can find a rejected row.
        cells = ", ".join(f'nullif(trim("{name}"), \'\') AS "{name}"' for name in required)
        try:
            # Strict parsing on purpose: the lenient mode silently accepts lines with extra columns.
            con.execute(
                f"""CREATE TABLE raw_{file} AS
                    SELECT row_number() OVER () AS record, {cells}
                    FROM read_csv($path, columns = $columns, header = true, delim = ',',
                                  quote = '"', escape = '"', auto_detect = false,
                                  store_rejects = true, rejects_table = 'bad_lines',
                                  rejects_scan = 'bad_scans')""",
                {"path": str(path), "columns": {name: "VARCHAR" for name in header}})
        except duckdb.Error:
            # DuckDB's own message can quote the bad line, so it is replaced, not repeated.
            raise LoadError(f"{path.name} cannot be parsed as CSV. "
                            "Check for mixed line endings (\\r\\n and \\n).") from None
        # DuckDB also keeps the text of each bad line. We copy only its number, then drop it.
        bad = audit.remove(file, "SELECT DISTINCT 'line ' || line AS position, "
                                 "'malformed_line' AS rule FROM bad_lines")
        con.execute("DROP TABLE bad_lines; DROP TABLE bad_scans")
        loaded[file] = con.execute(f"SELECT count(*) FROM raw_{file}").fetchone()[0]
        # A stray quote can absorb the lines after it, so compare with the file's own line count.
        hidden = count_lines(path) - 1 - loaded[file] - bad
        audit.note(file, "line_hidden_by_quote", "flagged", max(hidden, 0))
    return loaded
