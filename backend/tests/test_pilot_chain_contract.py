"""Static guarantees of the pilot chain E2E (scripts/pilot_chain_e2e.py).

The E2E itself runs in CI against a real API and PostgreSQL 17 (job "E2E · pilot chain on real
backend"). These checks keep it honest without a database: it may only call operations of the
frozen runtime OpenAPI, never ML, external datasets, the worker or the LLM draft, and its import
package is synthetic and valid.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re

import pytest

from aegis_nexus.import_validation import ImportEnvelope, validate_envelope

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "pilot_chain_e2e.py"
RUNNER = ROOT / "scripts" / "run_pilot_chain_real_stack.sh"
FIXTURE = ROOT / "examples" / "pilot" / "pilot_infrastructure.json"
OPENAPI = ROOT / "backend" / "src" / "aegis_nexus" / "openapi-v1.8.json"
CI = ROOT / ".github" / "workflows" / "ci.yml"

pytestmark = pytest.mark.skipif(not SCRIPT.is_file() or not CI.is_file(),
                                reason="repository checkout only (scripts/ and CI are not in the API image)")


def load_script():
    spec = importlib.util.spec_from_file_location("pilot_chain_e2e", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_operation_is_in_the_frozen_openapi() -> None:
    paths = json.loads(OPENAPI.read_text(encoding="utf-8"))["paths"]
    module = load_script()
    missing = sorted(f"{m} {p}" for m, p in module.OPERATIONS if m.lower() not in paths.get(p, {}))
    assert not missing, f"not in openapi-v1.8.json: {missing}"


def test_every_call_goes_through_a_listed_operation() -> None:
    module = load_script()
    text = SCRIPT.read_text(encoding="utf-8")
    calls = set(re.findall(r'api\(\s*[A-Za-z_]+,\s*"([A-Z]+)",\s*"([^"]+)"', text))
    assert calls, "no api() call found"
    assert calls <= module.OPERATIONS, sorted(calls - module.OPERATIONS)
    assert "urlopen(" in text and text.count("urlopen(") == 1, "only api() may reach the network"


def test_the_chain_never_touches_ml_external_data_worker_or_llm() -> None:
    module = load_script()
    forbidden = re.compile(r"/ml|llm|external|preparation|training|prediction")
    assert not [p for _, p in module.OPERATIONS if forbidden.search(p)]
    runner = RUNNER.read_text(encoding="utf-8")
    assert "compose.worker" not in runner and "AEGIS_LLM_DRAFT_ENABLED=false" in runner
    assert "select count(*) from ml_training_run" in runner


def test_the_import_package_is_synthetic_and_valid() -> None:
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))
    report = validate_envelope(ImportEnvelope.model_validate(document))
    assert report["status"] == "valid" and report["summary"]["errors"] == 0
    assert {item["source_type"] for item in document["provenance"]} == {"synthetic"}
    assert "Synthetic" in document["model"]["description"] or "synthetic" in document["model"]["description"].lower()


def test_ci_runs_the_chain_on_a_real_backend() -> None:
    ci = CI.read_text(encoding="utf-8")
    assert "name: E2E · pilot chain on real backend" in ci
    assert "bash scripts/run_pilot_chain_real_stack.sh" in ci


# ---------------------------------------------------------------- issue #83: dataset part of the pilot chain
DATASET_SCRIPT = ROOT / "scripts" / "pilot_dataset_chain_e2e.py"
OPENAPI_0_20 = ROOT / "backend" / "src" / "aegis_nexus" / "openapi-v1.11.json"
RECORDS = ROOT / "examples" / "pilot" / "pilot_infrastructure_records.csv"


def load_dataset_script():
    spec = importlib.util.spec_from_file_location("pilot_dataset_chain_e2e", DATASET_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dataset_chain_uses_only_frozen_0_20_operations_through_api() -> None:
    module = load_dataset_script()
    paths = json.loads(OPENAPI_0_20.read_text(encoding="utf-8"))["paths"]
    missing = sorted(f"{m} {p}" for m, p in module.OPERATIONS if m.lower() not in paths.get(p, {}))
    assert not missing, f"not in openapi-v1.11.json: {missing}"
    assert module.base.OPERATIONS is module.OPERATIONS  # api() of the base script enforces this list
    text = DATASET_SCRIPT.read_text(encoding="utf-8")
    calls = set(re.findall(r'api\(\s*[A-Za-z_]+,\s*"([A-Z]+)",\s*"([^"]+)"', text))
    assert calls and calls <= module.OPERATIONS, sorted(calls - module.OPERATIONS)
    assert "urlopen(" not in text, "only api() of the base script may reach the network"


def test_dataset_chain_never_trains_predicts_prepares_or_calls_the_llm() -> None:
    module = load_dataset_script()
    forbidden = re.compile(r"llm|explanation|preparation|training|prediction|/ml/models|/ml/datasets")
    assert not [p for _, p in module.OPERATIONS if forbidden.search(p)]


def test_dataset_chain_covers_approval_import_monte_carlo_and_refusals() -> None:
    module = load_dataset_script()
    ops = module.OPERATIONS
    for needed in (("POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/submission"),
                   ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/decisions"),
                   ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/revocation"),
                   ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/review-decisions"),
                   ("POST", "/api/v1/imports/from-dataset-version"), ("POST", "/api/v1/imports/{import_id}/commit"),
                   ("GET", "/api/v1/models/{model_id}/components/{component_id}/provenance"),
                   ("POST", "/api/v1/simulation-runs")):
        assert needed in ops, needed
    text = DATASET_SCRIPT.read_text(encoding="utf-8")
    for label in ("ML-only approval does not permit an infrastructure import", "revocation blocks a new import",
                  "revocation blocks the commit of an earlier import", "open finding blocks the submission",
                  "another organization cannot import"):
        assert label in text, label
    runner = RUNNER.read_text(encoding="utf-8")
    assert "pilot_dataset_chain_e2e.py main" in runner and "pilot_dataset_chain_e2e.py foreign" in runner
    assert "pilot-admin2:Admin" in runner and 'FOREIGN_ACCOUNTS="pilot-foreign:Admin"' in runner
    assert "e2e-real/pilot-dataset-source.spec.ts" in runner


def test_the_records_sample_is_synthetic_and_a_valid_import_package() -> None:
    from aegis_nexus.infrastructure_dataset import checked_package

    envelope, summary = checked_package(RECORDS.read_bytes())
    assert summary == {"component": 3, "dependency": 2, "business_service": 1, "service_component": 2}
    assert all(c.name.startswith("Synthetic") for c in envelope.components)
