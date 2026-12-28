"""The command itself: it works on any folder, and never shows patient details."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
SECRETS = {"Id": "SECRET-ID", "FIRST": "SECRETFIRST", "LAST": "SECRETLAST", "SSN": "999-99-SECRET",
           "ADDRESS": "SECRET Street"}


def command(data: Path, out: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "run.py"), "--data", str(data), "--out", str(out)],
                          capture_output=True, text=True,
                          env={**os.environ, "CLINICAL_KEY": "made-up key used only by the tests"})


def test_output_and_files_contain_no_identifiers(make_folder, tmp_path):
    event = {"PATIENT": "SECRET-ID"}
    data = make_folder(patients=[SECRETS], conditions=[event, event], medications=[event],
                       observations=[event, {**event, "VALUE": "SECRETVALUE"}])
    result = command(data, tmp_path / "out")
    assert result.returncode == 0, result.stderr
    written = "".join(path.read_text(errors="replace") for path in (tmp_path / "out").iterdir())
    assert "SECRET" not in result.stdout + result.stderr + written
    assert "exact_duplicate" in written and "not_a_number" in written


def test_bad_folder_gives_a_short_message_not_a_traceback(tmp_path):
    result = command(tmp_path, tmp_path / "out")
    assert result.returncode == 1
    assert result.stderr == "Cannot run: Missing file: patients.csv\n"


def test_files_with_a_header_and_no_rows_still_run(make_folder, tmp_path):
    data = make_folder(patients=[], conditions=[], medications=[], observations=[])
    assert command(data, tmp_path / "out").returncode == 0
