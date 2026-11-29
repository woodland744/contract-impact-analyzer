"""Compile the vendored dbt project offline and write the normalised manifest (KTD5, KTD6).

Runs in the `gen` service: no network (network_mode none), the vendored project at /gen/dbt and
this directory at /gen/bin, both read-only, and one writable output directory /gen/out. The host
script creates /gen/out/<GEN_RUN> (empty) and passes its name in GEN_RUN. This script:
  1. records that the container has only the loopback interface and that an outbound connect
     fails (isolation.json);
  2. copies the project to <run>/project and runs
     `dbt --no-populate-cache compile --no-introspect --vars '{run_id: impact_fixture}'` there,
     which leaves build_mode at its default of full;
  3. reads this container's own cgroup memory.events after dbt finished, writes cgroup.json, and fails
     unless max, oom and oom_kill are all 0 (a throttled or killed compile must not pass as evidence);
  4. writes <run>/manifest.json, dbt's manifest with its volatile fields fixed.
"""

import errno
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import normalise_manifest  # noqa: E402

OUT = Path("/gen/out")
PROJECT_SOURCE = Path("/gen/dbt")
PROFILES = "/gen/bin"
RUN_NAME = re.compile(r"run\.[A-Za-z0-9]{6}(?![\s\S])")
# A reserved documentation address (RFC 5737): with no network at all the connect fails at once.
PROBE = ("192.0.2.1", 5432)
VARS = "{run_id: impact_fixture}"
MEMORY_EVENTS = Path("/sys/fs/cgroup/memory.events")
LIMIT_COUNTERS = ("max", "oom", "oom_kill")


def isolation_record():
    interfaces = sorted(os.listdir("/sys/class/net"))
    try:
        socket.create_connection(PROBE, timeout=5).close()
        error = None
    except OSError as exc:
        error = f"{type(exc).__name__} {errno.errorcode.get(exc.errno, 'no errno')}"
    record = {"interfaces": interfaces, "connect_probe": f"{PROBE[0]}:{PROBE[1]}", "connect_error": error}
    if interfaces != ["lo"] or error is None:
        raise SystemExit("compile_manifest: the generator is not isolated from the network")
    return record


def parse_memory_events(raw):
    """{counter: value} from the bytes of a cgroup v2 memory.events file; split on LF only."""
    events = {}
    for line in raw.split(b"\n"):
        if line.strip():
            name, value = line.split()
            events[name.decode("ascii")] = int(value)
    return events


def memory_limit_problems(events):
    """The limit counters that are missing or not 0 (names only)."""
    return [name for name in LIMIT_COUNTERS if events.get(name) != 0]


def main():
    run = os.environ.get("GEN_RUN", "")
    if not RUN_NAME.match(run):
        raise SystemExit("compile_manifest: GEN_RUN must name a directory the host script created")
    out = OUT / run
    if not out.is_dir() or any(out.iterdir()):
        raise SystemExit("compile_manifest: the output directory must exist and be empty")
    (out / "isolation.json").write_bytes((json.dumps(isolation_record(), sort_keys=True) + "\n").encode("ascii"))
    project = out / "project"
    shutil.copytree(PROJECT_SOURCE, project)
    env = {"PATH": os.environ["PATH"], "HOME": "/tmp", "TZ": "UTC", "LANG": "C.UTF-8",
           "DO_NOT_TRACK": "1", "DBT_PROFILES_DIR": PROFILES}
    command = ["dbt", "--no-version-check", "--no-use-colors", "--no-populate-cache", "compile", "--no-introspect",
               "--vars", VARS]
    with open(out / "dbt-stdout.log", "wb") as log:
        status = subprocess.run(command, cwd=project, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
    if status != 0:
        raise SystemExit(f"compile_manifest: dbt exited {status}; see dbt-stdout.log")
    events = parse_memory_events(MEMORY_EVENTS.read_bytes())
    (out / "cgroup.json").write_bytes((json.dumps(events, sort_keys=True) + "\n").encode("ascii"))
    problems = memory_limit_problems(events)
    if problems:
        raise SystemExit(f"compile_manifest: memory.events shows the memory limit was hit ({', '.join(problems)})")
    with open(project / "target" / "manifest.json", "rb") as handle:
        raw = handle.read()
    forbidden = [str(project), str(out), str(OUT)]
    try:
        result = normalise_manifest.normalise(raw, forbidden)
    except normalise_manifest.NormaliseError as exc:
        raise SystemExit(f"compile_manifest: {exc}") from None
    (out / "manifest.json").write_bytes(result)
    print(f"compile_manifest: wrote {out / 'manifest.json'} ({len(result)} bytes)")


if __name__ == "__main__":
    main()
