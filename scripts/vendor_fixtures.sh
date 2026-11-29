#!/usr/bin/env bash
# Vendor the proof's inputs from pinned git objects (KTD4). Runs on the host and only READS the
# source repositories, with `git show` and `git ls-tree` on a commit: it never checks out, never
# switches branches and never writes to them. Every copied file is recorded in
# fixtures/SOURCES.json with its repo, commit, source path, target path and SHA-256.
#
# A target that already exists with a hash other than the one SOURCES.json records is refused
# (someone edited a vendored file); --refresh re-copies and rewrites the record.
# Usage: bash scripts/vendor_fixtures.sh [--refresh]
set -euo pipefail
shopt -s inherit_errexit

repo=$(cd "$(dirname "$0")/.." && pwd)
releases=${CIA_RELEASES:?set CIA_RELEASES to the directory holding the released DC repositories (streaming-reference-platform, data-contracts-toolkit)}
streaming="$releases/streaming-reference-platform"
refresh=no
case "${1:-}" in
  "") ;;
  --refresh) refresh=yes ;;
  *) echo "usage: vendor_fixtures.sh [--refresh]" >&2; exit 2 ;;
esac

# The pinned commits (R16). A ref that resolves to anything else is refused.
MASTER=6ad319e0e8ebb5ed0e21865db5dcbd54a26a0994
CONTRACTS=c9d2c133215d5d47d3034dee14b0aeff0cd0de1b
WHEEL_SHA=9abb3144b0a1e5036a147f633fbfebc5e21d432353ef32811c5da03e2bc102e8

sources="$repo/fixtures/SOURCES.json"
mkdir -p "$repo/fixtures"
[ -f "$sources" ] || printf '[]\n' > "$sources"

resolve() {  # resolve REPO REF EXPECTED: the full commit hash, which must equal EXPECTED
  local commit
  commit=$(git -C "$1" rev-parse --verify "$2^{commit}")
  [ "$commit" = "$3" ] || { echo "vendor_fixtures: $2 in $(basename "$1") is $commit, expected $3" >&2; exit 1; }
  printf '%s\n' "$commit"
}

recorded() {  # recorded TARGET: the SHA-256 SOURCES.json holds for TARGET, or nothing
  sed -n 's|.*"sha256": "\([0-9a-f]*\)", "source": "[^"]*", "target": "'"$1"'".*|\1|p' "$sources"
}

entries=$(mktemp)
trap 'rm -f "$entries" "$entries.list"' EXIT

copy() {  # copy REPO_NAME REPO_DIR COMMIT SOURCE TARGET: one file, from the commit's tree
  local name=$1 dir=$2 commit=$3 source=$4 target=$5 tmp digest old
  tmp=$(mktemp "$repo/fixtures/.vendor.XXXXXX")
  git -C "$dir" show "$commit:$source" > "$tmp"
  digest=$(sha256sum "$tmp")
  digest=${digest%% *}
  if [ -e "$repo/$target" ] && [ "$refresh" = no ]; then
    old=$(recorded "$target")
    local have
    have=$(sha256sum "$repo/$target")
    have=${have%% *}
    if [ "$have" != "$old" ]; then
      rm -f "$tmp"
      echo "vendor_fixtures: $target differs from its recorded hash; use --refresh to replace it" >&2
      exit 1
    fi
  fi
  mkdir -p "$(dirname "$repo/$target")"
  mv "$tmp" "$repo/$target"
  printf '{"commit": "%s", "repo": "%s", "sha256": "%s", "source": "%s", "target": "%s"}\n' \
    "$commit" "$name" "$digest" "$source" "$target" >> "$entries"
}

# list COMMIT PATHSPEC...: the files of a commit's tree under the given paths
list() {
  local dir=$1 commit=$2
  shift 2
  git -C "$dir" ls-tree -r --name-only "$commit" -- "$@"
}

master=$(resolve "$streaming" master "$MASTER")
contracts=$(resolve "$streaming" feat/v0.1.1-contracts "$CONTRACTS")
echo "vendor_fixtures: streaming-reference-platform master $master"
echo "vendor_fixtures: streaming-reference-platform feat/v0.1.1-contracts $contracts"

dbt=booking-analytics/dbt
{
  echo "$dbt/dbt_project.yml"
  list "$streaming" "$master" "$dbt/models" "$dbt/macros" "$dbt/tests"
  list "$streaming" "$master" booking-analytics/sql/metrics | grep -E '\.sql$'
  echo database/migrations/0002_ingest.sql
} > "$entries.list"
while read -r source; do
  case "$source" in
    "$dbt"/*) target="fixtures/streaming/dbt/${source#"$dbt"/}" ;;
    booking-analytics/sql/metrics/*) target="fixtures/streaming/sql/metrics/${source##*/}" ;;
    database/migrations/0002_ingest.sql) target=fixtures/streaming/ddl/0002_ingest.sql ;;
    *) echo "vendor_fixtures: no target for $source" >&2; exit 1 ;;
  esac
  copy streaming-reference-platform "$streaming" "$master" "$source" "$target"
done < "$entries.list"

for source in contracts/booking-event.baseline.contract.yaml contracts/quality-indicators.yaml \
    contracts/examples/compatible/booking-event.contract.yaml contracts/examples/breaking/booking-event.contract.yaml; do
  copy streaming-reference-platform "$streaming" "$contracts" "$source" "fixtures/$source"
done
wheel=vendor/data_contracts_toolkit-0.1.0-py3-none-any.whl
copy streaming-reference-platform "$streaming" "$contracts" "$wheel" "$wheel"
have=$(sha256sum "$repo/$wheel")
[ "${have%% *}" = "$WHEEL_SHA" ] || { echo "vendor_fixtures: the wheel is not the pinned one" >&2; exit 1; }
rm -f "$entries.list"

# One entry per line, sorted by target, so a diff shows exactly which file changed.
{
  echo '['
  sed -E 's/^(.*"target": "([^"]*)".*)$/\2\t\1/' "$entries" | LC_ALL=C sort | cut -f2- | awk 'NR > 1 {print prev ","} {prev = $0} END {print prev}'
  echo ']'
} > "$sources.new"
mv "$sources.new" "$sources"
echo "vendor_fixtures: $(grep -c '"target"' "$sources") files recorded in fixtures/SOURCES.json"
