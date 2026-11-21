"""The report (R12, R13, R15, KTD15): a versioned record, JSON and human text rendered from the same record.

The record has no times, no absolute paths and a fixed sort order; its JSON is written with sorted keys and ASCII escapes, so
the same inputs give the same bytes. It is checked against `schemas/report.v1.json` before it is written. The human text
escapes every control and separator character, and `--output` is written through a new file that is fsynced and renamed.
"""

import json
import os
import unicodedata
from pathlib import Path

import jsonschema

from contract_impact import __version__
from contract_impact.errors import AnalysisError

IMPACT_VERSION = 1
SCHEMA = json.loads((Path(__file__).parent / "schemas" / "report.v1.json").read_bytes())
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)
OUTCOMES = {0: "no_impact", 1: "impact", 2: "incomplete"}
NOTICES = (
    "The toolkit's decision is repeated unchanged: this report adds reach, not a second compatibility judgement.",
    "Lineage is of the compiled configuration named under compile.configuration; other configurations were not analysed.",
    "A left join is assumed to match at most one right-side row per left row (row multiplication is not modelled); every such "
    "join of an impacted node is listed under assumptions, whether a column reads its right side or nothing does.",
)


def build_report(run, manifest, binding, impact, hashes, ignored_queries=0):
    """The report record of a completed analysis."""
    changed = [dict(entry) for entry in impact.changed]
    impacted = [{"node": key, "kind": item["kind"],
                 "columns": [{"column": column, "reached_by": [{"field": f, "kind": k} for f, k in by.items()]}
                             for column, by in item["columns"].items()]}
                for key, item in impact.impacted.items()]
    notices = list(NOTICES)
    if ignored_queries:
        notices.append(f"{ignored_queries} entries of the queries directory were ignored (not .sql files).")
    report = {
        "impact_version": IMPACT_VERSION, "tool_version": __version__,
        "outcome": OUTCOMES[impact.exit_code], "exit_code": impact.exit_code, "complete": impact.complete,
        "toolkit": {"decision": run.decision, "compatible": run.decision == "compatible", "exit_code": run.exit_code,
                    "tool_version": run.tool_version,
                    "findings": [{"path": path, "code": code} for path, code in run.findings]},
        "compile": {"dbt_version": manifest.compile_info.get("dbt_version"), "manifest_schema": manifest.compile_info["schema"],
                    "configuration": dict(binding.configuration)},
        "changed_fields": changed, "impacted": impacted, "possibly_impacted": list(impact.possibly),
        "unresolved": [dict(item) for item in impact.unresolved], "assumptions": [dict(item) for item in impact.assumptions],
        "input_hashes": dict(sorted(hashes.items())), "notices": notices,
    }
    validate(report)
    return report


def build_error_report(error, exception=None):
    """The report of a run that ended in an error: the role and the code, and for an internal error the exception type."""
    detail = {"role": error.role, "code": error.code}
    if exception is not None:
        detail["exception"] = exception
    report = {"impact_version": IMPACT_VERSION, "tool_version": __version__, "outcome": "error", "exit_code": 3,
              "complete": False, "error": detail, "notices": []}
    validate(report)
    return report


def validate(report):
    if next(VALIDATOR.iter_errors(report), None) is not None:
        raise AnalysisError("report", "report_invalid")


def render_json(report):
    return json.dumps(report, sort_keys=True, ensure_ascii=True, indent=2) + "\n"


def escape(value):
    """Text safe for a terminal: every control, format and separator character (other than a plain space) is escaped."""
    out = []
    for char in str(value):
        if char == " " or (unicodedata.category(char)[0] not in "CZ" and char.isprintable()):
            out.append(char)
        else:
            out.append(f"\\u{ord(char):04x}" if ord(char) <= 0xFFFF else f"\\U{ord(char):08x}")
    return "".join(out)


def render_human(report):
    """Plain text from the record, every interpolated value escaped."""
    e = escape
    if report["outcome"] == "error":
        detail = report["error"]
        extra = f" ({e(detail['exception'])})" if "exception" in detail else ""
        return f"contract-impact {report['tool_version']}: ERROR (exit 3): {e(detail['role'])}: {e(detail['code'])}{extra}\n"
    lines = [f"contract-impact {report['tool_version']}: {report['outcome'].upper()} (exit {report['exit_code']}), "
             f"{'complete' if report['complete'] else 'INCOMPLETE'}"]
    toolkit = report["toolkit"]
    if not toolkit["compatible"]:
        lines.append(f"WARNING: the toolkit says {e(toolkit['decision'])} (exit {toolkit['exit_code']}); this exit code reports "
                     "downstream reach only, so gate compatibility separately.")
    lines.append(f"Toolkit {e(toolkit['tool_version'])} says: {e(toolkit['decision'])} (exit {toolkit['exit_code']}); "
                 + (", ".join(f"{e(f['code'])} at {e(f['path'] or '(whole record)')}" for f in toolkit["findings"]) or "no findings"))
    compiled = report["compile"]
    config = " ".join(f"{e(k)}={e(v)}" for k, v in compiled["configuration"].items())
    lines.append(f"Compile: dbt {e(compiled['dbt_version'])}, {e(compiled['manifest_schema'])}; configuration {config}")
    lines.append(f"Changed fields ({len(report['changed_fields'])}):")
    for item in report["changed_fields"]:
        where = f" -> {', '.join(e(c) for c in item['columns'])}" if item.get("columns") else ""
        lines.append(f"  {e(item['field'])}  [{', '.join(e(x) for x in item['evidence'])}]  {e(item['landing'])}{where}")
    lines.append(f"Reached ({len(report['impacted'])} nodes):")
    for node in report["impacted"]:
        lines.append(f"  {e(node['node'])}")
        for column in node["columns"]:
            by = ", ".join(f"{e(r['field'])} {e(r['kind'])}" for r in column["reached_by"])
            lines.append(f"    {e(column['column'])}: {by}")
    if report["possibly_impacted"]:
        lines.append(f"Possibly impacted, in all columns ({len(report['possibly_impacted'])}): "
                     + ", ".join(e(n) for n in report["possibly_impacted"]))
    if report["unresolved"]:
        lines.append(f"Unresolved ({len(report['unresolved'])}):")
        for item in report["unresolved"]:
            path = "on the impacted path" if item["on_impacted_path"] else "off the impacted path"
            lines.append(f"  {e(item['kind'])} {e(item['id'])}: {e(item['code'])} ({path})")
    lines.append(f"Assumptions ({len(report['assumptions'])} left joins assumed to match at most one right-side row):")
    for item in report["assumptions"]:
        lines.append(f"  {e(item['node'])}: left join {e(item['right'])} on {', '.join(e(r) for r in item['relations']) or '-'} "
                     f"({'read by a column' if item['read'] else 'read by nothing'}); keys "
                     f"{', '.join(e(k) for k in item['left_keys']) or '-'} = {', '.join(e(k) for k in item['right_keys']) or '-'}")
    lines.append("Note: a left join repeats a left row once per right-side match. This analysis assumes at most one match, so a "
                 "change that only multiplies rows through a listed join is not reported as reaching it.")
    hashes = report["input_hashes"]
    lines.append("Inputs: " + ", ".join(f"{e(k)} {e(v)}" for k, v in hashes.items()))
    lines.extend(f"Notice: {e(n)}" for n in report["notices"])
    return "\n".join(lines) + "\n"


def write_atomic(path, text):
    """Write `text` to `path` through a new file in the same directory, fsynced and renamed; no partial file is left."""
    directory = os.path.dirname(os.path.abspath(path))
    temporary = os.path.join(directory, f".contract-impact-{os.urandom(8).hex()}.tmp")
    created = False
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        created = True
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        created = False
    except OSError:
        raise AnalysisError("output", "output_unwritable") from None
    finally:
        if created:
            try:
                os.unlink(temporary)
            except OSError:
                pass
