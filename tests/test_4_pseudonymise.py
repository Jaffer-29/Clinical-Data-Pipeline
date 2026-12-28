"""Stage 4: made-up IDs, shifted dates, and nothing that identifies a patient on disk."""
import stat
import sys
from datetime import date

import duckdb
import pytest

from pipeline.audit import Audit
from pipeline.clean import clean
from pipeline.load import load
from pipeline.pseudonymise import KeyProblem, date_offset, get_key, pseudonymise, stable_id
from pipeline.validate import validate

KEY = b"made-up key used only by the tests"


def run(folder, database, key: bytes = KEY) -> tuple[duckdb.DuckDBPyConnection, Audit]:
    con = duckdb.connect()
    audit = Audit(con)
    load(con, folder, audit)
    validate(con, audit, today=date(2026, 12, 27))
    clean(con, audit)
    pseudonymise(con, audit, key, database)
    return duckdb.connect(str(database), read_only=True), audit


def all_cells(con) -> list[str]:
    tables = [name for (name,) in con.execute("SHOW TABLES").fetchall()]
    return [str(cell) for table in tables
            for row in con.execute(f"SELECT * FROM {table}").fetchall() for cell in row]


def test_ids_are_stable_for_one_key_and_different_for_another():
    assert stable_id(KEY, "patient", "p1") == stable_id(KEY, "patient", "p1")
    assert stable_id(KEY, "patient", "p1") != stable_id(KEY, "patient", "p2")
    assert stable_id(KEY, "patient", "p1") != stable_id(b"another key", "patient", "p1")
    assert stable_id(KEY, "patient", "123") != stable_id(KEY, "ssn", "123")


def test_offset_is_stable_never_zero_and_within_a_year():
    offsets = [date_offset(KEY, f"p{n}") for n in range(5000)]
    assert offsets == [date_offset(KEY, f"p{n}") for n in range(5000)]
    assert 0 not in offsets and min(offsets) == -365 and max(offsets) == 365


def test_no_identifier_survives_in_the_saved_database(make_folder, tmp_path):
    secret = {"Id": "SECRET-ID", "SSN": "SECRET-SSN", "DRIVERS": "SECRET-DL", "PASSPORT": "SECRET-PP",
              "FIRST": "SECRETFIRST", "LAST": "SECRETLAST", "MAIDEN": "SECRETMAIDEN",
              "ADDRESS": "SECRET Street", "CITY": "SECRETCITY", "ZIP": "SECRETZIP", "LAT": "SECRETLAT",
              "BIRTHPLACE": "SECRETPLACE", "BIRTHDATE": "1970-01-02", "GENDER": "SECRETGENDER"}
    event = {"PATIENT": "SECRET-ID", "ENCOUNTER": "SECRET-ENC", "DESCRIPTION": "SECRET-TEXT"}
    con, _ = run(make_folder(
        patients=[secret], conditions=[event], medications=[{**event, "PAYER": "SECRET-PAYER"}],
        observations=[event, {**event, "CODE": "99999-9", "UNITS": "SECRET-UNIT"},
                      {**event, "CODE": "99999-9", "TYPE": "text", "VALUE": "SECRET-VALUE"}]),
        tmp_path / "safe.duckdb")
    cells = all_cells(con)
    assert not [cell for cell in cells if "SECRET" in cell or cell == "1970-01-02"]
    assert b"SECRET" not in (tmp_path / "safe.duckdb").read_bytes()


def test_every_table_links_to_the_same_made_up_patient(make_folder, tmp_path):
    con, _ = run(make_folder(patients=[{"Id": "p1"}, {"Id": "p2"}]), tmp_path / "safe.duckdb")
    for table in ("conditions", "medications", "observations"):
        assert con.execute(f"SELECT patient_id FROM {table}").fetchone() == (
            stable_id(KEY, "patient", "p1"),)


def test_people_who_share_an_ssn_stay_two_people(make_folder, tmp_path):
    con, _ = run(make_folder(patients=[{"Id": "p1"}, {"Id": "p2"}]), tmp_path / "safe.duckdb")
    assert con.execute("SELECT count(DISTINCT patient_id), count(DISTINCT ssn_id) FROM patients"
                       ).fetchone() == (2, 1)


def test_all_dates_of_a_patient_move_by_the_same_offset(make_folder, tmp_path):
    con, _ = run(make_folder(
        patients=[{"DEATHDATE": "2020-03-01"}],
        conditions=[{"START": "2010-01-01", "STOP": "2010-02-01"}],
        medications=[{"START": "2012-02-29T23:59:00Z", "STOP": "2012-03-01T00:01:00Z"}],
        observations=[{"DATE": "2012-02-29T00:00:00Z"}]), tmp_path / "safe.duckdb")
    moved = [value for sql in ("SELECT death_date FROM patients",
                               "SELECT start_date, stop_date FROM conditions",
                               "SELECT start_date, stop_date FROM medications",
                               "SELECT date FROM observations")
             for value in con.execute(sql).fetchone()]
    original = [date(2020, 3, 1), date(2010, 1, 1), date(2010, 2, 1),
                date(2012, 2, 29), date(2012, 3, 1), date(2012, 2, 29)]
    assert {(new - old).days for new, old in zip(moved, original)} == {date_offset(KEY, "p1")}


@pytest.mark.parametrize("birth, start, age", [
    ("2000-03-01", "2018-02-28", 17),
    ("2000-03-01", "2018-03-01", 18),   # exactly 18 today
    ("2000-02-29", "2018-02-28", 17),   # leap-day birthday: turns 18 on 1 March
    ("2000-02-29", "2018-03-01", 18),
    ("2002-02-28", "2020-02-28", 18),
    ("2002-03-01", "2020-02-29", 17),   # treatment starts on a leap day
    ("1920-01-01", "2010-01-01", 90),
    ("1915-01-01", "2010-01-01", 90),   # older ages are capped, because very old people stand out
])
@pytest.mark.parametrize("key", [b"key number one, long", b"key number two, long", b"key number 3, long"])
def test_age_uses_the_real_dates_whatever_the_shift(make_folder, tmp_path, birth, start, age, key):
    con, _ = run(make_folder(patients=[{"BIRTHDATE": birth}], medications=[{"START": start}],
                             conditions=[], observations=[]), tmp_path / "safe.duckdb", key)
    assert con.execute("SELECT age FROM medications").fetchone() == (age,)


def test_rows_that_reveal_age_are_removed_and_logged(make_folder, tmp_path):
    con, audit = run(make_folder(observations=[
        {}, {"CODE": "QALY", "UNITS": "a"}, {"CODE": "DALY", "UNITS": "a"}]), tmp_path / "safe.duckdb")
    assert con.execute("SELECT code FROM observations").fetchall() == [("4548-4",)]
    assert audit.removed_rows() == [("observations", "record 2", "reveals_age"),
                                    ("observations", "record 3", "reveals_age")]


@pytest.mark.parametrize("patients, saved", [(9, "unrecognised"), (10, "newdrug")])
def test_new_drug_name_is_saved_only_if_ten_patients_share_it(make_folder, tmp_path, patients, saved):
    ids = [f"p{n}" for n in range(patients)]
    con, _ = run(make_folder(
        patients=[{"Id": i} for i in ids],
        medications=[{"PATIENT": i, "DESCRIPTION": "Newdrug 5 MG"} for i in ids]), tmp_path / "safe.duckdb")
    assert con.execute("SELECT DISTINCT drug FROM medications").fetchall() == [(saved,)]


def test_running_twice_gives_the_same_database(make_folder, tmp_path):
    folder = make_folder(patients=[{"Id": f"p{n}"} for n in range(20)])
    first, _ = run(folder, tmp_path / "one.duckdb")
    second, _ = run(folder, tmp_path / "two.duckdb")
    assert all_cells(first) == all_cells(second)


def test_key_is_created_once_outside_the_repo_and_private(tmp_path, monkeypatch):
    monkeypatch.delenv("CLINICAL_KEY", raising=False)
    path = tmp_path / "folder" / "secret.key"
    key = get_key(path)
    assert len(key) >= 32 and get_key(path) == key
    if sys.platform != "win32":  # Windows has no owner-only file mode
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_short_key_is_refused_without_showing_it(tmp_path, monkeypatch):
    monkeypatch.setenv("CLINICAL_KEY", "short-secret")
    with pytest.raises(KeyProblem) as error:
        get_key(tmp_path / "unused.key")
    assert "short-secret" not in str(error.value)
