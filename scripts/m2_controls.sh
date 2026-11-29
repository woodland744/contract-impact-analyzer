#!/usr/bin/env bash
# M2 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding test fail at the
# assertion under test (scripts/controls.sh). Run it through `make controls M=m2`.
# Usage: bash scripts/m2_controls.sh FACTS_DIR   (the facts the compose tests read)
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
facts=${1:?usage: m2_controls.sh FACTS_DIR}
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m2-controls
compose_env=("CIA_FACTS=/workspace/$facts")
LX=tests/test_lineage_expected.py
L=tests/test_lineage.py

# Projection-only lineage: the scope-level dependencies (WHERE, GROUP BY, joins, ...) are dropped
control projection-only-lineage src/contract_impact/lineage.py \
  '        rows = context.row_dependencies()' \
  '        rows = set(); context.row_dependencies()' \
  "$LX::test_the_engine_equals_the_expected_lineage[model:mart_booking_daily]" \
  'assert got["rows"] == sorted(want["rows"])' "${compose_env[@]}"

# A left join treated as an inner join: its condition would narrow every column
control left-join-as-inner src/contract_impact/lineage.py \
  '            side = (join.args.get("side") or "").upper()' \
  '            side = "" if (join.args.get("side") or "").upper() == "LEFT" else (join.args.get("side") or "").upper()' \
  "$L::test_a_left_join_condition_is_indirect_for_the_right_side_columns_only" \
  'assert result.rows == set()' "${compose_env[@]}"

# ORDER BY always a dependency, not only with DISTINCT ON, LIMIT or OFFSET
control order-by-always-indirect src/contract_impact/lineage.py \
  '        if order is not None and (distinct is not None and distinct.args.get("on") is not None
                                  or select.args.get("limit") is not None or select.args.get("offset") is not None):' \
  '        if order is not None:' \
  "$L::test_distinct_on_and_its_order_by_are_row_dependencies_and_a_plain_order_by_is_not" \
  'assert plain.rows == set()' "${compose_env[@]}"

# Stars left unexpanded
control stars-left-unexpanded src/contract_impact/lineage.py \
  'validate_qualify_columns=True, expand_stars=True,' \
  'validate_qualify_columns=True, expand_stars=False,' \
  "$LX::test_the_engine_equals_the_expected_lineage[model:fct_booking_event]" \
  'assert result.unresolved is None, (key, result.unresolved)' "${compose_env[@]}"

# The recursive CTE read once instead of to a fixpoint
control fixpoint-off src/contract_impact/lineage.py \
  '        recursive = any(id(getattr(s, "expression", None)) == anchor for s in right.sources.values())' \
  '        recursive = False' \
  "$L::test_a_recursive_cte_reaches_a_fixpoint_a_single_pass_would_miss" \
  'assert result.unresolved is None' "${compose_env[@]}"

# Names instead of lineage: a column of a derived table is looked up by name in every source
control name-matching-instead-of-lineage src/contract_impact/lineage.py \
  '        for ref, kind in source.result.edges[name].items():' \
  '        for ref, kind in [(r, k) for s in self.sources.values() if s.result for r, k in s.result.edges.get(name, {}).items()]:' \
  "$LX::test_the_engine_equals_the_expected_lineage[model:fct_booking]" \
  'assert {c: sorted(e) for c, e in got["edges"].items()} == {c: sorted(e) for c, e in want["edges"].items()}' \
  "${compose_env[@]}"

# An unresolved node publishing no column names
control unresolved-publishes-no-names src/contract_impact/lineage.py \
  '        names = output_names(statement, names_by_relation) if statement is not None else None' \
  '        names = None' \
  "$L::test_a_planted_unresolvable_node_upstream_of_a_this_run_star_reader_leaves_the_reader_resolved" \
  'assert results["model:dimension_conflict"].unresolved is None' "${compose_env[@]}"

# Determinism: a row list in hash order
control rows-in-hash-order src/contract_impact/lineage.py \
  '        return {"columns": list(self.columns), "edges": edges, "rows": sorted(self.rows), "assumptions": self.assumptions}' \
  '        return {"columns": list(self.columns), "edges": edges, "rows": list(self.rows), "assumptions": self.assumptions}' \
  "$L::test_the_output_is_identical_under_hash_seeds_0_and_1" \
  'assert outputs[0] == outputs[1] and len(outputs[0]) > 1000' "${compose_env[@]}"

# The replay: a row-level dependency that is never followed
control replay-ignores-rows oracle/replay.py \
  '        rows_hit = any(ref in reached for ref in node["rows"])' \
  '        rows_hit = False' \
  tests/test_replay.py::test_the_replay_reproduces_every_expected_impact \
  'assert (problems, count) == ([], 10)' "${compose_env[@]}"

# The manifest reader and the query files
control manifest-version-not-checked src/contract_impact/manifest.py \
  '    if not isinstance(metadata, dict) or metadata.get("dbt_schema_version") != SCHEMA_V12:' \
  '    if not isinstance(metadata, dict):' \
  "tests/test_manifest.py::test_another_schema_version_is_refused_with_its_code[https://schemas.getdbt.com/dbt/manifest/v11.json]" \
  'with pytest.raises(AnalysisError) as caught:' "${compose_env[@]}"

control query-symlinks-followed src/contract_impact/queries.py \
  '        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)' \
  '        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)' \
  "tests/test_queries.py::test_a_symlinked_file_a_file_that_is_not_utf8_and_a_file_over_a_mebibyte_are_reported_with_codes" \
  'assert codes == {"query:big.sql": "too_large", "query:latin.sql": "not_utf8", "query:link.sql": "symlink",' \
  "${compose_env[@]}"

# Rules both the engine and the expectations share: semantic tests reasoned from SQL (tests/test_lineage_semantics.py)
SEM=tests/test_lineage_semantics.py
control left-join-right-side-filter-ignored src/contract_impact/lineage.py \
  '            rows |= set(self.left_side_extras(alias))' \
  '            pass' \
  "$SEM::test_an_anti_join_depends_on_the_condition_and_the_filter_for_every_row" \
  'assert result.rows == {"u.x", "u.k", "t.k"} and result.edges == {"a": {"t.a": DIRECT}}' "${compose_env[@]}"

control chained-left-join-condition-ignored src/contract_impact/lineage.py \
  '            for other in sorted((touched & set(self.left_joins)) - set(seen) - {alias}):' \
  '            for other in []:' \
  "$SEM::test_chained_left_joins_bring_the_earlier_condition_when_a_later_right_side_is_filtered" \
  'assert result.rows == {"m.b", "m.a", "u.x", "u.k", "t.k", "m.#rows"}' "${compose_env[@]}"

control named-window-ignored src/contract_impact/lineage.py \
  '            for definition in self.window_definitions(node):' \
  '            for definition in [node]:' \
  "$SEM::test_a_named_window_makes_its_partition_and_order_indirect_for_the_column_that_uses_it" \
  'assert result.edges["r"] == {"t.c": INDIRECT, "t.k": INDIRECT}' "${compose_env[@]}"

control set-operation-order-limit-ignored src/contract_impact/lineage.py \
  '        rows |= self.ordered_columns(scope.expression, columns, edges)' \
  '        pass' \
  "$SEM::test_order_by_and_limit_on_a_union_make_the_ordered_columns_row_dependencies" \
  'assert result.unresolved is None and result.rows == {"t.a", "u.k"}' "${compose_env[@]}"

control unread-clauses-accepted src/contract_impact/lineage.py \
  '    if any(value and key not in allowed for key, value in expression.args.items()):' \
  '    if False:' \
  "$SEM::test_constructs_the_walk_does_not_read_fail_closed[select t.a from wh.t as t qualify true]" \
  'assert analyze(sql).unresolved in {"unsupported_construct", "parse_error", "unknown_relation"}' "${compose_env[@]}"

control source-and-model-join-guessed src/contract_impact/lineage.py \
  '        if len(parts) > 1 and unknown and scope.unqualified_columns:' \
  '        if False:' \
  "$SEM::test_an_unqualified_column_over_a_source_and_a_model_is_ambiguous" \
  'assert analyze("select x from wh.s as s join wh.m as m on m.a = s.k").unresolved == "ambiguous_column"' "${compose_env[@]}"

control sampled-table-accepted src/contract_impact/lineage.py \
  '"TableArgument", "TableFromRows", "TableSample",' \
  '"TableArgument", "TableFromRows",' \
  "$SEM::test_a_sampled_table_fails_closed" \
  'assert analyze("select t.a from wh.t as t tablesample system (10)").unresolved == "unsupported_construct"' "${compose_env[@]}"

control unreadable-directory-passes-silently src/contract_impact/queries.py \
  '            raise AnalysisError(ROLE, "unreadable") from None' \
  '            listing = []' \
  "tests/test_queries.py::test_an_unreadable_directory_is_an_input_error_with_a_code" \
  'with pytest.raises(AnalysisError) as caught:' "${compose_env[@]}"

control fifo-open-blocks src/contract_impact/queries.py \
  'os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK' \
  'os.O_RDONLY | os.O_NOFOLLOW' \
  "tests/test_queries.py::test_a_fifo_swapped_in_after_the_walk_is_reported_not_waited_for" \
  'assert queries.read_file(str(fifo)) == (None, "unreadable")' "${compose_env[@]}"

control file-cap-checked-late src/contract_impact/queries.py \
  '            if len(found) > MAX_FILES:' \
  '            if False:' \
  "tests/test_queries.py::test_the_file_cap_stops_the_walk_instead_of_finishing_it" \
  'with pytest.raises(AnalysisError) as caught:' "${compose_env[@]}"

# The delta review: correlation through nested scopes, inherited windows, GROUP BY ALL and the completeness guard
control correlation-through-nested-scopes-lost src/contract_impact/lineage.py \
  '                self.walker.escapes.setdefault(id(current), set()).add(alias)' \
  '                pass' \
  "$SEM::test_a_correlated_reference_inside_a_derived_table_of_a_subquery_depends_on_the_left_join" \
  'assert result.unresolved is None and result.rows == NESTED_ROWS' "${compose_env[@]}"

control inherited-window-not-followed src/contract_impact/lineage.py \
  '            found += self.window_definitions(self.windows[name.name], (*seen, name.name))' \
  '            pass' \
  "$SEM::test_a_named_window_defined_from_another_keeps_the_partition_of_the_base" \
  'assert result.unresolved is None and result.edges["r"] == {"t.b": INDIRECT, "t.c": INDIRECT}' "${compose_env[@]}"

control group-by-all-accepted src/contract_impact/lineage.py \
  '            if any(value and key not in GROUP_ARGS for key, value in group.args.items()):' \
  '            if False:' \
  "$SEM::test_group_by_all_fails_closed_because_its_keys_are_implicit" \
  'assert analyze("select t.a, count(*) as n from wh.t as t group by all").unresolved == "unsupported_construct"' "${compose_env[@]}"

control completeness-guard-disabled src/contract_impact/lineage.py \
  '                if id(item) not in self.visited and id(item) not in self.exempt:' \
  '                if False:' \
  "$SEM::test_the_guard_fails_a_node_closed_when_the_walk_skips_a_column_reference" \
  'assert result.unresolved == "unsupported_construct" and result.edges == {}' "${compose_env[@]}"

control plain-order-by-not-exempt src/contract_impact/lineage.py \
  '            walker.exempt_all(order, "an ORDER BY without DISTINCT ON, LIMIT or OFFSET changes neither values nor rows")' \
  '            pass' \
  "$SEM::test_columns_that_semantics_says_cannot_matter_do_not_make_a_node_unresolved" \
  'assert result.unresolved is None, sql' "${compose_env[@]}"

# The second delta review: LIMIT subqueries, whole-row references, unwalked queries, the classification, the exemptions
control limit-subquery-accepted src/contract_impact/lineage.py \
  '        if node is not None and any(isinstance(n, (exp.Column, exp.Query)) for n in node.walk()):' \
  '        if False:' \
  "$SEM::test_a_subquery_in_limit_fails_closed_by_itself_even_without_the_guard" \
  'assert result.unresolved == "unsupported_construct"' "${compose_env[@]}"

control whole-row-reference-accepted src/contract_impact/lineage.py \
  '        if kind in REJECTED_KINDS or' \
  '        if False or' \
  "$SEM::test_a_whole_row_reference_fails_closed[select to_jsonb(t) as j from wh.t as t]" \
  'assert analyze(sql).unresolved == "unsupported_construct"' "${compose_env[@]}"

control unwalked-query-not-checked src/contract_impact/lineage.py \
  '            for query in queries:' \
  '            for query in []:' \
  "$SEM::test_a_subquery_nobody_walks_in_any_other_position_fails_closed" \
  'assert result.unresolved == "unsupported_construct"' "${compose_env[@]}"

control node-kind-unclassified src/contract_impact/lineage.py \
  '"TableSample", "Lateral", "Values"' \
  '"TableSample", "Values"' \
  "$SEM::test_every_reference_bearing_kind_of_sqlglot_is_classified" \
  'assert found - classified == set(), "classify these sqlglot node kinds in lineage.py"' "${compose_env[@]}"

control unread-left-join-not-exempt src/contract_impact/lineage.py \
  '                walker.exempt_all(join.args["on"], "nothing reads the right side; at most one match per left row is assumed and the join is listed")' \
  '                pass' \
  "$SEM::test_columns_that_semantics_says_cannot_matter_do_not_make_a_node_unresolved" \
  'assert result.unresolved is None, sql' "${compose_env[@]}"

control unused-window-not-exempt src/contract_impact/lineage.py \
  '    in_windows = {id(n) for w in (expression.args.get("windows") or []) for n in w.walk()}' \
  '    in_windows = set()' \
  "$SEM::test_columns_that_semantics_says_cannot_matter_do_not_make_a_node_unresolved" \
  'assert result.unresolved is None, sql' "${compose_env[@]}"

control unused-cte-not-exempt src/contract_impact/lineage.py \
  '                if not ({id(query), id(inner)} & (walked | set(self.exempt))) and not isinstance(query.parent, exp.CTE):' \
  '                if not ({id(query), id(inner)} & (walked | set(self.exempt))):' \
  "$SEM::test_an_unused_cte_with_a_subquery_and_an_unused_window_are_exempt" \
  'assert result.unresolved is None and result.rows == set()' "${compose_env[@]}"

# The fan-out assumption is stated, never silent (user decision)
control assumption-not-recorded src/contract_impact/lineage.py \
  '        context.record_assumptions()' \
  '        pass' \
  "$SEM::test_a_left_join_nothing_reads_is_listed_with_read_false" \
  'assert result.assumptions == [entry("u", False, ["u"], ["t.k"], ["u.k"])]' "${compose_env[@]}"

control read-flag-not-recorded src/contract_impact/lineage.py \
  '                "right": alias, "read": alias in self.read_left, "relations":' \
  '                "right": alias, "read": False, "relations":' \
  "$SEM::test_a_left_join_read_only_by_projection_columns_is_listed_with_read_true" \
  'assert result.assumptions == [entry("u", True, ["u"], ["t.k"], ["u.k"])]' "${compose_env[@]}"

control row-clause-join-listed-as-assumed src/contract_impact/lineage.py \
  '            if alias in self.row_joins or on is None:' \
  '            if on is None:' \
  "$SEM::test_a_left_join_read_by_a_row_clause_is_not_listed" \
  'assert analyze("select t.a from wh.t as t left join wh.u as u on u.k = t.k where u.x is null").assumptions == []' "${compose_env[@]}"

control replay-ignores-assumptions oracle/replay.py \
  '    if result["assumptions"] != expected["assumptions"]:' \
  '    if False:' \
  "tests/test_replay.py::test_a_missing_or_an_extra_assumption_is_reported" \
  'assert problems == ["status-enum-added: assumptions differ"]' "${compose_env[@]}"

# The evidence: a row's status is pinned
control evidence-row-flipped docs/evidence/m2.md \
  '| 3 | The oracle container passes its content walk, mount table and replay as composed | **passed** |' \
  '| 3 | The oracle container passes its content walk, mount table and replay as composed | **failed** |' \
  tests/test_evidence_m2.py::test_every_row_of_the_exit_check_table_has_its_pinned_status \
  'assert mismatches(DOC.read_bytes().decode("utf-8"), EXPECTED) == []' "${compose_env[@]}"

[ "$failures" -eq 0 ] || { echo "m2_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m2_controls: passed (every mutation failed its guarding test at the assertion under test)"
