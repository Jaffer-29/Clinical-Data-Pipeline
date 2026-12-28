"""Stage 6: break the pipeline on purpose, and compare it with the independent cross-check."""
import random
from datetime import date, timedelta

import duckdb
import pytest
from fastapi.testclient import TestClient

import crosscheck
from pipeline.api import app
from pipeline.audit import Audit
from pipeline.clean import clean
from pipeline.load import load
from pipeline.pseudonymise import pseudonymise
from pipeline.query import TooFew, research_count
from pipeline.validate import validate

KEY = b"made-up key used only by the tests"
TEN = [f"p{n}" for n in range(10)]


def pipeline_answer(folder, database) -> tuple[int | None, Audit]:
    """The answer (None if refused) and the audit record."""
    con = duckdb.connect()
    audit = Audit(con)
    load(con, folder, audit)
    validate(con, audit)
    clean(con, audit)
    database.unlink(missing_ok=True)
    pseudonymise(con, audit, KEY, database)
    with duckdb.connect(str(database), read_only=True) as safe:
        try:
            return research_count(safe), audit
        except TooFew:
            return None, audit


@pytest.mark.parametrize("name, bad_test, reason", [
    ("wrong unit", {"VALUE": "48", "UNITS": "mmol/mol"}, "wrong_unit"),
    ("wrong unit hidden behind the right label", {"VALUE": "48"}, "impossible_value"),
    ("impossible date", {"DATE": "2021-02-30T08:00:00Z"}, "impossible_date"),
    ("date in the future", {"DATE": "2999-01-01T08:00:00Z"}, "impossible_date"),
    ("unknown patient", {"PATIENT": "nobody"}, "unknown_patient"),
    ("not a number", {"VALUE": "NaN"}, "not_a_number"),
    ("ID number in the code column", {"CODE": "000-00-0001"}, "bad_code"),
])
def test_bad_lab_result_is_logged_and_cannot_change_the_answer(make_folder, tmp_path, name, bad_test, reason):
    """Ten people count. An eleventh would also count if the bad row were believed."""
    ids = TEN + ["p10"]
    folder = make_folder(
        patients=[{"Id": i} for i in ids], conditions=[{"PATIENT": i} for i in ids],
        medications=[{"PATIENT": i} for i in ids],
        observations=[{"PATIENT": i} for i in TEN] + [{"PATIENT": "p10", **bad_test}])
    answer, audit = pipeline_answer(folder, tmp_path / "safe.duckdb")
    assert answer == 10
    assert audit.removed_rows() == [("observations", "record 11", reason)]
    assert crosscheck.count(folder) == 10


def test_duplicate_rows_cannot_lift_a_small_group_over_the_limit(make_folder, tmp_path):
    nine = TEN[:9]
    folder = make_folder(
        patients=[{"Id": i} for i in nine], conditions=[{"PATIENT": i} for i in nine],
        medications=[{"PATIENT": i} for i in nine], observations=[{"PATIENT": i} for i in nine * 3])
    answer, audit = pipeline_answer(folder, tmp_path / "safe.duckdb")
    assert answer is None  # refused
    assert ("observations", "exact_duplicate", "removed", 18) in audit.counts()
    assert crosscheck.count(folder) == 9


def test_query_built_to_single_out_one_person_is_refused(make_folder, tmp_path, monkeypatch):
    """Everyone has diabetes, but only one person has the rare second diagnosis."""
    folder = make_folder(
        patients=[{"Id": i} for i in TEN],
        conditions=[{"PATIENT": i} for i in TEN] + [{"PATIENT": "p0", "CODE": "427089005"}])
    pipeline_answer(folder, tmp_path / "safe.duckdb")
    monkeypatch.setenv("CLINICAL_DB", str(tmp_path / "safe.duckdb"))
    api = TestClient(app)
    assert api.get("/patients/count?diagnosis=44054006").json() == {"patients": 10}
    assert api.get("/patients/count?diagnosis=427089005").status_code == 403
    assert api.get("/patients/count?patient_id=p0").status_code == 422


def random_folder(make_folder, seed: int):
    """300 made-up people close to every boundary in the question, with bad rows mixed in."""
    pick = random.Random(seed)
    files = {"patients": [], "conditions": [], "medications": [], "observations": []}
    for n in range(300):
        birth = date(1990, 1, 1) + timedelta(pick.randrange(4000))
        start = birth + timedelta(6574 + pick.choice([-400, -2, -1, 0, 1, 2, 400, 3000]))
        who = {"PATIENT": f"p{n}"}
        files["patients"].append({"Id": f"p{n}", "BIRTHDATE": pick.choice([str(birth)] * 30 + ["", "1990-02-31"])})
        files["conditions"].append({**who, "CODE": pick.choice(["44054006"] * 6 + ["15777000", "bad"]),
                                    "START": pick.choice([str(start), "2020-01-01"])})
        for _ in range(pick.randrange(4)):
            day = start + timedelta(pick.choice([0, 0, 1, 30]))
            files["medications"].append({**who, "START": f"{day}T{pick.randrange(24):02}:00:00Z", "DESCRIPTION":
                pick.choice(["metformin hcl 500mg tablet", "Metformin 1 G", "Glipizide 5 MG / Metformin 500 MG",
                             "Janumet 50/500", "Simvastatin 10 MG"])})
        for _ in range(pick.randrange(4)):
            day = start + timedelta(pick.choice([-5, 0, 0, 1, 2, 30, 31]))
            row = {**who, "DATE": pick.choice([f"{day}T{pick.randrange(24):02}:30:00Z"] * 9 + ["2015-02-29"]),
                   "VALUE": pick.choice(["5.6", "5.7", "5.8", "9", "9", "NaN", "", "48"]),
                   "UNITS": pick.choice(["%"] * 9 + ["mmol/mol"])}
            files["observations"] += [row] * pick.choice([1, 1, 1, 2])
    return make_folder(**files)


@pytest.mark.parametrize("seed", range(20))
def test_two_independent_programs_agree_on_messy_data(make_folder, tmp_path, seed):
    folder = random_folder(make_folder, seed)
    answer, _ = pipeline_answer(folder, tmp_path / "safe.duckdb")
    assert answer is not None and answer == crosscheck.count(folder)


def test_crosscheck_shares_no_code_with_the_pipeline():
    source = open(crosscheck.__file__, encoding="utf-8").read()
    assert "pipeline" not in source.split('"""', 2)[2] and "duckdb" not in source.split('"""', 2)[2]
