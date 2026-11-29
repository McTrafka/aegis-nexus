"""Issue #83: an external dataset version used for the infrastructure model.

Project Lead decision 2026-11-29: one stable account (aegisadmin for the first pilot) alone controls this
use. The right is a separate server-side grant bound to the user id (migration 0015, ``dataset_use_grant``),
granted by the operator; other administrators do not get it, and no username is compared in code.
Checks on the server before an import, and again by the database guard at insert and at commit:

* the file is the stored quarantine file (sha256 = the asset row) and follows the CSV records schema
  ``infrastructure-records-1.0``; the records convert to an import package that passes the regular
  import validator (``validate_envelope``) without errors;
* provenance exists, permits ``cyber_risk_modelling`` and has a retention date that has not passed
  (rights of use); no open privacy or quality finding (``ml_dataset_version_blockers``);
* the version belongs to the user's organization; the acting account holds the grant.

The import is a regular JSON import package (validate -> preview -> commit) whose provenance records carry
the dataset version and the file sha256. Audit records hold identifiers, codes and counts only - never
dataset values or names. The ML review (V14.5) is neither used nor changed.
"""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import io
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.import_validation import ImportEnvelope, package_sha256, validate_envelope
from aegis_nexus.problem import ProblemException
from aegis_nexus.settings import get_settings

RECORDS_SCHEMA = "infrastructure-records-1.0"
PURPOSE = "infrastructure_model"
HEADERS = [
    "record_type", "external_key", "name", "component_type", "criticality", "capacity",
    "provider_id", "dependent_id", "dependency_type", "weight", "propagation_probability", "delay_steps",
    "rto_target_minutes", "rpo_target_minutes", "service_id", "component_id", "mandatory",
]
RECORD_FIELDS = {
    "component": ("external_key", "name", "component_type", "criticality"),
    "dependency": ("provider_id", "dependent_id", "dependency_type", "weight", "delay_steps"),
    "business_service": ("external_key", "name", "criticality"),
    "service_component": ("service_id", "component_id", "mandatory", "weight"),
}
OPTIONAL_FIELDS = {
    "component": ("capacity",),
    "dependency": ("propagation_probability",),
    "business_service": ("rto_target_minutes", "rpo_target_minutes"),
    "service_component": (),
}
MAX_BYTES = 25 * 1024 * 1024


def _problem(status: int, code: str, title: str, detail: str) -> ProblemException:
    return ProblemException(status=status, code=code, title=title, detail=detail)


def version_not_found() -> ProblemException:
    return _problem(404, "ml.dataset.version_not_found", "Dataset version not found",
                    "The dataset version does not exist in this organization")


def schema_invalid(detail: str) -> ProblemException:
    return _problem(422, "infrastructure_dataset.schema_invalid", "Dataset does not follow the infrastructure records schema",
                    detail[:2000])


# ------------------------------------------------------------------------------ CSV records
def _decimal(value: str, field: str, line: int) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise schema_invalid(f"line {line}: {field} is not a decimal number") from exc


def _integer(value: str, field: str, line: int) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise schema_invalid(f"line {line}: {field} is not an integer") from exc


def parse_records(content: bytes) -> dict[str, list[dict[str, Any]]]:
    """infrastructure-records-1.0 -> import package sections. Error messages carry line numbers and field
    names only, never values (the file is untrusted and may hold data that must not be echoed)."""
    try:
        textual = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise schema_invalid("the file must be UTF-8") from exc
    reader = csv.DictReader(io.StringIO(textual, newline=""), delimiter=",")
    actual = reader.fieldnames or []
    if actual != HEADERS:
        missing = sorted(set(HEADERS) - set(actual))
        extra = len(set(actual) - set(HEADERS))
        raise schema_invalid(f"header must be exactly {','.join(HEADERS)}; missing={missing}, unexpected columns={extra}")
    sections: dict[str, list[dict[str, Any]]] = {kind: [] for kind in RECORD_FIELDS}
    for line, row in enumerate(reader, start=2):
        if None in row:
            raise schema_invalid(f"line {line}: too many columns")
        values = {key: (value or "").strip() for key, value in row.items()}
        kind = values["record_type"]
        if kind not in RECORD_FIELDS:
            raise schema_invalid(f"line {line}: record_type must be one of {', '.join(RECORD_FIELDS)}")
        used = set(RECORD_FIELDS[kind]) | set(OPTIONAL_FIELDS[kind]) | {"record_type"}
        for field in RECORD_FIELDS[kind]:
            if values[field] == "":
                raise schema_invalid(f"line {line}: {kind} requires {field}")
        stray = sorted(field for field in HEADERS if field not in used and values[field] != "")
        if stray:
            raise schema_invalid(f"line {line}: {kind} must leave {', '.join(stray)} empty")
        if kind == "component":
            item = {k: values[k] for k in RECORD_FIELDS[kind]}
            if values["capacity"]:
                item["capacity"] = _decimal(values["capacity"], "capacity", line)
        elif kind == "dependency":
            item = {"provider_id": values["provider_id"], "dependent_id": values["dependent_id"],
                    "dependency_type": values["dependency_type"],
                    "weight": _decimal(values["weight"], "weight", line),
                    "delay_steps": _integer(values["delay_steps"], "delay_steps", line)}
            if values["propagation_probability"]:
                item["propagation_probability"] = _decimal(values["propagation_probability"], "propagation_probability", line)
        elif kind == "business_service":
            item = {k: values[k] for k in RECORD_FIELDS[kind]}
            for field in ("rto_target_minutes", "rpo_target_minutes"):
                if values[field]:
                    item[field] = _integer(values[field], field, line)
        else:
            if values["mandatory"] not in ("true", "false"):
                raise schema_invalid(f"line {line}: mandatory must be true or false")
            item = {"service_id": values["service_id"], "component_id": values["component_id"],
                    "mandatory": values["mandatory"] == "true", "weight": _decimal(values["weight"], "weight", line)}
        sections[kind].append(item)
    if not sections["component"]:
        raise schema_invalid("the file has no component record")
    return sections


def build_envelope(sections: dict[str, list[dict[str, Any]]], *, model_name: str, model_description: str,
                   provenance: list[dict[str, Any]] | None = None) -> ImportEnvelope:
    payload = {
        "schema_version": "1.0",
        "model": {"name": model_name, "description": model_description},
        "components": sections["component"],
        "dependencies": sections["dependency"],
        "business_services": sections["business_service"],
        "service_components": sections["service_component"],
        "provenance": provenance or [],
    }
    try:
        return ImportEnvelope.model_validate(payload)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in err["loc"][:2]) for err in exc.errors(include_input=False, include_url=False)})
        raise schema_invalid(f"records do not form a valid import package; fields: {', '.join(fields[:20])}") from exc


def checked_package(content: bytes, *, model_name: str = "Dataset check", model_description: str = "") -> tuple[ImportEnvelope, dict[str, int]]:
    """Parse and validate with the regular import validator; raise on any validation error."""
    sections = parse_records(content)
    envelope = build_envelope(sections, model_name=model_name, model_description=model_description or "check")
    report = validate_envelope(envelope)
    if report["status"] != "valid":
        codes = sorted({issue.get("code", "?") for issue in report["issues"] if issue.get("severity") == "error"})
        raise schema_invalid(f"the import validator reports {report['summary'].get('errors', len(codes))} error(s): {', '.join(codes[:20])}")
    summary = {kind: len(items) for kind, items in sections.items()}
    return envelope, summary


# ------------------------------------------------------------------------------ database
PURPOSE_SQL = "infrastructure_model"
CHECK_CODES = ("schema", "file_sha256", "provenance", "usage_rights", "privacy_findings", "organization")
# blocker code -> the check it belongs to (codes of infrastructure_dataset_blockers and ml_dataset_version_blockers)
CHECK_OF = {
    "dataset.not_found": "organization", "dataset.format_not_csv": "schema", "dataset.file_changed": "file_sha256",
    "policy.version_not_reviewable": "schema", "policy.profile_missing": "schema",
    "policy.provenance_missing": "provenance", "usage.purpose_not_permitted": "usage_rights",
    "usage.retention_missing": "usage_rights", "policy.retention_expired": "usage_rights",
    "policy.finding_unresolved": "privacy_findings", "policy.finding_not_acceptable": "privacy_findings",
    "policy.personal_data_undeclared": "privacy_findings",
}


def _version(connection: Connection, version_id: UUID, user: AuthenticatedUser):
    row = connection.execute(text("""
        SELECT v.id, v.version_no, v.status::text AS status, a.sha256 AS file_sha256, a.storage_key, a.byte_size,
               a.asset_format::text AS asset_format
          FROM ml_external_dataset_version v
          JOIN ml_dataset_asset a ON a.id = v.asset_id
         WHERE v.id = :id AND v.organization_id = :org"""),
        {"id": version_id, "org": user.organization_id}).mappings().one_or_none()
    if row is None:
        raise version_not_found()
    return row


def read_file(version) -> bytes:
    """The stored quarantine file, checked against the sha256 of its asset row."""
    if version["asset_format"] != "csv":
        raise schema_invalid("only a CSV dataset can describe infrastructure records")
    if version["byte_size"] > MAX_BYTES:
        raise schema_invalid("the dataset is larger than the 25 MiB import limit")
    path = get_settings().ml_dataset_quarantine_root / str(version["storage_key"])
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise _problem(503, "infrastructure_dataset.storage_unavailable", "Dataset storage unavailable",
                       "The stored dataset file cannot be read") from exc
    if sha256(data).hexdigest() != version["file_sha256"]:
        raise _problem(409, "infrastructure_dataset.file_changed", "Dataset file changed",
                       "The stored dataset file no longer matches its sha256")
    return data


def holds_grant(connection: Connection, user: AuthenticatedUser) -> bool:
    """The separate server-side right of migration 0015, bound to the user id (not to a username or role)."""
    return bool(connection.execute(text("SELECT dataset_use_allowed(:user, :org, :purpose)"),
                                   {"user": user.id, "org": user.organization_id, "purpose": PURPOSE_SQL}).scalar_one())


def not_granted() -> ProblemException:
    return _problem(403, "infrastructure_dataset.not_granted", "No right to use datasets for the infrastructure model",
                    "Only the account granted the use of external datasets for infrastructure_model may do this")


def blockers(connection: Connection, version_id: UUID, user: AuthenticatedUser, sha: str | None) -> list[str]:
    return sorted({row[0] for row in connection.execute(
        text("SELECT * FROM infrastructure_dataset_blockers(:id, :org, :sha)"),
        {"id": version_id, "org": user.organization_id, "sha": sha}).all()})


def readiness(connection: Connection, user: AuthenticatedUser, version_id: UUID) -> dict[str, Any]:
    """All server checks of a version for infrastructure_model; codes and counts only, never values."""
    version = _version(connection, version_id, user)
    failing: dict[str, set[str]] = {code: set() for code in CHECK_CODES}
    for code in blockers(connection, version_id, user, version["file_sha256"]):
        failing[CHECK_OF.get(code, "privacy_findings")].add(code)
    summary = None
    try:
        _, summary = checked_package(read_file(version))
    except ProblemException as exc:
        failing["file_sha256" if exc.code.endswith("file_changed") else "schema"].add(exc.code)
    checks = [{"code": code, "passed": not failing[code], "reasons": sorted(failing[code])} for code in CHECK_CODES]
    ready = all(check["passed"] for check in checks)
    granted = holds_grant(connection, user)
    return {"purpose": PURPOSE, "records_schema": RECORDS_SCHEMA, "dataset_version_id": version_id,
            "source_sha256": version["file_sha256"], "records": summary, "checks": checks, "ready": ready,
            "granted": granted, "can_import": ready and granted}


def _audit_denied(engine, user: AuthenticatedUser, version_id: UUID, correlation_id: str, reason: str) -> None:
    with engine.begin() as connection:
        append_audit(connection, user=user, action="imports.from_dataset_version", object_type="ml_external_dataset_version",
                     object_id=version_id, result="denied", correlation_id=correlation_id,
                     details={"purpose": PURPOSE, "reason": reason})


def source_ref(version_id: UUID, sha: str) -> str:
    return f"external-dataset-version:{version_id};sha256:{sha}"


def create_import(user: AuthenticatedUser, version_id: UUID, model_name: str | None, correlation_id: str,
                  engine) -> dict[str, Any]:
    """A regular JSON import package from a ready dataset version, only for the granted account
    (validate -> preview -> commit follow). The database guard checks the right and the data again."""
    settings = get_settings()
    with engine.connect() as connection:
        version = _version(connection, version_id, user)
        if not holds_grant(connection, user):
            granted = False
        else:
            granted = True
            reasons = blockers(connection, version_id, user, version["file_sha256"])
    if not granted:
        _audit_denied(engine, user, version_id, correlation_id, "not_granted")
        raise not_granted()
    if reasons:
        _audit_denied(engine, user, version_id, correlation_id, "not_ready")
        raise not_ready(reasons)
    try:
        sections = parse_records(read_file(version))
    except ProblemException as exc:
        _audit_denied(engine, user, version_id, correlation_id, exc.code)
        raise
    observed = datetime.now(UTC).isoformat()
    note = f"Dataset version v{version['version_no']} used for {PURPOSE}; records schema {RECORDS_SCHEMA}"
    provenance = []
    for kind, entity_type, key in (("component", "component", lambda i: i["external_key"]),
                                   ("business_service", "business_service", lambda i: i["external_key"]),
                                   ("dependency", "dependency", lambda i: f"{i['provider_id']}->{i['dependent_id']}:{i['dependency_type']}")):
        for item in sections[kind]:
            provenance.append({"entity_type": entity_type, "entity_key": key(item), "source_type": "csv",
                               "source_ref": source_ref(version_id, version["file_sha256"]), "observed_at": observed,
                               "confidence": "1", "verification_status": "reviewed", "note": note})
    name = (model_name or f"From dataset v{version['version_no']}").strip()[:200] or "From dataset"
    envelope = build_envelope(sections, model_name=name,
                              model_description=f"Imported from an external dataset version for {PURPOSE}",
                              provenance=provenance)
    if validate_envelope(envelope)["status"] != "valid":
        raise schema_invalid("the dataset does not form a valid import package")

    settings.import_root.mkdir(mode=0o770, parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".dataset-", dir=settings.import_root))
    import_id = uuid4()
    final_path = settings.import_root / str(import_id)
    filename = f"dataset-{version_id}.json"
    try:
        (temporary / filename).write_text(envelope.model_dump_json(exclude_none=True), encoding="utf-8")
        content_hash = package_sha256(temporary)
        size = (temporary / filename).stat().st_size
        os.replace(temporary, final_path)
        with engine.begin() as connection:
            try:
                with connection.begin_nested():
                    connection.execute(text("""
                        INSERT INTO import_job (id, organization_id, requested_by, format, original_filename,
                            stored_object_ref, content_sha256, size_bytes, status, source_dataset_version_id, source_sha256)
                        VALUES (:id, :org, :user, 'json', :filename, :ref, :hash, :size, 'uploaded', :version, :sha)"""),
                        {"id": import_id, "org": user.organization_id, "user": user.id, "filename": filename,
                         "ref": str(import_id), "hash": content_hash, "size": size, "version": version_id,
                         "sha": version["file_sha256"]})
            except DBAPIError as exc:
                raise db_problem(exc) from exc
            append_audit(connection, user=user, action="imports.from_dataset_version", object_type="import_job",
                         object_id=import_id, result="success", correlation_id=correlation_id,
                         details={"dataset_version_id": str(version_id), "purpose": PURPOSE,
                                  "source_sha256": version["file_sha256"], "content_sha256": content_hash,
                                  "records": {k: len(v) for k, v in sections.items()}})
    except Exception:
        if temporary.exists():
            shutil.rmtree(temporary)
        if final_path.exists():
            shutil.rmtree(final_path)
        raise
    return {"import_id": import_id, "format": "json", "status": "uploaded", "size_bytes": size,
            "content_sha256": content_hash, "source_dataset_version_id": version_id,
            "source_sha256": version["file_sha256"], "validate_url": f"/api/v1/imports/{import_id}/validate",
            "preview_url": f"/api/v1/imports/{import_id}/preview"}


def not_ready(reasons: list[str]) -> ProblemException:
    return _problem(409, "infrastructure_dataset.not_ready", "Dataset version is not ready for the infrastructure model",
                    "Failed checks: " + ", ".join(reasons[:20]))


def db_problem(exc: DBAPIError) -> ProblemException:
    """Map the import guards of 0015/0016: no right -> 403, data state -> 409. Fixed texts, never values."""
    state = getattr(getattr(exc, "orig", None), "sqlstate", None)
    if state == "42501":
        return not_granted()
    if state == "23514":
        message = str(getattr(getattr(getattr(exc, "orig", None), "diag", None), "message_primary", "") or "")
        reason = message.rsplit(": ", 1)[-1] if "not ready for infrastructure_model" in message else "dataset.state_changed"
        return not_ready([reason])
    raise exc
