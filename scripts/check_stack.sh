#!/usr/bin/env bash
# Start the dev + oracle stack in this run's project, collect the Docker facts while it runs, run the
# compose check inside the running dev container, and remove the stack whatever happens. The facts
# directory is the argument (it must not exist). Runs under scripts/run_project.sh, so the project is
# a run project (scripts/stack.sh refuses any other).
# Usage: bash scripts/check_stack.sh FACTS_DIR
set -euo pipefail
shopt -s inherit_errexit

repo=$(cd "$(dirname "$0")/.." && pwd)
facts=${1:?usage: check_stack.sh FACTS_DIR}
project=${COMPOSE_PROJECT_NAME:?run through scripts/run_project.sh}
cd "$repo"

set +e
(
  set -e
  bash scripts/stack.sh up
  bash scripts/docker_facts.sh "$facts"
  docker exec "$project-dev-stack" python scripts/check_compose.py --facts "$facts" --repo .
)
status=$?
set -e
bash scripts/stack.sh down
exit "$status"
