"""Issue #93: experimental training of the holder of experimental_ml against a REAL API, worker and PostgreSQL 17
(scripts/run_experimental_training_real_stack.sh, after scripts/pilot_chain_e2e.py created four completed
synthetic simulation runs).

Project Lead decision 2026-11-29: one stable account (aegisadmin on the pilot; pilot-admin here) alone
formulates the feature mapping, starts the data preparation and the experimental training. The runner grants
experimental_ml to that account by its id and switches the database stage on (operator steps) before this
script runs; the API and the worker run with AEGIS_ML_EXTERNAL_TRAINING_ENABLED=true. The worker is a separate
process (python -m aegis_nexus.ml_worker) on an internal network without internet, as aegis_worker.

Phase "main":
  * synthetic_only regression, before: synthetic ML dataset from the completed runs -> local model -> publish
    -> prediction, all synthetic_only;
  * synthetic CSV upload (Analyst) -> validation and profiling -> findings resolved -> provenance
    (model_training, retention) -> experimental readiness (no two-person approval of the version);
  * refusals: an ordinary Admin (pilot-admin2) cannot create the mapping, enqueue the preparation or the
    training run (403); a Modeler is not allowed at all (403);
  * mapping of the holder (sole_holder, approved alone) -> preparation in the worker -> training in the worker
    -> result experimental_external with metrics on validation and test and checksums;
  * reproducibility: a second run with the same seed gives the same artifact and result checksums;
  * synthetic_only regression, after: the synthetic model, its prediction and the capabilities are unchanged,
    the experimental run is not a model.
Phase "revoked" (after the runner revoked the right): readiness says not granted, a new run is refused (403).
Phase "switched_off" (right granted again, database switch off): a new run is refused (503).

Only operations of the OpenAPI 0.21.0 snapshot (openapi-v1.12.json) are used (OPERATIONS below,
backend/tests/test_pilot_chain_contract.py). Synthetic data only. Evidence:
$AEGIS_E2E_WORK/experimental-training-evidence-<phase>.json (ids, codes, checksums and metrics only).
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

DATASETS = "/api/v1/ml/external-datasets"
TRAINING = "/api/v1/ml/external-training"
LABEL = "Эксперимент · внешние данные · не проверено"
SEED = 20261129
ROWS = 120
GROUPS = 24

OPERATIONS = frozenset({
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/api/v1/ml-capabilities"),
    ("POST", "/api/v1/ml/datasets"),
    ("POST", "/api/v1/ml/models/train"),
    ("GET", "/api/v1/ml/models"),
    ("POST", "/api/v1/ml/models/{model_id}/publish"),
    ("POST", "/api/v1/ml/models/{model_id}/predictions"),
    ("GET", "/api/v1/simulation-runs"),
    ("POST", "/api/v1/ml/external-datasets/uploads"),
    ("POST", "/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs"),
    ("GET", "/api/v1/ml/external-datasets/validation-jobs/{job_id}"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/findings/{finding_id}/resolution"),
    ("POST", "/api/v1/ml/external-datasets/versions/{version_id}/provenance"),
    ("GET", "/api/v1/ml/external-training/dataset-versions/{version_id}/training-eligibility"),
    ("GET", "/api/v1/ml/external-training/dataset-versions/{version_id}/experimental-readiness"),
    ("POST", "/api/v1/ml/external-training/dataset-versions/{version_id}/experimental-mappings"),
    ("POST", "/api/v1/ml/external-training/dataset-versions/{version_id}/preparations"),
    ("GET", "/api/v1/ml/external-training/preparations/{job_id}"),
    ("POST", "/api/v1/ml/external-training/dataset-versions/{version_id}/training-runs"),
    ("GET", "/api/v1/ml/external-training/dataset-versions/{version_id}/training-runs"),
    ("GET", "/api/v1/ml/external-training/training-runs/{run_id}"),
})
base.OPERATIONS = OPERATIONS  # api() of the base script refuses anything outside this list
api, expect, require, Session, Failure = base.api, base.expect, base.require, base.Session, base.Failure
WORK = base.WORK
STATE = WORK / "experimental-training.json"
EVIDENCE: dict = {"format": "aegis-experimental-training-e2e/1", "result": "FAIL", "checks": base.CHECKS}

MAPPING = {
    "feature_schema_version": "exp-fs-1",
    "target": {"column": "incident", "kind": "binary", "positive_label": "1"},
    "split": {
        "strategy": "group",
        "fractions_percent": {"train": 70, "validation": 15, "test": 15},
        "embargo_seconds": 0,
        "min_rows": {"train": 10, "validation": 3, "test": 3},
        "min_positive": {"train": 3, "validation": 1, "test": 1},
        "dedup": "none",
    },
    "columns": [
        {"column": "component_ref", "role": "group"},
        {"column": "zone", "role": "feature", "feature_type": "categorical",
         "transform": {"kind": "categorical", "missing": "category", "max_categories": 10, "min_frequency": 1}},
        {"column": "load_level", "role": "feature", "feature_type": "numeric",
         "transform": {"kind": "numeric", "missing": "median", "scale": "zscore", "outliers": "none"}},
        {"column": "incident", "role": "target"},
        {"column": "batch", "role": "ignore"},
    ],
}
PROVENANCE = {
    "source_owner": "Synthetic Risk Office",
    "source_uri": "https://data.example.internal/datasets/synthetic-incidents",
    "lawful_basis": "no_personal_data",
    "permitted_purposes": ["model_training"],
    "license_or_terms": "Internal synthetic pilot data",
    "contains_personal_data": False,
    "retention_until": "2030-12-31",
}


def dataset_csv(marker: str) -> bytes:
    zones = ("core", "edge", "dmz")
    lines = ["component_ref,zone,load_level,incident,batch"]
    for i in range(ROWS):
        lines.append(f"cmp-{i % GROUPS},{zones[i % 3]},{(i * 7) % 13}.5,{(i // 3) % 2},{marker}")
    return ("\n".join(lines) + "\n").encode()


def multipart(name: str, content: bytes) -> tuple[bytes, str]:
    boundary = "aegis" + secrets.token_hex(8)
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}.csv\"\r\n"
            "Content-Type: text/csv\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def wait(session, template: str, label: str, done: set[str], **params) -> dict:
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        body = base.expect_quiet(api(session, "GET", template, **params), 200, label)
        if body["status"] in done:
            return body
        time.sleep(1)
    raise Failure(f"{label}: not finished within 240 s")


def checked_version(analyst, admin2, marker: str) -> tuple[str, str]:
    raw, content_type = multipart(f"exp-{marker}", dataset_csv(marker))
    asset = expect(api(analyst, "POST", f"{DATASETS}/uploads", raw=raw, content_type=content_type), 201, "upload synthetic CSV")
    job = expect(api(analyst, "POST", f"{DATASETS}/uploads/{{asset_id}}/validation-jobs", asset_id=asset["id"],
                     body={"dataset_name": f"exp-{marker}", "target_column": "incident"}), 202, "validation job")
    report = wait(analyst, f"{DATASETS}/validation-jobs/{{job_id}}", "validation and profiling", {"completed", "failed"},
                  job_id=job["id"])
    require(report["status"] == "completed", "profiling completed", report.get("status"))
    version = report["report"]
    for finding in version["findings"]:
        if finding["status"] == "open" and finding["severity"] != "info":
            expect(api(admin2, "POST", f"{DATASETS}/versions/{{version_id}}/findings/{{finding_id}}/resolution",
                       version_id=version["id"], finding_id=finding["id"],
                       body={"decision": "accepted" if finding["acceptable"] else "false_positive",
                             "rationale": "Reviewed synthetic pilot value"}), 201, "finding resolved")
    expect(api(analyst, "POST", f"{DATASETS}/versions/{{version_id}}/provenance", version_id=version["id"],
               body=PROVENANCE), 201, "provenance for model_training")
    return version["id"], asset["id"]


def readiness(session, version_id: str) -> dict:
    return expect(api(session, "GET", f"{TRAINING}/dataset-versions/{{version_id}}/experimental-readiness",
                      version_id=version_id), 200, f"experimental readiness ({session.username})")


def synthetic_baseline(analyst, admin2) -> dict:
    capabilities = expect(api(analyst, "GET", "/api/v1/ml-capabilities"), 200, "ML capabilities")
    require(capabilities["synthetic_only"] is True and capabilities["approved_external"]["training"] is False,
            "capabilities: synthetic_only, two-person external path without training", capabilities)
    dataset = expect(api(analyst, "POST", "/api/v1/ml/datasets", body={"name": f"Exp regression {secrets.token_hex(3)}",
                                                                     "max_runs": 200}), 201, "synthetic ML dataset")
    require(dataset["validation_status"] == "synthetic_only" and dataset["row_count"] >= 4, "dataset is synthetic_only", dataset)
    model = expect(api(analyst, "POST", "/api/v1/ml/models/train", body={"dataset_id": dataset["id"],
                   "name": f"Exp regression model {secrets.token_hex(3)}", "alpha": 1.0}), 201, "synthetic model trained")
    require(model["status"] == "draft" and model["metrics"]["validation"] == "leave_one_out",
            "synthetic model trained locally (leave-one-out)", model["status"])
    published = expect(api(admin2, "POST", "/api/v1/ml/models/{model_id}/publish", model_id=model["id"]), 200, "publish synthetic model")
    require(published["status"] == "published", "synthetic model published", published.get("status"))
    runs = expect(api(analyst, "GET", "/api/v1/simulation-runs", query="?limit=50"), 200, "completed runs")
    run_id = next(item["id"] for item in runs["items"] if item["status"] == "completed")
    prediction = expect(api(analyst, "POST", "/api/v1/ml/models/{model_id}/predictions", model_id=model["id"],
                            body={"run_id": run_id}), 201, "synthetic prediction")
    require(prediction["validation_status"] == "synthetic_only", "prediction is synthetic_only", prediction.get("validation_status"))
    return {"model_id": model["id"], "prediction_id": prediction["id"], "run_id": run_id,
            "score": prediction["predicted_impact_score"], "models_total": None}


def models_page(session) -> dict:
    return expect(api(session, "GET", "/api/v1/ml/models", query="?limit=100"), 200, "list ML models")


def main_phase() -> dict:
    analyst, holder, admin2, modeler = (Session(n) for n in ("pilot-analyst", "pilot-admin", "pilot-admin2", "pilot-modeler"))
    for session in (analyst, holder, admin2, modeler):
        session.login()
    synthetic = synthetic_baseline(analyst, admin2)
    models_before = models_page(analyst)
    synthetic["models_total"] = models_before["total"]

    marker = secrets.token_hex(5)
    version_id, asset_id = checked_version(analyst, admin2, marker)
    state = readiness(holder, version_id)
    require(state["granted"] and state["eligible"] and state["experimental_training_enabled"] and state["label"] == LABEL,
            "holder: granted, eligible, enabled, labelled", state)
    require(readiness(admin2, version_id)["granted"] is False, "ordinary Admin: not granted")
    two_person = expect(api(holder, "GET", f"{TRAINING}/dataset-versions/{{version_id}}/training-eligibility",
                            version_id=version_id), 200, "two-person eligibility")
    require(two_person["eligible"] is False and two_person["training_enabled"] is False,
            "two-person path unchanged: no approval, no training", two_person)

    for session, code in ((admin2, 403), (modeler, 403)):
        response = api(session, "POST", f"{TRAINING}/dataset-versions/{{version_id}}/experimental-mappings",
                       version_id=version_id, body=MAPPING)
        require(response.status == code, f"{session.username} cannot create the experimental mapping ({code})",
                {"status": response.status})
    mapping = expect(api(holder, "POST", f"{TRAINING}/dataset-versions/{{version_id}}/experimental-mappings",
                         version_id=version_id, body=MAPPING), 201, "mapping of the holder")
    require(mapping["approval_mode"] == "sole_holder" and mapping["status"] == "approved" and not mapping["decisions"],
            "mapping approved by the holder alone, no votes", {k: mapping[k] for k in ("approval_mode", "status")})

    refused = api(admin2, "POST", f"{TRAINING}/dataset-versions/{{version_id}}/preparations", version_id=version_id,
                  body={"mapping_id": mapping["id"]})
    require(refused.status == 403 and refused.json["code"] == "ml.experimental_training.not_granted",
            "ordinary Admin cannot prepare the holder mapping (403)", refused.json)
    prep = expect(api(holder, "POST", f"{TRAINING}/dataset-versions/{{version_id}}/preparations", version_id=version_id,
                      body={"mapping_id": mapping["id"]}), 201, "preparation enqueued by the holder")
    prep = wait(holder, f"{TRAINING}/preparations/{{job_id}}", "preparation in the worker",
                {"succeeded", "failed", "cancelled"}, job_id=prep["id"])
    require(prep["status"] == "succeeded" and prep["result"]["rows_read"] == ROWS and prep["result"]["group_overlap"] == 0,
            "worker prepared the dataset (all rows, no group overlap)", {"status": prep["status"], "code": prep["failure_code"]})

    run_body = {"mapping_id": mapping["id"], "preparation_id": prep["id"], "seed": SEED, "alpha": 1}
    refused = api(admin2, "POST", f"{TRAINING}/dataset-versions/{{version_id}}/training-runs", version_id=version_id, body=run_body)
    require(refused.status == 403 and refused.json["code"] == "ml.experimental_training.not_granted",
            "ordinary Admin cannot start the training (403)", refused.json)
    results = []
    for attempt in ("first", "same seed"):
        queued = expect(api(holder, "POST", f"{TRAINING}/dataset-versions/{{version_id}}/training-runs",
                            version_id=version_id, body=run_body), 201, f"training run enqueued ({attempt})")
        require(queued["validation_status"] == "experimental_external" and queued["label"] == LABEL,
                "run is labelled experimental_external", queued["validation_status"])
        run = wait(holder, f"{TRAINING}/training-runs/{{run_id}}", f"training in the worker ({attempt})",
                   {"succeeded", "failed", "cancelled"}, run_id=queued["id"])
        require(run["status"] == "succeeded", f"worker trained the experimental model ({attempt})",
                {"status": run["status"], "code": run["failure_code"]})
        require(run["validation_status"] == "experimental_external" and run["algorithm"] == "ridge-closed-form-1",
                "result experimental_external, ridge closed form", run["validation_status"])
        for part in ("validation", "test"):
            require(run["metrics"][part]["rows"] > 0 and "auc" in run["metrics"][part], f"metrics on {part}",
                    run["metrics"][part])
        require(sum(run["rows"].values()) == ROWS, "train + validation + test = all rows", run["rows"])
        raw = api(holder, "GET", f"{TRAINING}/training-runs/{{run_id}}", run_id=run["id"]).raw.decode()
        require(marker not in raw and "cmp-" not in raw, "no dataset value in the result")
        results.append(run)
    require(results[0]["artifact_checksum"] == results[1]["artifact_checksum"]
            and results[0]["result_checksum"] == results[1]["result_checksum"]
            and results[0]["metrics"] == results[1]["metrics"], "same seed: same artifact, result and metrics",
            [r["artifact_checksum"] for r in results])

    models_after = models_page(analyst)
    require(models_after["total"] == synthetic["models_total"], "experimental runs are not models", models_after["total"])
    require([item["id"] for item in models_after["items"]] == [item["id"] for item in models_before["items"]],
            "the model registry is unchanged (synthetic models only; checked in the database by the runner)")
    require(all(r["id"] not in json.dumps(models_after) for r in results), "experimental run ids absent from the model registry")
    repeated = expect(api(analyst, "POST", "/api/v1/ml/models/{model_id}/predictions", model_id=synthetic["model_id"],
                          body={"run_id": synthetic["run_id"]}), 201, "synthetic prediction again")
    require(repeated["id"] == synthetic["prediction_id"] and repeated["validation_status"] == "synthetic_only"
            and repeated["predicted_impact_score"] == synthetic["score"], "synthetic prediction unchanged", repeated)
    capabilities = expect(api(analyst, "GET", "/api/v1/ml-capabilities"), 200, "ML capabilities after")
    require(capabilities["synthetic_only"] is True, "capabilities still synthetic_only")
    for session in (analyst, holder, admin2, modeler):
        session.logout()
    state = {"version_id": version_id, "asset_id": asset_id, "mapping_id": mapping["id"], "preparation_id": prep["id"],
             "runs": [r["id"] for r in results]}
    STATE.write_text(json.dumps(state), encoding="utf-8")
    return {**state, "artifact_checksum": results[0]["artifact_checksum"], "result_checksum": results[0]["result_checksum"],
            "metrics": results[0]["metrics"], "synthetic_model_id": synthetic["model_id"]}


def refused_phase(phase: str) -> dict:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    holder = Session("pilot-admin")
    holder.login()
    body = {"mapping_id": state["mapping_id"], "preparation_id": state["preparation_id"], "seed": SEED + 1, "alpha": 1}
    response = api(holder, "POST", f"{TRAINING}/dataset-versions/{{version_id}}/training-runs",
                   version_id=state["version_id"], body=body)
    if phase == "revoked":
        require(readiness(holder, state["version_id"])["granted"] is False, "after the revocation: not granted")
        require(response.status == 403 and response.json["code"] == "ml.experimental_training.not_granted",
                "after the revocation a new run is refused (403)", response.json)
    else:
        require(readiness(holder, state["version_id"])["experimental_training_enabled"] is False,
                "database switch off: training not enabled")
        require(response.status == 503 and response.json["code"] == "ml.experimental_training.disabled",
                "database switch off: a new run is refused (503)", response.json)
    listing = expect(api(holder, "GET", f"{TRAINING}/dataset-versions/{{version_id}}/training-runs",
                         version_id=state["version_id"]), 200, "runs of the version")
    require(listing["total"] == len(state["runs"]), "no run was added", listing["total"])
    holder.logout()
    return {"phase": phase, "status": response.status, "code": response.json["code"]}


def main() -> int:
    phase = sys.argv[1] if len(sys.argv) > 1 else "main"
    started = time.monotonic()
    try:
        EVIDENCE["phase"] = phase
        EVIDENCE["outcome"] = main_phase() if phase == "main" else refused_phase(phase)
        EVIDENCE["result"] = "PASS"
    except Failure as exc:
        EVIDENCE["failed_at"] = str(exc)[:2000]
        print(f"FAIL: {exc}", file=sys.stderr)
    except Exception as exc:  # unexpected: still write evidence
        EVIDENCE["failed_at"] = f"{type(exc).__name__}: {exc}"[:2000]
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
    EVIDENCE["duration_seconds"] = round(time.monotonic() - started, 1)
    text = json.dumps(EVIDENCE, indent=1, sort_keys=True, ensure_ascii=False, default=str) + "\n"
    secret_files = [*WORK.glob("*.password"), WORK / "db_password", WORK / "fingerprint_key", WORK / "split_key"]
    leaked = [p.name for p in secret_files if p.is_file() and (value := p.read_text(encoding="utf-8").strip()) and value in text]
    if leaked:
        print(f"FAIL: secret values of {leaked} would be written to the evidence", file=sys.stderr)
        EVIDENCE["result"] = "FAIL"
        text = json.dumps({"format": EVIDENCE["format"], "result": "FAIL", "failed_at": "secret in evidence"}) + "\n"
    (WORK / f"experimental-training-evidence-{phase}.json").write_text(text, encoding="utf-8")
    print(f"EXPERIMENTAL TRAINING E2E ({phase}): {EVIDENCE['result']} ({len(base.CHECKS)} checks)")
    return 0 if EVIDENCE["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
