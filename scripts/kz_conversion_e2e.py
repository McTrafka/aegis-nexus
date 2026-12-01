"""The «Инфраструктура KZ» converter output against a REAL API and PostgreSQL 17 (scripts/run_pilot_chain_real_stack.sh).

The runner generates a SYNTHETIC copy of the archive structure (backend/tests/kz_synthetic.py) and converts it inside
the API container (python -m aegis_nexus.kz_infrastructure) into $AEGIS_E2E_WORK/kz/out: one records CSV and one
import package per profile and manifest.json. No row of the real archive is used anywhere. For each of the four
profiles this script checks:
  * the manifest SHA256 of every output equals the file;
  * the records CSV passes the existing path of issue #83 under the account with the right for infrastructure_model
    (granted by the runner): upload to quarantine -> profiling -> findings resolved -> provenance (cyber_risk_modelling)
    -> readiness -> import from the dataset version -> validate -> preview -> commit; the model has exactly the
    components and dependencies of the manifest;
  * the import package (same records, description with the rules kz-infra-1.0 assumptions) passes the regular
    import validate -> preview -> commit; the model description names it a synthetic demonstration model.
Only operations of the OpenAPI 0.21.0 snapshot (OPERATIONS) are used. Evidence: $AEGIS_E2E_WORK/kz-conversion-evidence.json.
"""

from __future__ import annotations

from hashlib import sha256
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
    ("POST", "/api/v1/imports"),
    ("POST", "/api/v1/imports/{import_id}/validate"),
    ("GET", "/api/v1/imports/{import_id}/preview"),
    ("POST", "/api/v1/imports/{import_id}/commit"),
    ("GET", "/api/v1/models/{model_id}"),
    ("GET", "/api/v1/models/{model_id}/components"),
    ("GET", "/api/v1/models/{model_id}/dependencies"),
})
base.OPERATIONS = OPERATIONS
api, expect, require, Session = base.api, base.expect, base.require, base.Session
WORK = base.WORK
OUT = WORK / "kz" / "out"
EVIDENCE: dict = {"format": "aegis-kz-conversion-e2e/1", "result": "FAIL", "checks": base.CHECKS, "profiles": []}
PROVENANCE = {
    "source_owner": "Synthetic KZ demonstration archive",
    "source_uri": "https://data.example.internal/datasets/synthetic-kz-infrastructure",
    "lawful_basis": "no_personal_data",
    "permitted_purposes": ["cyber_risk_modelling"],
    "license_or_terms": "Internal synthetic pilot data",
    "contains_personal_data": False,
    "retention_until": "2030-12-31",
}


def multipart(field: str, filename: str, content: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = "----AegisKz" + secrets.token_hex(12)
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {content_type}\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def total(session: Session, template: str, model_id: str, label: str) -> int:
    return expect(api(session, "GET", template, model_id=model_id, query="?limit=1&offset=0"), 200, label)["total"]


def validate_preview_commit(session: Session, import_id: str, label: str) -> str:
    validated = expect(api(session, "POST", "/api/v1/imports/{import_id}/validate", import_id=import_id), 202, f"{label}: validate")
    require(validated["status"] == "valid", f"{label}: valid", validated)
    preview = expect(api(session, "GET", "/api/v1/imports/{import_id}/preview", import_id=import_id), 200, f"{label}: preview")
    require(preview["validation_report"]["status"] == "valid", f"{label}: preview valid")
    committed = expect(api(session, "POST", "/api/v1/imports/{import_id}/commit", import_id=import_id), 201, f"{label}: commit")
    return committed["model_id"]


def via_dataset(entry: dict, content: bytes, analyst: Session, admin: Session, admin2: Session) -> str:
    pid = entry["profile_id"]
    label = f"{pid} CSV"
    raw, content_type = multipart("file", f"kz-{pid}.records.csv", content, "text/csv")
    asset = expect(api(analyst, "POST", "/api/v1/ml/external-datasets/uploads", raw=raw, content_type=content_type), 201,
                   f"{label}: upload to quarantine")
    job = expect(api(analyst, "POST", "/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs",
                     body={"dataset_name": f"kz-{pid}"}, asset_id=asset["id"]), 202, f"{label}: validation job")
    deadline = time.monotonic() + 90
    while True:
        detail = expect(api(analyst, "GET", "/api/v1/ml/external-datasets/validation-jobs/{job_id}", job_id=job["id"]), 200,
                        f"{label}: validation status")
        if detail["status"] == "completed":
            break
        if time.monotonic() > deadline:
            raise base.Failure(f"{label}: validation did not complete")
        time.sleep(0.5)
    report = detail["report"]
    for finding in report["findings"]:
        if finding["status"] == "open" and finding["severity"] != "info":
            report = expect(api(admin2, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/findings/{finding_id}/resolution",
                                body={"decision": "accepted" if finding["acceptable"] else "false_positive",
                                      "rationale": "Reviewed synthetic KZ demonstration value"},
                                version_id=report["id"], finding_id=finding["id"]), 201, f"{label}: resolve finding")
    expect(api(analyst, "POST", "/api/v1/ml/external-datasets/versions/{version_id}/provenance", body=PROVENANCE,
               version_id=report["id"]), 201, f"{label}: provenance cyber_risk_modelling")
    state = expect(api(admin, "GET", "/api/v1/ml/external-datasets/versions/{version_id}/infrastructure-readiness",
                       version_id=report["id"]), 200, f"{label}: readiness")
    require(state["ready"] and state["can_import"] and state["source_sha256"] == entry["records_csv"]["sha256"],
            f"{label}: every server check passes, file sha256 = manifest", {k: state[k] for k in ("ready", "can_import")})
    require(state["records"]["component"] == entry["counts"]["component"], f"{label}: server reads the manifest counts", state["records"])
    created = expect(api(admin, "POST", "/api/v1/imports/from-dataset-version",
                         body={"dataset_version_id": report["id"], "model_name": f"{entry['model_name']} · CSV"[:200]}),
                     201, f"{label}: import from the dataset version")
    return validate_preview_commit(admin, created["import_id"], label)


def via_package(entry: dict, content: bytes, modeler: Session) -> str:
    label = f"{entry['profile_id']} package"
    raw, content_type = multipart("files", f"kz-{entry['profile_id']}.import.json", content, "application/json")
    uploaded = expect(api(modeler, "POST", "/api/v1/imports", raw=raw, content_type=content_type), 201, f"{label}: upload")
    return validate_preview_commit(modeler, uploaded["import_id"], label)


def check_model(session: Session, model_id: str, entry: dict, label: str) -> dict:
    components = total(session, "/api/v1/models/{model_id}/components", model_id, f"{label}: components")
    dependencies = total(session, "/api/v1/models/{model_id}/dependencies", model_id, f"{label}: dependencies")
    require(components == entry["counts"]["component"] and dependencies == entry["counts"]["dependency"],
            f"{label}: every component and dependency of the profile is in the model",
            {"components": components, "dependencies": dependencies})
    return expect(api(session, "GET", "/api/v1/models/{model_id}", model_id=model_id), 200, f"{label}: model")


def run() -> None:
    manifest = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    require(manifest["label"] == "synthetic_demo" and manifest["rules"]["version"] == "kz-infra-1.0",
            "manifest: synthetic demonstration, rules kz-infra-1.0")
    require(len(manifest["outputs"]) == 4, "four profiles, four models", len(manifest["outputs"]))
    analyst, admin, admin2, modeler = (Session(n) for n in ("pilot-analyst", "pilot-admin", "pilot-admin2", "pilot-modeler"))
    for session in (analyst, admin, admin2, modeler):
        session.login()
    for entry in manifest["outputs"]:
        csv_bytes = (OUT / entry["records_csv"]["file"]).read_bytes()
        package = (OUT / entry["import_package"]["file"]).read_bytes()
        require(sha256(csv_bytes).hexdigest() == entry["records_csv"]["sha256"]
                and sha256(package).hexdigest() == entry["import_package"]["sha256"], f"{entry['profile_id']}: output sha256 = manifest")
        csv_model = via_dataset(entry, csv_bytes, analyst, admin, admin2)
        check_model(admin, csv_model, entry, f"{entry['profile_id']} CSV")
        package_model = via_package(entry, package, modeler)
        model = check_model(modeler, package_model, entry, f"{entry['profile_id']} package")
        require("Синтетическая демонстрационная модель" in (model.get("description") or "")
                and "kz-infra-1.0" in model["description"], f"{entry['profile_id']}: description names the synthetic demo and the rules")
        EVIDENCE["profiles"].append({"profile_id": entry["profile_id"], "counts": entry["counts"],
                                     "records_csv_sha256": entry["records_csv"]["sha256"],
                                     "csv_model": csv_model, "package_model": package_model})
    for session in (analyst, admin, admin2, modeler):
        session.logout()
    EVIDENCE["rules"] = manifest["rules"]["version"]
    EVIDENCE["input_archive_sha256"] = manifest["input"]["archive"]["sha256"]


def main() -> int:
    try:
        run()
        EVIDENCE["result"] = "PASS"
    except base.Failure as exc:
        EVIDENCE["failed_at"] = str(exc)[:2000]
        print(f"FAIL: {exc}", file=sys.stderr)
    except Exception as exc:  # unexpected: still write evidence
        EVIDENCE["failed_at"] = f"{type(exc).__name__}: {exc}"[:2000]
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
    text = json.dumps(EVIDENCE, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    secrets_found = [p.name for p in WORK.glob("*.password") if p.read_text(encoding="utf-8").strip() in text]
    if secrets_found:
        EVIDENCE["result"] = "FAIL"
        text = json.dumps({"format": EVIDENCE["format"], "result": "FAIL", "failed_at": "secret in evidence"}) + "\n"
    (WORK / "kz-conversion-evidence.json").write_text(text, encoding="utf-8")
    print(f"KZ CONVERSION E2E: {EVIDENCE['result']} ({len(base.CHECKS)} checks)")
    return 0 if EVIDENCE["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
