"""The impact closure (U10, R7, R10, R14, KTD14): from changed fields to reached nodes, with the honesty rule."""

import json
from pathlib import Path

from contract_impact import impact, lineage, queries
from contract_impact import manifest as reader
from contract_impact.changes import Changes
from contract_impact.binding import Binding

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "fixtures" / "streaming"
MANIFEST = reader.load_manifest(str(FIXTURES / "manifest.json"))
BINDING_JSON = json.loads((FIXTURES / "binding.json").read_bytes())


def lineages(manifest):
    results = lineage.analyze_manifest(manifest)
    found, _ = queries.load_queries(str(FIXTURES / "sql" / "metrics"), manifest, lineage.published_names(manifest, results))
    return {**results, **found}


RESULTS = lineages(MANIFEST)


def binding(**changes):
    columns = {pointer: list(cols) for pointer, cols in BINDING_JSON["fields"].items()}
    columns.update(changes.pop("columns", {}))
    data = dict(source="ingest.ledger", source_known=True, configuration=BINDING_JSON["compile_configuration"],
                columns=columns, unbound=[])
    data.update(changes)
    return Binding(**data)


def run(fields, bound=None, manifest=MANIFEST, results=None, **kw):
    changed = Changes(fields={f: ["definition"] for f in fields}, **kw)
    return impact.compute(manifest, results or RESULTS, changed, bound or binding())


def planted(tmp_path, node, code):
    document = json.loads((FIXTURES / "manifest.json").read_bytes())
    document["nodes"][node]["compiled_code"] = code
    path = tmp_path / "planted.json"
    path.write_text(json.dumps(document), "utf-8")
    manifest = reader.load_manifest(str(path))
    return manifest, lineages(manifest)


def test_a_status_change_reaches_the_fact_the_mart_the_views_the_queries_and_the_accepted_values_test():
    result = run(["/status"])
    assert result.exit_code == 1 and result.complete
    assert result.impacted["model:fct_booking"]["columns"] == {"status": {"/status": "direct"}}
    assert set(result.impacted["model:mart_booking_daily"]["columns"]) == {
        "run_id", "date", "region", "currency", "bookings", "cancelled_bookings", "active_booking_value_minor"}
    assert "test:accepted_values_fct_booking_status__confirmed__cancelled__deleted" in result.impacted
    assert result.impacted["query:detail.sql"]["columns"]["status"] == {"/status": "direct"}
    assert "query:net_fee_revenue.sql" not in result.impacted and "model:fct_booking_fee" not in result.impacted


def test_direct_wins_when_a_column_is_reached_both_ways():
    result = run(["/booking_id"])
    assert result.impacted["model:fct_booking"]["columns"]["booking_id"] == {"/booking_id": "direct"}
    assert result.impacted["model:fct_booking"]["columns"]["status"] == {"/booking_id": "indirect"}


def test_a_bound_field_nobody_reads_reaches_nothing_and_is_not_incomplete():
    result = run(["/emitted_at"])
    assert (result.exit_code, result.complete, result.impacted, result.possibly) == (0, True, {}, [])


def test_a_field_that_lands_nowhere_is_reported_not_landed_and_reaches_nothing():
    result = run(["/channel"])
    assert result.exit_code == 0 and [c for c in result.changed if c["field"] == "/channel"][0]["landing"] == "not_landed"


def test_the_assumptions_of_the_impacted_nodes_are_reported():
    result = run(["/status"])
    nodes = sorted({entry["node"] for entry in result.assumptions})
    assert nodes == ["model:fct_booking"]
    assert [e["right"] for e in result.assumptions] == ["c", "p"] and all(e["read"] for e in result.assumptions)


def test_a_planted_star_over_the_ledger_makes_everything_downstream_possibly_impacted_and_the_result_incomplete(tmp_path):
    manifest, results = planted(tmp_path, "model.booking_analytics.stg_ledger", 'select * from "booking"."ingest"."ledger"')
    result = run(["/status"], manifest=manifest, results=results)
    assert (result.exit_code, result.complete, result.impacted) == (2, False, {})
    expected = json.loads((REPO / "tests" / "cases" / "star-from-source" / "expected-impact.json").read_bytes())
    assert result.possibly == sorted(expected["possibly_impacted"])
    on_path = {u["id"]: u["code"] for u in result.unresolved if u["kind"] == "node" and u["on_impacted_path"]}
    assert on_path == expected["engine_unresolved"]


def test_an_unresolved_node_off_the_impacted_path_is_listed_and_does_not_affect_completeness(tmp_path):
    # unresolved (a right join is outside the subset) but reading only a relation no change reaches
    code = 'select 1 as one from "booking"."wh"."fee_decision" as a right join "booking"."wh"."fee_decision" as b on true'
    manifest, results = planted(tmp_path, "model.booking_analytics.fee_rejection", code)
    result = run(["/status"], manifest=manifest, results=results)
    assert (result.exit_code, result.complete) == (1, True)
    off = [u for u in result.unresolved if u["id"] == "model:fee_rejection"]
    assert off == [{"kind": "node", "id": "model:fee_rejection", "code": "unsupported_construct", "on_impacted_path": False}]


def test_impact_plus_an_unresolved_node_on_the_path_gives_2(tmp_path):
    manifest, results = planted(tmp_path, "model.booking_analytics.mart_booking_daily", "select 1 from nowhere")
    result = run(["/status"], manifest=manifest, results=results)
    assert result.exit_code == 2 and "model:fct_booking" in result.impacted and "model:mart_booking_daily" in result.possibly


def test_a_query_whose_relations_cannot_be_told_is_on_the_path_whenever_a_field_lands(tmp_path):
    results = dict(RESULTS)
    results["query:broken.sql"] = lineage.NodeLineage(None, {}, set(), None, "parse_error")
    assert run(["/status"], results=results).possibly == ["query:broken.sql"]
    assert run(["/channel"], results=results).possibly == []
    assert run(["/emitted_at"], results=results).possibly == ["query:broken.sql"]   # emitted_at lands in a bound column


def test_a_changed_field_with_no_binding_is_unresolved_on_the_path_and_incomplete():
    result = run(["/status"], bound=binding(unbound=["/status"], columns={"/status": None}))
    assert result.exit_code == 2 and not result.complete
    assert {"kind": "field", "id": "/status", "code": "unbound_field", "on_impacted_path": True} in result.unresolved


def test_an_unbound_field_that_did_not_change_is_listed_off_the_path():
    result = run(["/status"], bound=binding(unbound=["/currency"]))
    assert result.exit_code == 1 and result.complete
    assert {"kind": "field", "id": "/currency", "code": "unbound_field", "on_impacted_path": False} in result.unresolved


def test_a_binding_to_a_missing_source_makes_a_landed_changed_field_unresolved():
    result = run(["/status"], bound=binding(source="ingest.nope", source_known=False))
    assert result.exit_code == 2
    assert {"kind": "field", "id": "/status", "code": "unknown_source", "on_impacted_path": True} in result.unresolved
    off = run(["/channel"], bound=binding(source="ingest.nope", source_known=False))
    assert off.exit_code == 0 and any(u["code"] == "unknown_source" and not u["on_impacted_path"] for u in off.unresolved)


def test_a_field_name_the_toolkit_could_not_carry_is_unresolved_and_incomplete():
    result = run([], unresolved=[{"code": "field_name_unsupported", "id": "<?3>"}])
    assert result.exit_code == 2 and result.unresolved == [
        {"kind": "field", "id": "<?3>", "code": "field_name_unsupported", "on_impacted_path": True}]


def test_a_whole_record_change_reaches_every_bound_field():
    result = run(sorted(BINDING_JSON["fields"]), whole_record=True)
    assert result.exit_code == 1 and result.impacted["model:stg_ledger"]["columns"]["run_id"] == {"/event_id": "indirect"}


def test_two_conditions_at_once_follow_the_precedence_incomplete_beats_impact_beats_nothing():
    both = run(["/status"], bound=binding(unbound=["/status"], columns={"/status": None}))
    assert both.exit_code == 2 and both.impacted == {}
    quiet = run(["/emitted_at"], bound=binding(unbound=["/currency"]))
    assert quiet.exit_code == 0


def test_an_unresolved_model_that_reads_a_reached_relation_by_its_name_is_on_the_path(tmp_path):
    # a hard-coded relation, not a ref: the manifest's depends_on does not list fct_booking, the SQL does
    manifest, results = planted(tmp_path, "model.booking_analytics.fee_rejection", 'select m.nope from "booking"."wh"."fct_booking" as m')
    assert "model.booking_analytics.fct_booking" not in manifest.nodes["model:fee_rejection"].depends_on
    result = run(["/status"], manifest=manifest, results=results)
    assert (result.exit_code, result.complete) == (2, False)
    assert "model:fee_rejection" in result.possibly
    assert {"kind": "node", "id": "model:fee_rejection", "code": results["model:fee_rejection"].unresolved, "on_impacted_path": True} in result.unresolved


def test_a_resolved_model_that_reads_a_reached_relation_by_its_name_is_reached(tmp_path):
    manifest, results = planted(tmp_path, "model.booking_analytics.fee_rejection", 'select m.status from "booking"."wh"."fct_booking" as m')
    result = run(["/status"], manifest=manifest, results=results)
    assert result.impacted["model:fee_rejection"]["columns"] == {"status": {"/status": "direct"}}


def test_a_model_whose_relations_cannot_be_known_is_on_the_path_of_every_landed_change(tmp_path):
    manifest, results = planted(tmp_path, "model.booking_analytics.fee_rejection", "select from from")
    assert results["model:fee_rejection"].relations is None
    result = run(["/status"], manifest=manifest, results=results)
    assert (result.exit_code, result.complete) == (2, False) and "model:fee_rejection" in result.possibly
    assert run(["/channel"], manifest=manifest, results=results).exit_code == 0     # nothing lands: nothing can reach it
