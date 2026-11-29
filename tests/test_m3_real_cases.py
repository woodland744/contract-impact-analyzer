"""scripts/m3_real_cases.py asserts what the evidence quotes, and fails (exit 1, a MISMATCH line) on a planted mismatch."""

import subprocess
import sys

from helpers import REPO

SCRIPT = str(REPO / "scripts" / "m3_real_cases.py")


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, timeout=300, cwd=REPO)


def test_the_real_changes_match_their_expected_values():
    done = run()
    assert done.returncode == 0 and done.stderr == b""
    assert done.stdout.count(b"\n") == 3


def test_a_planted_mismatch_fails_naming_the_case():
    done = run("--plant")
    assert done.returncode == 1 and b"MISMATCH status-enum-added" in done.stderr
