"""The field-to-column binding (R5, KTD11): which source columns hold each field of a contract.

One JSON file binds one contract to one dbt source table. It is read through the toolkit's loader and checked for
completeness: a structural problem is an input error (`invalid_binding`), and the R5 cases that make the analysis incomplete
(an old field with no binding, a binding to a source the manifest lacks) are returned for the closure to report as
unresolved. Errors name the role and the rule, never a value.
"""

import hashlib
import re
from dataclasses import dataclass, field

from data_contracts import parser

from contract_impact.changes import definitions
from contract_impact.errors import AnalysisError

ROLE = "binding"
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}(?![\s\S])")
FIELD = re.compile(r"/[^\s/][^\s]{0,200}(?![\s\S])")
IDENTIFIER = re.compile(r"[A-Za-z0-9_.-]{1,64}(?![\s\S])")
KEYS = {"binding_version", "contract", "source", "compile_configuration", "fields"}
NOT_LANDED = "not_landed"


@dataclass
class Binding:
    source: str                                 # "source_name.table", the key of the manifest's source
    source_known: bool
    configuration: dict                         # echoed into every report as declared
    columns: dict = field(default_factory=dict)  # field pointer -> [columns], or None when declared not landed
    unbound: list = field(default_factory=list)  # old fields with no entry (R5), sorted
    sha256: str = ""                            # of the binding file's bytes


def invalid():
    return AnalysisError(ROLE, "invalid_binding")


def is_name(value):
    return isinstance(value, str) and NAME.match(value) is not None


def load_binding(path, old, new, manifest):
    """The Binding for a binding file, the two envelopes and the manifest."""
    try:
        document, file_bytes = parser.load(path)
    except parser.InputError as exc:
        raise AnalysisError(ROLE, exc.code) from None
    if not isinstance(document, dict) or set(document) != KEYS:
        raise invalid()
    if type(document["binding_version"]) is not int or document["binding_version"] != 1:
        raise invalid()
    if document["contract"] != old.get("name") or not isinstance(document["contract"], str):
        raise invalid()
    source = document["source"]
    if not isinstance(source, dict) or set(source) != {"source_name", "table"} \
            or not is_name(source["source_name"]) or not is_name(source["table"]):
        raise invalid()
    configuration = document["compile_configuration"]
    if not isinstance(configuration, dict) or not all(
            isinstance(k, str) and IDENTIFIER.match(k) and isinstance(v, str) and IDENTIFIER.match(v)
            for k, v in configuration.items()):
        raise invalid()
    raw = document["fields"]
    if not isinstance(raw, dict):
        raise invalid()
    known = set(definitions(old, "old")[0]) | set(definitions(new, "new")[0])
    columns = {}
    for pointer, value in raw.items():
        if not isinstance(pointer, str) or not FIELD.match(pointer) or pointer not in known:
            raise invalid()
        if value == NOT_LANDED and isinstance(value, str):
            columns[pointer] = None
        elif isinstance(value, list) and value and all(is_name(item) for item in value) and len(set(value)) == len(value):
            columns[pointer] = list(value)
        else:
            raise invalid()
    key = f"{source['source_name']}.{source['table']}"
    unbound = sorted(pointer for pointer in definitions(old, "old")[0] if pointer not in columns)
    return Binding(source=key, source_known=key in manifest.sources, configuration=dict(sorted(configuration.items())),
                   columns=dict(sorted(columns.items())), unbound=unbound,
                   sha256="sha256:" + hashlib.sha256(file_bytes).hexdigest())
