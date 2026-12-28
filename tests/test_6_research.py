"""Stage 6: the question in the brief, on made-up patients whose answer is known."""
from datetime import date

import duckdb
import pytest

from pipeline.audit import Audit
from pipeline.clean import clean
from pipeline.load import load
from pipeline.pseudonymise import pseudonymise
from pipeline.query import TooFew, research_count
from pipeline.validate import validate

START, LATER = "2018-03-01T10:00:00Z", "2018-03-02T09:00:00Z"
# Someone who counts. Each case below changes one thing.
COUNTS = {"birth": "2000-03-01", "diagnosis": "44054006", "diagnosed": "2010-01-01",
          "drugs": [("metformin", START)], "tests": [("5.8", LATER)]}


def answer(make_folder, tmp_path, groups: list[tuple[int, dict]], key: bytes) -> int:
    """groups = [(number of people, what is different about them)]"""
    files = {"patients": [], "conditions": [], "medications": [], "observations": []}
    for g, (number, change) in enumerate(groups):
        case = {**COUNTS, **change}
        for n in range(number):
            who = {"PATIENT": f"g{g}n{n}"}
            files["patients"].append({"Id": who["PATIENT"], "BIRTHDATE": case["birth"]})
            files["conditions"].append({**who, "CODE": case["diagnosis"], "START": case["diagnosed"]})
            files["medications"] += [{**who, "DESCRIPTION": d, "START": t} for d, t in case["drugs"]]
            files["observations"] += [{**who, "VALUE": v, "DATE": t} for v, t in case["tests"]]
    con = duckdb.connect()
    audit = Audit(con)
    load(con, make_folder(**files), audit)
    validate(con, audit, today=date(2026, 12, 27))
    clean(con, audit)
    pseudonymise(con, audit, key, tmp_path / "safe.duckdb")
    with duckdb.connect(str(tmp_path / "safe.duckdb"), read_only=True) as safe:
        return research_count(safe)


@pytest.mark.parametrize("change, is_counted", [
    ({}, True),                                                      # turns 18 on the start day
    ({"birth": "2000-03-02"}, False),                                # one day too young
    ({"birth": "2000-02-29"}, True),                                 # leap-day birthday
    ({"birth": "2000-02-29", "drugs": [("metformin", "2018-02-28T10:00:00Z")]}, False),
    ({"tests": [("5.7", LATER)]}, False),                            # above 5.7, not equal
    ({"tests": [("9.0", "2018-03-01T23:59:00Z")]}, False),           # same day, later hour
    ({"tests": [("9.0", "2018-02-01T10:00:00Z")]}, False),           # before metformin
    ({"tests": [("9.0", "2018-03-01T23:59:00Z"), ("5.0", LATER)]}, False),
    ({"tests": [("5.0", LATER), ("9.0", "2020-01-01T10:00:00Z")]}, True),
    ({"tests": []}, False),
    ({"diagnosed": "2020-01-01"}, True),                             # diagnosis from any date
    ({"diagnosis": "15777000"}, False),                              # prediabetes
    ({"drugs": [("simvastatin", START)]}, False),
    ({"drugs": [("Glipizide 5 MG / Metformin 500 MG", START)]}, True),
    # A minor at the first of two prescriptions stays out, whatever order the rows are in.
    ({"drugs": [("metformin", START), ("metformin", "2016-01-01T10:00:00Z")]}, False),
    # A test between two prescriptions is after the FIRST one, so it counts.
    ({"drugs": [("metformin", "2018-06-01T10:00:00Z"), ("metformin", START)]}, True),
])
@pytest.mark.parametrize("key", [b"key number one, long enough", b"key number two, long enough"])
def test_one_change_at_a_time(make_folder, tmp_path, change, is_counted, key):
    # 10 people who always count, plus 3 with the change
    assert answer(make_folder, tmp_path, [(10, {}), (3, change)], key) == (13 if is_counted else 10)


@pytest.mark.parametrize("people", [0, 1, 9])
def test_small_answers_are_refused_without_the_number(make_folder, tmp_path, people):
    with pytest.raises(TooFew) as error:
        answer(make_folder, tmp_path, [(people, {}), (12, {"tests": []})], b"key number one, long enough")
    assert str(error.value) == ""


def test_the_query_takes_no_input():
    """There is nothing to inject into and no threshold to vary."""
    import inspect
    assert list(inspect.signature(research_count).parameters) == ["con"]
