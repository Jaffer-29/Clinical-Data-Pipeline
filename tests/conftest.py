"""Made-up data builder. No row here comes from the real files."""
import csv
from pathlib import Path
from typing import Callable

import duckdb
import pytest

from pipeline.load import COLUMNS

# A valid row for each file. Tests override only the fields they care about.
DEFAULTS: dict[str, dict[str, str]] = {
    "patients": {
        "Id": "p1", "BIRTHDATE": "1970-01-01", "SSN": "000-00-0001", "FIRST": "Testname",
        "LAST": "Madeup", "ADDRESS": "1 Fake Street", "GENDER": "F",
    },
    "conditions": {
        "START": "2010-01-01", "PATIENT": "p1", "ENCOUNTER": "e1",
        "CODE": "44054006", "DESCRIPTION": "Diabetes",
    },
    "medications": {
        "START": "2010-01-01T08:00:00Z", "PATIENT": "p1", "ENCOUNTER": "e1", "CODE": "860975",
        "DESCRIPTION": "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet",
    },
    "observations": {
        "DATE": "2011-01-01T08:00:00Z", "PATIENT": "p1", "ENCOUNTER": "e1", "CODE": "4548-4",
        "DESCRIPTION": "Hemoglobin A1c", "VALUE": "6.5", "UNITS": "%", "TYPE": "numeric",
    },
}

Rows = list[dict[str, str]]


@pytest.fixture
def make_folder(tmp_path: Path) -> Callable[..., Path]:
    """make_folder(observations=[{"UNITS": "mmol/mol"}]) writes all four CSV files."""
    def build(**files: Rows) -> Path:
        for name, columns in COLUMNS.items():
            rows = files.get(name, [{}])
            with open(tmp_path / f"{name}.csv", "w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, columns)
                writer.writeheader()
                writer.writerows({**DEFAULTS[name], **row} for row in rows)
        return tmp_path
    return build


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    return duckdb.connect()
