"""Query files (U8, R6, R11, KTD17): the dashboard's metric SQL is part of the lineage, read defensively."""

import json
import os
from pathlib import Path

import pytest

from contract_impact import lineage, queries
from contract_impact import manifest as reader
from contract_impact.errors import AnalysisError

REPO = Path(__file__).resolve().parents[1]
METRICS = REPO / "fixtures" / "streaming" / "sql" / "metrics"
EXPECTED = json.loads((REPO / "tests" / "expected" / "lineage.json").read_bytes())["nodes"]
MANIFEST = reader.load_manifest(str(REPO / "fixtures" / "streaming" / "manifest.json"))
MODELS = lineage.analyze_manifest(MANIFEST)


def load(directory):
    return queries.load_queries(str(directory), MANIFEST, lineage.published_names(MANIFEST, MODELS))


def test_the_seven_metric_queries_resolve_to_published_nodes_and_equal_their_expectations():
    found, ignored = load(METRICS)
    assert sorted(found) == sorted(k for k in EXPECTED if k.startswith("query:")) and len(found) == 7 and ignored == 0
    for key, result in found.items():
        assert result.unresolved is None, key
        got, want = result.compact(), EXPECTED[key]
        assert got["columns"] == want["columns"]
        assert {c: sorted(e) for c, e in got["edges"].items()} == {c: sorted(e) for c, e in want["edges"].items()}
        assert got["rows"] == sorted(want["rows"])
        assert sorted(result.relations) == sorted(want["depends_on"])
        assert all(rel.startswith("published_") for rel in result.relations)


def test_the_detail_query_makes_booked_at_and_booking_id_indirect_through_order_by_and_limit():
    found, _ = load(METRICS)
    rows = found["query:detail.sql"].rows
    assert {"published_fct_booking.booked_at", "published_fct_booking.booking_id"} <= rows
    assert found["query:detail.sql"].edges["booking_id"] == {"published_fct_booking.booking_id": lineage.DIRECT}


def write(directory, name, data):
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def test_a_query_that_reads_an_unknown_relation_is_unresolved_with_its_code(tmp_path):
    write(tmp_path, "bad.sql", "select u.x from public.unknown as u")
    found, _ = load(tmp_path)
    assert found["query:bad.sql"].unresolved == "unknown_relation" and found["query:bad.sql"].relations is None


def test_a_query_that_names_a_relation_in_upper_case_reads_the_folded_relation(tmp_path):
    write(tmp_path, "upper.sql", "select m.bookings from PUBLISHED.MART_BOOKING_DAILY as m")
    write(tmp_path, "quoted.sql", 'select m.bookings from "PUBLISHED"."MART_BOOKING_DAILY" as m')
    found, _ = load(tmp_path)
    assert found["query:upper.sql"].unresolved is None and found["query:upper.sql"].relations == {"published_mart_booking_daily"}
    assert found["query:quoted.sql"].unresolved == "unknown_relation" and found["query:quoted.sql"].relations is None


def test_a_symlinked_file_a_file_that_is_not_utf8_and_a_file_over_a_mebibyte_are_reported_with_codes(tmp_path):
    canary = "canary-9d41"
    write(tmp_path, "target.sql", f"select 1 as x -- {canary}")
    os.symlink(tmp_path / "target.sql", tmp_path / "link.sql")
    write(tmp_path, "latin.sql", b"select '\xe9' as x -- " + canary.encode())
    write(tmp_path, "big.sql", b"select 1 as x /* " + b"x" * (1024 * 1024) + canary.encode() + b" */")
    found, _ = load(tmp_path)
    codes = {key: result.unresolved for key, result in found.items()}
    assert codes == {"query:big.sql": "too_large", "query:latin.sql": "not_utf8", "query:link.sql": "symlink",
                     "query:target.sql": None}
    assert all(canary not in repr(vars(result)) for result in found.values())
    assert all(found[key].relations is None for key in ("query:big.sql", "query:latin.sql", "query:link.sql"))


def test_only_regular_sql_files_are_read_and_the_others_are_counted(tmp_path):
    write(tmp_path, "keep.sql", "select 1 as x")
    write(tmp_path, "notes.txt", "x")
    write(tmp_path, "README.md", "x")
    write(tmp_path, "sub/nested.sql", "select 2 as y")
    os.symlink(tmp_path / "sub", tmp_path / "linked-dir")
    found, ignored = load(tmp_path)
    assert sorted(found) == ["query:keep.sql", "query:sub/nested.sql"] and ignored == 3


def test_files_are_walked_in_sorted_order(tmp_path):
    for name in ("b.sql", "a.sql", "c/d.sql", "c/a.sql"):
        write(tmp_path, name, "select 1 as x")
    found, _ = load(tmp_path)
    assert list(found) == ["query:a.sql", "query:b.sql", "query:c/a.sql", "query:c/d.sql"]


def test_more_than_a_thousand_files_is_an_input_error(tmp_path):
    for index in range(1001):
        write(tmp_path, f"q{index:04}.sql", "select 1 as x")
    with pytest.raises(AnalysisError) as caught:
        load(tmp_path)
    assert (caught.value.role, caught.value.code) == ("queries", "too_many_files")


def test_a_missing_or_non_directory_input_is_an_input_error(tmp_path):
    for target in (tmp_path / "absent", write(tmp_path, "file.sql", "select 1")):
        with pytest.raises(AnalysisError) as caught:
            load(target)
        assert (caught.value.role, caught.value.code) == ("queries", "not_a_directory")


def test_an_unreadable_directory_is_an_input_error_with_a_code(tmp_path):
    write(tmp_path, "locked/q.sql", "select 1 as x")
    (tmp_path / "locked").chmod(0)
    try:
        with pytest.raises(AnalysisError) as caught:
            load(tmp_path)
        assert (caught.value.role, caught.value.code) == ("queries", "unreadable")
        assert "locked" not in str(caught.value)
    finally:
        (tmp_path / "locked").chmod(0o755)


def test_a_fifo_swapped_in_after_the_walk_is_reported_not_waited_for(tmp_path):
    import signal

    fifo = tmp_path / "pipe.sql"
    os.mkfifo(fifo)

    def hung(*_):
        raise AssertionError("reading the pipe hung")

    previous = signal.signal(signal.SIGALRM, hung)
    signal.alarm(20)
    try:
        assert queries.read_file(str(fifo)) == (None, "unreadable")
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def test_the_file_cap_stops_the_walk_instead_of_finishing_it(tmp_path, monkeypatch):
    for index in range(10):
        write(tmp_path, f"q{index}.sql", "select 1 as x")
    monkeypatch.setattr(queries, "MAX_FILES", 3)
    with pytest.raises(AnalysisError) as caught:
        queries.walk(str(tmp_path))
    assert caught.value.code == "too_many_files"
