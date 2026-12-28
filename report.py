"""Everything the pipeline prints. It only formats results and never sees patient data."""
from dataclasses import dataclass
from pathlib import Path

from pipeline.query import SMALLEST_GROUP

WIDTH = 78
QUESTION = ("Patients with type 2 diabetes, aged 18+ at their first metformin,\n"
            "  with an HbA1c above 5.7% on a later day")

# What each rule means in plain words. A new rule still prints without an entry here.
EXPLANATIONS = {
    "after_death": "Dated after the patient's death",
    "bad_code": "Code is not in the expected format",
    "bad_death_date": "Impossible death date blanked",
    "bad_stop_date": "Stop date before start date blanked",
    "before_birth": "Dated before the patient was born",
    "conflicting_patient": "Same patient ID with different details",
    "differs_only_in_cost": "Repeat that differs only in cost",
    "drug_not_recognised": "Drug name not recognised",
    "drug_to_generic_name": "Drug name made generic",
    "exact_duplicate": "Exact copy of another row",
    "gender_to_unknown": "Gender not M or F, set to unknown",
    "impossible_date": "Date does not exist or is out of range",
    "impossible_value": "Lab value is not possible",
    "lab_not_in_reference": "Value hidden: lab test not on our list",
    "line_hidden_by_quote": "Line possibly swallowed by a stray quote",
    "malformed_line": "Wrong number of columns",
    "missing_code": "Code is blank",
    "missing_date": "Date is blank",
    "missing_drug_name": "Drug name is blank",
    "missing_patient": "Patient ID is blank",
    "missing_value": "Lab value is blank",
    "not_a_number": "Lab value is not a number",
    "patient_was_removed": "Belongs to a patient who was removed",
    "rare_new_drug_hidden": "Rare unknown drug name hidden",
    "reveals_age": "Score that reveals the patient's age",
    "text_not_approved": "Text result not on our approved list",
    "timestamp_to_date": "Timestamp shortened to a date",
    "unit_label_fixed": "Wrong unit label corrected",
    "unknown_patient": "Patient is not in patients.csv",
    "value_converted": "Value converted to the standard unit",
    "wrong_unit": "Lab result in the wrong unit",
}
ACTIONS = {
    "removed": "REMOVED (each row is logged with its position and reason)",
    "changed": "CHANGED (row kept, value standardised or blanked)",
    "flagged": "FLAGGED (row kept as it was)",
}


@dataclass(frozen=True)
class Result:
    """What one run of the pipeline produced. 'answer' is None when the group is too small to show."""
    steps: dict[str, dict[str, int]]          # step name -> file -> rows
    counts: list[tuple[str, str, str, int]]   # file, rule, action, rows
    answer: int | None
    database: Path
    removed_log: Path


def title(text: str) -> None:
    print(f"\n{'=' * WIDTH}\n{text}\n{'=' * WIDTH}")


def heading(text: str) -> None:
    print(f"\n{text}\n{'-' * WIDTH}")


def print_steps(result: Result) -> None:
    heading("ROWS AFTER EACH STEP")
    print(f"  {'File':<16}" + "".join(f"{step:>15}" for step in result.steps))
    for file in next(iter(result.steps.values())):
        print(f"  {file:<16}" + "".join(f"{rows[file]:>15,}" for rows in result.steps.values()))
    totals = [sum(rows.values()) for rows in result.steps.values()]
    print(f"  {'TOTAL':<16}" + "".join(f"{total:>15,}" for total in totals))

    # Malformed lines could not be loaded, so they are not part of the loaded total.
    removed = sum(rows for _, rule, action, rows in result.counts
                  if action == "removed" and rule != "malformed_line")
    verdict = "OK" if totals[0] == totals[-1] + removed else "DOES NOT ADD UP"
    print(f"\n  Check: {totals[0]:,} loaded = {totals[-1]:,} saved + {removed:,} removed   {verdict}")


def print_rules(result: Result, actions: tuple[str, ...] = tuple(ACTIONS)) -> None:
    heading("WHAT HAPPENED TO THE ROWS")
    for action in actions:
        rules = sorted((row for row in result.counts if row[2] == action), key=lambda row: -row[3])
        print(f"  {ACTIONS[action]}")
        for file, rule, _, rows in rules:
            print(f"  {rows:>11,}  {file:<13} {EXPLANATIONS.get(rule, rule.replace('_', ' '))} [{rule}]")
        if not rules:
            print("            0  none")
        print()


def print_answer(result: Result) -> None:
    heading("ANSWER TO THE RESEARCH QUESTION")
    print(f"  {QUESTION}:\n")
    if result.answer is None:
        print(f"  >>> Refused: fewer than {SMALLEST_GROUP} patients match.")
    else:
        print(f"  >>> {result.answer:,} patients")


def print_report(result: Result) -> None:
    print_steps(result)
    print_rules(result)
    heading("FILES WRITTEN")
    print(f"  Private database     {result.database}")
    print(f"  Log of removed rows  {result.removed_log}")
    print_answer(result)
