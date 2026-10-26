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
  '        rows = set()' \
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
  '        return {"columns": list(self.columns), "edges": edges, "rows": sorted(self.rows)}' \
  '        return {"columns": list(self.columns), "edges": edges, "rows": list(self.rows)}' \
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
  '        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)' \
  '        descriptor = os.open(path, os.O_RDONLY)' \
  "tests/test_queries.py::test_a_symlinked_file_a_file_that_is_not_utf8_and_a_file_over_a_mebibyte_are_reported_with_codes" \
  'assert codes == {"query:big.sql": "too_large", "query:latin.sql": "not_utf8", "query:link.sql": "symlink",' \
  "${compose_env[@]}"

# The evidence: a row's status is pinned
control evidence-row-flipped docs/evidence/m2.md \
  '| 3 | The oracle container passes its content walk, mount table and replay as composed | **passed** |' \
  '| 3 | The oracle container passes its content walk, mount table and replay as composed | **failed** |' \
  tests/test_evidence_m2.py::test_every_row_of_the_exit_check_table_has_its_pinned_status \
  'assert mismatches(DOC.read_bytes().decode("utf-8"), EXPECTED) == []' "${compose_env[@]}"

[ "$failures" -eq 0 ] || { echo "m2_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m2_controls: passed (every mutation failed its guarding test at the assertion under test)"
