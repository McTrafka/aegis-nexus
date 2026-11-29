"""Pilot chain, issue #83: infrastructure model from an external dataset under the granted account, against a
REAL API and PostgreSQL 17 (scripts/run_pilot_chain_real_stack.sh, after scripts/pilot_chain_e2e.py).

Project Lead decision 2026-11-29: one stable account (aegisadmin on the pilot; pilot-admin here) holds the
separate server-side right for infrastructure_model; the runner grants it by the account id through the
operator function before this script runs. Synthetic data only (examples/pilot/pilot_infrastructure_records.csv
plus a random component per upload):
  upload to quarantine (Analyst) -> validation and profiling -> provenance (cyber_risk_modelling, retention)
  -> readiness: every server check passes -> import from the dataset version (pilot-admin) -> validate
  -> preview -> commit -> every component carries the dataset version and file sha256 -> publish -> Monte Carlo.
Refusals on the server:
  * phase "main": an ordinary Admin (pilot-admin2) and a Modeler cannot import (403) and the ordinary Admin
    cannot commit the import of the granted account (403); an open privacy finding, provenance without
    cyber_risk_modelling and a missing retention date refuse the import (409);
  * phase "revoked" (after the runner revoked the right): no new import and no commit of the earlier one (403);
  * phase "foreign" (after the runner switched the active organization): another organization sees nothing (404).

Phase "main" writes $AEGIS_E2E_WORK/pilot-dataset.json (ids and the sha256 only) for the browser check
(frontend/e2e-real/pilot-dataset-source.spec.ts) and the later phases. Only operations of the frozen runtime
OpenAPI 0.20.0 (openapi-v1.11.json) are used, through ``api()`` of scripts/pilot_chain_e2e.py with the
OPERATIONS below (backend/tests/test_pilot_chain_contract.py). No worker, no training, no LLM.
Evidence: $AEGIS_E2E_WORK/pilot-dataset-evidence-<phase>.json.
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
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/findings/{finding_id}/resolution"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/provenance"),
    ("GET", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-readiness"),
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


def provenance(session: Session, version_id: str, name: str, purposes: list[str], retention: bool = True) -> None:
    body = {**PROVENANCE, "permitted_purposes": purposes}
    if not retention:
        body.pop("retention_until")
    expect(api(session, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/provenance",
               body=body, version_id=version_id), 201, f"{name}: provenance {purposes}" + ("" if retention else " without retention"))


def readiness(session: Session, version_id: str, label: str) -> dict:
    return expect(api(session, "GET", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-readiness",
                      version_id=version_id), 200, label)


def failed_checks(state: dict) -> set[str]:
    return {c["code"] for c in state["checks"] if not c["passed"]}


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

    # ------------------------------------------------------------------ 1. synthetic CSV -> ready version
    report = resolve(admin2, upload(analyst, "pilot-infra-records", synthetic_csv()), "pilot-infra-records")
    version_id = report["id"]
    provenance(analyst, version_id, "pilot-infra-records", ["cyber_risk_modelling"])
    state = readiness(admin, version_id, "readiness for the granted account")
    require(state["ready"] and state["granted"] and state["can_import"] and not failed_checks(state),
            "every server check passes: schema, sha256, provenance, rights of use, findings, organization", state)
    require([c["code"] for c in state["checks"]] == ["schema", "file_sha256", "provenance", "usage_rights",
                                                     "privacy_findings", "organization"], "six server checks reported", state["checks"])
    require(state["records"]["component"] == 4, "records schema: 4 components, 2 dependencies, 1 business service", state["records"])
    sha = state["source_sha256"]
    require(len(sha) == 64, "readiness names the file sha256", sha)
    other = readiness(admin2, version_id, "readiness for an ordinary Admin")
    require(other["ready"] and not other["granted"] and not other["can_import"], "an ordinary Admin has no right", other)
    for session, label in ((admin2, "ordinary Admin"), (modeler, "Modeler")):
        refused(import_from(session, version_id, "Not granted"), 403, "infrastructure_dataset.not_granted",
                f"{label} cannot import from the dataset")
    review = {"summary": state["records"]}

    # ------------------------------------------------------------------ 2. import -> validate -> preview -> commit
    created = expect(import_from(admin, version_id, "Pilot model from the dataset"), 201, "import from the dataset version (granted account)")
    require(created["source_dataset_version_id"] == version_id and created["source_sha256"] == sha,
            "import keeps the dataset version and its sha256", created)
    import_id = created["import_id"]
    validated = expect(api(admin, "POST", "/api/v1/imports/{import_id}/validate", import_id=import_id), 202, "validate import")
    require(validated["status"] == "valid", "import from the dataset is valid", validated)
    preview = expect(api(admin, "GET", "/api/v1/imports/{import_id}/preview", import_id=import_id), 200, "preview import")
    summary = preview["validation_report"]["summary"]
    require((summary["components"], summary["dependencies"], summary["business_services"]) == (4, 2, 1),
            "preview: 4 components, 2 dependencies, 1 business service", summary)
    committed = expect(api(admin, "POST", "/api/v1/imports/{import_id}/commit", import_id=import_id), 201, "commit import")
    model_id = committed["model_id"]
    components = expect(api(admin, "GET", "/api/v1/models/{model_id}/components", model_id=model_id, query="?limit=200"),
                        200, "read components")["items"]
    by_key = {item["external_key"]: item for item in components}
    for component in components:
        sources = expect(api(admin, "GET", "/api/v1/models/{model_id}/components/{component_id}/provenance",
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

    # ------------------------------------------------------------------ 4. refusals: data checks
    finding = upload(analyst, "pilot-infra-finding", synthetic_csv("Owner synthetic.person@example.com"))
    open_findings = [f for f in finding["findings"] if f["status"] == "open" and f["severity"] != "info"]
    require(len(open_findings) >= 1, "a synthetic e-mail opens a privacy finding", [f["code"] for f in finding["findings"]])
    provenance(analyst, finding["id"], "pilot-infra-finding", ["cyber_risk_modelling"])
    require("privacy_findings" in failed_checks(readiness(admin, finding["id"], "readiness with an open finding")),
            "readiness reports the open privacy finding")
    refused(import_from(admin, finding["id"], "Open finding"), 409, "infrastructure_dataset.not_ready", "open finding refuses the import")
    purpose = resolve(admin2, upload(analyst, "pilot-infra-purpose", synthetic_csv()), "pilot-infra-purpose")
    provenance(analyst, purpose["id"], "pilot-infra-purpose", ["model_validation"])
    refused(import_from(admin, purpose["id"], "No purpose"), 409, "infrastructure_dataset.not_ready",
            "provenance without cyber_risk_modelling refuses the import")
    retention = resolve(admin2, upload(analyst, "pilot-infra-retention", synthetic_csv()), "pilot-infra-retention")
    provenance(analyst, retention["id"], "pilot-infra-retention", ["cyber_risk_modelling"], retention=False)
    refused(import_from(admin, retention["id"], "No retention"), 409, "infrastructure_dataset.not_ready",
            "a missing retention date refuses the import")

    # ------------------------------------------------------------------ 5. refusal: commit by an ordinary Admin
    pending = expect(import_from(admin, version_id, "Pilot import committed later"), 201, "second import (granted account)")
    expect(api(admin, "POST", "/api/v1/imports/{import_id}/validate", import_id=pending["import_id"]), 202, "validate second import")
    refused(api(admin2, "POST", "/api/v1/imports/{import_id}/commit", import_id=pending["import_id"]), 403,
            "infrastructure_dataset.not_granted", "an ordinary Admin cannot commit the import")

    for session in (analyst, admin, admin2, modeler):
        session.logout()

    (base.WORK / "pilot-dataset.json").write_text(json.dumps({
        "dataset_version_id": version_id, "dataset_asset_id": report["asset_id"], "pending_import_id": pending["import_id"],
        "model_id": model_id,
        "db_component_id": seed, "source_sha256": sha, "monte_carlo_run": run_id,
    }, indent=1) + "\n", encoding="utf-8")
    EVIDENCE.update({
        "dataset": {"records_schema": "infrastructure-records-1.0", "summary": review["summary"], "source_sha256": sha,
                    "granted_account": "pilot-admin (by id, operator grant)"},
        "model": {"components": len(components), "status": "published", "provenance": "dataset version + sha256"},
        "monte_carlo": {"impact_score": result["impact_score"], "p50": result["monte_carlo"]["quantiles"]["p50"],
                        "p95": result["monte_carlo"]["quantiles"]["p95"]},
        "refusals": ["ordinary Admin import", "Modeler import", "ordinary Admin commit", "open finding",
                     "purpose not permitted", "retention missing"],
    })


def revoked_phase() -> None:
    ids = json.loads((base.WORK / "pilot-dataset.json").read_text(encoding="utf-8"))
    admin = Session("pilot-admin")
    admin.login()
    refused(import_from(admin, ids["dataset_version_id"], "After revocation"), 403, "infrastructure_dataset.not_granted",
            "after the revocation the account cannot import")
    refused(api(admin, "POST", "/api/v1/imports/{import_id}/commit", import_id=ids["pending_import_id"]), 403,
            "infrastructure_dataset.not_granted", "after the revocation the earlier import cannot be committed")
    state = readiness(admin, ids["dataset_version_id"], "readiness after the revocation")
    require(state["ready"] and not state["granted"], "data still ready, right revoked", state)
    admin.logout()
    EVIDENCE["revocation"] = "new import and earlier commit refused (403)"


def foreign_phase() -> None:
    ids = json.loads((base.WORK / "pilot-dataset.json").read_text(encoding="utf-8"))
    foreign = Session("pilot-foreign")
    foreign.login()
    version_id = ids["dataset_version_id"]
    refused(api(foreign, "GET", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-readiness", version_id=version_id),
            404, "ml.dataset.version_not_found", "another organization: readiness is invisible")
    refused(import_from(foreign, version_id, "Foreign import"), 404, "ml.dataset.version_not_found",
            "another organization cannot import")
    foreign.logout()
    EVIDENCE["foreign_organization"] = "404 for readiness and import"


def run(phase: str) -> int:
    started = time.monotonic()
    try:
        {"main": main_phase, "revoked": revoked_phase, "foreign": foreign_phase}[phase]()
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
    name = f"pilot-dataset-evidence-{phase}.json"
    (base.WORK / name).write_text(text, encoding="utf-8")
    print(f"PILOT DATASET CHAIN E2E ({phase}): {EVIDENCE['result']} ({len(base.CHECKS)} checks)")
    return 0 if EVIDENCE["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else "main"))
