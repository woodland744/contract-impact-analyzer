"""The command (R1, R14, R15, KTD16): `contract-impact OLD NEW --manifest M --binding B [--queries DIR] [--indicators F]
[--format human|json] [--output FILE]`.

Exit codes carry meaning, so Python's own must never escape: 0 complete and nothing reached, 1 complete and something reached,
2 incomplete, 3 any input, configuration or run error. An argument error (argparse's 2) and an uncaught exception (Python's 1)
both become 3, and an error names the input role and the rule, never a value from the input.
"""

import argparse
import hashlib
import json
import sys

from contract_impact import __version__, binding as bindings, changes, impact, lineage, manifest as manifests, queries
from contract_impact import report as reports
from contract_impact import toolkit_run
from contract_impact.errors import AnalysisError

FALLBACK = "contract-impact: error: internal_error"


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse would print the offending text and exit 2
        raise AnalysisError("command line", "usage_error")


def build_parser():
    parser = Parser(prog="contract-impact", description="Report what a data-contract change reaches downstream.")
    parser.add_argument("old", help="the old contract envelope")
    parser.add_argument("new", help="the new contract envelope")
    parser.add_argument("--manifest", required=True, help="the compiled dbt manifest (schema v12)")
    parser.add_argument("--binding", required=True, help="the field-to-column binding file")
    parser.add_argument("--queries", help="a directory of .sql query files")
    parser.add_argument("--indicators", help="the quality indicator manifest the toolkit needs for some contracts")
    parser.add_argument("--format", choices=("human", "json"), default="human")
    parser.add_argument("--output", help="write the report here, atomically, instead of to stdout")
    parser.add_argument("--version", action="version", version=f"contract-impact {__version__}")
    return parser


def analyze(args):
    """The report record for parsed arguments."""
    run = toolkit_run.run_toolkit(args.old, args.new, args.indicators)
    manifest = manifests.load_manifest(args.manifest)
    found = changes.changed_fields(run.old, run.new, run.findings)
    bound = bindings.load_binding(args.binding, run.old, run.new, manifest)
    results = lineage.analyze_manifest(manifest)
    hashes = {**run.hashes, "manifest": manifest.sha256, "binding": bound.sha256}
    ignored = 0
    if args.queries is not None:
        file_hashes = {}
        found_queries, ignored = queries.load_queries(args.queries, manifest, lineage.published_names(manifest, results), file_hashes)
        results.update(found_queries)
        hashes["queries"] = queries_digest(file_hashes)
    result = impact.compute(manifest, results, found, bound)
    return reports.build_report(run, manifest, bound, result, hashes, ignored)


def queries_digest(file_hashes):
    """One hash for the whole query directory: its files' names and hashes (or the codes of the unreadable ones), sorted."""
    listing = json.dumps(sorted(file_hashes.items()), ensure_ascii=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(listing.encode("ascii")).hexdigest()


def emit(report, args):
    text = reports.render_json(report) if args.format == "json" else reports.render_human(report)
    if args.output:
        reports.write_atomic(args.output, text)
    else:
        sys.stdout.write(text)
        sys.stdout.flush()


def main(argv=None):
    """Run the command; always returns 0, 1, 2 or 3."""
    args = None
    try:
        try:
            args = build_parser().parse_args(argv)
            report = analyze(args)
        except AnalysisError as error:
            report = reports.build_error_report(error)
        except SystemExit as stop:
            if stop.code in (0, None):
                return 0
            report = reports.build_error_report(AnalysisError("command line", "usage_error"))
        except BaseException as exc:  # noqa: BLE001 - nothing may end the run with Python's own exit code
            report = reports.build_error_report(AnalysisError("analysis", "internal_error"), type(exc).__name__)
        if args is None:
            args = argparse.Namespace(format="human", output=None)
        try:
            emit(report, args)
        except AnalysisError as error:
            print(f"contract-impact: error: {error.role}: {error.code}", file=sys.stderr)
            return 3
        return report["exit_code"]
    except BaseException:  # noqa: BLE001 - even the report could not be built or written
        try:
            print(FALLBACK, file=sys.stderr)
        except BaseException:  # noqa: BLE001
            pass
        return 3


if __name__ == "__main__":
    sys.exit(main())
