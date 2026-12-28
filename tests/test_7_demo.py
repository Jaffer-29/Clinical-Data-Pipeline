"""Stage 7: the demo runs from start to finish on any folder and shows no identifiers."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_demo_runs_and_shows_every_bad_input(make_folder, tmp_path):
    people = [f"SECRET{n}" for n in range(11)]
    data = make_folder(patients=[{"Id": i} for i in people], conditions=[{"PATIENT": i} for i in people],
                       medications=[{"PATIENT": i} for i in people],
                       observations=[{"PATIENT": i} for i in people])
    result = subprocess.run(
        [sys.executable, str(ROOT / "demo.py"), "--data", str(data), "--out", str(tmp_path / "out")],
        capture_output=True, text=True,
        env={**os.environ, "CLINICAL_KEY": "made-up key used only by the tests"})
    assert result.returncode == 0, result.stderr
    assert "Pipeline: 11   Cross-check: 11   MATCH" in result.stdout
    for rule in ("wrong_unit", "impossible_date", "unknown_patient", "exact_duplicate", "bad_code"):
        assert rule in result.stdout
    assert result.stdout.count("PASS") == 3 and "FAIL" not in result.stdout
    assert "Warning" not in result.stderr
    assert "Refused" in result.stdout and "SECRET" not in result.stdout + result.stderr


def test_demo_on_a_bad_folder_gives_a_short_message(tmp_path):
    result = subprocess.run([sys.executable, str(ROOT / "demo.py"), "--data", str(tmp_path)],
                            capture_output=True, text=True, cwd=tmp_path,
                            env={**os.environ, "CLINICAL_KEY": "made-up key used only by the tests"})
    assert result.returncode == 1
    assert result.stderr == "Cannot run: Missing file: patients.csv\n"
