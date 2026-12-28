"""Stage 5: the API gives counts of 10 or more and nothing else."""
import duckdb
import pytest
from fastapi.testclient import TestClient

from pipeline.api import app
from pipeline.audit import Audit
from pipeline.clean import clean
from pipeline.load import load
from pipeline.pseudonymise import pseudonymise
from pipeline.validate import validate

REFUSED = {"detail": "Refused: fewer than 10 patients match, so the number is not shown."}


def people(prefix: str, number: int) -> list[str]:
    return [f"{prefix}{n}" for n in range(number)]


@pytest.fixture
def api(make_folder, tmp_path, monkeypatch) -> TestClient:
    """12 people take metformin, 10 take a combination, 9 take simvastatin. HbA1c is 5.7 or 8."""
    metformin, combination, simvastatin = people("m", 12), people("c", 10), people("s", 9)
    everyone = metformin + combination + simvastatin
    folder = make_folder(
        patients=[{"Id": i} for i in everyone],
        conditions=[{"PATIENT": i} for i in metformin] + [
            {"PATIENT": i, "CODE": "59621000"} for i in everyone],
        medications=[{"PATIENT": i} for i in metformin * 2] + [   # two prescriptions each
            {"PATIENT": i, "DESCRIPTION": "Glipizide 5 MG / Metformin 500 MG"} for i in combination] + [
            {"PATIENT": i, "DESCRIPTION": "Simvastatin 10 MG"} for i in simvastatin],
        observations=[{"PATIENT": i, "VALUE": "5.7"} for i in combination] + [
            {"PATIENT": i, "VALUE": "8"} for i in metformin])
    con = duckdb.connect()
    audit = Audit(con)
    load(con, folder, audit)
    validate(con, audit)
    clean(con, audit)
    pseudonymise(con, audit, b"made-up key used only by the tests", tmp_path / "safe.duckdb")
    monkeypatch.setenv("CLINICAL_DB", str(tmp_path / "safe.duckdb"))
    return TestClient(app)


@pytest.mark.parametrize("query, patients", [
    ("diagnosis=44054006", 12),
    ("diagnosis=59621000", 31),
    ("drug=metformin", 22),                      # people, not prescriptions, and combinations count
    ("drug=METFORMIN", 22),
    ("drug=glipizide", 10),                      # exactly 10 is allowed
    ("lab=4548-4", 22),
    ("lab=4548-4&lab_above=5.7", 12),            # above means above, not equal
    ("lab=4548-4&lab_below=6", 10),
    ("lab=4548-4&lab_above=5&lab_below=6", 10),  # one result must satisfy both limits
    ("diagnosis=44054006&drug=metformin&lab=4548-4&lab_above=5.7", 12),
])
def test_counts_distinct_patients(api, query, patients):
    response = api.get(f"/patients/count?{query}")
    assert response.status_code == 200
    assert response.json() == {"patients": patients}  # nothing but the number


@pytest.mark.parametrize("query", [
    "drug=simvastatin",                          # 9 people
    "drug=metformin&lab=4548-4&lab_above=100",   # nobody
    "drug=doesnotexist",                         # unknown name looks the same as a small group
    "diagnosis=59621000&drug=simvastatin",
])
def test_under_ten_is_refused_and_every_refusal_looks_the_same(api, query):
    response = api.get(f"/patients/count?{query}")
    assert (response.status_code, response.json()) == (403, REFUSED)


@pytest.mark.parametrize("query", [
    "",                                          # no filter
    "sql=SELECT * FROM patients",
    "drug=metformin&patient_id=abc",             # cannot ask about one person
    "drug=metformin&lab_abov=5.7",               # a typo must not be silently ignored
    "drug=metformin' OR '1'='1",
    "diagnosis=1; DROP TABLE patients",
    "lab_above=5.7",                             # a limit without a test
    "lab=4548-4&lab_above=nan",
    "lab=4548-4&lab_above=inf",
    "lab=4548-4&lab_above=high",
    "drug=metformin&drug=simvastatin",
])
def test_anything_but_the_fixed_filters_is_rejected(api, query):
    assert api.get(f"/patients/count?{query}").status_code == 422


@pytest.mark.parametrize("path", ["/patients", "/observations", "/query", "/patients/abc"])
def test_there_is_no_way_to_list_records(api, path):
    assert api.get(path).status_code == 404


def test_database_is_opened_read_only(api):
    from pipeline.query import open_database
    with pytest.raises(duckdb.Error):
        open_database().execute("DELETE FROM patients")


def test_missing_database_gives_a_clear_message(monkeypatch, tmp_path):
    monkeypatch.setenv("CLINICAL_DB", str(tmp_path / "SECRET-PLACE.duckdb"))
    response = TestClient(app).get("/patients/count?drug=metformin")
    assert response.status_code == 503 and "SECRET-PLACE" not in response.text
