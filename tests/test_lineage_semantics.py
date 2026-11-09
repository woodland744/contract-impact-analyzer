"""Semantic tests of the classification rules on SQL the vendored project does not use (M2 review, P1 and P2).

The expected answers are reasoned from what SQL means in PostgreSQL, not from the README or from the engine, and the
reasoning is written beside each test. There is no database (plan Q3): "reasoned" means each statement about which rows
or values can change when a column's data changes. Everything here uses small relations: t(a, b, c, k, run_id) and
u(k, x, y) are sources, m(a, b, run_id) is a model. A model contributes its row set as `m.#rows` whenever its rows
are read.

A reference is "relation.column"; for a rows set every member is an indirect dependency of every output column.
"""

import pytest

from contract_impact import lineage
from contract_impact.lineage import DIRECT, INDIRECT, Unresolved

TABLES = {("wh", "t"): (["a", "b", "c", "k", "run_id"], False), ("wh", "u"): (["k", "x", "y"], False),
          ("wh", "m"): (["a", "b", "run_id"], True), ("wh", "s"): (None, False)}


def resolve(schema, name):
    if (schema, name) not in TABLES:
        raise Unresolved(lineage.UNKNOWN_RELATION)
    return (name if TABLES[(schema, name)][0] else f"{schema}.{name}"), TABLES[(schema, name)][1]


def analyze(sql):
    return lineage.analyze_sql(sql, resolve, {key: cols for key, (cols, _) in TABLES.items() if cols})


# A left join keeps every left row, so its condition alone never removes a row. But once a clause reads the right side,
# the condition decides what that clause sees: `where u.x is null` keeps exactly the left rows with no match, and
# "no match" is decided by u.k = t.k and by which rows u has. So the join condition (both sides) and the right side's
# own row set are row-level dependencies of the node, exactly as if the join were inner.

ANTI = "select t.a from wh.t as t left join wh.u as u on u.k = t.k where u.x is null"


def test_an_anti_join_depends_on_the_condition_and_the_filter_for_every_row():
    result = analyze(ANTI)
    assert result.unresolved is None
    assert result.rows == {"u.x", "u.k", "t.k"} and result.edges == {"a": {"t.a": DIRECT}}


def test_an_anti_join_against_a_model_also_depends_on_the_models_row_set():
    result = analyze("select t.a from wh.t as t left join wh.m as m on m.a = t.k where m.b is null")
    assert result.rows == {"m.b", "m.a", "t.k", "m.#rows"}


def test_a_right_side_filter_in_a_derived_table_brings_its_condition_and_its_rows():
    result = analyze("select t.a from wh.t as t left join (select * from wh.m where run_id = 'x') as d on d.a = t.k "
                     "where d.b is null")
    assert result.rows == {"m.b", "m.a", "t.k", "m.run_id", "m.#rows"}


def test_grouping_by_a_right_side_column_depends_on_the_condition():
    result = analyze("select count(*) as n from wh.t as t left join wh.u as u on u.k = t.k group by u.x")
    assert result.rows == {"u.x", "u.k", "t.k"}


def test_having_a_right_side_column_depends_on_the_condition():
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k group by t.a having max(u.x) > 1")
    assert result.rows == {"t.a", "u.x", "u.k", "t.k"}


def test_distinct_over_a_right_side_column_depends_on_the_condition():
    result = analyze("select distinct u.x from wh.t as t left join wh.u as u on u.k = t.k")
    assert result.rows == {"u.x", "u.k", "t.k"}


def test_ordering_by_a_right_side_column_under_a_limit_depends_on_the_condition():
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k order by u.x limit 1")
    assert result.rows == {"u.x", "u.k", "t.k"}
    assert analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k order by u.x").rows == set()


def test_a_later_inner_join_on_a_right_side_column_depends_on_the_first_condition():
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k join wh.m as m on m.a = u.x")
    assert result.rows == {"m.a", "u.x", "u.k", "t.k", "m.#rows"}


def test_a_subquery_filter_on_a_right_side_column_depends_on_the_condition():
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k "
                     "where u.x in (select m.a from wh.m as m)")
    assert result.rows == {"u.x", "u.k", "t.k", "m.a", "m.#rows"}


def test_a_left_join_inside_a_cte_feeding_a_filter_keeps_the_condition_through_the_columns():
    result = analyze("with c as (select t.a, u.x from wh.t as t left join wh.u as u on u.k = t.k) "
                     "select c.a from c where c.x is null")
    assert result.rows == {"u.x", "u.k", "t.k"}


def test_a_left_join_whose_right_side_is_not_read_by_any_row_clause_does_not_narrow_the_left_rows():
    # every left row survives and the left columns are what they were: the condition changes nothing the node outputs
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k")
    assert result.rows == set() and result.edges == {"a": {"t.a": DIRECT}}


def test_a_full_join_condition_is_a_row_dependency_of_every_column():
    result = analyze("select t.a, u.x from wh.t as t full join wh.u as u on u.k = t.k")
    assert result.rows == {"u.k", "t.k"}


# A named window is part of the value of the window expression: row_number() over w depends on w's PARTITION BY and
# ORDER BY exactly as if they were written inline.


def test_a_named_window_makes_its_partition_and_order_indirect_for_the_column_that_uses_it():
    result = analyze("select t.a, row_number() over w as r, lead(t.b) over w as nxt from wh.t as t "
                     "window w as (partition by t.c order by t.k)")
    assert result.unresolved is None
    assert result.edges["a"] == {"t.a": DIRECT}
    assert result.edges["r"] == {"t.c": INDIRECT, "t.k": INDIRECT}
    assert result.edges["nxt"] == {"t.b": DIRECT, "t.c": INDIRECT, "t.k": INDIRECT}


# ORDER BY ... LIMIT on a set operation decides which rows survive: it reads output columns, i.e. every branch's
# column at that position. Without LIMIT or OFFSET the order changes neither values nor the row set.


def test_order_by_and_limit_on_a_union_make_the_ordered_columns_row_dependencies():
    result = analyze("select t.a as v from wh.t as t union all select u.k from wh.u as u order by 1 limit 3")
    assert result.unresolved is None and result.rows == {"t.a", "u.k"}
    by_name = analyze("select t.a as v from wh.t as t union all select u.k from wh.u as u order by v offset 1")
    assert by_name.rows == {"t.a", "u.k"}
    assert analyze("select t.a as v from wh.t as t union all select u.k from wh.u as u order by 1").rows == set()


# Clauses the walk does not read must not be ignored: the node is unresolved, so everything downstream is possibly
# impacted, never silently unaffected.


@pytest.mark.parametrize("sql", [
    "select t.a from wh.t as t union all select u.k from wh.u as u order by t.a limit 1",
    "select t.a from wh.t as t qualify row_number() over (partition by t.b order by t.c) = 1",
    "select t.a into new_table from wh.t as t",
    "select t.a from wh.t as t qualify true",   # no column in it: only the allowlist can refuse this one
    "select t.a from wh.t as t, lateral (select u.x from wh.u as u where u.k = t.k) as l",
])
def test_constructs_the_walk_does_not_read_fail_closed(sql):
    assert analyze(sql).unresolved in {"unsupported_construct", "parse_error", "unknown_relation"}


# Rollup, cube and grouping sets read their expressions: every one is a row dependency.


@pytest.mark.parametrize("group", ["rollup (t.a, t.b)", "cube (t.a, t.b)", "grouping sets ((t.a), (t.b))"])
def test_grouping_extensions_read_all_their_expressions(group):
    result = analyze(f"select t.a, count(*) as n from wh.t as t group by {group}")
    assert result.rows == {"t.a", "t.b"}


# A subquery in HAVING and an OFFSET are rule-table rows no vendored query exercises.


def test_a_subquery_in_having_and_an_offset_make_everything_they_read_indirect():
    result = analyze("select t.a from wh.t as t group by t.a having count(*) > (select count(*) from wh.u as u where u.x = t.a)")
    assert result.rows == {"t.a", "u.x"}
    offset = analyze("select t.a from wh.t as t order by t.b offset 2")
    assert offset.rows == {"t.b"}


# Postgres rejects an unqualified column that two sources of a select could hold, and a source's columns are unknown:
# the analyzer must not guess which source it names.


def test_an_unqualified_column_over_a_source_and_a_model_is_ambiguous():
    assert analyze("select x from wh.s as s join wh.m as m on m.a = s.k").unresolved == "ambiguous_column"
    assert analyze("select m.a from wh.m as m join wh.s as s on m.a = s.k").unresolved is None
    assert analyze("select a from wh.m as m").unresolved is None


def test_chained_left_joins_bring_the_earlier_condition_when_a_later_right_side_is_filtered():
    # v's condition reads u.x, and which u row matched decides u.x, so u's condition decides which rows survive v's filter
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k left join wh.m as m on m.a = u.x "
                     "where m.b is null")
    assert result.rows == {"m.b", "m.a", "u.x", "u.k", "t.k", "m.#rows"}


def test_a_correlated_subquery_that_reads_the_right_side_depends_on_the_condition():
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k "
                     "where exists (select 1 from wh.m as m where m.a = u.x)")
    assert result.rows == {"m.a", "u.x", "u.k", "t.k", "m.#rows"}


def test_an_order_by_inside_an_aggregate_changes_its_value_and_is_direct():
    # string_agg(a, ',' order by b) concatenates in b's order: b is part of the value
    result = analyze("select string_agg(t.a, ',' order by t.b) as s from wh.t as t")
    assert result.edges == {"s": {"t.a": DIRECT, "t.b": DIRECT}}


def test_a_sampled_table_fails_closed():
    # TABLESAMPLE keeps a random part of the rows, so no column dependency describes them
    assert analyze("select t.a from wh.t as t tablesample system (10)").unresolved == "unsupported_construct"


# -- the delta review (c61fbc4): correlation through nested scopes, inherited windows, GROUP BY ALL --------------------
# A correlated reference may sit in a derived table or a CTE inside the subquery; it still reads the outer row, so it is
# the same dependency as in a direct correlated EXISTS (rows: what the subquery reads, its inherited rows, and the
# outer left join's condition and rows, because the filter sees only matched rows).

NESTED_ROWS = {"m.b", "u.x", "m.#rows", "u.k", "t.k"}


def test_a_correlated_reference_inside_a_derived_table_of_a_subquery_depends_on_the_left_join():
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k where exists "
                     "(select 1 from (select m.a from wh.m as m where m.b = u.x) as d)")
    assert result.unresolved is None and result.rows == NESTED_ROWS


def test_a_correlated_reference_inside_a_cte_of_a_subquery_depends_on_the_left_join():
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k where exists "
                     "(with z as (select m.a from wh.m as m where m.b = u.x) select 1 from z)")
    assert result.unresolved is None and result.rows == NESTED_ROWS


# A window may be defined from another named window: it keeps that window's PARTITION BY (and ORDER BY unless it adds
# its own), so the value depends on both definitions.


def test_a_named_window_defined_from_another_keeps_the_partition_of_the_base():
    result = analyze("select row_number() over w2 as r from wh.t as t "
                     "window w1 as (partition by t.b), w2 as (w1 order by t.c)")
    assert result.unresolved is None and result.edges["r"] == {"t.b": INDIRECT, "t.c": INDIRECT}


def test_a_window_that_names_an_undefined_base_fails_closed():
    assert analyze("select row_number() over (nope order by t.c) as r from wh.t as t").unresolved == "unsupported_construct"
    assert analyze("select row_number() over w as r from wh.t as t window w as (w order by t.c)").unresolved == "unsupported_construct"


def test_group_by_all_fails_closed_because_its_keys_are_implicit():
    assert analyze("select t.a, count(*) as n from wh.t as t group by all").unresolved == "unsupported_construct"


# The completeness guard: a resolved node has read every column reference in its SQL. What is not read is exempt only
# for a reason that SQL semantics gives: a plain ORDER BY (no DISTINCT ON, LIMIT or OFFSET) changes neither values nor
# the row set; the condition of a left join nothing reads leaves every left row as it was; a CTE or named window
# nothing uses is never evaluated.


def test_columns_that_semantics_says_cannot_matter_do_not_make_a_node_unresolved():
    for sql in ["select t.a from wh.t as t order by t.b",
                "select t.a from wh.t as t left join wh.u as u on u.k = t.k",
                "with unused as (select u.x from wh.u as u where u.y = 1) select t.a from wh.t as t",
                "select t.a from wh.t as t window w as (partition by t.b order by t.c)",
                "select t.a from wh.t as t union all select u.k from wh.u as u order by 1"]:
        result = analyze(sql)
        assert result.unresolved is None, sql


def test_the_guard_fails_a_node_closed_when_the_walk_skips_a_column_reference(monkeypatch):
    original = lineage.SelectContext.visit

    def skipping_filters(self, node, mode, refs, touched, projection):
        if isinstance(node, lineage.exp.Filter):
            return   # the walk "forgets" an aggregate FILTER: its WHERE columns are never visited
        return original(self, node, mode, refs, touched, projection)

    monkeypatch.setattr(lineage.SelectContext, "visit", skipping_filters)
    result = analyze("select sum(t.a) filter (where t.b = 1) as s from wh.t as t")
    assert result.unresolved == "unsupported_construct" and result.edges == {}


# -- the second delta review (fbfa404): references the guard could not see --------------------------------------------
# LIMIT and OFFSET (and FETCH) decide which rows survive; a subquery in them reads columns the walk never visits. They
# may be a literal or a parameter, and nothing else.


@pytest.mark.parametrize("sql", [
    "select t.a from wh.t as t order by t.b limit (select count(*) from wh.u as u where u.x = 'x')",
    "select t.a from wh.t as t order by t.b offset (select count(*) from wh.u as u where u.x = 'x')",
    "select t.a from wh.t as t order by t.b fetch first (select count(*) from wh.u as u) rows only",
    "select t.a from wh.t as t union all select u.k from wh.u as u order by 1 limit (select count(*) from wh.u as u where u.x = 'x')",
])
def test_a_subquery_in_limit_offset_or_fetch_fails_closed(sql):
    assert analyze(sql).unresolved == "unsupported_construct"


@pytest.mark.parametrize("sql", [
    "select t.a from wh.t as t order by t.b limit 3",
    "select t.a from wh.t as t order by t.b limit %(row_limit)s offset %(skip)s",
    "select t.a from wh.t as t order by t.b offset 2 rows fetch first 3 rows only",
    "select t.a from wh.t as t order by t.b limit 2 + 1",
])
def test_a_literal_or_a_parameter_in_limit_offset_or_fetch_is_read(sql):
    result = analyze(sql)
    assert result.unresolved is None and result.rows == {"t.b"}


# A whole-row reference (`to_jsonb(t)`, `row_to_json(t)`, `array_agg(t)`) depends on every column of the relation.


@pytest.mark.parametrize("sql", [
    "select to_jsonb(t) as j from wh.t as t",
    "select row_to_json(t) as j from wh.t as t",
    "select array_agg(t) as j from wh.t as t",
    "select t::text as j from wh.t as t",
])
def test_a_whole_row_reference_fails_closed(sql):
    assert analyze(sql).unresolved == "unsupported_construct"


def test_a_subquery_nobody_walks_in_any_other_position_fails_closed(monkeypatch):
    # the guard's own rule: a nested query of a completed scope is walked, or is exempt for a stated reason
    original = lineage.SelectContext.subquery

    def forgetting(self, node, refs, touched, projection):
        return None   # the walk "forgets" every subquery it meets

    monkeypatch.setattr(lineage.SelectContext, "subquery", forgetting)
    result = analyze("select t.a from wh.t as t where t.k in (select u.k from wh.u as u)")
    monkeypatch.setattr(lineage.SelectContext, "subquery", original)
    assert result.unresolved == "unsupported_construct"


def test_an_unread_left_join_with_a_derived_right_side_is_exempt_as_a_whole():
    result = analyze("select t.a from wh.t as t left join (select u.x from wh.u as u where u.k = 1) as d on d.x = t.k")
    assert result.unresolved is None and result.rows == set()


def test_an_unused_cte_with_a_subquery_and_an_unused_window_are_exempt():
    result = analyze("with unused as (select u.x from wh.u as u where u.k in (select m.a from wh.m as m)) "
                     "select t.a from wh.t as t window w as (partition by t.b)")
    assert result.unresolved is None and result.rows == set()


def test_ordinary_sql_stays_resolved():
    for sql in ["select t.a, count(*) as n from wh.t as t where t.k = %(k)s group by t.a order by n desc limit 10",
                "select m.a, m.b from wh.m as m where m.run_id = 'x'",
                "select * from wh.m as m",
                "with c as (select * from wh.m as m) select c.a from c",
                "select t.*, u.x from wh.t as t left join wh.u as u on u.k = t.k",
                "select coalesce(t.a, 'z') as v, date_trunc('day', t.b::timestamp) as d, t.c::bigint as c from wh.t as t",
                "select (t.a || t.b) as ab, count(distinct t.c) as n from wh.t as t group by 1 having count(*) > 1"]:
        assert analyze(sql).unresolved is None, sql


# Every kind of syntax node that can name a column, a relation or a row is classified: handled by the walk, inert, or
# rejected. A sqlglot upgrade that adds one must be classified by a person, never ignored.

import inspect  # noqa: E402
import re  # noqa: E402

from sqlglot import exp  # noqa: E402

DISCOVER = re.compile(r"Column|Pseudo|Star|Table|Lateral|Unnest|Values|Lambda|Command|Dynamic|Positional|Identifier|Param|Placeholder|"
                      r"Struct|^Dot$|Bracket|Query|Subquery|^Var$|Columns")
NOT_SYNTAX_OF_A_SELECT = re.compile(r"Constraint|Property|Alter|Analyze|Swap|Truncate|Rename|Modify|Replace|Policy|Def$|Hint|"
                                    r"Journal|Rowid|Prefix|Option|Transform|TableSpace|Skip|Watermark|Allowed|InOut|Indexes|"
                                    r"ColumnPosition|StartsWith|ParameterStyle|CopyParameter|IndexParameters|ParameterizedAgg|"
                                    r"Starts|QueryBand|Tables$|^Reference$|ObjectAgg|ObjectInsert|ObjectId$|PseudoType|"
                                    r"StructExtract$|Hint|SwapTable|ToTable")


def test_every_reference_bearing_kind_of_sqlglot_is_classified():
    found = {name for name, cls in inspect.getmembers(exp, inspect.isclass)
             if issubclass(cls, exp.Expr) and DISCOVER.search(name) and not NOT_SYNTAX_OF_A_SELECT.search(name)}
    classified = lineage.HANDLED_KINDS | lineage.INERT_KINDS | lineage.REJECTED_KINDS
    assert found - classified == set(), "classify these sqlglot node kinds in lineage.py"
    assert not (lineage.HANDLED_KINDS & lineage.INERT_KINDS) and not (lineage.HANDLED_KINDS & lineage.REJECTED_KINDS)
    assert not (lineage.INERT_KINDS & lineage.REJECTED_KINDS)
    assert all(hasattr(exp, name) for name in classified)


def test_a_subquery_in_limit_fails_closed_by_itself_even_without_the_guard(monkeypatch):
    monkeypatch.setattr(lineage.Walker, "check_complete", lambda self: None)
    result = analyze("select t.a from wh.t as t order by t.b limit (select count(*) from wh.u as u)")
    assert result.unresolved == "unsupported_construct"


# -- the user's decision on fan-out (P2-3): the assumption is stated, never silent ----------------------------------------
# A left join keeps every left row but repeats it once per right-side match. The analyzer assumes at most one match, so
# it takes the node's row set not to depend on the join, and it lists every left join where that assumption was made: the
# join's condition and the right side's rows are not row dependencies of the node (they are attached only to the projection
# columns that read the right side, or to nothing). Each entry has the right alias, whether a projection reads the right
# side (`read`), the relations on the right and the key columns of both sides. A join whose condition IS a row dependency
# (a WHERE, GROUP BY, HAVING, DISTINCT, ORDER BY with LIMIT, a later ON or a subquery reads the right side) is not listed:
# nothing is assumed there. It changes neither the exit code nor completeness.


def entry(right, read, relations, left, rights):
    return {"right": right, "read": read, "relations": relations, "left_keys": left, "right_keys": rights}


def test_a_left_join_nothing_reads_is_listed_with_read_false():
    result = analyze("select count(*) as n from wh.t as t left join wh.u as u on u.k = t.k")
    assert result.unresolved is None and result.rows == set()
    assert result.assumptions == [entry("u", False, ["u"], ["t.k"], ["u.k"])]


def test_a_left_join_read_only_by_projection_columns_is_listed_with_read_true():
    result = analyze("select u.x from wh.t as t left join wh.u as u on u.k = t.k")
    assert result.assumptions == [entry("u", True, ["u"], ["t.k"], ["u.k"])]
    assert result.rows == set() and result.edges["x"] == {"u.x": DIRECT, "u.k": INDIRECT, "t.k": INDIRECT}


def test_a_left_join_read_by_a_row_clause_is_not_listed():
    assert analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k where u.x is null").assumptions == []
    assert analyze("select count(*) as n from wh.t as t left join wh.u as u on u.k = t.k group by u.x").assumptions == []
    assert analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k order by u.x limit 1").assumptions == []


def test_a_left_join_read_by_a_projection_and_a_row_clause_is_not_listed():
    result = analyze("select u.x from wh.t as t left join wh.u as u on u.k = t.k where u.y = 1")
    assert result.assumptions == [] and {"u.k", "t.k", "u.y"} <= result.rows


def test_a_chained_left_join_attached_through_another_is_listed_only_if_no_row_clause_reaches_it():
    sql = "select m.b from wh.t as t left join wh.u as u on u.k = t.k left join wh.m as m on m.a = u.x"
    assert [e["right"] for e in analyze(sql).assumptions] == ["m", "u"]
    # a row clause on the later join pulls the earlier condition into the rows, so neither is assumed
    assert analyze(sql + " where m.b is null").assumptions == []


def test_every_listed_join_is_in_a_deterministic_order_including_derived_right_sides():
    result = analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k "
                     "left join (select * from wh.m as m where m.run_id = 'x') as d on d.a = t.b and d.b = t.c")
    assert result.unresolved is None
    assert result.assumptions == [entry("d", False, ["m"], ["t.b", "t.c"], ["m.a", "m.b"]),
                                  entry("u", False, ["u"], ["t.k"], ["u.k"])]


def test_an_assumed_join_does_not_make_the_node_unresolved():
    result = analyze("select count(*) as n from wh.t as t left join wh.u as u on u.k = t.k")
    assert result.unresolved is None and result.compact()["assumptions"] == result.assumptions


def test_the_relations_of_an_assumed_join_come_from_its_right_side_not_from_its_keys():
    # the condition says nothing about the right side here, but the join is still on u (and, for a derived side, on m)
    assert analyze("select count(*) as n from wh.t as t left join wh.u as u on true").assumptions == [
        entry("u", False, ["u"], [], [])]
    assert analyze("select count(*) as n from wh.t as t left join wh.u as u on t.k = 1").assumptions == [
        entry("u", False, ["u"], ["t.k"], [])]
    derived = analyze("select count(*) as n from wh.t as t left join (select * from wh.m as m where m.run_id = 'x') as d on true")
    assert derived.assumptions == [entry("d", False, ["m"], [], [])]
