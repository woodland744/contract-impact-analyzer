"""The changed fields of a contract change (R3, R4, KTD10): a typed comparison of each top-level field, plus the fields
the toolkit's findings name.

The comparison inlines local `$defs` references, drops the annotation keywords and keeps int, Decimal, bool and string
distinct (JSON `true`, `1` and `1.0` are three different values). A change the toolkit calls compatible, such as a new enum
member, changes no finding but does change the field, which is why the comparison exists at all.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from contract_impact.errors import AnalysisError

ANNOTATIONS = {"title", "description", "$comment", "examples", "default", "readOnly", "writeOnly"}
REF = "#/$defs/"
WHOLE_RECORD = "whole_record"


@dataclass
class Changes:
    fields: dict = field(default_factory=dict)      # field pointer -> sorted evidence
    whole_record: bool = False
    undeclared: bool = False                        # a finding on undeclared fields (/*): reaches no bound column
    unresolved: list = field(default_factory=list)  # [{"code", "id"}] for findings whose field name cannot be told


def envelope_invalid(role):
    return AnalysisError(role, "envelope_invalid")


def pointer_of(name):
    return "/" + name.replace("~", "~0").replace("/", "~1")


def unescape(segment):
    return segment.replace("~1", "/").replace("~0", "~")


def typed(value):
    """A canonical, hashable form that keeps int, Decimal, bool and str distinct, with annotations dropped."""
    if isinstance(value, dict):
        return ("d", tuple(sorted((key, typed(item)) for key, item in value.items() if key not in ANNOTATIONS)))
    if isinstance(value, list):
        return ("l", tuple(typed(item) for item in value))
    if isinstance(value, bool):
        return ("b", value)
    if isinstance(value, int):
        return ("i", value)
    if isinstance(value, Decimal):
        return ("D", value)
    if isinstance(value, str):
        return ("s", value)
    return ("n", value)


def definitions(doc, role):
    """({field pointer: canonical definition}, {required field pointers}) of one envelope."""
    try:
        schema = doc["schema"]
        properties, defs = schema["properties"], schema.get("$defs") or {}
        required = schema.get("required") or []
        if not isinstance(properties, dict) or not isinstance(defs, dict) or not isinstance(required, list):
            raise TypeError
    except (KeyError, TypeError):
        raise envelope_invalid(role) from None
    found = {}
    for name, definition in properties.items():
        if isinstance(definition, dict) and isinstance(definition.get("$ref"), str) and definition["$ref"].startswith(REF):
            definition = defs.get(definition["$ref"][len(REF):], definition)
        found[pointer_of(name)] = typed(definition)
    return found, {pointer_of(name) for name in required if isinstance(name, str)}


def finding_field(path, known):
    """The field pointer a finding path names, None when it names none, or "<unresolved>" for a name it cannot carry.
    `/name` is a field only when a contract declares it: `/owner` and `/retention` are metadata."""
    if path == "/*" or path == "":
        return None
    if "<?" in path or not path.startswith("/"):
        return "<unresolved>"
    parts = path.split("/")[1:]
    if len(parts) == 1:
        return "/" + parts[0] if "/" + parts[0] in known else None
    if parts[0] in ("semantics", "classifications") and parts[-1].startswith("~1"):
        return unescape(parts[-1])
    return None


def changed_fields(old, new, findings):
    """The Changes between two envelopes, given the toolkit's findings as (path, code)."""
    old_defs, old_required = definitions(old, "old")
    new_defs, new_required = definitions(new, "new")
    result = Changes()
    evidence = {}
    for pointer in sorted(set(old_defs) | set(new_defs)):
        if old_defs.get(pointer) != new_defs.get(pointer):
            evidence.setdefault(pointer, set()).add("definition")
        if (pointer in old_required) != (pointer in new_required):
            evidence.setdefault(pointer, set()).add("required")
    for path, code in findings:
        if path == "":
            result.whole_record = True
        elif path == "/*":
            result.undeclared = True
        named = finding_field(path, set(old_defs) | set(new_defs))
        if named == "<unresolved>":
            result.unresolved.append({"code": "field_name_unsupported", "id": path})
        elif named is not None:
            evidence.setdefault(named, set()).add(code)
    if result.whole_record:
        for pointer in set(old_defs) | set(new_defs):
            evidence.setdefault(pointer, set()).add(WHOLE_RECORD)
    result.fields = {pointer: sorted(items) for pointer, items in sorted(evidence.items())}
    return result
