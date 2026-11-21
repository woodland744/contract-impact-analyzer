# Toolchain images (KTD1). One pinned base, the digest the toolkit and streaming already run;
# docs/decisions/0001-toolchain-pins.md records every pin and when it was resolved.
#
# Targets:
#   dev     Python 3.12 with the hash-locked analyzer toolchain (requirements.lock): sqlglot, the
#           vendored toolkit wheel (by SHA-256), pytest. No dbt.
#   gen     the same base with only requirements-gen.lock (dbt-core, dbt-postgres): the manifest
#           generator, the only place dbt exists (R19). It runs with no network (KTD5).
#   oracle  the same base with the standard library only: the replay oracle, which never sees
#           this package (KTD18)

FROM python:3.12-slim-trixie@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1 AS base
ARG UID=1000
ARG GID=1000
ENV TZ=UTC \
    LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN groupadd -g "${GID}" app && useradd -u "${UID}" -g "${GID}" -m -d /home/app app

FROM base AS dev
# The lock names ./vendor/<wheel> by its SHA-256; the path resolves from /tmp.
COPY requirements.lock /tmp/requirements.lock
COPY vendor/ /tmp/vendor/
RUN cd /tmp && pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock \
 && rm -rf /tmp/requirements.lock /tmp/vendor
# The analyzer runs from the mounted repo (src/ on the path) through the command the README shows.
ENV PYTHONPATH=/workspace/src
RUN printf '#!/bin/sh\nexec python -m contract_impact "$@"\n' > /usr/local/bin/contract-impact \
 && chmod 0755 /usr/local/bin/contract-impact
WORKDIR /workspace
USER ${UID}:${GID}

FROM base AS gen
COPY requirements-gen.lock /tmp/requirements-gen.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-gen.lock && rm /tmp/requirements-gen.lock \
 && mkdir /gen
WORKDIR /gen
USER ${UID}:${GID}

FROM base AS oracle
RUN mkdir /oracle
# The image's own files by content (KTD18): oracle/check.py allows a file outside /oracle only if its
# path and SHA-256 (or symlink target) are in this manifest, so nothing mounted or added later passes.
# The walk is oracle/manifest.py, the one check.py uses at run time.
COPY oracle/manifest.py /opt/oracle-manifest.py
RUN python /opt/oracle-manifest.py /opt/oracle-image.json /opt/oracle-env.json
WORKDIR /oracle
USER ${UID}:${GID}
