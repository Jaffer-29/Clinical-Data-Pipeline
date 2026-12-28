"""Turn a written drug description into its generic name.

"24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet" becomes "metformin".
A combination becomes its sorted parts: "glipizide / metformin".

For each part of the description we try, in order:
1. a known generic name anywhere in the text (works for any layout),
2. for a new drug, the words written before the strength ("Gabapentin 300 MG"),
3. otherwise "unrecognised". The original text is never passed on.
"""
import csv
import re
from pathlib import Path

REFERENCE = Path(__file__).parent.parent / "reference"
UNKNOWN = "unrecognised"


def read_rows(name: str) -> list[dict[str, str]]:
    with open(REFERENCE / name, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def whole_word(name: str) -> re.Pattern:
    return re.compile(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])")


BRANDS = {whole_word(row["brand"].lower()): row["generic"] for row in read_rows("brand_drugs.csv")}
# Longest first, so "ethinyl estradiol" is found before "estradiol"
GENERICS = {name: whole_word(name) for name in sorted(
    (row["generic"] for row in read_rows("generic_drugs.csv")), key=len, reverse=True)}

UNIT = r"(?:mg|mcg|g|ml|unt|units?|iu|hr|actuat)"
# "+" or "/" separates ingredients, unless the slash belongs to a unit such as MG/ML or mg/tablet
SEPARATOR = re.compile(rf"\s*\+\s*(?=[a-z])|\s*/\s*(?!(?:{UNIT}|tab|tablet|capsule|dose|day)\b)(?=[a-z])")
# Words before the name: "nda020503 200 actuat", "24 hr", "0.25 ml"
LEADING = re.compile(rf"^(?:nda\d+\s+|[\d.,]+\s*{UNIT}\s+)+")
STRENGTH = re.compile(rf"\s[\d.,]+\s*{UNIT}\b.*$")
# Salt words do not change which drug it is
SALTS = set("hydrochloride hcl hydrobromide sodium potassium sulfate maleate acetate propionate "
            "bitartrate succinate besylate mesylate tartrate fumarate monohydrate bromide".split())


def names_in_part(part: str) -> set[str]:
    found = set()
    for name, pattern in GENERICS.items():
        part, hits = pattern.subn(" ", part)
        if hits:
            found.add(name)
    if found:
        return found
    before_strength, hits = STRENGTH.subn("", LEADING.sub("", part))
    words = before_strength.split()
    while len(words) > 1 and words[-1] in SALTS:
        words.pop()
    return {" ".join(words)} if hits and words else {UNKNOWN}


def generic_name(description: str) -> str:
    text = " ".join(description.lower().split())
    for brand, generic in BRANDS.items():
        if brand.search(text):
            return generic
    text = re.sub(r"\[.*?\]", "", text)  # "[humulin]" is a brand label after the generic name
    return " / ".join(sorted(set().union(*map(names_in_part, SEPARATOR.split(text)))))
