"""The three real v0.1.1 changes through the real command, every quoted value asserted (exit non-zero on a mismatch).

Run: python scripts/m3_real_cases.py [--plant]. `--plant` changes one expected value, so the run must fail; the test
tests/test_m3_real_cases.py runs both. Prints one line per case with exit code, toolkit decision, reached nodes,
reached columns and assumptions, and the SHA-256 of each report's bytes.
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "fixtures"
CASES = REPO / "tests" / "cases"

# case, new contract, expected exit, toolkit decision, toolkit exit, toolkit codes, reached nodes, reached columns, assumptions
EXPECTED = [
    ("compatible-channel", FIXTURES / "contracts" / "examples" / "compatible" / "booking-event.contract.yaml",
     0, "compatible", 0, [], 0, 0, 0),
    ("breaking-channel", FIXTURES / "contracts" / "examples" / "breaking" / "booking-event.contract.yaml",
     0, "incompatible", 1, ["required_added", "witness_unavailable"], 0, 0, 0),
    ("status-enum-added", CASES / "status-enum-added" / "new.contract.yaml", 1, "compatible", 0, [], 14, 40, 2),
]


def report(new):
    command = [sys.executable, "-m", "contract_impact", str(FIXTURES / "contracts" / "booking-event.baseline.contract.yaml"),
               str(new), "--manifest", str(FIXTURES / "streaming" / "manifest.json"), "--binding",
               str(FIXTURES / "streaming" / "binding.json"), "--queries", str(FIXTURES / "streaming" / "sql" / "metrics"),
               "--indicators", str(FIXTURES / "contracts" / "quality-indicators.yaml"), "--format", "json"]
    done = subprocess.run(command, cwd=REPO, env={"PYTHONPATH": str(REPO / "src"), "PATH": "/usr/local/bin:/usr/bin:/bin"},
                          capture_output=True, timeout=120)
    return done.returncode, done.stdout


def main(argv):
    plant = "--plant" in argv
    problems = []
    for name, new, exit_code, decision, toolkit_exit, codes, nodes, columns, assumptions in EXPECTED:
        if plant and name == "status-enum-added":
            nodes += 1
        code, body = report(new)
        record = json.loads(body)
        found = (code, record["toolkit"]["decision"], record["toolkit"]["exit_code"],
                 sorted(f["code"] for f in record["toolkit"]["findings"]), len(record["impacted"]),
                 sum(len(item["columns"]) for item in record["impacted"]), len(record["assumptions"]))
        want = (exit_code, decision, toolkit_exit, codes, nodes, columns, assumptions)
        print(f"{name}: exit {code}, toolkit {found[1]} (exit {found[2]}, codes {found[3]}), reached {found[4]} nodes and "
              f"{found[5]} columns, assumptions {found[6]}, report sha256 {hashlib.sha256(body).hexdigest()}")
        if found != want:
            problems.append(f"{name}: expected {want}, found {found}")
    for problem in problems:
        print("MISMATCH " + problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
