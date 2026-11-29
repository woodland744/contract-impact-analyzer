"""The lineage engine (U7): the rules of the classification table on small SQL, the streaming facts the plan
names, the unresolved-node cases with their codes (never a message), and determinism."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from contract_impact import lineage
from contract_impact import manifest as reader
from contract_impact.lineage import DIRECT, INDIRECT, Unresolved

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "fixtures" / "streaming" / "manifest.json"
MANIFEST = reader.load_manifest(str(FIXTURE))
RESULTS = lineage.analyze_manifest(MANIFEST)
# relation -> (columns, is a model); t and u are sources with known columns here, m is a model, ingest.src a source
# whose columns nobody knows
TABLES = {("wh", "t"): (["a", "b", "c", "k", "run_id"], False), ("wh", "u"): (["k", "x", "y"], False),
          ("wh", "m"): (["a", "b", "run_id"], True), ("ingest", "src"): (None, False)}


def resolve(schema, name):
    if (schema, name) not in TABLES:
        raise Unresolved(lineage.UNKNOWN_RELATION)
    columns, is_model = TABLES[(schema, name)]
    return (name if columns is not None else f"{schema}.{name}", is_model)


def analyze(sql):
    names = {key: cols for key, (cols, _) in TABLES.items() if cols is not None}
    return lineage.analyze_sql(sql, resolve, names)


def effective(result, column):
    """A column's dependencies: its edges, and the node's row dependencies as indirect ones; direct wins."""
    refs = dict(result.edges[column])
    for ref in result.rows:
        refs.setdefault(ref, INDIRECT)
    return refs


# -- the classification table ------------------------------------------------------------------------------------


def test_a_projection_is_direct_and_a_where_group_by_or_having_makes_every_column_indirect():
    result = analyze("select t.a, t.b as bb from wh.t as t where t.c = 1 group by t.a, t.b having count(t.k) > 1")
    assert result.unresolved is None and result.columns == ["a", "bb"]
    assert result.edges == {"a": {"t.a": DIRECT}, "bb": {"t.b": DIRECT}}
    assert result.rows == {"t.c", "t.a", "t.b", "t.k"}


def test_case_conditions_and_function_arguments_are_direct():
    result = analyze("select case when t.a = 1 then t.b else 'x' end as v, coalesce(t.c, t.k)::bigint as w from wh.t as t")
    assert result.edges == {"v": {"t.a": DIRECT, "t.b": DIRECT}, "w": {"t.c": DIRECT, "t.k": DIRECT}}


def test_an_aggregate_filter_is_indirect_for_that_column_only():
    result = analyze("select sum(t.a) filter (where t.b = 'x') as s, count(*) as n from wh.t as t")
    assert result.edges == {"s": {"t.a": DIRECT, "t.b": INDIRECT}, "n": {}}


def test_window_partition_and_order_are_indirect_for_that_column_only():
    result = analyze("select t.a, lead(t.b) over (partition by t.c order by t.k) as nxt from wh.t as t")
    assert result.edges == {"a": {"t.a": DIRECT}, "nxt": {"t.b": DIRECT, "t.c": INDIRECT, "t.k": INDIRECT}}
    assert result.rows == set()


def test_a_join_condition_is_a_row_dependency_of_every_column():
    result = analyze("select t.a, u.x from wh.t as t join wh.u as u on t.k = u.k")
    assert result.rows == {"t.k", "u.k"}
    assert result.edges == {"a": {"t.a": DIRECT}, "x": {"u.x": DIRECT}}


def test_a_left_join_condition_is_indirect_for_the_right_side_columns_only():
    result = analyze("select t.a, u.x, u.x is not null as has_x from wh.t as t left join wh.u as u on u.k = t.k")
    assert result.rows == set()
    assert result.edges["a"] == {"t.a": DIRECT}
    assert result.edges["x"] == {"u.x": DIRECT, "u.k": INDIRECT, "t.k": INDIRECT}
    assert result.edges["has_x"] == {"u.x": DIRECT, "u.k": INDIRECT, "t.k": INDIRECT}


def test_a_left_join_treated_as_inner_would_widen_the_left_columns():
    inner = analyze("select t.a from wh.t as t join wh.u as u on u.k = t.k")
    left = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k")
    assert inner.rows == {"u.k", "t.k"} and left.rows == set()


def test_distinct_on_and_its_order_by_are_row_dependencies_and_a_plain_order_by_is_not():
    on = analyze("select distinct on (t.k) t.a from wh.t as t order by t.k, t.b desc")
    assert on.rows == {"t.k", "t.b"}
    plain = analyze("select t.a from wh.t as t order by t.b")
    assert plain.rows == set()
    limited = analyze("select t.a from wh.t as t order by t.b limit 3")
    assert limited.rows == {"t.b"}
    distinct = analyze("select distinct t.a, t.b from wh.t as t")
    assert distinct.rows == {"t.a", "t.b"}


def test_group_by_positions_and_output_aliases_are_resolved():
    result = analyze("select t.a as x, (t.b)::text as y, count(*) from wh.t as t group by 1, y")
    assert result.rows == {"t.a", "t.b"}


def test_union_all_takes_each_branch_by_position_and_distinct_union_adds_every_branch_column_to_the_rows():
    union_all = analyze("select t.a as v, 'x' as w from wh.t as t where t.c = 1 union all select u.x, u.y from wh.u as u")
    assert union_all.columns == ["v", "w"]
    assert union_all.edges == {"v": {"t.a": DIRECT, "u.x": DIRECT}, "w": {"u.y": DIRECT}}
    assert union_all.rows == {"t.c"}
    distinct = analyze("select t.a as v from wh.t as t union select u.x from wh.u as u")
    assert distinct.rows == {"t.a", "u.x"}


def test_a_subquery_in_where_makes_everything_it_reads_indirect_for_every_column():
    result = analyze("select t.a from wh.t as t where t.k in (select u.k from wh.u as u where u.x = t.b)")
    assert result.rows == {"t.k", "u.k", "u.x", "t.b"}
    exists = analyze("select t.a from wh.t as t where exists (select 1 from wh.u as u where u.k = t.k)")
    assert exists.rows == {"u.k", "t.k"}


def test_reading_a_model_inherits_its_row_set_and_a_derived_table_its_rows():
    result = analyze("select d.a, count(*) as n from (select * from wh.m where run_id = 'x') as d group by d.a")
    assert result.rows == {"m.run_id", "m.#rows", "m.a"}
    assert result.edges["n"] == {}


def test_a_cte_reads_like_a_derived_table_and_an_unused_cte_contributes_nothing():
    result = analyze("with used as (select m.a, m.b from wh.m as m where m.b = 1), unused as (select u.x from wh.u as u) "
                     "select used.a from used")
    assert result.edges == {"a": {"m.a": DIRECT}} and result.rows == {"m.b", "m.#rows"}


def test_composition_is_direct_only_when_every_hop_is():
    result = analyze("select d.v from (select case when t.a = 1 then t.b end as v from wh.t as t where t.c = 1) as d")
    assert result.edges == {"v": {"t.a": DIRECT, "t.b": DIRECT}}
    outer = analyze("select d.v from (select m.a as v from wh.m as m) as d where d.v = 1")
    assert outer.edges["v"] == {"m.a": DIRECT} and outer.rows == {"m.a", "m.#rows"}


def test_a_recursive_cte_reaches_a_fixpoint_a_single_pass_would_miss():
    sql = ("with recursive r(a, b, c) as (select t.a, t.b, t.c from wh.t as t union all "
           "select r.b, r.c, r.a from r join wh.u as u on u.k = r.a) select r.a, r.b, r.c from r")
    result = analyze(sql)
    everything = {"t.a", "t.b", "t.c"}
    assert result.unresolved is None
    for column in "abc":
        assert {ref for ref, kind in result.edges[column].items() if kind == DIRECT} == everything
    assert result.rows >= {"u.k"}


def test_psycopg_named_parameters_are_accepted():
    result = analyze("select t.a from wh.t as t where t.k = %(run_id)s and (%(regions)s::text[] is null or t.b = any(%(regions)s::text[])) "
                     "order by t.a limit %(row_limit)s")
    assert result.unresolved is None and result.rows == {"t.k", "t.b", "t.a"}


# -- the unresolved cases ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("sql", "code"), [
    ("do $x$ begin perform 1; end $x$", "not_a_query"),
    ("select 1; select 2", "not_a_query"),
    ("select t.a from wh.t as t intersect select u.k from wh.u as u", "unsupported_construct"),
    ("select t.a from wh.t as t except select u.k from wh.u as u", "unsupported_construct"),
    ("select * from wh.nope", "unknown_relation"),
    ("select * from ingest.src", "unexpandable_star"),
    ("select a from wh.t as t join wh.u as u on true join wh.t as t2 on true", "ambiguous_column"),
    ("select t.nope from wh.t as t", "unknown_column"),
    ("select ( " * 3 + "1" + " )" * 3 + " from", "parse_error"),
    ("select t.a, (select u.x from wh.u as u limit 1) as s from wh.t as t", "unsupported_construct"),
    ("select t.a from wh.t as t right join wh.u as u on u.k = t.k", "unsupported_construct"),
])
def test_each_unresolvable_construct_has_its_stable_code(sql, code):
    result = analyze(sql)
    assert result.unresolved == code and result.edges == {} and result.rows == set()


def test_ten_thousand_nested_parentheses_are_a_parse_error_without_any_message():
    result = analyze("select " + "(" * 10000 + "1" + ")" * 10000 + " as x from wh.t")
    assert result.unresolved == "parse_error" and result.edges == {}


def test_an_unresolved_node_still_publishes_the_names_of_its_outermost_projection():
    broken = analyze("select t.a as one, u.nope as two, 3 from wh.t as t, wh.u as u")
    assert broken.unresolved == "unknown_column" and broken.columns == ["one", "two", "_col_2"]
    star = analyze("select t.*, 1 as z from wh.t as t, wh.u as u where t.nope = 1")
    assert star.unresolved == "unknown_column" and star.columns == ["a", "b", "c", "k", "run_id", "z"]
    unknown = analyze("select * from ingest.src")
    assert unknown.columns is None


def test_a_planted_unresolvable_node_upstream_of_a_this_run_star_reader_leaves_the_reader_resolved(tmp_path):
    document = json.loads(FIXTURE.read_bytes())
    document["nodes"]["model.booking_analytics.stg_dimension_revision"]["compiled_code"] = (
        'select \'x\'::text as run_id, d.load_seq, d.dimension_name, d.natural_key, d.revision, d.valid_from, d.recorded_at, '
        'd.attributes, d.content_hash from "booking"."source"."nope" as d')
    path = tmp_path / "planted.json"
    path.write_text(json.dumps(document), "utf-8")
    results = lineage.analyze_manifest(reader.load_manifest(str(path)))
    assert results["model:dimension_conflict"].unresolved is None
    assert results["model:dim_customer_history"].unresolved is None
    broken = results["model:stg_dimension_revision"]
    assert broken.unresolved == "unknown_relation" and broken.columns[:2] == ["run_id", "load_seq"]


def planted_star_results(tmp_path):
    document = json.loads(FIXTURE.read_bytes())
    document["nodes"]["model.booking_analytics.stg_ledger"]["compiled_code"] = 'select * from "booking"."ingest"."ledger"'
    path = tmp_path / "planted.json"
    path.write_text(json.dumps(document), "utf-8")
    return lineage.analyze_manifest(reader.load_manifest(str(path)))


def test_a_star_over_the_ledger_source_is_unexpandable_and_cascades_exactly_as_expected(tmp_path):
    expected = json.loads((REPO / "tests" / "cases" / "star-from-source" / "expected-impact.json").read_bytes())
    results = planted_star_results(tmp_path)
    unresolved = {k: r.unresolved for k, r in results.items() if r.unresolved}
    assert unresolved == expected["engine_unresolved"]
    assert results["model:stg_ledger"].columns is None
    assert results["model:fct_booking"].columns is not None and results["model:published_fct_booking"].unresolved is None


# -- facts about the streaming project the plan names ----------------------------------------------------------------


def test_the_mart_depends_on_status_indirectly_through_where_and_cancelled_bookings_also_through_its_filter():
    mart = RESULTS["model:mart_booking_daily"]
    assert effective(mart, "bookings")["fct_booking.status"] == INDIRECT
    assert mart.edges["cancelled_bookings"] == {"fct_booking.status": INDIRECT}
    assert effective(mart, "active_booking_value_minor") == {
        **{ref: INDIRECT for ref in mart.rows}, "fct_booking.amount_minor": DIRECT, "fct_booking.status": INDIRECT}


def test_property_region_depends_on_the_ledger_property_id_indirectly_and_status_does_not():
    fact = RESULTS["model:fct_booking"]
    assert effective(fact, "property_region")["stg_ledger.property_id"] == INDIRECT
    assert "stg_ledger.property_id" not in effective(fact, "status") and effective(fact, "status")["stg_ledger.status"] == DIRECT


def test_every_booking_fact_column_depends_on_booking_version_through_distinct_on():
    fact = RESULTS["model:fct_booking"]
    assert all(effective(fact, c).get("stg_ledger.booking_version") in (INDIRECT, DIRECT) for c in fact.columns)
    assert "stg_ledger.booking_version" in fact.rows


def test_the_published_view_matches_its_upstream_through_the_star():
    view, mart = RESULTS["model:published_mart_booking_daily"], RESULTS["model:mart_booking_daily"]
    assert view.columns == mart.columns
    assert view.edges == {c: {f"mart_booking_daily.{c}": DIRECT} for c in mart.columns}


def test_the_fee_fact_reads_fee_entries_never_the_ledger():
    fee = RESULTS["model:fct_booking_fee"]
    refs = {ref for c in fee.columns for ref in fee.edges[c]} | fee.rows
    assert not any(ref.startswith(("stg_ledger.", "ingest.")) for ref in refs)
    assert fee.edges["property_id"] == {"fee_decision.property_id": DIRECT}


def test_the_fee_decision_depends_on_the_fee_amount_directly_through_the_recursive_accepted_column():
    decision = RESULTS["model:fee_decision"]
    assert decision.edges["decision"]["stg_fee_entry.fee_minor"] == DIRECT
    assert decision.edges["reason"]["stg_fee_entry.fee_minor"] == DIRECT


def test_the_union_of_unresolved_keys_takes_its_key_from_each_branch():
    keys = RESULTS["model:unresolved_keys"]
    assert set(keys.edges["key"]) == {"fct_booking.customer_id", "fct_booking.property_id", "fct_booking_fee.booking_id",
                                      "fct_booking_fee.property_id", "fee_decision.reversed_entry_id"}


# -- determinism -------------------------------------------------------------------------------------------------------

DUMP = """
import json, sys
sys.path.insert(0, 'src')
from contract_impact import lineage, manifest as reader
results = lineage.analyze_manifest(reader.load_manifest('fixtures/streaming/manifest.json'))
print(json.dumps({k: r.compact() if not r.unresolved else r.unresolved for k, r in sorted(results.items())}, sort_keys=True))
"""


def test_the_output_is_identical_under_hash_seeds_0_and_1():
    outputs = []
    for seed in ("0", "1"):
        done = subprocess.run([sys.executable, "-I", "-c", DUMP], cwd=REPO, capture_output=True, timeout=120,
                              env={"PATH": os.environ["PATH"], "PYTHONHASHSEED": seed})
        assert done.returncode == 0, done.stderr
        outputs.append(done.stdout)
    assert outputs[0] == outputs[1] and len(outputs[0]) > 1000


def test_an_unread_left_join_planted_in_the_vendored_project_is_listed_beside_the_projects_eight(tmp_path):
    document = json.loads(FIXTURE.read_bytes())
    document["nodes"]["model.booking_analytics.fct_booking_event"]["compiled_code"] = (
        'select l.event_id from "booking"."wh"."stg_ledger" as l left join "booking"."wh"."dim_customer_history" as c '
        'on c.natural_key = l.customer_id and c.valid_from <= l.booked_at')
    path = tmp_path / "planted.json"
    path.write_text(json.dumps(document), "utf-8")
    results = lineage.analyze_manifest(reader.load_manifest(str(path)))
    listed = {key: r.assumptions for key, r in results.items() if r.assumptions}
    assert listed.pop("model:fct_booking_event") == [{
        "right": "c", "read": False, "relations": ["dim_customer_history"],
        "left_keys": ["stg_ledger.booked_at", "stg_ledger.customer_id"],
        "right_keys": ["dim_customer_history.natural_key", "dim_customer_history.valid_from"]}]
    assert sorted(listed) == ["model:fct_booking", "model:fct_booking_fee", "model:fee_decision"]   # the eight of the project
    assert results["model:fct_booking_event"].unresolved is None
