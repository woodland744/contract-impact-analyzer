"""The vendored toolkit (R2, R16, KTD8): the wheel is the pinned one, the loader behaves the way the analyzer
relies on, and the vendored examples give the toolkit's own verdicts. A re-pin that changes any of this fails here."""

import hashlib
import json
import re
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from data_contracts import parser

REPO = Path(__file__).resolve().parents[1]
WHEEL = REPO / "vendor" / "data_contracts_toolkit-0.1.0-py3-none-any.whl"
WHEEL_SHA256 = "9abb3144b0a1e5036a147f633fbfebc5e21d432353ef32811c5da03e2bc102e8"
CONTRACTS = REPO / "fixtures" / "contracts"
BASELINE = CONTRACTS / "booking-event.baseline.contract.yaml"
INDICATORS = CONTRACTS / "quality-indicators.yaml"


def test_the_vendored_wheel_is_the_pinned_one():
    assert hashlib.sha256(WHEEL.read_bytes()).hexdigest() == WHEEL_SHA256


def test_the_lock_installs_that_wheel_by_its_hash():
    lock = (REPO / "requirements.lock").read_bytes().decode("utf-8")
    assert re.search(r"^\./vendor/data_contracts_toolkit-0\.1\.0-py3-none-any\.whl \\\n"
                     rf"    --hash=sha256:{WHEEL_SHA256}\n", lock, re.MULTILINE)


def load_text(tmp_path, name, text):
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    return parser.load(str(path))[0]


def test_the_loader_keeps_numbers_exact(tmp_path):
    """KTD8: 1.0 loads as a Decimal and 1 as an int, in YAML and in JSON, so typed comparison can tell them apart."""
    for name, text in (("n.yaml", "a: 1.0\nb: 1\n"), ("n.json", '{"a": 1.0, "b": 1}')):
        value = load_text(tmp_path, name, text)
        assert value["a"] == Decimal("1.0") and isinstance(value["a"], Decimal), name
        assert value["b"] == 1 and type(value["b"]) is int, name


@pytest.mark.parametrize(("name", "text", "code"), [
    ("tag.yaml", "a: !!python/object:os.system x\n", "tag_not_allowed"),
    ("dup.yaml", "a: 1\na: 2\n", "duplicate_key"),
    ("dup.json", '{"a": 1, "a": 2}', "duplicate_key"),
    ("nan.json", '{"a": NaN}', "nan_or_infinity"),
    ("surrogate.json", '{"a": "\\ud800"}', "lone_surrogate"),
])
def test_the_loader_refuses_what_the_analyzer_must_not_read(tmp_path, name, text, code):
    with pytest.raises(parser.InputError) as caught:
        load_text(tmp_path, name, text)
    assert caught.value.code == code


def compat(old, new, tmp_path):
    out = tmp_path / f"{new.parent.name}.json"
    done = subprocess.run(["data-contract", "compatibility", str(old), str(new), "--indicators", str(INDICATORS),
                           "--format", "json", "--output", str(out)], capture_output=True, timeout=60)
    return done.returncode, json.loads(out.read_bytes())


def test_the_compatible_example_is_compatible_and_the_tool_reports_its_version(tmp_path):
    status, result = compat(BASELINE, CONTRACTS / "examples" / "compatible" / "booking-event.contract.yaml", tmp_path)
    assert (status, result["exit_code"], result["decision"], result["findings"]) == (0, 0, "compatible", [])
    assert result["tool_version"] == "0.1.0" and result["result_version"] == 1 and result["operation"] == "compatibility"


def test_the_breaking_example_is_incompatible_with_required_added(tmp_path):
    status, result = compat(BASELINE, CONTRACTS / "examples" / "breaking" / "booking-event.contract.yaml", tmp_path)
    assert (status, result["exit_code"], result["decision"]) == (1, 1, "incompatible")
    assert [(f["code"], f["path"]) for f in result["findings"] if f["severity"] == "incompatible"] == [
        ("required_added", "/channel")]


def test_a_contract_that_lists_indicators_needs_the_manifest(tmp_path):
    """R1: the streaming contracts list quality indicators, and without the manifest the toolkit errors (exit 3)."""
    out = tmp_path / "r.json"
    done = subprocess.run(["data-contract", "compatibility", str(BASELINE), str(BASELINE), "--format", "json",
                           "--output", str(out)], capture_output=True, timeout=60)
    result = json.loads(out.read_bytes())
    assert (done.returncode, result["decision"], result["exit_code"]) == (3, "error", 3)
    assert [f["code"] for f in result["findings"]] == ["indicator_manifest_missing"]
