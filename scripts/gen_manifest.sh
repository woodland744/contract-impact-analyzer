#!/usr/bin/env bash
# Compile the vendored dbt project in the network-less `gen` service and install or check the
# manifest (KTD5, KTD6). Runs on the host, where compose is.
#   install   write fixtures/streaming/manifest.json from a fresh generation
#   check     regenerate into a fresh directory and compare the bytes with the committed manifest
# The run's output directory is made with mktemp under build/gen-out (git-ignored) and is the only
# thing removed afterwards; the container sees it as /gen/out/<name>.
# Usage: bash scripts/gen_manifest.sh install|check
set -euo pipefail
shopt -s inherit_errexit

repo=$(cd "$(dirname "$0")/.." && pwd)
mode=${1:-}
[ "$mode" = install ] || [ "$mode" = check ] || { echo "usage: gen_manifest.sh install|check" >&2; exit 2; }
export UID GID="${GID:-$(id -g)}"
committed="$repo/fixtures/streaming/manifest.json"

mkdir -p "$repo/build/gen-out"
out=$(mktemp -d "$repo/build/gen-out/run.XXXXXX")
cleanup() {
  case "$out" in
    "$repo"/build/gen-out/run.??????) rm -rf -- "$out" ;;   # the directory this run made, nothing else
  esac
}
trap cleanup EXIT

run_name=$(basename "$out")
docker compose --project-directory "$repo" -f "$repo/compose.yaml" --profile gen run --rm --no-deps \
  -e "GEN_RUN=$run_name" gen
echo "--- isolation.json"
cat "$out/isolation.json"
echo "--- cgroup.json (memory.events of the generator's own container, read after dbt)"
cat "$out/cgroup.json"
echo "--- dbt-stdout.log"
cat "$out/dbt-stdout.log"
fresh=$(sha256sum "$out/manifest.json")
echo "--- fresh manifest sha256 ${fresh%% *}"

if [ "$mode" = install ]; then
  cp "$out/manifest.json" "$committed"
  echo "gen_manifest: installed $committed"
else
  have=$(sha256sum "$committed")
  echo "--- committed manifest sha256 ${have%% *}"
  if cmp -s "$out/manifest.json" "$committed"; then
    echo "gen_manifest: manifest-check passed (byte for byte)"
  else
    echo "gen_manifest: manifest-check FAILED: the committed manifest differs from a fresh offline compile" >&2
    exit 1
  fi
fi
