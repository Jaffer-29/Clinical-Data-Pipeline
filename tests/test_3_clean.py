"""Stage 3: one row per fact, one date format, one unit per test, generic drug names."""
from datetime import date

import pytest

from pipeline.audit import Audit
from pipeline.clean import clean
from pipeline.drugs import generic_name
from pipeline.load import load
from pipeline.validate import validate


def run(con, folder) -> tuple[dict, Audit]:
    audit = Audit(con)
    load(con, folder, audit)
    validate(con, audit, today=date(2026, 12, 27))
    return clean(con, audit), audit


def test_exact_repeats_are_removed_and_the_first_copy_is_kept(con, make_folder):
    rows, audit = run(con, make_folder(patients=[{}, {}], observations=[{}, {"VALUE": "7"}, {}, {}]))
    assert rows["patients"] == 1 and rows["observations"] == 2
    assert audit.removed_rows() == [
        ("observations", "record 3", "exact_duplicate"),
        ("observations", "record 4", "exact_duplicate"),
        ("patients", "record 2", "exact_duplicate")]


def test_rows_that_differ_in_any_field_are_not_duplicates(con, make_folder):
    rows, audit = run(con, make_folder(
        observations=[{}, {"DATE": "2011-01-01T08:00:01Z"}],
        medications=[{"BASE_COST": "1"}, {"BASE_COST": "2"}]))
    assert rows["observations"] == 2 and rows["medications"] == 2
    assert ("medications", "differs_only_in_cost", "flagged", 1) in audit.counts()


@pytest.mark.parametrize("written", [
    "2015-03-01", "2015-03-01T00:00:00Z", "2015-03-01T23:59:59Z", "2015-03-01T23:30:00-08:00"])
def test_dates_keep_the_day_as_written(con, make_folder, written):
    run(con, make_folder(observations=[{"DATE": written}], medications=[{"START": written}]))
    assert con.execute("SELECT date FROM clean_observations").fetchone() == (date(2015, 3, 1),)
    assert con.execute("SELECT start_date FROM clean_medications").fetchone() == (date(2015, 3, 1),)


@pytest.mark.parametrize("code, value, unit, new_value, new_unit", [
    ("4548-4", "5.7", "%", 5.7, "%"),               # untouched
    ("10834-0", "2.7", "g/L", 2.7, "g/dL"),         # wrong label: keep the value
    ("10834-0", "27", "g/L", 2.7, "g/dL"),          # real g/L: convert
    ("10834-0", "2.7", "g/dL", 2.7, "g/dL"),
    ("2885-2", "72", "g/dL", 7.2, "g/dL"),          # really g/L: convert
    ("2885-2", "7.2", "g/dL", 7.2, "g/dL"),
    ("1742-6", "40", "[iU]/L", 40, "U/L"),          # two spellings of one unit
    ("33914-3", "70", "mL/min", 70, "mL/min/{1.73_m2}"),
])
def test_each_lab_test_ends_with_one_unit(con, make_folder, code, value, unit, new_value, new_unit):
    run(con, make_folder(observations=[{"CODE": code, "VALUE": value, "UNITS": unit}]))
    assert con.execute("SELECT value_number, unit FROM clean_observations").fetchall() == [
        (new_value, new_unit)]


def test_unit_changes_are_counted(con, make_folder):
    _, audit = run(con, make_folder(observations=[
        {"CODE": "10834-0", "VALUE": "2.7", "UNITS": "g/L"},
        {"CODE": "2885-2", "VALUE": "72", "UNITS": "g/dL"}, {}]))
    assert ("observations", "unit_label_fixed", "changed", 1) in audit.counts()
    assert ("observations", "value_converted", "changed", 1) in audit.counts()


SMOKING = {"CODE": "72166-2", "TYPE": "text", "UNITS": ""}


@pytest.mark.parametrize("change, kept", [
    ({"VALUE": "Never smoker"}, "Never smoker"),
    ({"VALUE": "Smokes with SECRET-NAME"}, None),              # free text could name someone
    ({"VALUE": "HIV positive"}, None),                         # approved, but for a different test
])
def test_only_approved_text_results_are_kept(con, make_folder, change, kept):
    rows, audit = run(con, make_folder(observations=[{**SMOKING, **change}]))
    assert rows["observations"] == 1  # the row itself always stays
    assert con.execute("SELECT value_text FROM clean_observations").fetchone() == (kept,)
    noted = ("observations", "text_not_approved", "changed", 1) in audit.counts()
    assert noted == (kept is None)


@pytest.mark.parametrize("row", [
    {"CODE": "99999-9", "VALUE": "123456789", "UNITS": "SECRET"},            # could be an ID number
    {"CODE": "99999-9", "VALUE": "Never smoker", "TYPE": "text", "UNITS": ""},
    {"CODE": "29303009", "VALUE": "0.1 0.2 " * 300, "TYPE": "text", "UNITS": ""},   # ECG signal
])
def test_value_of_a_lab_test_not_on_our_list_is_not_kept(con, make_folder, row):
    rows, audit = run(con, make_folder(observations=[row]))
    assert rows["observations"] == 1  # we still know that the test was done
    assert con.execute("SELECT value_number, value_text, unit FROM clean_observations").fetchone() == (
        None, None, None)
    assert ("observations", "lab_not_in_reference", "changed", 1) in audit.counts()


@pytest.mark.parametrize("written, kept", [
    ("M", "M"), ("F", "F"), ("", "unknown"), ("X", "unknown"), ("SECRET-NAME", "unknown")])
def test_only_known_gender_codes_are_kept(con, make_folder, written, kept):
    _, audit = run(con, make_folder(patients=[{"GENDER": written}]))
    assert con.execute("SELECT gender FROM clean_patients").fetchone() == (kept,)
    noted = ("patients", "gender_to_unknown", "changed", 1) in audit.counts()
    assert noted == (kept == "unknown")


def test_events_after_death_are_kept_and_flagged(con, make_folder):
    rows, audit = run(con, make_folder(
        patients=[{"DEATHDATE": "2011-01-01"}],
        observations=[{}, {"DATE": "2011-01-02T08:00:00Z"}]))  # day of death, then the day after
    assert rows["observations"] == 2
    assert con.execute("SELECT after_death FROM clean_observations ORDER BY date").fetchall() == [
        (False,), (True,)]
    assert ("observations", "after_death", "flagged", 1) in audit.counts()


@pytest.mark.parametrize("written, generic", [
    ("24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet", "metformin"),
    ("Glipizide 5 MG / Metformin Hydrochloride 500 MG Oral Tablet", "glipizide / metformin"),
    ("Metformin hydrochloride 500 MG / sitagliptin 50 MG Oral Tablet [Janumet]",
     "metformin / sitagliptin"),
    ("Metformin/Glipizide", "glipizide / metformin"),
    ("Janumet 50/500 Oral Tablet", "metformin / sitagliptin"),
    ("Metformin Oral Tablet", "metformin"),
    ("metformin", "metformin"),
    ("Metformin 1 G Oral Tablet", "metformin"),
    ("metformin hcl 500mg tablet", "metformin"),
    ("Metformin Hydrochloride ER 500 MG", "metformin"),
    ("500 MG METFORMIN", "metformin"),
    ("Sitagliptin-Metformin 50/500 mg tab", "metformin / sitagliptin"),
    ("glipizide 5mg + metformin 500mg", "glipizide / metformin"),
    ("Glucophage XR 500mg", "metformin"),
    ("Simvastatin", "simvastatin"),
    ("lisinopril tab 10mg", "lisinopril"),
    ("amlodipine besylate 5mg tablet", "amlodipine"),
    ("Levothyroxine Oral Tablet", "levothyroxine"),
    ("Ethinyl Estradiol 0.02 MG", "ethinyl estradiol"),           # not also "estradiol"
    ("Gabapentin 300mg capsule", "gabapentin"),                   # new drug, name is before strength
    ("Metformin 500 MG / Newdrug", "metformin / unrecognised"),   # do not hide the unknown part
    ("Mysterybrand Day Pack", "unrecognised"),
    ("ask Dr SECRET about dose", "unrecognised"),
    ("amLODIPine 2.5 MG Oral Tablet", "amlodipine"),
    ("Amlodipine 5 MG Oral Tablet", "amlodipine"),
    ("NDA020503 200 ACTUAT Albuterol 0.09 MG/ACTUAT Metered Dose Inhaler", "albuterol"),
    ("0.25 ML Leuprolide Acetate 30 MG/ML Prefilled Syringe", "leuprolide"),
    ("ferrous sulfate 325 MG Oral Tablet", "ferrous sulfate"),
    ("Yaz 28 Day Pack", "drospirenone / ethinyl estradiol"),
    ("insulin human  isophane 70 UNT/ML / Regular Insulin  Human 30 UNT/ML Injectable Suspension "
     "[Humulin]", "insulin human isophane / regular insulin human"),
])
def test_generic_names(written, generic):
    assert generic_name(written) == generic


def test_unrecognised_drug_is_flagged_and_its_text_is_not_kept(con, make_folder):
    rows, audit = run(con, make_folder(medications=[{"DESCRIPTION": "Tablet for SECRET-NAME"}]))
    assert rows["medications"] == 1
    assert con.execute("SELECT drug FROM clean_medications").fetchone() == ("unrecognised",)
    assert ("medications", "drug_not_recognised", "flagged", 1) in audit.counts()
