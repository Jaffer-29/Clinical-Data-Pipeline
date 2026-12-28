"""Stage 1: every row is either loaded or logged, and errors never show data."""
import pytest

from pipeline.audit import Audit
from pipeline.load import LoadError, load


def test_loads_every_row_of_all_four_files(con, make_folder):
    folder = make_folder(patients=[{"Id": "p1"}, {"Id": "p2"}], observations=[{}, {}, {}])
    assert load(con, folder, Audit(con)) == {
        "patients": 2, "conditions": 1, "medications": 1, "observations": 3}


def test_everything_is_text_and_blank_or_spaces_become_null(con, make_folder):
    load(con, make_folder(observations=[{"VALUE": " 6.50 ", "ENCOUNTER": "   "}]), Audit(con))
    assert con.execute("SELECT VALUE, ENCOUNTER FROM raw_observations").fetchone() == ("6.50", None)


def test_missing_file_is_a_clear_error(con, make_folder):
    folder = make_folder()
    (folder / "conditions.csv").unlink()
    with pytest.raises(LoadError, match="conditions.csv"):
        load(con, folder, Audit(con))


def test_missing_column_is_named_but_file_contents_are_not_shown(con, make_folder):
    folder = make_folder()
    # No header row, so the first line is a patient. It must not be echoed back.
    (folder / "patients.csv").write_text("p1,1970-01-01,SECRET-NAME\n")
    with pytest.raises(LoadError, match="BIRTHDATE") as error:
        load(con, folder, Audit(con))
    assert "SECRET-NAME" not in str(error.value)


def test_columns_are_matched_by_name_not_position(con, make_folder):
    folder = make_folder()
    (folder / "conditions.csv").write_text(
        "CODE,EXTRA,DESCRIPTION,ENCOUNTER,PATIENT,STOP,START\n44054006,x,Diabetes,e1,p1,,2010-01-01\n")
    load(con, folder, Audit(con))
    assert con.execute("SELECT PATIENT, CODE FROM raw_conditions").fetchone() == ("p1", "44054006")


@pytest.mark.parametrize("bad_line", [
    "2010-01-01,,p1,SECRET\n",                               # too few columns
    "2010-01-01,,p1,e1,44054006,Diabetes,SECRET,SECRET\n",   # too many columns
])
def test_malformed_line_is_logged_with_its_line_number_only(con, make_folder, bad_line):
    folder = make_folder()
    with open(folder / "conditions.csv", "a", newline="\r\n") as handle:
        handle.write(bad_line + "2012-01-01,,p1,e1,1,Good row\n")
    audit = Audit(con)
    assert load(con, folder, audit)["conditions"] == 2
    assert audit.removed_rows() == [("conditions", "line 3", "malformed_line")]


def test_quoted_commas_and_accents_survive(con, make_folder):
    load(con, make_folder(conditions=[{"DESCRIPTION": 'Café, "quoted"'}]), Audit(con))
    assert con.execute("SELECT DESCRIPTION FROM raw_conditions").fetchone() == ('Café, "quoted"',)


def test_mixed_line_endings_stop_the_run_without_showing_data(con, make_folder):
    folder = make_folder(conditions=[{"DESCRIPTION": "SECRET"}])  # written with \r\n
    with open(folder / "conditions.csv", "a", newline="") as handle:
        handle.write("2012-01-01,,p1,e1,1,SECRET\n")
    with pytest.raises(LoadError, match="conditions.csv.*line endings") as error:
        load(con, folder, Audit(con))
    assert "SECRET" not in str(error.value)


def test_lines_swallowed_by_a_stray_quote_are_reported(con, make_folder):
    folder = make_folder()
    header = "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION\n"
    good = "2010-01-01,,p1,e1,1,Good\n"
    (folder / "conditions.csv").write_text(header + good + '2010-01-01,,p1,e1,1,"Oops\n' + good * 2)
    audit = Audit(con)
    load(con, folder, audit)
    # 5 lines: 1 header, 1 loaded, 1 logged as malformed, 2 swallowed by the open quote
    assert ("conditions", "line_hidden_by_quote", "flagged", 2) in audit.counts()
