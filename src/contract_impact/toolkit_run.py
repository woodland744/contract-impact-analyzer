"""Run the hash-pinned toolkit on private copies and bind its result (R2, KTD9).

The analyzer does not judge compatibility: it runs the toolkit's compatibility check on the two envelopes and carries the
decision, finding codes and tool version into the report unchanged. The inputs are read once, copied into a private
directory this run made, hashed there, and every later step reads only those bytes. The toolkit runs as a subprocess with a
minimal environment (no secrets) and a timeout; its output and error text are never echoed.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass

from data_contracts import parser

from contract_impact.errors import AnalysisError

ROLE = "toolkit"
DECISION_EXIT = {"compatible": 0, "incompatible": 1, "review_required": 2, "invalid": 1, "error": 3}
TIMEOUT_SECONDS = 60
# The pinned toolkit, run as a module in isolated mode so nothing in the environment reaches it.
COMMAND = [sys.executable, "-I", "-m", "data_contracts"]
VERSION = re.compile(r"[0-9A-Za-z.+-]{1,32}(?![\s\S])")
CODE = re.compile(r"[a-z][a-z0-9_]{0,63}(?![\s\S])")
MAX_PATH = 512


@dataclass
class ToolkitRun:
    decision: str
    exit_code: int
    tool_version: str
    findings: list       # [(path, code)], as the toolkit gave them, in its order
    hashes: dict         # sha256 of the private copies: old, new and, when given, indicators
    old: object          # the old envelope, parsed from the private copy
    new: object


def read_input(path, role):
    try:
        data = parser.read_file(path)
        suffix = "." + parser.kind_of(path)
    except parser.InputError as exc:
        raise AnalysisError(role, exc.code) from None
    return data, suffix


def mismatch():
    return AnalysisError(ROLE, "toolkit_result_mismatch")


def sha256(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def parse_result(data, returncode):
    try:
        result = parser.parse(data, "json")
    except parser.InputError:
        raise mismatch() from None
    if not isinstance(result, dict) or type(result.get("result_version")) is not int or result["result_version"] != 1 \
            or result.get("operation") != "compatibility":
        raise mismatch()
    decision, code = result.get("decision"), result.get("exit_code")
    if decision not in DECISION_EXIT or type(code) is not int or code != DECISION_EXIT[decision] or code != returncode:
        raise mismatch()
    version = result.get("tool_version")
    findings = result.get("findings")
    if not isinstance(version, str) or not VERSION.match(version) or not isinstance(findings, list):
        raise mismatch()
    kept = []
    for finding in findings:
        if not isinstance(finding, dict) or not isinstance(finding.get("path"), str) or len(finding["path"]) > MAX_PATH \
                or not isinstance(finding.get("code"), str) or not CODE.match(finding["code"]):
            raise mismatch()
        kept.append((finding["path"], finding["code"], finding.get("input")))
    return decision, code, version, kept


def run_toolkit(old, new, indicators=None, *, command=None, timeout=TIMEOUT_SECONDS, workdir=None):
    """The ToolkitRun for two envelope files; AnalysisError (exit 3) names the role and a code, never a value."""
    inputs = {"old": read_input(old, "old"), "new": read_input(new, "new")}
    if indicators is not None:
        inputs["indicators"] = read_input(indicators, "indicators")
    documents = {}
    for role in ("old", "new"):  # the loader's own errors name the input before the toolkit sees it
        data, suffix = inputs[role]
        try:
            documents[role] = parser.parse(data, suffix[1:])
        except parser.InputError as exc:
            raise AnalysisError(role, exc.code) from None
    private = tempfile.mkdtemp(prefix="contract-impact-", dir=workdir)
    try:
        paths = {}
        for role, (data, suffix) in inputs.items():
            paths[role] = os.path.join(private, role + suffix)
            with open(paths[role], "wb") as handle:
                handle.write(data)
        out = os.path.join(private, "result.json")
        argv = list(command or COMMAND) + ["compatibility", paths["old"], paths["new"], "--format", "json", "--output", out]
        if indicators is not None:
            argv += ["--indicators", paths["indicators"]]
        env = {"PATH": os.defpath, "LANG": "C.UTF-8", "TZ": "UTC"}
        try:
            done = subprocess.run(argv, cwd=private, env=env, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            raise AnalysisError(ROLE, "toolkit_failed") from None
        try:
            data = parser.read_file(out)
        except parser.InputError:
            raise AnalysisError(ROLE, "toolkit_failed") from None
        decision, code, version, findings = parse_result(data, done.returncode)
        if decision == "invalid":
            raise AnalysisError("contracts", "envelope_invalid")
        if decision == "error":
            raise AnalysisError(ROLE, "toolkit_error")
        return ToolkitRun(decision, code, version, [(p, c) for p, c, _ in findings],
                          {role: sha256(data) for role, (data, _) in inputs.items()}, documents["old"], documents["new"])
    finally:
        shutil.rmtree(private, ignore_errors=True)
