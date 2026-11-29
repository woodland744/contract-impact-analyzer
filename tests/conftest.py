import json

import pytest

from helpers import CASES, REPO, run_cli


@pytest.fixture
def cli():
    return run_cli


@pytest.fixture
def case_path():
    def find(name):
        case = json.loads((CASES / name / "case.json").read_bytes())
        return REPO / case["new_contract"] if case["new_contract"] != "new.contract.yaml" else CASES / name / "new.contract.yaml"

    return find
