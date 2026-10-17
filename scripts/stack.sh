#!/usr/bin/env bash
# The running dev + oracle stack and its container identity baseline (workspace rule: a restart
# creates a new cgroup and resets memory.events, and `docker compose restart` leaves RestartCount at
# 0, so each container's Id and State.StartedAt are recorded at stack start and compared by
# scripts/check_compose.py).
#   up      start dev and oracle as idle one-offs of this run's compose project (`run -d`, so their
#           service definitions, limits and mounts are exactly the compose file's), wait until both
#           run, and write docs/evidence/raw/.stack-baseline-<project>: "service id started_at restarts"
#   down    stop and remove the containers `up` started (the run project's teardown also would)
# Usage: bash scripts/stack.sh up|down
set -euo pipefail
shopt -s inherit_errexit

repo=$(cd "$(dirname "$0")/.." && pwd)
project=${COMPOSE_PROJECT_NAME:-dc-contract-impact-analyzer}
baseline="$repo/docs/evidence/raw/.stack-baseline-$project"
export UID GID="${GID:-$(id -g)}"

# Only a run project (scripts/run_project.sh): the interactive project is never started or removed here.
run_pattern="^dc-contract-impact-analyzer-run-[a-z0-9]+-[0-9]{8}t[0-9]{6}z-[0-9a-f]{6}\$"
[[ "$project" =~ $run_pattern ]] || { echo "stack: $project is not a run project" >&2; exit 2; }

compose() { docker compose --project-directory "$repo" -f "$repo/compose.yaml" "$@"; }
members() { docker ps -aq --no-trunc --filter "label=com.docker.compose.project=$project" \
  --filter "label=com.docker.compose.oneoff=True"; }

case "${1:-}" in
  up)
    mkdir -p "$repo/docs/evidence/raw"
    existing=$(members)
    [ -z "$existing" ] || { echo "stack: $project already has containers; refusing to start a second stack" >&2; exit 1; }
    compose --profile tools run -d --no-deps --name "$project-dev-stack" dev sleep infinity > /dev/null
    compose --profile tools run -d --no-deps --name "$project-oracle-stack" oracle sleep infinity > /dev/null
    : > "$baseline.new"
    for service in dev oracle; do
      id=$(docker ps -q --no-trunc --filter "label=com.docker.compose.project=$project" \
        --filter "label=com.docker.compose.service=$service" --filter status=running)
      [ -n "$id" ] || { echo "stack: $service did not start" >&2; exit 1; }
      docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}} {{.Id}} {{.State.StartedAt}} {{.RestartCount}}' \
        "$id" >> "$baseline.new"
    done
    mv "$baseline.new" "$baseline"
    echo "stack baseline:"
    cat "$baseline" ;;
  down)
    ids=$(members)
    if [ -n "$ids" ]; then
      # shellcheck disable=SC2086
      docker stop -t 10 $ids > /dev/null
      # shellcheck disable=SC2086
      docker rm $ids > /dev/null
    fi
    rm -f "$baseline" ;;
  *)
    echo "usage: stack.sh up|down" >&2
    exit 2 ;;
esac
