# Command surface (U1). Everything runs in containers; the host needs Docker, Compose and git.
# Scripts are called through their interpreter because the workspace mount drops exec bits.

# Recipes run in bash with errexit and pipefail. A command substitution inside an argument is
# not checked even then, so a recipe assigns it to a variable first (workspace CLAUDE.md).
SHELL := bash
.SHELLFLAGS := -euo pipefail -O inherit_errexit -c

export UID := $(shell id -u)
export GID := $(shell id -g)

COMPOSE := docker compose
DEV := $(COMPOSE) run --rm --no-deps dev
EXCLUSIVE := bash scripts/run_exclusive.sh
# Every target that starts containers runs in a compose project of its own and tears down only that
# project (scripts/run_project.sh); the *-steps targets are what runs inside it.
RUN_PROJECT := bash scripts/run_project.sh
RAW := docs/evidence/raw
STAMP := $(shell date -u +%Y%m%dT%H%M%SZ)
FACTS ?= $(RAW)/facts-$(STAMP)
# The pinned base, read from the Dockerfile so a re-pin cannot leave the lock on another base.
BASE_IMAGE := $(shell sed -n 's/^FROM \(python[^ ]*@sha256:[0-9a-f]\{64\}\) AS base$$/\1/p' Dockerfile)
UV := uv==0.13.0
M ?=
HEADER_FACTS ?= $(FACTS)-stack
REPEAT ?= 20

.PHONY: help build down facts check-compose check-compose-steps test test-steps test-host test-host-steps \
	stack-work-steps manifest manifest-steps manifest-check manifest-check-steps oracle-check oracle-check-steps \
	repeat repeat-steps readme-check readme-check-steps controls controls-steps evidence-header evidence-header-steps ci ci-steps lock vendor \
	pytest pytest-steps py py-steps collect collect-steps

help:
	@echo "build ci check-compose test test-host manifest manifest-check controls M=m1 lock vendor down"

# Images from the current clean tree, labelled with HEAD's tree hash (scripts/build_images.sh).
build:
	bash scripts/build_images.sh

# The interactive project only; run projects tear themselves down (scripts/run_project.sh).
down:
	$(COMPOSE) --profile '*' down -v --remove-orphans

vendor:
	bash scripts/vendor_fixtures.sh

# One facts directory per make run; targets in the same run (make ci) share it.
facts:
	test -d $(FACTS) || bash scripts/docker_facts.sh $(FACTS)

# The compose check judges the RUNNING dev + oracle stack in total: scripts/stack.sh starts both in
# this run's project and records their identities, the facts are collected while they run, and the
# checker runs inside the running dev container. The stack is removed afterwards, whatever happened.
check-compose:
	$(RUN_PROJECT) compose check-compose-steps
check-compose-steps:
	$(EXCLUSIVE) --starts "dev oracle" check-compose -- bash scripts/check_stack.sh $(FACTS)-stack
# make ci runs pytest INSIDE that stack and checks it again afterwards (scripts/check_stack.sh), so the
# containers that did the work are the ones judged.
stack-work-steps:
	$(EXCLUSIVE) --starts "dev oracle" check-compose-and-test -- bash scripts/check_stack.sh $(FACTS)-stack \
		env CIA_FACTS=$(FACTS)-stack python -m pytest

# pytest in dev. The compose tests read the live `docker compose config` from the facts directory.
test:
	$(RUN_PROJECT) test test-steps
test-steps: facts
	$(EXCLUSIVE) test -- $(DEV) env CIA_FACTS=$(FACTS) python -m pytest

# Host-side tests: they need the Docker CLI, so they cannot run in dev.
test-host:
	$(RUN_PROJECT) testhost test-host-steps
test-host-steps:
	$(EXCLUSIVE) --starts "oracle gen" test-host -- bash scripts/run_host_tests.sh

# Each timing-sensitive host test REPEAT (20) times, every run's status and duration in the log.
repeat:
	$(RUN_PROJECT) repeat repeat-steps
repeat-steps:
	$(EXCLUSIVE) --starts "oracle gen" repeat -- bash scripts/repeat_tests.sh $(REPEAT) \
		tests/infra/test_scratch.sh tests/infra/test_run_exclusive.sh tests/infra/test_run_project.sh

# The oracle container (KTD18): isolation by content and the mount table, as composed.
oracle-check:
	$(RUN_PROJECT) oracle oracle-check-steps
oracle-check-steps:
	$(EXCLUSIVE) --starts oracle oracle-check -- $(COMPOSE) run --rm --no-deps oracle

# Every command the README shows, run verbatim, each exit code compared with the documented one.
readme-check:
	$(RUN_PROJECT) readme readme-check-steps
readme-check-steps:
	$(EXCLUSIVE) readme-check -- bash scripts/check_readme.sh README.md

# The manifest generator: no network (KTD5). `manifest` installs, `manifest-check` compares bytes.
manifest:
	$(RUN_PROJECT) manifest manifest-steps
manifest-steps:
	$(EXCLUSIVE) --starts gen manifest -- bash scripts/gen_manifest.sh install
manifest-check:
	$(RUN_PROJECT) mcheck manifest-check-steps
manifest-check-steps:
	$(EXCLUSIVE) --starts gen manifest-check -- bash scripts/gen_manifest.sh check

# Mutation controls in a scratch clone of HEAD (scripts/m<N>_controls.sh): make controls M=m1
controls:
	test -n "$(M)" && [[ "$(M)" =~ ^m[1-3]$$ ]]
	$(RUN_PROJECT) $(M) controls-steps M=$(M)
controls-steps: facts
	$(EXCLUSIVE) --starts "dev gen" $(M)-controls -- bash scripts/$(M)_controls.sh $(FACTS)

evidence-header:
	$(RUN_PROJECT) header evidence-header-steps FACTS=$(FACTS) STAMP=$(STAMP) CHECKS="$(CHECKS)"
evidence-header-steps:
	$(EXCLUSIVE) evidence-header -- $(DEV) python scripts/evidence.py header --expect-limits 1.00 1280 \
		--facts $(HEADER_FACTS) --out $(RAW)/header-$(STAMP).json $(CHECKS)

# Local CI: each step must exit 0 before the next runs, so the header lists them as passed.
ci:
	$(RUN_PROJECT) ci ci-steps
ci-steps: build
	$(MAKE) stack-work-steps FACTS=$(FACTS)
	$(MAKE) test-host-steps
	$(MAKE) oracle-check-steps
	$(MAKE) manifest-check-steps
	$(MAKE) readme-check-steps
	$(MAKE) evidence-header-steps FACTS=$(FACTS) STAMP=$(STAMP) HEADER_FACTS=$(FACTS)-stack-after \
		CHECKS="--check check-compose=passed --check test=passed --check test-host=passed --check oracle-check=passed --check manifest-check=passed --check readme-check=passed"

# Both locks, resolved for the image's platform in a capped, labelled one-off of the pinned base
# image (no dev image needed, so a fresh clone can lock before its first build).
lock:
	test -n "$(BASE_IMAGE)"
	$(EXCLUSIVE) lock -- docker run --rm --cpus 1 --memory 1280m --memory-swap 1280m \
		--label jobs.team=dc --label jobs.repo=contract-impact-analyzer --user $(UID):$(GID) \
		-e HOME=/tmp -v "$(CURDIR):/workspace" -w /workspace $(BASE_IMAGE) sh -c '\
		pip install -q --user $(UV) && \
		for name in requirements requirements-gen; do \
			/tmp/.local/bin/uv pip compile --quiet --generate-hashes --python-version 3.12 \
				--python-platform x86_64-unknown-linux-gnu --no-header -o $$name.lock $$name.in || exit 1; \
		done'

# pytest --collect-only in dev, in a run project of its own (test IDs for controls): make collect ARGS="tests/x.py".
collect:
	$(RUN_PROJECT) collect collect-steps ARGS="$(ARGS)"
collect-steps:
	$(EXCLUSIVE) collect -- $(DEV) python -m pytest --collect-only -q $(ARGS)

# Any pytest selection, or any Python file, in dev, in a run project of its own:
#   make pytest ARGS="tests/test_fixtures.py -k hash"      make py ARGS="scripts/x.py"
pytest:
	$(RUN_PROJECT) pytest pytest-steps ARGS="$(ARGS)"
pytest-steps:
	$(EXCLUSIVE) pytest -- $(DEV) python -m pytest $(ARGS)
py:
	$(RUN_PROJECT) py py-steps ARGS="$(ARGS)"
py-steps:
	$(EXCLUSIVE) py -- $(DEV) python $(ARGS)
