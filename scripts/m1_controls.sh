#!/usr/bin/env bash
# M1 mutation controls: each mutation, made in a scratch clone of HEAD, must make its guarding test
# fail at the assertion under test (scripts/controls.sh). Run it through `make controls M=m1`.
# Usage: bash scripts/m1_controls.sh FACTS_DIR   (the facts the compose tests read)
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
facts=${1:?usage: m1_controls.sh FACTS_DIR}
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup m1-controls
compose_env=("CIA_FACTS=/workspace/$facts")
zeros=$(printf '0%.0s' $(seq 40))   # the parametrize id of the stale-tree case

# KTD2: the compose check, judged on the running stack
control swap-not-checked scripts/check_compose.py \
  '        elif svc.get("memswap_limit") != svc["mem_limit"]:' \
  '        elif False:' \
  tests/infra/test_check_compose.py::test_uncapped_swap_is_reported_with_its_values \
  'assert "FAIL swap_not_capped: dev memswap_limit 2684354560 != mem_limit 1342177280" in result.stdout' \
  "${compose_env[@]}"

control running-total-counts-only-this-project scripts/check_compose.py \
  '            continue  # another dc repo or project: it counts toward the track budget only' \
  '            total_cpus -= cpus; total_mib -= mem / 1024**2; continue' \
  tests/infra/test_check_compose.py::test_other_dc_repo_containers_count_toward_the_budget \
  'assert "FAIL over_budget_running: dc containers hold 3.10 CPUs and 5120 MiB" in result.stdout' \
  "${compose_env[@]}"

control budget-exclusive scripts/check_compose.py \
  '    if total_cpus > BUDGET_CPUS + 1e-9 or total_mib > BUDGET_MIB:' \
  '    if total_cpus >= BUDGET_CPUS or total_mib >= BUDGET_MIB:' \
  tests/infra/test_check_compose.py::test_other_dc_repo_containers_exactly_at_the_budget_pass \
  'assert "FAIL over_budget_running" not in result.stdout' "${compose_env[@]}"

control negative-any-reason scripts/check_compose.py \
  '        details = [d for r, d in found if r == reason]' \
  '        details = [d for r, d in found]' \
  tests/infra/test_check_compose.py::test_negative_control_failing_for_another_reason_fails_the_check \
  'assert "negative privileged: NOT rejected for privileged (got docker_socket)" in result.stdout' \
  "${compose_env[@]}"

control restart-ignored scripts/check_compose.py \
  '        if c.get("RestartCount"):' \
  '        if False:' \
  tests/infra/test_check_compose.py::test_a_restarted_container_fails_with_its_count \
  'assert f"FAIL container_restarted: {LIVE}-dev-1 restarted 2 time(s); memory.events were reset" in result.stdout' \
  "${compose_env[@]}"

control identity-ignores-started-at scripts/check_compose.py \
  '            identity = {(c["Id"], (c.get("State") or {}).get("StartedAt"), c.get("RestartCount") or 0)' \
  '            identity = {(c["Id"], baseline.get(service, (0, 0))[1], c.get("RestartCount") or 0)' \
  tests/infra/test_check_compose.py::test_the_identity_baseline_catches_a_restart_that_leaves_the_restart_count_at_zero \
  'assert "FAIL container_replaced: dev is [('"'"'" in result.stdout' \
  "${compose_env[@]}"

control tree-label-not-compared scripts/check_compose.py \
  '            if labels.get("jobs.tree") != host.get("git_tree"):' \
  '            if False:' \
  "tests/infra/test_check_compose.py::test_an_image_not_built_from_heads_tree_fails[$zeros]" \
  'assert "FAIL stale_image_tree: dev runs an image whose jobs.tree label is not HEAD'"'"'s tree hash" in result.stdout' \
  "${compose_env[@]}"

control stack-not-required scripts/check_compose.py \
  '        if len(ours.get(service, [])) != 1:' \
  '        if False:' \
  tests/infra/test_check_compose.py::test_a_stack_that_is_not_running_fails \
  'assert f"FAIL stack_not_running: {service}: 0 running container(s), expected 1" in result.stdout' \
  "${compose_env[@]}"

control gen-network-allowed scripts/check_compose.py \
  '    if name in NO_NETWORK_SERVICES and (svc.get("network_mode") != "none" or svc.get("networks")):' \
  '    if False:' \
  "tests/infra/test_check_compose.py::test_violation_fails_with_its_reason[gen_network-change0]" \
  'assert f"FAIL {reason}:" in result.stdout' \
  "${compose_env[@]}"

control fact-negative-vacuous scripts/check_compose.py \
  '        if reason in base:' \
  '        if False:' \
  tests/infra/test_check_compose.py::test_a_fact_negative_that_the_real_facts_already_show_proves_nothing \
  'assert "negative stale_image_tree: the real facts already show stale_image_tree" in result.stdout' \
  "${compose_env[@]}"

# Text hygiene: U+2028 must be reported
control hygiene-misses-line-separator tests/test_text_hygiene.py \
  'INVISIBLE = {"Cc", "Cf", "Zl", "Zp"}' \
  'INVISIBLE = {"Cc", "Cf", "Zp"}' \
  tests/test_text_hygiene.py::test_the_check_reports_each_kind_without_echoing_the_line \
  'assert result == [("x.md", 2, code)] and canary not in repr(result)'

# The line-splitting guard must see splitlines
control guard-ignores-splitlines tests/test_no_line_splitting.py \
  'FORBIDDEN_METHODS = {"splitlines", "readlines", "read_text", "write_text"}' \
  'FORBIDDEN_METHODS = {"readlines", "read_text", "write_text"}' \
  "tests/test_no_line_splitting.py::test_the_guard_finds_each_form[text.splitlines()-expected0]" \
  'assert violations(ast.parse(source)) == expected'

# Evidence headers: a status must match whole
control status-prefix-match scripts/evidence.py \
  'STATUS = re.compile(r"(passed|failed|unavailable|pending: \S.*)\Z")' \
  'STATUS = re.compile(r"(passed|failed|unavailable|pending: \S.*)")' \
  "tests/infra/test_evidence.py::test_header_rejects_any_other_status[passed!]" \
  'assert "status must be passed, failed, unavailable or '"'"'pending: <reason>'"'"'" in result.stderr'

# errexit (host side): a substitution used as an argument, and a function called from a condition
host_control facts-substitution-as-argument scripts/docker_facts.sh \
  'porcelain=$(git -C "$repo" status --porcelain)
dirty=false
[ -z "$porcelain" ] || dirty=true' \
  'dirty=false
[ -z "$(git -C "$repo" status --porcelain)" ] || dirty=true' \
  'FAIL: docker_facts.sh recorded facts after git status failed' \
  bash tests/infra/test_errexit.sh

host_control owned-in-a-condition scripts/run_project.sh \
  '  ( set -e; owned "$project" "$token" )
  rc=$?' \
  '  owned "$project" "$token" && rc=0 || rc=$?' \
  'FAIL: run_project.sh down went on after docker ps failed' \
  bash tests/infra/test_errexit.sh

# Vendored inputs: a changed byte, a changed pin, a renamed or dropped binding column
control fixture-byte-changed fixtures/streaming/dbt/models/staging/stg_ledger.sql \
  '-- Accepted booking events of this run' \
  '-- Accepted booking events of this runs' \
  tests/test_fixtures.py::test_every_recorded_file_exists_with_its_recorded_hash \
  'assert sha256(path) == entry["sha256"], entry["target"]'

control wheel-pin-changed requirements.lock \
  '    --hash=sha256:9abb3144b0a1e5036a147f633fbfebc5e21d432353ef32811c5da03e2bc102e8' \
  '    --hash=sha256:9abb3144b0a1e5036a147f633fbfebc5e21d432353ef32811c5da03e2bc102e9' \
  tests/test_toolkit_pin.py::test_the_lock_installs_that_wheel_by_its_hash \
  'assert re.search('

control binding-column-renamed fixtures/streaming/binding.json \
  '"/status": ["status"]' \
  '"/status": ["state"]' \
  tests/test_binding_fixture.py::test_every_bound_column_is_a_ledger_column \
  'assert bound and bound <= columns'

control binding-field-dropped fixtures/streaming/binding.json \
  '    "/schema_version": ["schema_version"],
    "/status": ["status"]' \
  '    "/schema_version": ["schema_version"]' \
  tests/test_binding_fixture.py::test_every_baseline_field_is_bound_and_nothing_else \
  'assert set(BINDING["fields"]) == baseline_fields()'

control whole-record-column-bound fixtures/streaming/binding.json \
  '"/event_id": ["event_id"]' \
  '"/event_id": ["payload"]' \
  tests/test_binding_fixture.py::test_no_field_is_bound_to_a_whole_record_column \
  'assert not bound & WHOLE_RECORD'

# The manifest: its normalisation, and the byte comparison of manifest-check
control normalise-rewrites-other-fields gen/normalise_manifest.py \
  '                entry["created_at"] = 0' \
  '                entry["created_at"] = 0
                entry["name"] = "rewritten"' \
  tests/test_manifest_fixture.py::test_normalise_fixes_every_volatile_field \
  'assert result["nodes"] == {"a": {"created_at": 0}} and result["macros"] == {"m": {"created_at": 0}}'

control path-check-removed gen/normalise_manifest.py \
  '            if path in text:' \
  '            if False:' \
  tests/test_manifest_fixture.py::test_normalise_refuses_a_forbidden_path_without_rewriting_or_echoing_it \
  'with pytest.raises(normalise_manifest.NormaliseError) as caught:'

control created-at-data-zeroed gen/normalise_manifest.py \
  '            if key == "created_at" and not (depth == 2 and child == 0):' \
  '            if False:' \
  tests/test_manifest_fixture.py::test_normalise_refuses_a_created_at_that_is_not_a_collection_entrys_timestamp \
  'with pytest.raises(normalise_manifest.NormaliseError) as caught:'

control full-mode-not-asserted fixtures/streaming/manifest.json \
  'Empty in full mode.\n\n\nselect '"'"'impact_fixture'"'"'::text as run_id, null::text as kind, null::text as key where false\n"' \
  'Empty in full mode.\n\n\nselect '"'"'impact_fixture'"'"'::text as run_id, null::text as kind, null::text as key\n"' \
  tests/test_manifest_fixture.py::test_the_manifest_is_compiled_in_full_mode \
  'assert group.endswith("where false\n")'

control memory-limit-counters-ignored gen/compile_manifest.py \
  '    return [name for name in LIMIT_COUNTERS if events.get(name) != 0]' \
  '    return [name for name in LIMIT_COUNTERS if events.get(name, 0) > 5]' \
  tests/test_manifest_fixture.py::test_the_generator_reads_the_memory_limit_counters_and_names_only_the_bad_ones \
  'assert compile_manifest.memory_limit_problems(hit) == [counter]'

control dirty-tree-accepted scripts/check_compose.py \
  '    if host.get("git_dirty") is not False:' \
  '    if False:' \
  tests/infra/test_check_compose.py::test_a_dirty_working_tree_fails \
  'assert "FAIL dirty_tree: the working tree is not clean" in result.stdout, result.stdout' \
  "${compose_env[@]}"

control evidence-accepts-a-dirty-tree scripts/evidence.py \
  '    if host.get("git_dirty") is not False:' \
  '    if False:' \
  tests/infra/test_evidence.py::test_header_refuses_a_dirty_working_tree \
  'assert result.returncode == 1 and "the working tree is not clean" in result.stderr'

# The work runs inside the checked stack: the second check is part of the script
clone_control check-stack-skips-the-second-check scripts/check_stack.sh \
  '    check "$facts-after"' \
  '    true' \
  'FAIL: unexpected sequence' \
  bash tests/infra/test_check_stack.sh

# Another project's gen container is another runner
clone_control exclusive-ignores-gen scripts/run_exclusive.sh \
  '($3 == "dev" || $3 == "gen")' \
  '($3 == "dev")' \
  'FAIL: expected exit 3, got 0' \
  bash tests/infra/test_run_exclusive.sh

# The evidence: statuses are pinned, and every cited raw file is tracked
control evidence-row-flipped docs/evidence/m1.md \
  '| 3 | Every compose negative control is rejected for its own reason | **passed** |' \
  '| 3 | Every compose negative control is rejected for its own reason | **failed** |' \
  tests/test_evidence_m1.py::test_every_row_of_the_exit_check_table_has_its_pinned_status \
  'assert mismatches(DOC.read_bytes().decode("utf-8"), EXPECTED) == []'

clone_control evidence-cites-an-untracked-file docs/evidence/m1.md \
  '`m1-stack-facts-baseline.txt`' \
  '`m1-stack-facts-baseline-gone.txt`' \
  'FAIL: docs/evidence/m1.md cites a raw file that is not tracked' \
  bash tests/infra/test_evidence_files.sh

committed_control manifest-check-compares-nothing scripts/gen_manifest.sh \
  '  if cmp -s "$out/manifest.json" "$committed"; then' \
  '  if true; then' \
  'FAIL: one-byte-of-the-manifest' \
  bash tests/infra/test_manifest_drift.sh

[ "$failures" -eq 0 ] || { echo "m1_controls: $failures control(s) did not fail as required" >&2; exit 1; }
echo "m1_controls: passed (every mutation failed its guarding test at the assertion under test)"
