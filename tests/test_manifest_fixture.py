"""The committed manifest (R16, KTD6) and the normaliser that fixes its volatile fields."""

import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO / "fixtures" / "streaming" / "manifest.json"


def load_gen_module(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "gen" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


normalise_manifest = load_gen_module("normalise_manifest")
compile_manifest = load_gen_module("compile_manifest")


@pytest.fixture(scope="module")
def manifest():
    return json.loads(MANIFEST_PATH.read_bytes())


def test_the_manifest_is_dbts_v12_schema_from_dbt_1_12_5(manifest):
    assert manifest["metadata"]["dbt_schema_version"] == "https://schemas.getdbt.com/dbt/manifest/v12.json"
    assert manifest["metadata"]["dbt_version"] == "1.12.5"


def test_the_manifest_holds_19_models_and_13_tests_each_compiled(manifest):
    nodes = manifest["nodes"].values()
    models = [n for n in nodes if n["resource_type"] == "model"]
    tests = [n for n in nodes if n["resource_type"] == "test"]
    assert (len(models), len(tests), len(manifest["nodes"])) == (19, 13, 32)
    assert all(n["compiled_code"] for n in models + tests)
    generic = [n for n in tests if n.get("test_metadata")]
    assert len(generic) == 8 and len(tests) - len(generic) == 5
    assert all(n["attached_node"] and n["column_name"] for n in generic)


def test_the_manifest_is_compiled_in_full_mode(manifest):
    """KTD5: no build_mode var is passed, so the project default (full) applies, and what the compiled SQL
    shows depends on it: affected_group is empty in full mode, and the mart carries nothing forward from it."""
    group = manifest["nodes"]["model.booking_analytics.affected_group"]["compiled_code"]
    assert group.endswith("where false\n")
    mart = manifest["nodes"]["model.booking_analytics.mart_booking_daily"]
    assert mart["depends_on"]["nodes"] == ["model.booking_analytics.fct_booking"]


def test_the_manifest_has_the_eight_sources(manifest):
    assert sorted(manifest["sources"]) == [
        "source.booking_analytics.ingest.ledger", "source.booking_analytics.ops.manifest_dimension",
        "source.booking_analytics.ops.manifest_fee", "source.booking_analytics.ops.manifest_ledger",
        "source.booking_analytics.ops.publication", "source.booking_analytics.ops.run",
        "source.booking_analytics.source.dimension_revision", "source.booking_analytics.source.fee_entry"]


def strings(value):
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


def test_no_string_holds_an_absolute_path_of_the_generator(manifest):
    found = [text for text in strings(manifest) if "/gen/" in text or "/workspace" in text or "/media/" in text]
    assert found == []


def test_the_volatile_fields_are_the_fixed_constants(manifest):
    metadata = manifest["metadata"]
    for key, value in normalise_manifest.FIXED_METADATA.items():
        assert metadata[key] == value, key
    created = []
    stack = [manifest]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            created += [v for k, v in item.items() if k == "created_at"]
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    assert created and set(created) == {0}


def test_the_file_is_sorted_compact_ascii_with_a_final_newline():
    raw = MANIFEST_PATH.read_bytes()
    raw.decode("ascii")
    assert raw.endswith(b"}\n") and not raw.endswith(b"\n\n")
    assert raw == (json.dumps(json.loads(raw), sort_keys=True, ensure_ascii=True, separators=(",", ":")) + "\n").encode()


def raw_manifest(**metadata):
    base = {"metadata": {"generated_at": "now", "invocation_id": "x", "invocation_started_at": "now",
                         "run_started_at": "now", "env": {"SECRET": "v"}, "user_id": "u"},
            "nodes": {"a": {"created_at": 1.5}}, "macros": {"m": {"created_at": 2.5}}}
    base["metadata"].update(metadata)
    return json.dumps(base).encode()


def test_normalise_fixes_every_volatile_field():
    result = json.loads(normalise_manifest.normalise(raw_manifest()))
    assert result["metadata"] == normalise_manifest.FIXED_METADATA
    assert result["nodes"] == {"a": {"created_at": 0}} and result["macros"] == {"m": {"created_at": 0}}


def test_normalise_refuses_a_created_at_that_is_not_a_collection_entrys_timestamp():
    """A column named created_at is data: zeroing it would hide a change, so the run fails instead."""
    for nested in ({"columns": {"created_at": {"name": "created_at"}}}, {"n": [{"created_at": 2.5}]}):
        raw = json.loads(raw_manifest())
        raw["nodes"]["a"].update(nested)
        with pytest.raises(normalise_manifest.NormaliseError) as caught:
            normalise_manifest.normalise(json.dumps(raw).encode())
        assert "created_at" in str(caught.value) and "2.5" not in str(caught.value)


def test_normalise_is_deterministic_for_different_volatile_input():
    first = normalise_manifest.normalise(raw_manifest())
    second = normalise_manifest.normalise(raw_manifest(generated_at="later", invocation_id="y", user_id=None))
    assert first == second


def test_normalise_refuses_a_forbidden_path_without_rewriting_or_echoing_it():
    raw = json.dumps({"metadata": json.loads(raw_manifest())["metadata"],
                      "nodes": {"a": {"created_at": 1, "p": "/gen/out/run.abc123/project/x"}}}).encode()
    with pytest.raises(normalise_manifest.NormaliseError) as caught:
        normalise_manifest.normalise(raw, ["/gen/out"])
    assert "/gen/out" not in str(caught.value) and "run.abc123" not in str(caught.value)


def test_normalise_refuses_a_manifest_without_the_fields_it_must_fix():
    with pytest.raises(normalise_manifest.NormaliseError):
        normalise_manifest.normalise(b'{"metadata": {"generated_at": "x"}, "nodes": {}}')
    with pytest.raises(normalise_manifest.NormaliseError):
        normalise_manifest.normalise(json.dumps({"metadata": json.loads(raw_manifest())["metadata"]}).encode())


def test_normalise_escapes_non_ascii_text():
    raw = json.dumps({"metadata": json.loads(raw_manifest())["metadata"],
                      "nodes": {"a": {"created_at": 1, "t": "café"}}}, ensure_ascii=False).encode("utf-8")
    result = normalise_manifest.normalise(raw)
    result.decode("ascii")
    assert b"caf\\u00e9" in result


def test_the_generator_reads_the_memory_limit_counters_and_names_only_the_bad_ones():
    events = compile_manifest.parse_memory_events(b"low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\noom_group_kill 0\n")
    assert events["oom_kill"] == 0 and compile_manifest.memory_limit_problems(events) == []
    for counter in ("max", "oom", "oom_kill"):
        hit = {**events, counter: 3}
        assert compile_manifest.memory_limit_problems(hit) == [counter]
    assert compile_manifest.memory_limit_problems({"max": 1, "oom": 0, "oom_kill": 2}) == ["max", "oom_kill"]


def test_a_memory_events_file_without_the_counters_fails_closed():
    assert compile_manifest.memory_limit_problems(compile_manifest.parse_memory_events(b"low 0\n")) == [
        "max", "oom", "oom_kill"]
