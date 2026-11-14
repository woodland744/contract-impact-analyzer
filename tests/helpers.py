"""Shared inputs and a runner for the command line tests: the real CLI as a subprocess with a hard timeout (KTD19)."""

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "fixtures"
BASELINE = FIXTURES / "contracts" / "booking-event.baseline.contract.yaml"
INDICATORS = FIXTURES / "contracts" / "quality-indicators.yaml"
MANIFEST = FIXTURES / "streaming" / "manifest.json"
BINDING = FIXTURES / "streaming" / "binding.json"
METRICS = FIXTURES / "streaming" / "sql" / "metrics"
CASES = REPO / "tests" / "cases"


class Result:
    def __init__(self, done):
        self.code = done.returncode
        self.out = done.stdout.decode("utf-8")
        self.err = done.stderr.decode("utf-8")

    def json(self):
        return json.loads(self.out)


def run_cli(*args, env=None, cwd=None, timeout=120):
    environment = {"PATH": os.environ["PATH"], "PYTHONPATH": str(REPO / "src"), "HOME": "/tmp", **(env or {})}
    done = subprocess.run([sys.executable, "-m", "contract_impact", *map(str, args)], cwd=cwd or REPO,
                          env=environment, capture_output=True, timeout=timeout)
    return Result(done)


def standard(new, *extra, manifest=MANIFEST, binding=BINDING, queries=METRICS, fmt="json"):
    return [BASELINE, new, "--manifest", manifest, "--binding", binding, "--queries", queries,
            "--indicators", INDICATORS, "--format", fmt, *extra]
