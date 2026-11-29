"""The vendored inputs (R16, KTD4): every file is where fixtures/SOURCES.json says, with the hash it
records, from the two pinned commits; nothing else sits under fixtures/ except an explicit allowlist."""

import hashlib
import json
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCES = json.loads((REPO / "fixtures" / "SOURCES.json").read_bytes())
MASTER = "6ad319e0e8ebb5ed0e21865db5dcbd54a26a0994"
CONTRACTS = "c9d2c133215d5d47d3034dee14b0aeff0cd0de1b"
# Files under fixtures/ that are not vendored: the hand-written binding, the generated manifest, the record itself.
NOT_VENDORED = {"fixtures/SOURCES.json", "fixtures/streaming/binding.json", "fixtures/streaming/manifest.json"}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_every_recorded_file_exists_with_its_recorded_hash():
    assert SOURCES
    for entry in SOURCES:
        path = REPO / entry["target"]
        assert path.is_file(), entry["target"]
        assert sha256(path) == entry["sha256"], entry["target"]


def test_nothing_under_fixtures_or_vendor_is_unrecorded():
    recorded = {entry["target"] for entry in SOURCES}
    found = {str(p.relative_to(REPO)) for top in ("fixtures", "vendor") for p in (REPO / top).rglob("*") if p.is_file()}
    assert found - recorded == NOT_VENDORED
    assert recorded - found == set()


def test_each_entry_names_one_of_the_two_pinned_commits_and_a_unique_target():
    assert {(e["repo"], e["commit"]) for e in SOURCES} == {("streaming-reference-platform", MASTER),
                                                           ("streaming-reference-platform", CONTRACTS)}
    targets = [e["target"] for e in SOURCES]
    assert len(targets) == len(set(targets))
    assert all(set(e) == {"commit", "repo", "sha256", "source", "target"} for e in SOURCES)


def test_the_commit_matches_the_part_of_the_project_it_supplies():
    """Contracts and the wheel come from the v0.1.1 branch commit; the dbt project, queries and DDL from master."""
    commits = {e["target"]: e["commit"] for e in SOURCES}
    for target, commit in commits.items():
        from_contracts = target.startswith(("fixtures/contracts/", "vendor/"))
        assert commit == (CONTRACTS if from_contracts else MASTER), target


def test_the_vendored_file_counts_are_the_expected_ones():
    """19 models, 5 singular tests, 4 macros, 7 metric queries, the project files, the DDL, 4 contract files, the wheel."""
    kinds = Counter()
    for entry in SOURCES:
        target = entry["target"]
        if target.startswith("fixtures/streaming/dbt/models/") and target.endswith(".sql"):
            kinds["models"] += 1
        elif target.startswith("fixtures/streaming/dbt/models/"):
            kinds["model_yaml"] += 1
        elif target.startswith("fixtures/streaming/dbt/tests/"):
            kinds["singular_tests"] += 1
        elif target.startswith("fixtures/streaming/dbt/macros/"):
            kinds["macros"] += 1
        elif target.startswith("fixtures/streaming/sql/metrics/"):
            kinds["queries"] += 1
        elif target.startswith("fixtures/contracts/"):
            kinds["contracts"] += 1
        else:
            kinds[target] += 1
    assert kinds == {"models": 19, "model_yaml": 2, "singular_tests": 5, "macros": 4, "queries": 7, "contracts": 4,
                     "fixtures/streaming/dbt/dbt_project.yml": 1, "fixtures/streaming/ddl/0002_ingest.sql": 1,
                     "vendor/data_contracts_toolkit-0.1.0-py3-none-any.whl": 1}


def test_the_sources_file_is_sorted_and_one_entry_per_line():
    lines = (REPO / "fixtures" / "SOURCES.json").read_bytes().split(b"\n")
    assert lines[0] == b"[" and lines[-2:] == [b"]", b""]
    targets = [e["target"] for e in SOURCES]
    assert targets == sorted(targets)
    assert len(lines) == len(SOURCES) + 3
