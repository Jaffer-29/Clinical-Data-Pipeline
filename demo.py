"""Short demo: python demo.py --data <folder>

1. Run the pipeline and answer the research question.
2. Check the answer with the independent program.
3. Feed the pipeline bad rows (made-up patients) and show what it does with each.
4. Ask the API normal questions, and questions built to single someone out.
"""
import csv
import os
import sys
import tempfile
import warnings
from pathlib import Path

import crosscheck
from pipeline.api import app
from pipeline.load import COLUMNS
from pipeline.query import SMALLEST_GROUP
from report import print_answer, print_report, print_rules, title
from run import exit_code, read_options, run

BAD_ROWS = 6


def answers_match(answer: int | None, data: Path) -> bool:
    """Compare with the separate program. A small group must be refused, not shown."""
    check = crosscheck.count(data)
    if answer is None:
        print(f"Refused: fewer than {SMALLEST_GROUP} patients match.")
        return check < SMALLEST_GROUP
    print(f"Pipeline: {answer}   Cross-check: {check}   {'MATCH' if answer == check else 'DIFFERENT'}")
    return answer == check


def write_bad_folder(folder: Path) -> None:
    """Ten made-up patients who count, and an eleventh whose lab results are all bad."""
    ids = [f"made-up-{n}" for n in range(11)]
    good = {"DATE": "2011-01-01T08:00:00Z", "CODE": "4548-4", "DESCRIPTION": "Hemoglobin A1c",
            "VALUE": "6.5", "UNITS": "%", "TYPE": "numeric"}
    bad = [{"VALUE": "48", "UNITS": "mmol/mol"},      # wrong unit
           {"DATE": "2021-02-30T08:00:00Z"},          # impossible date
           {"PATIENT": "nobody"},                     # unknown patient
           {"VALUE": "NaN"},                          # not a number
           {"CODE": "000-00-0001"},                   # an ID number in the code column
           {"PATIENT": ids[0]}]                       # duplicate of a good row
    files = {
        "patients": [{"Id": i, "BIRTHDATE": "1970-01-01", "GENDER": "F"} for i in ids],
        "conditions": [{"PATIENT": i, "START": "2010-01-01", "CODE": "44054006"} for i in ids],
        "medications": [{"PATIENT": i, "START": "2010-01-01T08:00:00Z", "CODE": "860975",
                         "DESCRIPTION": "metformin hcl 500mg tablet"} for i in ids],
        "observations": [{**good, "PATIENT": i} for i in ids[:10]]
                        + [{**good, "PATIENT": ids[10], **change} for change in bad],
    }
    for name, rows in files.items():
        with open(folder / f"{name}.csv", "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, COLUMNS[name])
            writer.writeheader()
            writer.writerows(rows)


def bad_rows_are_removed() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        write_bad_folder(Path(folder))
        result = run(Path(folder), Path(folder) / "out")
    print_rules(result, actions=("removed",))
    print_answer(result)
    removed = sum(rows for _, _, action, rows in result.counts if action == "removed")
    return removed == BAD_ROWS and result.answer == 10


def api_is_safe(database: Path) -> bool:
    """True if every reply is a count of 10 or more, or a refusal."""
    os.environ["CLINICAL_DB"] = str(database)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # a notice about a future version of the test client
        from fastapi.testclient import TestClient
    api = TestClient(app)
    safe = True
    print(f"  {'Question':<36}{'Status':<9}Reply\n  {'-' * 74}")
    for meaning, query in [
        ("Patients with type 2 diabetes", "diagnosis=44054006"),
        ("Patients on metformin", "drug=metformin"),
        ("Patients with an HbA1c above 5.7", "lab=4548-4&lab_above=5.7"),
        ("ATTACK: a very rare diagnosis", "diagnosis=427089005"),
        ("ATTACK: an extreme lab value", "lab=4548-4&lab_above=19.9"),
        ("ATTACK: ask about one patient", "patient_id=abc"),
        ("ATTACK: send SQL", "sql=SELECT * FROM patients"),
    ]:
        response = api.get(f"/patients/count?{query}")
        if response.status_code == 200:
            patients = response.json()["patients"]
            safe = safe and patients >= SMALLEST_GROUP
            reply = f"{patients:,} patients"
        else:
            safe = safe and response.status_code in (403, 422)
            reply = {403: f"Refused: fewer than {SMALLEST_GROUP} patients",
                     422: "Rejected: not an allowed filter"}.get(response.status_code, "Unexpected error")
        print(f"  {meaning:<36}{response.status_code:<9}{reply}")
    return safe


def main() -> bool:
    options = read_options("Demo of the clinical data pipeline")

    title("1. RUN THE PIPELINE")
    print("The full dataset takes under a minute...", flush=True)
    result = run(options.data, options.out)
    print_report(result)

    title("2. CHECK THE ANSWER WITH A SEPARATE PROGRAM")
    checks = {"Two separate programs agree": answers_match(result.answer, options.data)}

    title(f"3. BAD INPUTS: ten made-up patients who count, plus {BAD_ROWS} bad rows")
    checks["Bad rows are removed and the answer stays 10"] = bad_rows_are_removed()

    title("4. ASK THE API")
    checks["The API never shows a count under 10"] = api_is_safe(result.database)

    title("SUMMARY")
    for name, passed in checks.items():
        print(f"  {'PASS' if passed else 'FAIL'}  {name}")
    return all(checks.values())


if __name__ == "__main__":
    sys.exit(exit_code(main))
