#!/usr/bin/env bash
# Every raw file docs/evidence/m1.md cites is committed (workspace rule): a cited name is a backticked
# `m1-...` or `r2-...` token, and `git ls-files --error-unmatch` must find it under docs/evidence/raw/m1/.
# Controls, in both directions: the real document passes; a document citing a missing name fails; a
# file that exists but is untracked (the directory is git-ignored) fails; a document citing nothing fails
# (an empty parse must not pass). Pure bash and git: runs on the host in test-host.
set -euo pipefail
shopt -s inherit_errexit

repo=$(cd "$(dirname "$0")/../.." && pwd)
cd "$repo"
raw=docs/evidence/raw/m1
failures=0
fail() { echo "FAIL: $*" >&2; failures=$((failures + 1)); }
pass() { echo "ok: $*"; }

untracked="$raw/r2-selftest-untracked.tmp"
tmpdoc=$(mktemp)
cleanup() { rm -f -- "$tmpdoc" "$repo/$untracked"; }
trap cleanup EXIT

cited() {  # cited DOC: the cited names, one per line, each once
  local found
  found=$(grep -oE '`(m1|r2)-[A-Za-z0-9._/-]+`' "$1" || true)
  printf '%s\n' "$found" | tr -d '`' | sort -u | sed '/^$/d'
}

verify() {  # verify DOC: 0 when at least one name is cited and every one is a tracked file or directory
  local names name bad=0 count=0
  names=$(cited "$1")
  while read -r name; do
    [ -n "$name" ] || continue
    count=$((count + 1))
    if ! git ls-files --error-unmatch -- "$raw/$name" > /dev/null 2>&1; then
      echo "not tracked: $raw/$name" >&2
      bad=1
    fi
  done <<< "$names"
  [ "$count" -gt 0 ] || { echo "no cited raw file in $1" >&2; return 1; }
  return "$bad"
}

set +e
( set -e; verify docs/evidence/m1.md ) > /dev/null 2>&1
status=$?
set -e
[ "$status" -eq 0 ] && pass "every raw file docs/evidence/m1.md cites is tracked ($(cited docs/evidence/m1.md | wc -l) names)" \
  || fail "docs/evidence/m1.md cites a raw file that is not tracked"

printf 'see `m1-header.json` and `m1-no-such-file.log`\n' > "$tmpdoc"
set +e
( set -e; verify "$tmpdoc" ) > /dev/null 2>&1
status=$?
set -e
[ "$status" -ne 0 ] && pass "control: a cited file that does not exist fails" || fail "a missing cited file passed"

echo x > "$repo/$untracked"
printf 'see `r2-selftest-untracked.tmp`\n' > "$tmpdoc"
set +e
( set -e; verify "$tmpdoc" ) > /dev/null 2>&1
status=$?
set -e
[ "$status" -ne 0 ] && pass "control: a cited file that exists but is untracked fails" || fail "an untracked cited file passed"

printf 'nothing is cited here\n' > "$tmpdoc"
set +e
( set -e; verify "$tmpdoc" ) > /dev/null 2>&1
status=$?
set -e
[ "$status" -ne 0 ] && pass "control: a document citing nothing fails" || fail "an empty parse passed"

[ "$failures" -eq 0 ] || { echo "test_evidence_files: $failures failure(s)" >&2; exit 1; }
echo "test_evidence_files: passed"
