"""Fix the volatile fields of a dbt manifest (KTD6). Standard library only.

The committed manifest is dbt's own output with exactly these changes:
  1. metadata.generated_at, invocation_id, invocation_started_at and run_started_at become fixed
     constants, metadata.env becomes {}, metadata.user_id becomes null, and every created_at
     becomes 0.
  2. The run fails, rather than rewrites, if any string still contains a forbidden path (the
     container's project or output directory).
  3. The result is written with sorted keys, ASCII escapes and a final newline.

The analyzer reads only the fields it needs (KTD7), so these values never change a report.
Usage: python normalise_manifest.py IN OUT [--forbid TEXT ...]
"""

import argparse
import json
import sys

FIXED_METADATA = {
    "generated_at": "1970-01-01T00:00:00.000000Z",
    "invocation_id": "00000000-0000-0000-0000-000000000000",
    "invocation_started_at": "1970-01-01T00:00:00.000000Z",
    "run_started_at": "1970-01-01T00:00:00.000000+00:00",
    "env": {},
    "user_id": None,
}


class NormaliseError(Exception):
    """The manifest cannot be normalised; the message names the rule, never a value."""


def _reset_created_at(value):
    """Set every created_at, at any depth, to 0; returns how many were set."""
    count = 0
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            for key, child in item.items():
                if key == "created_at":
                    item[key] = 0
                    count += 1
                else:
                    stack.append(child)
        elif isinstance(item, list):
            stack.extend(item)
    return count


def _strings(value):
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, dict):
            stack.extend(item.keys())
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)


def normalise(raw, forbidden=()):
    """The normalised manifest bytes for dbt's manifest.json bytes."""
    manifest = json.loads(raw)
    metadata = manifest.get("metadata")
    if not isinstance(metadata, dict) or set(FIXED_METADATA) - set(metadata):
        raise NormaliseError("metadata lacks a field that must be fixed")
    metadata.update(FIXED_METADATA)
    if _reset_created_at(manifest) == 0:
        raise NormaliseError("no created_at found")
    for text in _strings(manifest):
        for path in forbidden:
            if path in text:
                raise NormaliseError("a string still contains a forbidden path")
    return (json.dumps(manifest, sort_keys=True, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source")
    parser.add_argument("target")
    parser.add_argument("--forbid", action="append", default=[])
    args = parser.parse_args(argv)
    with open(args.source, "rb") as handle:
        raw = handle.read()
    try:
        result = normalise(raw, args.forbid)
    except NormaliseError as exc:
        print(f"normalise_manifest: {exc}", file=sys.stderr)
        return 1
    with open(args.target, "wb") as handle:
        handle.write(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
