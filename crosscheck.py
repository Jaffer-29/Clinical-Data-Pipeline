"""Independent check of the research answer: python crosscheck.py --data <folder>

Written from the brief alone. It reads the raw CSV files with plain Python and shares no code,
no reference file and no database with the pipeline.
"""
import argparse
import csv
import math
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Iterator

METFORMIN = ("metformin", "glucophage", "janumet", "jentadueto", "synjardy", "xigduo", "kombiglyze",
             "invokamet", "kazano", "actoplus met", "glucovance")


def rows(folder: Path, name: str) -> Iterator[dict[str, str]]:
    with open(folder / name, newline="", encoding="utf-8-sig") as handle:
        yield from csv.DictReader(handle)


def day(text: str) -> date | None:
    """The calendar date as written, or None if there is no such day or it is in the future."""
    try:
        found = date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None
    return found if found <= date.today() else None


def is_adult(born: date, on: date) -> bool:
    return (on.year - 18, on.month, on.day) >= (born.year, born.month, born.day)


def high_hba1c(row: dict[str, str]) -> bool:
    if row["CODE"].strip() != "4548-4" or row["UNITS"].strip() != "%":
        return False
    try:
        value = float(row["VALUE"])
    except ValueError:
        return False
    return math.isfinite(value) and 5.7 < value <= 20  # above 20% is not possible in a living person


def count(folder: Path) -> int:
    births = defaultdict(set)
    for row in rows(folder, "patients.csv"):
        births[row["Id"].strip()].add(day(row["BIRTHDATE"]))
    born = {who: min(days) for who, days in births.items() if len(days) == 1 and None not in days}

    diabetic = {row["PATIENT"].strip() for row in rows(folder, "conditions.csv")
                if row["CODE"].strip() == "44054006" and day(row["START"])}

    first: dict[str, date] = {}
    for row in rows(folder, "medications.csv"):
        who, start = row["PATIENT"].strip(), day(row["START"])
        if start and who in born and start >= born[who] \
                and any(name in row["DESCRIPTION"].lower() for name in METFORMIN):
            first[who] = min(start, first.get(who, start))

    adults = {who for who in first if who in diabetic and is_adult(born[who], first[who])}
    matched = set()
    for row in rows(folder, "observations.csv"):
        who = row["PATIENT"].strip()
        if who in adults and high_hba1c(row):
            taken = day(row["DATE"])
            if taken and taken > first[who]:
                matched.add(who)
    return len(matched)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Independent check of the research answer")
    parser.add_argument("--data", type=Path, required=True)
    answer = count(parser.parse_args().data)
    print(answer if answer >= 10 else "Refused: fewer than 10 patients match.")
    sys.exit(0)
