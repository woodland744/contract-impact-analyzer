#!/usr/bin/env bash
# M3 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding test fail at the
# assertion under test (scripts/controls.sh). Run it through `make controls M=m3`.
# Usage: bash scripts/m3_controls.sh FACTS_DIR   (the facts the compose tests read)
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
facts=${1:?usage: m3_controls.sh FACTS_DIR}
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m3-controls
compose_env=("CIA_FACTS=/workspace/$facts")
IMP=tests/test_impact.py
E2E=tests/test_cases_e2e.py

# Exit precedence swapped: impact below incomplete in the code, so an incomplete result that reached something exits 1
control exit-precedence-swapped src/contract_impact/impact.py \
  '    exit_code = EXIT_INCOMPLETE if not complete else EXIT_IMPACT if impacted else EXIT_NONE' \
  '    exit_code = EXIT_IMPACT if impacted else EXIT_INCOMPLETE if not complete else EXIT_NONE' \
  "$IMP::test_impact_plus_an_unresolved_node_on_the_path_gives_2" \
  'assert result.exit_code == 2 and "model:fct_booking" in result.impacted' "${compose_env[@]}"

# The comparison of definitions dropped: a compatible change the toolkit does not name is lost
control compatible-changes-dropped src/contract_impact/changes.py \
  '        if old_defs.get(pointer) != new_defs.get(pointer):' \
  '        if False:' \
  tests/test_changes.py::test_a_compatible_enum_widening_is_found_by_the_comparison_although_the_toolkit_names_nothing \
  'assert result.fields == {"/status": ["definition"]}' "${compose_env[@]}"

# The left-join rule removed (a left join read as an inner join), seen through the real command on AE4
control left-join-rule-removed src/contract_impact/lineage.py \
  '            side = (join.args.get("side") or "").upper()' \
  '            side = "" if (join.args.get("side") or "").upper() == "LEFT" else (join.args.get("side") or "").upper()' \
  "$E2E::test_the_report_equals_the_hand_written_impact_and_the_replay[property-id-pattern]" \
  'assert groups(record) == {k: {l: sorted(c) for l, c in v.items()} for k, v in expected["impacted"].items()}' "${compose_env[@]}"

# The toolkit result's exit code no longer compared with the process's
control toolkit-exit-code-unchecked src/contract_impact/toolkit_run.py \
  ' or code != DECISION_EXIT[decision] or code != returncode:' \
  ' or code != DECISION_EXIT[decision]:' \
  "tests/test_toolkit_run.py::test_a_result_that_disagrees_with_the_process_or_the_format_is_refused[exit-differs-toolkit_result_mismatch]" \
  'with pytest.raises(AnalysisError) as caught:' "${compose_env[@]}"

# A finding path with a "<?N>" placeholder no longer routed to unresolved
control placeholder-path-treated-as-field src/contract_impact/changes.py \
  '    if "<?" in path or not path.startswith("/"):' \
  '    if "<?" in path:
        return path
    if "<?" in path or not path.startswith("/"):' \
  tests/test_changes.py::test_a_finding_on_a_field_name_the_pointer_cannot_carry_is_unresolved \
  'assert result.unresolved == [{"code": "field_name_unsupported", "id": "<?3>"}]' "${compose_env[@]}"

# Honesty: an unresolved node on the impacted path no longer makes anything possibly impacted
control unresolved-on-path-read-as-no-impact src/contract_impact/impact.py \
  '            if (unresolved and on_path) or downstream:' \
  '            if downstream:' \
  "$IMP::test_a_planted_star_over_the_ledger_makes_everything_downstream_possibly_impacted_and_the_result_incomplete" \
  'assert (result.exit_code, result.complete, result.impacted) == (2, False, {})' "${compose_env[@]}"

# The assumptions section dropped from the report
control assumptions-dropped-from-report src/contract_impact/report.py \
  '"unresolved": [dict(item) for item in impact.unresolved], "assumptions": [dict(item) for item in impact.assumptions],' \
  '"unresolved": [dict(item) for item in impact.unresolved], "assumptions": [],' \
  tests/test_report.py::test_the_assumptions_section_and_the_standing_notices_are_always_present \
  'assert [a["right"] for a in sample["assumptions"]] == ["c", "p"] and len(sample["notices"]) == 3' "${compose_env[@]}"

# Human text no longer escapes separators
control human-escape-off src/contract_impact/report.py \
  '        if char == " " or (unicodedata.category(char)[0] not in "CZ" and char.isprintable()):' \
  '        if True:' \
  tests/test_report.py::test_human_text_escapes_line_separators_and_c1_controls_in_every_interpolated_value \
  'assert char not in text' "${compose_env[@]}"

# argparse's own exit code 2 escaping: the SystemExit branch returns the code unchanged
control argparse-exit-escapes src/contract_impact/cli.py \
  '            report = reports.build_error_report(AnalysisError("command line", "usage_error"))
        except BaseException' \
  '            return stop.code
        except BaseException' \
  tests/test_cli.py::test_neither_a_keyboard_interrupt_nor_a_system_exit_escapes_with_python_codes \
  'assert command.main(["a", "b", "--manifest", "m", "--binding", "b"]) == 3' "${compose_env[@]}"

# The release checklist: a row's status is pinned
control checklist-row-flipped docs/release-checklist.md \
  'test_a_changed_field_with_no_binding_is_unresolved_on_the_path_and_incomplete` | m1.md, m3.md | **passed** |' \
  'test_a_changed_field_with_no_binding_is_unresolved_on_the_path_and_incomplete` | m1.md, m3.md | **failed** |' \
  tests/test_release_checklist.py::test_every_requirement_and_example_has_its_pinned_status \
  'assert mismatches(DOC.read_text("utf-8"), EXPECTED) == []' "${compose_env[@]}"

[ "$failures" -eq 0 ] || { echo "m3_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m3_controls: passed (every mutation failed its guarding test at the assertion under test)"
