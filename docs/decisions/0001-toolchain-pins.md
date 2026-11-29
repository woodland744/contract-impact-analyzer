# 0001: Toolchain pins

Resolved 2026-12-03 (plan KTD1). Every image builds from one base, and each lock is compiled with hashes
inside a container of that base (`make lock`, uv 0.13.0) and installed with `--require-hashes`.

| Pin | Value | Where | Why |
|---|---|---|---|
| Base image | `python:3.12-slim-trixie@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1` | `Dockerfile` | the digest the toolkit and streaming already run |
| sqlglot | 30.37.0 | `requirements.in` | exact version, no `[c]` or `[rs]` extra: its AST changes between near-daily releases |
| data-contracts-toolkit | 0.1.0 wheel, SHA-256 `9abb3144b0a1e5036a147f633fbfebc5e21d432353ef32811c5da03e2bc102e8` | `vendor/`, `requirements.lock` | the released toolkit, copied from streaming's v0.1.1 branch (the toolkit repo does not track `dist/`) |
| jsonschema | 4.26.0 | via the wheel | the toolkit's pin |
| ruamel.yaml | 0.19.1 | via the wheel | the toolkit's pin |
| pytest | 9.1.1 | `requirements.in` | streaming's and the toolkit's pin |
| dbt-core | 1.12.5 | `requirements-gen.in` | streaming's pin; writes manifest schema v12 |
| dbt-postgres | 1.11.0 | `requirements-gen.in` | streaming's pin |
| uv (lock tool only) | 0.13.0 | `Makefile` | the toolkit's pin |

`gen` holds only the two dbt packages and their dependencies; `dev` holds no dbt (R19); `oracle` holds
the standard library only.

The locks were compiled for `x86_64-unknown-linux-gnu`, Python 3.12.
