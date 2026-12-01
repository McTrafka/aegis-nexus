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


def test_dataset_chain_covers_the_granted_import_monte_carlo_and_refusals() -> None:
    module = load_dataset_script()
    ops = module.OPERATIONS
    for needed in (("GET", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-readiness"),
                   ("POST", "/api/v1/imports/from-dataset-version"), ("POST", "/api/v1/imports/{import_id}/commit"),
                   ("GET", "/api/v1/models/{model_id}/components/{component_id}/provenance"),
                   ("POST", "/api/v1/simulation-runs")):
        assert needed in ops, needed
    assert not [p for _, p in ops if "review-" in p or "approval" in p], "no approval workflow (Project Lead decision)"
    text = DATASET_SCRIPT.read_text(encoding="utf-8")
    for label in ("cannot import from the dataset", "(admin2, \"ordinary Admin\")", "an ordinary Admin cannot commit the import",
                  "open finding refuses the import", "provenance without cyber_risk_modelling refuses the import",
                  "a missing retention date refuses the import", "after the revocation the account cannot import",
                  "after the revocation the earlier import cannot be committed", "another organization cannot import"):
        assert label in text, label
    runner = RUNNER.read_text(encoding="utf-8")
    for phase in ("main", "revoked", "foreign"):
        assert f"pilot_dataset_chain_e2e.py {phase}" in runner, phase
    assert "aegis_grant_dataset_use" in runner and "aegis_revoke_dataset_use" in runner
    assert "pilot-admin2:Admin" in runner and 'FOREIGN_ACCOUNTS="pilot-foreign:Admin"' in runner
    assert "e2e-real/pilot-dataset-source.spec.ts" in runner


def test_the_records_sample_is_synthetic_and_a_valid_import_package() -> None:
    from aegis_nexus.infrastructure_dataset import checked_package

    envelope, summary = checked_package(RECORDS.read_bytes())
    assert summary == {"component": 3, "dependency": 2, "business_service": 1, "service_component": 2}
    assert all(c.name.startswith("Synthetic") for c in envelope.components)


# ---------------------------------------------------------------- issue #93: experimental training on a real stack
EXPERIMENTAL_SCRIPT = ROOT / "scripts" / "experimental_training_e2e.py"
EXPERIMENTAL_RUNNER = ROOT / "scripts" / "run_experimental_training_real_stack.sh"
OPENAPI_0_21 = ROOT / "backend" / "src" / "aegis_nexus" / "openapi-v1.12.json"


def load_experimental_script():
    spec = importlib.util.spec_from_file_location("experimental_training_e2e", EXPERIMENTAL_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_experimental_chain_uses_only_0_21_operations_through_api() -> None:
    module = load_experimental_script()
    paths = json.loads(OPENAPI_0_21.read_text(encoding="utf-8"))["paths"]
    missing = sorted(f"{m} {p}" for m, p in module.OPERATIONS if m.lower() not in paths.get(p, {}))
    assert not missing, f"not in openapi-v1.12.json: {missing}"
    assert module.base.OPERATIONS is module.OPERATIONS
    text = EXPERIMENTAL_SCRIPT.read_text(encoding="utf-8")
    assert "urlopen(" not in text, "only api() of the base script may reach the network"
    assert not [p for _, p in module.OPERATIONS if re.search(r"llm|explanation|review-|decisions|/ml/models/\{model_id\}/archive", p)]


def test_experimental_chain_covers_the_holder_path_refusals_and_regression() -> None:
    module = load_experimental_script()
    ops = module.OPERATIONS
    for needed in (("POST", "/api/v1/ml/external-training/dataset-versions/{version_id}/experimental-mappings"),
                   ("POST", "/api/v1/ml/external-training/dataset-versions/{version_id}/preparations"),
                   ("POST", "/api/v1/ml/external-training/dataset-versions/{version_id}/training-runs"),
                   ("GET", "/api/v1/ml/external-training/training-runs/{run_id}"),
                   ("POST", "/api/v1/ml/models/{model_id}/predictions")):
        assert needed in ops, needed
    text = EXPERIMENTAL_SCRIPT.read_text(encoding="utf-8")
    for label in ("cannot create the experimental mapping", "ordinary Admin cannot prepare the holder mapping",
                  "ordinary Admin cannot start the training", "same seed: same artifact, result and metrics",
                  "experimental runs are not models", "synthetic prediction unchanged",
                  "after the revocation a new run is refused", "database switch off: a new run is refused"):
        assert label in text, label
    runner = EXPERIMENTAL_RUNNER.read_text(encoding="utf-8")
    for phase in ("main", "revoked", "switched_off"):
        assert f"experimental_training_e2e.py {phase}" in runner, phase
    assert "docker network create --internal" in runner and '--network "$INTERNAL"' in runner
    assert "python -m aegis_nexus.ml_worker" in runner and "AEGIS_DB_USER=aegis_worker" in runner
    assert "aegis_grant_dataset_use" in runner and "'experimental_ml'" in runner and "aegis_set_external_training" in runner
    assert "scripts/pilot_chain_e2e.py" in runner and "e2e-real/experimental-training.spec.ts" in runner
    assert "AEGIS_LLM_DRAFT_ENABLED=false" in runner
    ci = CI.read_text(encoding="utf-8")
    assert "name: E2E · experimental training on real stack" in ci
    assert "bash scripts/run_experimental_training_real_stack.sh" in ci


# ---------------------------------------------------------------- KZ archive converter on a synthetic copy of the structure
KZ_SCRIPT = ROOT / "scripts" / "kz_conversion_e2e.py"
OPENAPI_0_21 = ROOT / "backend" / "src" / "aegis_nexus" / "openapi-v1.12.json"


def load_kz_script():
    spec = importlib.util.spec_from_file_location("kz_conversion_e2e", KZ_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_kz_conversion_uses_only_0_21_operations_and_existing_import_paths() -> None:
    module = load_kz_script()
    paths = json.loads(OPENAPI_0_21.read_text(encoding="utf-8"))["paths"]
    missing = sorted(f"{m} {p}" for m, p in module.OPERATIONS if m.lower() not in paths.get(p, {}))
    assert not missing, f"not in openapi-v1.12.json: {missing}"
    assert module.base.OPERATIONS is module.OPERATIONS
    assert "urlopen(" not in KZ_SCRIPT.read_text(encoding="utf-8")
    assert not [p for _, p in module.OPERATIONS if re.search(r"llm|training|prediction|/ml/models|/ml/datasets", p)]
    for needed in (("POST", "/api/v1/imports/from-dataset-version"), ("POST", "/api/v1/imports"),
                   ("POST", "/api/v1/imports/{import_id}/validate"), ("GET", "/api/v1/imports/{import_id}/preview"),
                   ("POST", "/api/v1/imports/{import_id}/commit")):
        assert needed in module.OPERATIONS, needed


def test_runner_converts_only_a_synthetic_copy() -> None:
    runner = RUNNER.read_text(encoding="utf-8")
    assert "python backend/tests/kz_synthetic.py /work/kz/archive.zip" in runner
    assert "python -m aegis_nexus.kz_infrastructure /work/kz/archive.zip /work/kz/out" in runner
    assert "scripts/kz_conversion_e2e.py" in runner
    assert "Инфраструктура" not in runner and ".xlsx" not in runner  # never the real archive
