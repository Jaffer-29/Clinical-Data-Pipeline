"""Run the pipeline: python run.py --data <folder>"""
import argparse
import sys
from collections.abc import Callable
from pathlib import Path

import duckdb

from pipeline.audit import Audit
from pipeline.clean import clean
from pipeline.load import LoadError, load
from pipeline.pseudonymise import KeyProblem, get_key, pseudonymise
from pipeline.query import TooFew, research_count
from pipeline.validate import validate
from report import Result, print_report


def answer_question(database: Path) -> int | None:
    """The answer from the private database, or None if the group is too small to show."""
    with duckdb.connect(str(database), read_only=True) as con:
        try:
            return research_count(con)
        except TooFew:
            return None


def run(data: Path, out: Path) -> Result:
    """load -> validate -> clean -> pseudonymise -> query"""
    key = get_key()
    out.mkdir(parents=True, exist_ok=True)
    database, removed_log = out / "clinical.duckdb", out / "removed_rows.csv"
    # In memory and with no temporary files, so raw patient rows are never written to disk.
    with duckdb.connect(config={"temp_directory": ""}) as con:
        audit = Audit(con)
        steps = {
            "Loaded": load(con, data, audit),
            "Validated": validate(con, audit),
            "Cleaned": clean(con, audit),
            "Saved": pseudonymise(con, audit, key, database),
        }
        audit.write_csv(removed_log)
        counts = audit.counts()
    return Result(steps, counts, answer_question(database), database, removed_log)


def exit_code(action: Callable[[], bool]) -> int:
    """Run the action. Turn known problems into a short message that shows no patient data."""
    try:
        return 0 if action() else 1
    except (LoadError, KeyProblem) as error:
        print(f"Cannot run: {error}", file=sys.stderr)
    except duckdb.Error as error:
        # Database messages can quote cell values, so show only the kind of error.
        print(f"Database error: {type(error).__name__}. Details hidden to protect patients.",
              file=sys.stderr)
    return 1


def read_options(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--data", type=Path, required=True, help="folder with the four CSV files")
    parser.add_argument("--out", type=Path, default=Path("out"), help="folder for results")
    return parser.parse_args()


def main() -> bool:
    options = read_options("Mini clinical data pipeline")
    print("Running the pipeline. The full dataset takes under a minute...", flush=True)
    print_report(run(options.data, options.out))
    return True


if __name__ == "__main__":
    sys.exit(exit_code(main))
