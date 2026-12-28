"""Stage 2: each bad row is removed once, with a reason and without its contents."""
from datetime import date

import pytest

from pipeline.audit import Audit
from pipeline.load import load
from pipeline.validate import validate


def run(con, folder) -> tuple[dict, Audit]:
    audit = Audit(con)
    load(con, folder, audit)
    return validate(con, audit, today=date(2026, 12, 27)), audit


def test_good_rows_all_pass(con, make_folder):
    rows, audit = run(con, make_folder())
    assert rows == {"patients": 1, "conditions": 1, "medications": 1, "observations": 1}
    assert audit.counts() == []


@pytest.mark.parametrize("file, bad, rule", [
    ("conditions", {"PATIENT": ""}, "missing_patient"),
    ("conditions", {"CODE": ""}, "missing_code"),
    ("conditions", {"START": ""}, "missing_date"),
    ("conditions", {"PATIENT": "nobody"}, "unknown_patient"),
    ("conditions", {"START": "2021-02-30"}, "impossible_date"),
    ("conditions", {"START": "2021-13-01"}, "impossible_date"),
    ("conditions", {"START": "03/04/2020"}, "impossible_date"),   # day or month first? Do not guess
    ("conditions", {"START": "2027-01-01"}, "impossible_date"),   # after 'today'
    ("conditions", {"START": "1850-01-01"}, "impossible_date"),
    ("medications", {"START": "2021-02-29T08:00:00Z"}, "impossible_date"),  # not a leap year
    ("medications", {"START": "1969-12-31T23:59:59Z"}, "before_birth"),
    ("medications", {"DESCRIPTION": ""}, "missing_drug_name"),
    ("conditions", {"CODE": "SECRET-NAME"}, "bad_code"),
    ("conditions", {"CODE": "44054006x"}, "bad_code"),
    ("conditions", {"CODE": "12345"}, "bad_code"),                # SNOMED has 6 to 18 digits
    ("conditions", {"CODE": "4548-4"}, "bad_code"),               # a lab code in the wrong file
    ("medications", {"CODE": "SECRET"}, "bad_code"),
    ("medications", {"CODE": "123456789"}, "bad_code"),           # RxNorm has at most 8 digits
    ("observations", {"CODE": "SECRET"}, "bad_code"),
    ("observations", {"CODE": "000-00-0001"}, "bad_code"),        # looks like an SSN
    ("observations", {"CODE": "4548"}, "bad_code"),
    ("observations", {"DATE": "not a date"}, "impossible_date"),
    ("observations", {"VALUE": ""}, "missing_value"),
    ("observations", {"VALUE": "high"}, "not_a_number"),
    ("observations", {"VALUE": "NaN"}, "not_a_number"),
    ("observations", {"VALUE": "inf"}, "not_a_number"),
    ("observations", {"UNITS": "mmol/mol", "VALUE": "48"}, "wrong_unit"),
    ("observations", {"UNITS": ""}, "wrong_unit"),
    ("observations", {"VALUE": "48"}, "impossible_value"),        # mmol/mol mislabelled as %
    ("observations", {"TYPE": "text", "VALUE": "high"}, "not_a_number"),  # HbA1c is always numeric
])
def test_bad_event_row_is_removed_with_a_reason(con, make_folder, file, bad, rule):
    rows, audit = run(con, make_folder(**{file: [{}, bad]}))
    assert rows[file] == 1
    assert audit.removed_rows() == [(file, "record 2", rule)]


@pytest.mark.parametrize("bad, rule", [
    ({"Id": ""}, "missing_patient"),
    ({"BIRTHDATE": ""}, "missing_date"),
    ({"BIRTHDATE": "1970-02-30"}, "impossible_date"),
])
def test_bad_patient_is_removed(con, make_folder, bad, rule):
    rows, audit = run(con, make_folder(patients=[{}, {"Id": "p2", **bad}]))
    assert rows["patients"] == 1
    assert audit.removed_rows() == [("patients", "record 2", rule)]


def test_events_of_a_removed_patient_get_their_own_reason(con, make_folder):
    _, audit = run(con, make_folder(patients=[{}, {"Id": "p2", "BIRTHDATE": "bad"}],
                                    conditions=[{"PATIENT": "p2"}]))
    assert ("conditions", "record 1", "patient_was_removed") in audit.removed_rows()


def test_same_id_with_different_details_is_removed_because_we_cannot_tell_who_is_right(con, make_folder):
    rows, audit = run(con, make_folder(patients=[{}, {"BIRTHDATE": "1980-01-01"}, {"Id": "p2"}]))
    assert rows["patients"] == 1
    assert [r[2] for r in audit.removed_rows() if r[0] == "patients"] == ["conflicting_patient"] * 2


def test_exact_copy_of_a_patient_is_not_a_conflict_and_does_not_multiply_events(con, make_folder):
    rows, _ = run(con, make_folder(patients=[{}, {}]))
    assert rows == {"patients": 2, "conditions": 1, "medications": 1, "observations": 1}


def test_shared_ssn_is_allowed_because_id_is_the_key(con, make_folder):
    rows, audit = run(con, make_folder(patients=[{"Id": "p1"}, {"Id": "p2"}]))  # same default SSN
    assert rows["patients"] == 2 and audit.counts() == []


@pytest.mark.parametrize("stop", ["2009-12-31T00:00:00Z", "2021-02-30T00:00:00Z"])
def test_bad_stop_is_blanked_but_the_row_is_kept(con, make_folder, stop):
    rows, audit = run(con, make_folder(medications=[{"STOP": stop}]))
    assert rows["medications"] == 1
    assert con.execute("SELECT STOP FROM valid_medications").fetchone() == (None,)
    assert audit.counts() == [("medications", "bad_stop_date", "changed", 1)]


def test_bad_death_date_is_blanked_but_the_patient_is_kept(con, make_folder):
    rows, audit = run(con, make_folder(patients=[{"DEATHDATE": "1960-01-01"}]))
    assert rows["patients"] == 1
    assert audit.counts() == [("patients", "bad_death_date", "changed", 1)]


@pytest.mark.parametrize("file, code", [
    ("conditions", "368581000119106"), ("medications", "860975"), ("observations", "718-7"),
    ("observations", "29303009"),                                 # SNOMED codes do occur here
    ("observations", "QOLS")])                                    # and so do the simulator's scores
def test_expected_code_formats_are_accepted(con, make_folder, file, code):
    unit = {"UNITS": {"718-7": "g/dL", "QOLS": "{score}"}.get(code, "")} if file == "observations" else {}
    rows, audit = run(con, make_folder(**{file: [{"CODE": code, **unit}]}))
    assert rows[file] == 1 and audit.counts() == []


def test_row_with_two_problems_is_logged_once(con, make_folder):
    _, audit = run(con, make_folder(observations=[{"DATE": "bad", "VALUE": "bad"}]))
    assert audit.removed_rows() == [("observations", "record 1", "impossible_date")]


def test_reject_file_contains_no_values_from_the_data(con, make_folder, tmp_path):
    _, audit = run(con, make_folder(
        patients=[{}, {"Id": "SECRET-ID", "BIRTHDATE": "bad", "LAST": "SECRET-NAME"}],
        observations=[{"PATIENT": "SECRET-ID"}, {"VALUE": "SECRET-VALUE"}, {"CODE": "SECRET-CODE"}]))
    audit.write_csv(tmp_path / "removed.csv")
    text = (tmp_path / "removed.csv").read_text()
    assert text.count("\n") == 5 and "SECRET" not in text
