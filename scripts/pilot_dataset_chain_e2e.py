"""Pilot chain, issue #83: infrastructure model from an approved external dataset, against a REAL API and
PostgreSQL 17 (scripts/run_pilot_chain_real_stack.sh, after scripts/pilot_chain_e2e.py).

Synthetic data only (examples/pilot/pilot_infrastructure_records.csv plus a random component per upload):
  upload of the synthetic CSV to quarantine (Analyst) -> validation and profiling -> provenance with the
  purpose cyber_risk_modelling -> submission for infrastructure_model (the creator) -> two approvals by two
  different Admins (neither uploaded the file) -> import from the dataset version (Modeler)
  -> validate -> preview -> commit -> every component carries the dataset version and file sha256
  -> model submit / publish -> Monte Carlo run with a fixed seed.
Refusals checked on the server:
  * an ML-only approval (V14.5 review, purpose model_validation) does not permit an import (409);
  * a revoked approval blocks a new import and the commit of an import created before (409);
  * an open privacy finding blocks the submission (409);
  * another organization sees nothing (404) - phase "foreign", after the runner switched the active
    organization in the throw-away database.

Phase "main" (default) writes $AEGIS_E2E_WORK/pilot-dataset.json (ids and the sha256 only) for the browser
check (frontend/e2e-real/pilot-dataset-source.spec.ts) and for phase "foreign".
Only operations of the frozen runtime OpenAPI 0.20.0 (openapi-v1.11.json) are used; every call goes through
``api()`` of scripts/pilot_chain_e2e.py with the OPERATIONS below (backend/tests/test_pilot_chain_contract.py).
No worker, no training, no LLM. Evidence: $AEGIS_E2E_WORK/pilot-dataset-evidence(-foreign).json.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import secrets
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("pilot_chain_e2e", ROOT / "scripts" / "pilot_chain_e2e.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

SAMPLE = ROOT / "examples" / "pilot" / "pilot_infrastructure_records.csv"
SEED = 20261128
ITERATIONS = 200
DATASETS = "/api/v1/ml/external-datasets"

OPERATIONS = frozenset({
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/ml/external-datasets/uploads"),
    ("POST", "/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs"),
    ("GET", "/api/v1/ml/external-datasets/validation-jobs/{job_id}"),
    ("GET", "/api/v1/ml/external-datasets/versions/{version_id}"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/findings/{finding_id}/resolution"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/provenance"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/review-submission"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/review-decisions"),
    ("GET", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/submission"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/decisions"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/revocation"),
    ("POST", "/api/v1/imports/from-dataset-version"),
    ("POST", "/api/v1/imports/{import_id}/validate"),
    ("GET", "/api/v1/imports/{import_id}/preview"),
    ("POST", "/api/v1/imports/{import_id}/commit"),
    ("GET", "/api/v1/models/{model_id}/components"),
    ("GET", "/api/v1/models/{model_id}/components/{component_id}/provenance"),
    ("POST", "/api/v1/models/{model_id}/validate"),
    ("POST", "/api/v1/models/{model_id}/submit"),
    ("POST", "/api/v1/models/{model_id}/publish"),
    ("POST", "/api/v1/scenarios"),
    ("POST", "/api/v1/scenarios/{scenario_id}/versions/{version_id}/publish"),
    ("POST", "/api/v1/parameter-sets"),
    ("POST", "/api/v1/parameter-sets/{parameter_id}/publish"),
    ("POST", "/api/v1/simulation-runs"),
    ("GET", "/api/v1/simulation-runs/{run_id}"),
    ("GET", "/api/v1/simulation-runs/{run_id}/result"),
})
base.OPERATIONS = OPERATIONS  # api() of the base script refuses anything outside this list
api, expect, require, Session = base.api, base.expect, base.require, base.Session

PROVENANCE = {
    "source_owner": "Synthetic Infrastructure Office",
    "source_uri": "https://data.example.internal/datasets/synthetic-infrastructure",
    "lawful_basis": "no_personal_data",
    "permitted_purposes": ["cyber_risk_modelling"],
    "license_or_terms": "Internal synthetic pilot data",
    "contains_personal_data": False,
    "retention_until": "2030-12-31",
}
EVIDENCE: dict = {"format": "aegis-pilot-dataset-chain-e2e/1", "result": "FAIL", "seed": SEED,
                  "iterations": ITERATIONS, "checks": base.CHECKS}


def synthetic_csv(component_name: str | None = None) -> bytes:
    """The synthetic sample plus one random component: every upload is a new file (new sha256)."""
    marker = secrets.token_hex(4)
    name = component_name or f"Synthetic node {marker}"
    return SAMPLE.read_bytes() + f"component,ds-extra-{marker},{name},application,low,,,,,,,,,,,,\n".encode()


def upload(session: Session, name: str, content: bytes) -> dict:
    boundary = "----AegisDataset" + secrets.token_hex(12)
    multipart = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}.csv\"\r\n"
                 "Content-Type: text/csv\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
    asset = expect(api(session, "POST", "/api/v1/ml/external-datasets/uploads", raw=multipart,
                       content_type=f"multipart/form-data; boundary={boundary}"), 201, f"{name}: upload to quarantine")
    job = expect(api(session, "POST", "/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs",
                     body={"dataset_name": name}, asset_id=asset["id"]), 202, f"{name}: validation job")
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        detail = expect(api(session, "GET", "/api/v1/ml/external-datasets/validation-jobs/{job_id}", job_id=job["id"]),
                        200, f"{name}: validation status")
        if detail["status"] == "completed":
            require(detail["outcome"] in {"profiled", "review_required"}, f"{name}: profiled", detail.get("outcome"))
            return detail["report"]
        time.sleep(0.5)
    raise base.Failure(f"{name}: validation did not complete")


def resolve(admin: Session, report: dict, name: str) -> dict:
    """Resolve every open non-info finding (synthetic fixture) so that only the purpose rules remain."""
    resolved = 0
    for finding in report["findings"]:
        if finding["status"] != "open" or finding["severity"] == "info":
            continue
        decision = "accepted" if finding["acceptable"] else "false_positive"
        report = expect(api(admin, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/findings/{finding_id}/resolution",
                            body={"decision": decision, "rationale": "Reviewed synthetic pilot value"},
                            version_id=report["id"], finding_id=finding["id"]), 201, f"{name}: resolve finding")
        resolved += 1
    EVIDENCE.setdefault("resolved_findings", {})[name] = resolved
    return report


def provenance(session: Session, version_id: str, name: str, purposes: list[str]) -> None:
    expect(api(session, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/provenance",
               body={**PROVENANCE, "permitted_purposes": purposes}, version_id=version_id), 201, f"{name}: provenance {purposes}")


def approval(session: Session, version_id: str, label: str) -> dict:
    return expect(api(session, "GET", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval",
                      version_id=version_id), 200, label)


def vote(session: Session, version_id: str, label: str, status: int = 201):
    return expect(api(session, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/decisions",
                      body={"decision": "approved", "rationale": "Independent infrastructure review of the synthetic file"},
                      version_id=version_id), status, label)


def import_from(session: Session, version_id: str, name: str):
    return api(session, "POST", "/api/v1/imports/from-dataset-version",
               body={"dataset_version_id": version_id, "model_name": name})


def refused(response, status: int, code: str, label: str) -> None:
    body = response.json or {}
    require(response.status == status and body.get("code") == code, f"{label} ({status} {code})",
            {"status": response.status, "body": body})


def main_phase() -> None:
    analyst, admin, admin2, modeler = (Session(n) for n in ("pilot-analyst", "pilot-admin", "pilot-admin2", "pilot-modeler"))
    for session in (analyst, admin, admin2, modeler):
        session.login()

    # ------------------------------------------------------------------ 1. synthetic CSV -> approved version
    report = resolve(admin, upload(analyst, "pilot-infra-records", synthetic_csv()), "pilot-infra-records")
    version_id = report["id"]
    provenance(analyst, version_id, "pilot-infra-records", ["cyber_risk_modelling"])
    state = approval(analyst, version_id, "infrastructure approval: initial state")
    require(state["purpose"] == "infrastructure_model" and state["review"] is None and state["active"] is False,
            "no approval yet: purpose infrastructure_model, not active", state)
    refused(import_from(modeler, version_id, "Before approval"), 409, "infrastructure_dataset.not_approved",
            "import without an approval is refused")
    submitted = expect(api(analyst, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/submission",
                           version_id=version_id), 201, "submission by the creator (Analyst, also the uploader)")
    review = submitted["review"]
    require(review["records_schema"] == "infrastructure-records-1.0" and review["summary"]["component"] == 4,
            "server checked the records schema: 4 components, 2 dependencies, 1 business service", review["summary"])
    sha = review["source_sha256"]
    require(len(sha) == 64, "submission pins the file sha256", sha)
    first = vote(admin, version_id, "first approval (Admin 1)")
    require(first["active"] is False, "one approval is not enough", first["active"])
    vote(admin, version_id, "the same Admin cannot approve twice", 409)
    second = vote(admin2, version_id, "second approval (Admin 2, another person)")
    require(second["active"] is True and second["review"]["status"] == "approved", "two different approvals: active", second)
    require(len({d["decided_by"] for d in second["decisions"]}) == 2, "the two approvals are by different users", second["decisions"])

    # ------------------------------------------------------------------ 2. import -> validate -> preview -> commit
    created = expect(import_from(modeler, version_id, "Pilot model from the approved dataset"), 201, "import from the dataset version")
    require(created["source_dataset_version_id"] == version_id and created["source_sha256"] == sha
            and created["source_review_id"] == review["id"], "import keeps version, review and sha256", created)
    import_id = created["import_id"]
    validated = expect(api(modeler, "POST", "/api/v1/imports/{import_id}/validate", import_id=import_id), 202, "validate import")
    require(validated["status"] == "valid", "import from the dataset is valid", validated)
    preview = expect(api(modeler, "GET", "/api/v1/imports/{import_id}/preview", import_id=import_id), 200, "preview import")
    summary = preview["validation_report"]["summary"]
    require((summary["components"], summary["dependencies"], summary["business_services"]) == (4, 2, 1),
            "preview: 4 components, 2 dependencies, 1 business service", summary)
    committed = expect(api(modeler, "POST", "/api/v1/imports/{import_id}/commit", import_id=import_id), 201, "commit import")
    model_id = committed["model_id"]
    components = expect(api(modeler, "GET", "/api/v1/models/{model_id}/components", model_id=model_id, query="?limit=200"),
                        200, "read components")["items"]
    by_key = {item["external_key"]: item for item in components}
    for component in components:
        sources = expect(api(modeler, "GET", "/api/v1/models/{model_id}/components/{component_id}/provenance",
                             model_id=model_id, component_id=component["id"]), 200, f"provenance of {component['external_key']}")["items"]
        require(len(sources) == 1 and sources[0]["source_dataset_version_id"] == version_id and sources[0]["source_sha256"] == sha,
                f"{component['external_key']}: source is the dataset version and its sha256", sources)

    # ------------------------------------------------------------------ 3. publish -> Monte Carlo
    report_model = api(modeler, "POST", "/api/v1/models/{model_id}/validate", body={}, model_id=model_id)
    expect(report_model, 200, "validate model")
    submitted_model = api(modeler, "POST", "/api/v1/models/{model_id}/submit", body={}, model_id=model_id,
                          headers={"If-Match": report_model.etag()})
    expect(submitted_model, 200, "submit model (Modeler)")
    expect(api(admin, "POST", "/api/v1/models/{model_id}/publish", body={}, model_id=model_id,
               headers={"If-Match": submitted_model.etag()}), 200, "publish model (Admin)")
    seed = by_key["ds-db"]["id"]
    scenario = api(analyst, "POST", "/api/v1/scenarios", body={
        "name": "Pilot dataset: database outage", "description": "Synthetic scenario on the dataset model", "model_id": model_id,
        "seeds": [{"component_id": seed, "initial_state": "failed", "start_step": 0, "initial_failure_probability": "0.7"}],
        "recoveries": [{"component_id": seed, "recovery_start_delay_steps": 3, "recovery_time_steps": 2}],
    })
    scenario_body = expect(scenario, 201, "create scenario (Analyst)")
    scenario_body = expect(api(admin, "POST", "/api/v1/scenarios/{scenario_id}/versions/{version_id}/publish", body={},
                               scenario_id=scenario_body["scenario_id"], version_id=scenario_body["version_id"],
                               headers={"If-Match": scenario.etag()}), 200, "publish scenario (Admin)")
    parameters = api(analyst, "POST", "/api/v1/parameter-sets", body={
        "model_id": model_id, "name": f"Pilot dataset Monte Carlo {ITERATIONS}", "mode": "monte_carlo", "max_steps": 8,
        "step_duration_minutes": 5, "parameters": {}, "monte_carlo_iterations": ITERATIONS})
    parameter_body = expect(parameters, 201, "create Monte Carlo parameter set")
    parameter_body = expect(api(admin, "POST", "/api/v1/parameter-sets/{parameter_id}/publish", body={}, parameter_id=parameter_body["id"],
                                headers={"If-Match": parameters.etag()}), 200, "publish Monte Carlo parameter set")
    run_id = base.start_run(analyst, {"scenario_version_id": scenario_body["version_id"], "parameter_set_version_id": parameter_body["id"],
                                      "control_set_id": None, "master_seed": SEED, "include_trace": False}, "dataset-mc")
    run = base.wait_for_run(analyst, run_id, "Monte Carlo on the dataset model")
    require(run.get("iterations_completed") == ITERATIONS, f"Monte Carlo: {ITERATIONS} iterations", run.get("iterations_completed"))
    result = base.result_of(analyst, run_id, "Monte Carlo on the dataset model")
    require(float(result["impact_score"]) > 0 and result.get("monte_carlo"), "Monte Carlo result with impact > 0", result.get("impact_score"))
    require(result.get("validation_status") == "synthetic_only", "result is marked synthetic_only", result.get("validation_status"))

    # ------------------------------------------------------------------ 4. refusal: ML-only approval
    ml = resolve(admin, upload(analyst, "pilot-infra-ml-only", synthetic_csv()), "pilot-infra-ml-only")
    provenance(analyst, ml["id"], "pilot-infra-ml-only", ["cyber_risk_modelling", "model_validation"])
    expect(api(analyst, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/review-submission", version_id=ml["id"]),
           201, "ML review submission (V14.5, unchanged)")
    for session, label in ((admin, "ML approval 1"), (admin2, "ML approval 2")):
        expect(api(session, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/review-decisions",
                   body={"decision": "approved", "rationale": "Independent governance review"}, version_id=ml["id"]), 201, label)
    ml_version = expect(api(analyst, "GET", "/api/v1/ml/external-datasets/versions/{version_id}", version_id=ml["id"]), 200, "read ML version")
    require(ml_version["status"] == "approved", "ML approval works as before (status approved)", ml_version["status"])
    refused(import_from(modeler, ml["id"], "From ML-only approval"), 409, "infrastructure_dataset.not_approved",
            "ML-only approval does not permit an infrastructure import")
    require(approval(analyst, ml["id"], "ML-only version: infrastructure approval")["active"] is False,
            "ML-only version has no infrastructure_model approval")

    # ------------------------------------------------------------------ 5. refusal: open privacy finding
    finding = upload(analyst, "pilot-infra-finding", synthetic_csv("Owner synthetic.person@example.com"))
    open_findings = [f for f in finding["findings"] if f["status"] == "open" and f["severity"] != "info"]
    require(len(open_findings) >= 1, "a synthetic e-mail opens a privacy finding", [f["code"] for f in finding["findings"]])
    provenance(analyst, finding["id"], "pilot-infra-finding", ["cyber_risk_modelling"])
    refused(api(analyst, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/submission",
                version_id=finding["id"]), 409, "infrastructure_dataset.policy_violation", "open finding blocks the submission")

    # ------------------------------------------------------------------ 6. refusal: revocation
    pending = expect(import_from(modeler, version_id, "Pilot import before revocation"), 201, "second import before revocation")
    expect(api(modeler, "POST", "/api/v1/imports/{import_id}/validate", import_id=pending["import_id"]), 202, "validate second import")
    revoked = expect(api(admin, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/revocation",
                         body={"reason": "Pilot check: the source owner withdrew the file"}, version_id=version_id), 201, "revoke approval (Admin)")
    require(revoked["review"]["status"] == "revoked" and revoked["active"] is False, "approval revoked, not active", revoked["review"])
    refused(import_from(modeler, version_id, "After revocation"), 409, "infrastructure_dataset.not_approved",
            "revocation blocks a new import")
    refused(api(modeler, "POST", "/api/v1/imports/{import_id}/commit", import_id=pending["import_id"]), 409,
            "infrastructure_dataset.not_approved", "revocation blocks the commit of an earlier import")

    for session in (analyst, admin, admin2, modeler):
        session.logout()

    (base.WORK / "pilot-dataset.json").write_text(json.dumps({
        "dataset_version_id": version_id, "dataset_asset_id": report["asset_id"], "ml_only_version_id": ml["id"],
        "ml_only_asset_id": ml["asset_id"], "model_id": model_id,
        "db_component_id": seed, "source_sha256": sha, "monte_carlo_run": run_id,
    }, indent=1) + "\n", encoding="utf-8")
    EVIDENCE.update({
        "dataset": {"records_schema": "infrastructure-records-1.0", "summary": review["summary"], "source_sha256": sha,
                    "approvals": 2, "revoked": True},
        "model": {"components": len(components), "status": "published", "provenance": "dataset version + sha256"},
        "monte_carlo": {"impact_score": result["impact_score"], "p50": result["monte_carlo"]["quantiles"]["p50"],
                        "p95": result["monte_carlo"]["quantiles"]["p95"]},
        "refusals": ["no approval", "ML-only approval", "open finding", "revocation (new import)", "revocation (earlier commit)",
                     "same reviewer twice"],
    })


def foreign_phase() -> None:
    ids = json.loads((base.WORK / "pilot-dataset.json").read_text(encoding="utf-8"))
    foreign = Session("pilot-foreign")
    foreign.login()
    version_id = ids["dataset_version_id"]
    refused(api(foreign, "GET", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval", version_id=version_id),
            404, "ml.dataset.version_not_found", "another organization: approval is invisible")
    refused(api(foreign, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/decisions",
                body={"decision": "approved", "rationale": "Foreign approval attempt"}, version_id=version_id),
            404, "ml.dataset.version_not_found", "another organization cannot approve")
    refused(api(foreign, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/revocation",
                body={"reason": "Foreign revocation attempt"}, version_id=version_id),
            404, "ml.dataset.version_not_found", "another organization cannot revoke")
    refused(import_from(foreign, ids["ml_only_version_id"], "Foreign import"), 404, "ml.dataset.version_not_found",
            "another organization cannot import")
    foreign.logout()
    EVIDENCE["foreign_organization"] = "404 for read, decision, revocation and import"


def run(phase: str) -> int:
    started = time.monotonic()
    try:
        (main_phase if phase == "main" else foreign_phase)()
        EVIDENCE["result"] = "PASS"
    except base.Failure as exc:
        EVIDENCE["failed_at"] = str(exc)[:2000]
        print(f"FAIL: {exc}", file=sys.stderr)
    except Exception as exc:  # unexpected: still write evidence
        EVIDENCE["failed_at"] = f"{type(exc).__name__}: {exc}"[:2000]
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
    EVIDENCE["phase"] = phase
    EVIDENCE["duration_seconds"] = round(time.monotonic() - started, 1)
    text = json.dumps(EVIDENCE, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    secret_files = [*base.WORK.glob("*.password"), base.WORK / "db_password", base.WORK / "fingerprint_key"]
    if any(p.is_file() and (value := p.read_text(encoding="utf-8").strip()) and value in text for p in secret_files):
        EVIDENCE["result"] = "FAIL"
        text = json.dumps({"format": EVIDENCE["format"], "result": "FAIL", "failed_at": "secret in evidence"}) + "\n"
    name = "pilot-dataset-evidence.json" if phase == "main" else "pilot-dataset-evidence-foreign.json"
    (base.WORK / name).write_text(text, encoding="utf-8")
    print(f"PILOT DATASET CHAIN E2E ({phase}): {EVIDENCE['result']} ({len(base.CHECKS)} checks)")
    return 0 if EVIDENCE["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else "main"))
