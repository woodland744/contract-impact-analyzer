"""The path matrix (decision 0008): how a node names a relation it reads, in which state its SQL is, and whether it is on the
path of a change. Every expectation below was reasoned from the rule in `docs/decisions/0008-which-relations-a-node-reads.md`
and written before the code that satisfies it; the leaf model `affected_group` (no consumers, no tests) carries each plant, so
nothing downstream muddies a cell.

R  reached: the node is in `impacted`, nothing is possibly impacted, exit 1, complete.
P  possibly impacted: the node is in `possibly_impacted`, exit 2, incomplete.
O  off the path: the node is neither reached nor possibly impacted, exit 1, complete (its own unresolved state is listed
   with `on_impacted_path` false).
"""

import json
from pathlib import Path

import pytest

from contract_impact import impact, lineage, queries
from contract_impact import manifest as reader
from contract_impact.binding import Binding
from contract_impact.changes import Changes

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "fixtures" / "streaming"
RAW = json.loads((FIXTURES / "manifest.json").read_bytes())
BINDING_JSON = json.loads((FIXTURES / "binding.json").read_bytes())
TARGET = "model.booking_analytics.affected_group"
KEY = "model:affected_group"
FCT = "model.booking_analytics.fct_booking"
FACT = '"booking"."wh"."fct_booking"'

OUTCOME = {"R": (1, True), "P": (2, False), "O": (1, True)}

def unsupported(relation):
    """SQL that is unresolved whatever the order of the manifest (a right join is outside the subset, and is rejected after the
    relations were read) and names one relation."""
    return f"select 1 as one from {relation} as m right join {relation} as n on true"


# id: (SQL, plant options, expected outcome)
NODE_CELLS = {
    # resolved, reading a reached relation by every spelling that resolves
    "resolved-exact": (f"select m.status from {FACT} as m", {}, "R"),
    "resolved-unquoted-upper-case-is-folded": ("select m.status from WH.FCT_BOOKING as m", {}, "R"),
    "resolved-quoted-exact": ('select m.status from "wh"."fct_booking" as m', {}, "R"),
    "resolved-relation-ordered-after-the-reader": ("select m.status from published.fct_booking as m", {}, "R"),
    "resolved-relation-ordered-before-the-reader": ("select m.status from wh.stg_ledger as m", {}, "R"),
    "resolved-and-listed-in-depends-on": (f"select m.status from {FACT} as m", {"depends": [FCT]}, "R"),
    "resolved-reading-an-unreached-relation": ('select 1 as one from "booking"."wh"."fee_decision" as m', {}, "O"),
    # unresolved, with relations that are known
    "unresolved-known-relation-exact": (unsupported(FACT), {}, "P"),
    "unresolved-known-relation-upper-case": (unsupported("WH.FCT_BOOKING"), {}, "P"),
    "unresolved-reaching-only-through-depends-on": (unsupported('"booking"."wh"."fee_decision"'), {"depends": [FCT]}, "P"),
    "unresolved-reading-only-unreached-relations": (unsupported('"booking"."wh"."fee_decision"'), {}, "O"),
    # an unknown relation: the node reads anything
    "unknown-quoted-wrong-case": ('select m.status from "WH"."FCT_BOOKING" as m', {}, "P"),
    "unknown-unqualified-name": ("select m.status from fct_booking as m", {}, "P"),
    "unknown-name": ("select m.status from nowhere as m", {}, "P"),
    "unknown-beside-a-known-one": (f"select m.status from {FACT} as m join nowhere as n on true", {}, "P"),
    # SQL that does not parse: reads anything
    "parse-error": ("select from from", {}, "P"),
    # SQL never read by design: reads what dbt says it depends on
    "ephemeral-depending-on-a-reached-model": ("select 1", {"ephemeral": True, "depends": [FCT]}, "P"),
    "ephemeral-off-the-path": ("select 1", {"ephemeral": True}, "O"),
    "not-compiled-depending-on-a-reached-model": ("select 1", {"uncompiled": True, "depends": [FCT]}, "P"),
    "not-compiled-off-the-path": ("select 1", {"uncompiled": True}, "O"),
}


def load(tmp_path, raw):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(raw), "utf-8")
    return reader.load_manifest(str(path))


def plant(tmp_path, code, ephemeral=False, uncompiled=False, depends=()):
    raw = json.loads(json.dumps(RAW))
    node = raw["nodes"][TARGET]
    node["compiled_code"] = None if uncompiled else code
    if ephemeral:
        node["config"] = {**node.get("config", {}), "materialized": "ephemeral"}
    node["depends_on"] = {"macros": [], "nodes": list(node["depends_on"].get("nodes", [])) + list(depends)}
    return load(tmp_path, raw)


def analyse(manifest, queries_dir=None):
    results = lineage.analyze_manifest(manifest)
    if queries_dir is not None:
        found, _ = queries.load_queries(str(queries_dir), manifest, lineage.published_names(manifest, results))
        results.update(found)
    return results


def run(manifest, results, fields=("/status",)):
    columns = {pointer: list(cols) for pointer, cols in BINDING_JSON["fields"].items()}
    bound = Binding(source="ingest.ledger", source_known=True, configuration=BINDING_JSON["compile_configuration"],
                    columns=columns, unbound=[])
    return impact.compute(manifest, results, Changes(fields={f: ["definition"] for f in fields}), bound)


def judge(result, key, outcome):
    assert (result.exit_code, result.complete) == OUTCOME[outcome], (result.exit_code, result.unresolved)
    assert (key in result.impacted, key in result.possibly) == {"R": (True, False), "P": (False, True), "O": (False, False)}[outcome]
    if outcome == "R":
        assert result.possibly == []


def test_the_unplanted_leaf_is_off_the_path_so_the_cells_start_from_a_clean_baseline(tmp_path):
    manifest = load(tmp_path, RAW)
    result = run(manifest, analyse(manifest))
    judge(result, KEY, "O")


@pytest.mark.parametrize("name", sorted(NODE_CELLS))
def test_a_node_cell(tmp_path, name):
    code, options, outcome = NODE_CELLS[name]
    manifest = plant(tmp_path, code, **options)
    judge(run(manifest, analyse(manifest)), KEY, outcome)


@pytest.mark.parametrize("name", ["parse-error", "unknown-name", "unknown-unqualified-name"])
def test_a_change_that_lands_in_a_column_nobody_reads_still_puts_a_node_that_reads_anything_on_its_path(tmp_path, name):
    code, options, _ = NODE_CELLS[name]
    manifest = plant(tmp_path, code, **options)
    judge(run(manifest, analyse(manifest), ["/emitted_at"]), KEY, "P")


@pytest.mark.parametrize("name", ["parse-error", "unknown-name", "unknown-unqualified-name", "unresolved-known-relation-exact"])
def test_a_change_that_lands_nowhere_puts_no_node_on_any_path(tmp_path, name):
    code, options, _ = NODE_CELLS[name]
    manifest = plant(tmp_path, code, **options)
    result = run(manifest, analyse(manifest), ["/channel"])
    assert (result.exit_code, result.complete, result.impacted, result.possibly) == (0, True, {}, [])


QUERY_CELLS = {
    "upper-case-unquoted-is-folded": ("select m.bookings from PUBLISHED.MART_BOOKING_DAILY as m", "R"),
    "quoted-exact": ('select m.bookings from "published"."mart_booking_daily" as m', "R"),
    "quoted-wrong-case": ('select m.bookings from "PUBLISHED"."MART_BOOKING_DAILY" as m', "P"),
    "unqualified": ("select m.bookings from mart_booking_daily as m", "P"),
    "unknown-name": ("select m.x from public.unknown as m", "P"),
    "unknown-beside-a-known-one": ("select m.bookings from published.mart_booking_daily as m join public.unknown as u on true", "P"),
    "parse-error": ("select from from", "P"),
}


@pytest.mark.parametrize("name", sorted(QUERY_CELLS))
def test_a_query_cell(tmp_path, name):
    sql, outcome = QUERY_CELLS[name]
    directory = tmp_path / "queries"
    directory.mkdir()
    for vendored in (FIXTURES / "sql" / "metrics").glob("*.sql"):
        (directory / vendored.name).write_bytes(vendored.read_bytes())
    (directory / "q.sql").write_text(sql, "utf-8")
    manifest = load(tmp_path, RAW)
    judge(run(manifest, analyse(manifest, directory)), "query:q.sql", outcome)
    # the vendored queries sit beside it and are reached as always
    assert {"query:bookings.sql", "query:detail.sql"} <= set(run(manifest, analyse(manifest, directory)).impacted)


def test_reach_does_not_depend_on_the_order_of_the_manifest_and_a_sql_cycle_terminates(tmp_path):
    raw = json.loads(json.dumps(RAW))
    raw["nodes"][TARGET]["compiled_code"] = (f'select m.status as status, a.status as other from {FACT} as m '
                                             'cross join "booking"."wh"."affected" as a')
    raw["nodes"]["model.booking_analytics.affected"]["compiled_code"] = 'select g.status as status from "booking"."wh"."affected_group" as g'
    manifest = load(tmp_path, raw)
    first = run(manifest, analyse(manifest))
    second = run(manifest, analyse(manifest))
    assert first.impacted == second.impacted and KEY in first.impacted and "model:affected" in first.impacted
    assert first.impacted[KEY]["columns"]["status"] == {"/status": "direct"}


def seed(name, nodes=None, relation=True):
    return {"resource_type": "seed", "name": name, "unique_id": f"seed.booking_analytics.{name}", "package_name": "booking_analytics",
            "relation_name": f'"booking"."wh"."{name}"' if relation else None, "config": {"materialized": "seed"},
            "depends_on": {"macros": []} if nodes is None else {"macros": [], "nodes": nodes}}


def test_a_seed_that_has_no_depends_on_nodes_is_read_and_changes_nothing(tmp_path):
    raw = json.loads(json.dumps(RAW))
    raw["nodes"]["seed.booking_analytics.country_codes"] = seed("country_codes")
    manifest = load(tmp_path, raw)
    assert manifest.nodes["seed:country_codes"].depends_on == () and manifest.nodes["seed:country_codes"].unresolved == "unsupported_node"
    result = run(manifest, analyse(manifest))
    assert (result.exit_code, result.complete) == (1, True)
    assert [u for u in result.unresolved if u["id"] == "seed:country_codes"] == [
        {"kind": "node", "id": "seed:country_codes", "code": "unsupported_node", "on_impacted_path": False}]


def test_a_model_that_reads_a_seed_resolves_and_is_off_the_path(tmp_path):
    raw = json.loads(json.dumps(RAW))
    raw["nodes"]["seed.booking_analytics.country_codes"] = seed("country_codes")
    raw["nodes"][TARGET]["compiled_code"] = 'select s.code from "booking"."wh"."country_codes" as s'
    manifest = load(tmp_path, raw)
    results = analyse(manifest)
    assert results[KEY].unresolved is None and results[KEY].relations == {"seed:country_codes"}
    judge(run(manifest, results), KEY, "O")


def test_a_snapshot_downstream_of_a_reached_model_is_possibly_impacted_not_a_crash(tmp_path):
    raw = json.loads(json.dumps(RAW))
    snapshot = {"resource_type": "snapshot", "name": "snap", "unique_id": "snapshot.booking_analytics.snap", "package_name": "booking_analytics",
                "relation_name": '"booking"."wh"."snap"', "config": {"materialized": "snapshot"}, "compiled_code": "select 1",
                "depends_on": {"macros": [], "nodes": [FCT]}}
    raw["nodes"]["snapshot.booking_analytics.snap"] = snapshot
    manifest = load(tmp_path, raw)
    result = run(manifest, analyse(manifest))
    assert (result.exit_code, result.complete) == (2, False) and "snapshot:snap" in result.possibly


def test_other_resource_types_a_v12_manifest_can_hold_are_read_and_never_crash(tmp_path):
    raw = json.loads(json.dumps(RAW))
    for kind, name in (("analysis", "scratch"), ("operation", "on_run_end"), ("sql_operation", "adhoc")):
        raw["nodes"][f"{kind}.booking_analytics.{name}"] = {
            "resource_type": kind, "name": name, "unique_id": f"{kind}.booking_analytics.{name}", "config": {},
            "depends_on": {"macros": []}}
    manifest = load(tmp_path, raw)
    result = run(manifest, analyse(manifest))
    assert (result.exit_code, result.complete) == (1, True)
    assert {u["id"]: u["code"] for u in result.unresolved if u["id"].split(":")[0] in ("analysis", "operation", "sql_operation")} == {
        "analysis:scratch": "unsupported_node", "operation:on_run_end": "unsupported_node", "sql_operation:adhoc": "unsupported_node"}


def test_a_report_with_a_snapshot_and_a_seed_validates_against_the_schema_through_the_command(tmp_path):
    from helpers import CASES, run_cli, standard

    raw = json.loads(json.dumps(RAW))
    raw["nodes"]["seed.booking_analytics.country_codes"] = seed("country_codes")
    raw["nodes"]["snapshot.booking_analytics.snap"] = {
        "resource_type": "snapshot", "name": "snap", "unique_id": "snapshot.booking_analytics.snap", "relation_name": '"booking"."wh"."snap"',
        "config": {"materialized": "snapshot"}, "compiled_code": "select 1", "depends_on": {"macros": [], "nodes": [FCT]}}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(raw), "utf-8")
    result = run_cli(*standard(CASES / "status-enum-added" / "new.contract.yaml", manifest=path))
    assert result.code == 2, result.out
    assert "snapshot:snap" in result.json()["possibly_impacted"]
