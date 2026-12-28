"""The printed report: clear, complete, and still free of identifiers."""
import re
from pathlib import Path

from pipeline import validate
from report import EXPLANATIONS, Result, print_report

ROOT = Path(__file__).parent.parent


def result(**change) -> Result:
    steps = {"Loaded": {"patients": 5}, "Validated": {"patients": 4}, "Cleaned": {"patients": 3},
             "Saved": {"patients": 3}}
    counts = [("patients", "missing_date", "removed", 1), ("patients", "exact_duplicate", "removed", 1)]
    return Result(**{"steps": steps, "counts": counts, "answer": 1234, "database": Path("a.duckdb"),
                     "removed_log": Path("b.csv"), **change})


def test_report_shows_every_step_the_answer_and_that_rows_balance(capsys):
    print_report(result())
    text = capsys.readouterr().out
    assert re.search(r"patients +5 +4 +3 +3", text)
    assert "1,234 patients" in text
    assert "5 loaded = 3 saved + 2 removed   OK" in text


def test_rows_that_do_not_add_up_are_never_reported_as_ok(capsys):
    print_report(result(counts=[]))
    text = capsys.readouterr().out
    assert "DOES NOT ADD UP" in text and "OK" not in text


def test_malformed_lines_were_never_loaded_so_they_do_not_break_the_balance(capsys):
    print_report(result(counts=[*result().counts, ("patients", "malformed_line", "removed", 7)]))
    assert "5 loaded = 3 saved + 2 removed   OK" in capsys.readouterr().out


def test_small_answer_is_refused(capsys):
    print_report(result(answer=None))
    assert "Refused: fewer than 10 patients match." in capsys.readouterr().out


def test_no_explanation_is_left_over_from_a_deleted_rule():
    rules = {name for file in validate.RULES.values() for name, _ in file}
    rules |= {rule for _, _, rule in validate.BLANKED.values()}
    for path in (ROOT / "pipeline").glob("*.py"):
        code = path.read_text(encoding="utf-8")
        rules |= set(re.findall(r'"(\w+)",\s*"(?:changed|flagged)"', code))
        rules |= set(re.findall(r"'(\w+)' AS rule", code))
    assert set(EXPLANATIONS) <= rules


def test_a_new_rule_without_an_explanation_still_prints(capsys):
    print_report(result(counts=[("patients", "too_old", "removed", 2)]))
    assert "too old" in capsys.readouterr().out
