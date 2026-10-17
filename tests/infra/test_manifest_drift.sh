#!/usr/bin/env bash
# Host-side test of `manifest-check` (U3): in a scratch clone of HEAD, the check passes on a clean tree
# and fails, with its own message, when one byte of the committed manifest changes, when a vendored model
# file changes, and when the normalisation of a volatile field is removed. Each mutation is restored and the
# restore verified (scripts/controls.sh); the clean case runs first and last so a failure cannot be a broken
# generator. Runs the network-less `gen` service, so it needs Docker and the built images.
set -euo pipefail
shopt -s inherit_errexit

repo=$(cd "$(dirname "$0")/../.." && pwd)
cd "$repo"
# shellcheck source=scripts/controls.sh
source scripts/controls.sh
controls_setup manifest-drift
failures=0

check() {  # check NAME EXPECT(0|1) EXPECTED_TEXT: gen_manifest.sh check in the clone
  local name=$1 want=$2 text=$3 status
  set +e
  ( cd "$scratch/repo" && bash scripts/gen_manifest.sh check ) > "$out/$name.txt" 2>&1
  status=$?
  set -e
  if [ "$want" = 0 ] && [ "$status" -eq 0 ] && grep -qF -- "$text" "$out/$name.txt"; then
    echo "ok: $name passes ($text)"
  elif [ "$want" = 1 ] && [ "$status" -ne 0 ] && grep -qF -- "$text" "$out/$name.txt"; then
    echo "ok: $name fails with: $text"
  else
    echo "FAIL: $name: exit $status, expected ${want/0/pass}${want/1/failure} with '$text' (see $out/$name.txt)" >&2
    failures=$((failures + 1))
  fi
}

PASS='manifest-check passed (byte for byte)'
FAIL='manifest-check FAILED: the committed manifest differs from a fresh offline compile'

check clean 0 "$PASS"

mutate fixtures/streaming/manifest.json '"dbt_version":"1.12.5"' '"dbt_version":"1.12.6"'
check one-byte-of-the-manifest 1 "$FAIL"
restore one-byte-of-the-manifest

mutate fixtures/streaming/dbt/models/staging/stg_ledger.sql \
  '-- Accepted booking events of this run' '-- Accepted booking events of this runs'
check one-byte-of-a-model-file 1 "$FAIL"
restore one-byte-of-a-model-file

mutate gen/normalise_manifest.py '    "generated_at": "1970-01-01T00:00:00.000000Z",
' ''
check normalisation-of-generated-at-removed 1 "$FAIL"
restore normalisation-of-generated-at-removed

check clean-again 0 "$PASS"

[ "$failures" -eq 0 ] || { echo "test_manifest_drift: $failures failure(s)" >&2; exit 1; }
echo "test_manifest_drift: passed"
