#!/usr/bin/env bash
# Run each timing-sensitive host test N times (workspace rule: ~20x before calling it green) and record
# every run's exit status and duration. The line `repeat_tests: passed` is printed only when every run of
# every script exited 0; the counts in it are the ones the script ran.
# Usage: bash scripts/repeat_tests.sh N SCRIPT...
set -euo pipefail
shopt -s inherit_errexit

repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
runs=${1:?usage: repeat_tests.sh N SCRIPT...}
shift
[ "$#" -gt 0 ] || { echo "usage: repeat_tests.sh N SCRIPT..." >&2; exit 2; }
failed=0
total=0
for script in "$@"; do
  ok=0
  for i in $(seq "$runs"); do
    started=$(date +%s)
    set +e
    ( set -e; bash "$script" ) > /dev/null 2>&1
    status=$?
    set -e
    seconds=$(( $(date +%s) - started ))
    echo "$script run $i/$runs: exit $status in ${seconds}s"
    total=$((total + 1))
    if [ "$status" -eq 0 ]; then ok=$((ok + 1)); else failed=$((failed + 1)); fi
  done
  echo "$script: $ok/$runs passed"
done
if [ "$failed" -ne 0 ]; then
  echo "repeat_tests: FAILED ($failed of $total runs failed)" >&2
  exit 1
fi
echo "repeat_tests: passed ($total runs, each exit 0)"
