"""The manifest reader (U6, KTD7, KTD13): a narrow, fail-closed reading of dbt's manifest into nodes, relations and a
dependency graph."""

import copy
import json
from pathlib import Path

import pytest

from contract_impact import manifest as reader
from contract_impact.errors import AnalysisError

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "fixtures" / "streaming" / "manifest.json"
RAW = json.loads(FIXTURE.read_bytes())


def write(tmp_path, document, name="manifest.json"):
    path = tmp_path / name
    path.write_text(json.dumps(document), "utf-8")
    return str(path)


def changed(mutate):
    document = copy.deepcopy(RAW)
    mutate(document)
    return document


@pytest.fixture(scope="module")
def loaded():
    return reader.load_manifest(str(FIXTURE))


def test_the_fixture_yields_19_models_13_tests_and_8_sources(loaded):
    kinds = [node.kind for node in loaded.nodes.values()]
    assert (kinds.count("model"), kinds.count("test"), len(loaded.nodes)) == (19, 13, 32)
    assert sorted(loaded.sources) == ["ingest.ledger", "ops.manifest_dimension", "ops.manifest_fee",
                                      "ops.manifest_ledger", "ops.publication", "ops.run", "source.dimension_revision",
                                      "source.fee_entry"]
    assert loaded.compile_info["dbt_version"] == "1.12.5" and loaded.compile_info["schema"] == reader.SCHEMA_V12


def test_eight_generic_tests_are_attached_to_their_model_column_and_five_are_singular(loaded):
    generic = {k: n.attached for k, n in loaded.nodes.items() if n.kind == "test" and n.attached}
    assert len(generic) == 8
    assert generic["test:accepted_values_fct_booking_status__confirmed__cancelled__deleted"] == ("model:fct_booking", "status")
    assert generic["test:not_null_fct_booking_fee_property_region"] == ("model:fct_booking_fee", "property_region")
    singular = sorted(k for k, n in loaded.nodes.items() if n.kind == "test" and not n.attached)
    assert singular == ["test:dim_history_intervals", "test:fee_rules", "test:manifest_counts", "test:marts_reconcile",
                        "test:unique_grain_per_run"]


def test_the_graph_is_ordered_so_that_every_node_follows_what_it_reads(loaded):
    position = {key: index for index, key in enumerate(loaded.nodes)}
    for key, node in loaded.nodes.items():
        for dependency in node.depends_on:
            if dependency in position:
                assert position[dependency] < position[key], (key, dependency)
    assert loaded.nodes["model:fct_booking_fee"].depends_on == ("model:dim_property_history", "model:fct_booking", "model:fee_decision")


def test_every_compiled_node_has_code_and_no_node_is_unresolved(loaded):
    assert all(node.compiled_code and node.unresolved is None for node in loaded.nodes.values())


def test_relations_resolve_by_schema_and_name_ignoring_the_database(loaded):
    assert loaded.resolve("wh", "fct_booking") == "model:fct_booking"
    assert loaded.resolve("published", "fct_booking") == "model:published_fct_booking"
    assert loaded.resolve("published", "mart_booking_daily") == "model:published_mart_booking_daily"
    assert loaded.resolve("ingest", "ledger") == "ingest.ledger"
    assert loaded.resolve("ops", "run") == "ops.run"
    assert loaded.resolve("public", "unknown") is None and loaded.resolve("wh", "ledger") is None


def test_a_relation_that_two_nodes_share_does_not_resolve(tmp_path):
    def clash(document):
        document["nodes"]["model.booking_analytics.mart_fee_daily"]["relation_name"] = '"booking"."wh"."fct_booking"'

    other = reader.load_manifest(write(tmp_path, changed(clash)))
    assert other.resolve("wh", "fct_booking") is None and other.resolve("wh", "mart_fee_daily") is None


def test_quoted_identifiers_with_dots_and_escaped_quotes_are_unquoted(tmp_path):
    def odd(document):
        document["nodes"]["model.booking_analytics.mart_fee_daily"]["relation_name"] = '"a.b"."s""x"."n.m"'

    other = reader.load_manifest(write(tmp_path, changed(odd)))
    assert other.resolve('s"x', "n.m") == "model:mart_fee_daily"


@pytest.mark.parametrize("url", ["https://schemas.getdbt.com/dbt/manifest/v11.json",
                                 "https://schemas.getdbt.com/dbt/manifest/v13.json", "", None, 12])
def test_another_schema_version_is_refused_with_its_code(tmp_path, url):
    path = write(tmp_path, changed(lambda d: d["metadata"].update(dbt_schema_version=url)))
    with pytest.raises(AnalysisError) as caught:
        reader.load_manifest(path)
    assert (caught.value.role, caught.value.code) == ("manifest", "manifest_version_unsupported")


def test_a_manifest_without_metadata_or_nodes_is_refused(tmp_path):
    for mutate in (lambda d: d.pop("metadata"), lambda d: d.pop("nodes"), lambda d: d.update(nodes=[])):
        with pytest.raises(AnalysisError) as caught:
            reader.load_manifest(write(tmp_path, changed(mutate)))
        assert caught.value.code in {"manifest_version_unsupported", "manifest_malformed"}


def test_a_duplicate_key_is_refused_with_the_loaders_code_and_the_message_names_the_role_not_the_key(tmp_path):
    path = tmp_path / "dup.json"
    path.write_text('{"metadata": {"canary_key": 1, "canary_key": 2}}', "utf-8")
    with pytest.raises(AnalysisError) as caught:
        reader.load_manifest(str(path))
    assert caught.value.code == "duplicate_key" and caught.value.role == "manifest"
    assert "canary_key" not in str(caught.value) and str(caught.value) == "manifest: duplicate_key"


def test_a_missing_file_is_an_input_error_naming_the_role(tmp_path):
    with pytest.raises(AnalysisError) as caught:
        reader.load_manifest(str(tmp_path / "absent.json"))
    assert (caught.value.role, caught.value.code) == ("manifest", "not_found")


def test_volatile_metadata_changes_nothing_that_is_read(tmp_path):
    def volatile(document):
        document["metadata"].update(generated_at="2030-01-01T00:00:00.000000Z", invocation_id="x", env={"A": "b"},
                                    user_id="u", run_started_at="later")
        for node in document["nodes"].values():
            node["created_at"] = 1234.5

    first = reader.load_manifest(str(FIXTURE))
    second = reader.load_manifest(write(tmp_path, changed(volatile)))
    assert first.nodes == second.nodes and first.sources == second.sources and first.index == second.index


def test_a_model_without_compiled_code_is_unresolved_not_compiled(tmp_path):
    other = reader.load_manifest(write(tmp_path, changed(
        lambda d: d["nodes"]["model.booking_analytics.stg_ledger"].update(compiled_code=None))))
    assert other.nodes["model:stg_ledger"].unresolved == "not_compiled"
    assert other.nodes["model:fct_booking"].unresolved is None


def test_a_singular_test_without_compiled_code_is_not_compiled_but_a_generic_test_needs_none(tmp_path):
    def mutate(document):
        document["nodes"]["test.booking_analytics.manifest_counts"]["compiled_code"] = None
        for uid, node in document["nodes"].items():
            if node.get("test_metadata"):
                node["compiled_code"] = None

    other = reader.load_manifest(write(tmp_path, changed(mutate)))
    assert other.nodes["test:manifest_counts"].unresolved == "not_compiled"
    assert all(n.unresolved is None for n in other.nodes.values() if n.kind == "test" and n.attached)


@pytest.mark.parametrize("resource_type", ["seed", "snapshot", "analysis"])
def test_seeds_snapshots_and_analyses_are_unsupported_nodes(tmp_path, resource_type):
    def mutate(document):
        node = copy.deepcopy(document["nodes"]["model.booking_analytics.stg_ledger"])
        node.update(resource_type=resource_type, unique_id=f"{resource_type}.booking_analytics.extra", name="extra")
        document["nodes"][node["unique_id"]] = node

    other = reader.load_manifest(write(tmp_path, changed(mutate)))
    assert other.nodes[f"{resource_type}:extra"].unresolved == "unsupported_node"


def test_an_ephemeral_model_is_an_unsupported_node(tmp_path):
    other = reader.load_manifest(write(tmp_path, changed(
        lambda d: d["nodes"]["model.booking_analytics.stg_ledger"]["config"].update(materialized="ephemeral"))))
    assert other.nodes["model:stg_ledger"].unresolved == "unsupported_node"


def test_a_cycle_exits_with_manifest_cycle(tmp_path):
    def cycle(document):
        document["nodes"]["model.booking_analytics.stg_ledger"]["depends_on"]["nodes"].append(
            "model.booking_analytics.fct_booking")

    with pytest.raises(AnalysisError) as caught:
        reader.load_manifest(write(tmp_path, changed(cycle)))
    assert caught.value.code == "manifest_cycle" and caught.value.role == "manifest"
    assert "fct_booking" not in str(caught.value)


def test_the_exit_code_of_every_input_error_is_3():
    assert AnalysisError("manifest", "x").exit_code == 3
