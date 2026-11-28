"""Issue #83: an external dataset version approved for the purpose ``infrastructure_model``.

The approval is independent of the ML review (V14.5, ``external_dataset_approval``): it has its own
submission, four-eyes decisions and revocation (migration 0015), and an ML approval never permits an
infrastructure import. Checks on the server, before anything is stored:

* the file is the stored quarantine file (sha256 = the asset row) and follows the CSV records schema
  ``infrastructure-records-1.0``; the records convert to an import package that passes the regular
  import validator (``validate_envelope``) without errors;
* provenance exists and permits ``cyber_risk_modelling``; no blocking condition (open privacy or quality
  findings, missing provenance, expired retention: ``ml_dataset_version_blockers``);
* the version belongs to the user's organization; two different active reviewers, neither the uploader,
  the version creator nor the submitter (database guards of 0015).

Every new import needs the active approval (``ml_dataset_infrastructure_approval``), and so does the
commit of an import created before a revocation. The import itself is a regular JSON import package
(validate -> preview -> commit) whose provenance records carry the dataset version and the file sha256.
Audit records hold identifiers, decisions and counts only - never dataset values or names.
"""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import io
import json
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
REQUIRED_PROVENANCE_PURPOSE = "cyber_risk_modelling"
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


def not_approved(detail: str = "The dataset version has no active approval for infrastructure_model") -> ProblemException:
    return _problem(409, "infrastructure_dataset.not_approved", "No active infrastructure_model approval", detail)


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
def _version(connection: Connection, version_id: UUID, user: AuthenticatedUser, *, lock: bool = False):
    row = connection.execute(text("""
        SELECT v.id, v.name, v.version_no, v.status::text AS status, v.created_by, v.normalized_checksum,
               p.checksum AS profile_checksum, a.sha256 AS file_sha256, a.storage_key, a.byte_size,
               a.uploaded_by, a.asset_format::text AS asset_format
          FROM ml_external_dataset_version v
          JOIN ml_dataset_asset a ON a.id = v.asset_id
          LEFT JOIN ml_dataset_profile p ON p.dataset_version_id = v.id
         WHERE v.id = :id AND v.organization_id = :org""" + (" FOR UPDATE OF v" if lock else "")),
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
    root = get_settings().ml_dataset_quarantine_root
    path = root / str(version["storage_key"])
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise _problem(503, "infrastructure_dataset.storage_unavailable", "Dataset storage unavailable",
                       "The stored dataset file cannot be read") from exc
    if sha256(data).hexdigest() != version["file_sha256"]:
        raise _problem(409, "infrastructure_dataset.file_changed", "Dataset file changed",
                       "The stored dataset file no longer matches its sha256")
    return data


def _db_problem(exc: DBAPIError) -> ProblemException:
    orig = getattr(exc, "orig", None)
    state = getattr(orig, "sqlstate", None)
    message = str(getattr(getattr(orig, "diag", None), "message_primary", "") or "")
    if state == "23505":
        return _problem(409, "infrastructure_dataset.duplicate", "Duplicate infrastructure review",
                        "An open review or a vote of this reviewer already exists")
    if state == "23503":
        return version_not_found()
    if state in {"23514", "40001"}:
        return _problem(409, "infrastructure_dataset.policy_violation", "Infrastructure approval policy", message[:500] or "Policy violation")
    raise exc


def state(connection: Connection, user: AuthenticatedUser, version_id: UUID) -> dict[str, Any]:
    _version(connection, version_id, user)
    reviews = connection.execute(text("""
        SELECT id, status, submitted_by, profile_checksum, source_sha256, records_schema, summary,
               submitted_at, decided_at, revoked_at, revoked_by
          FROM ml_dataset_infrastructure_review
         WHERE dataset_version_id = :id AND organization_id = :org
         ORDER BY submitted_at DESC, id DESC"""), {"id": version_id, "org": user.organization_id}).mappings().all()
    latest = dict(reviews[0]) if reviews else None
    decisions = []
    if latest:
        decisions = [dict(r) for r in connection.execute(text("""
            SELECT id, decision, decided_by, decided_at, profile_checksum
              FROM ml_dataset_infrastructure_decision WHERE review_id = :id ORDER BY decided_at, id"""),
            {"id": latest["id"]}).mappings().all()]
    active = connection.execute(text("SELECT ml_dataset_infrastructure_approval(:id, :org)"),
                                {"id": version_id, "org": user.organization_id}).scalar_one()
    return {"purpose": PURPOSE, "records_schema": RECORDS_SCHEMA, "review": latest, "decisions": decisions,
            "active": active is not None, "active_review_id": active, "previous_reviews": max(0, len(reviews) - 1)}


def submit(connection: Connection, user: AuthenticatedUser, version_id: UUID, correlation_id: str) -> dict[str, Any]:
    version = _version(connection, version_id, user, lock=True)
    if version["created_by"] != user.id:
        raise _problem(403, "infrastructure_dataset.submit_forbidden", "Submission forbidden",
                       "Only the dataset version creator may submit it for infrastructure_model")
    if version["profile_checksum"] is None:
        raise _problem(409, "infrastructure_dataset.policy_violation", "Infrastructure approval policy",
                       "The dataset version has no profile yet")
    _, summary = checked_package(read_file(version))
    review_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(text("""
                INSERT INTO ml_dataset_infrastructure_review(id, organization_id, dataset_version_id, submitted_by,
                    profile_checksum, source_sha256, records_schema, summary)
                VALUES (:id, :org, :version, :user, :checksum, :sha, :schema, CAST(:summary AS jsonb))"""),
                {"id": review_id, "org": user.organization_id, "version": version_id, "user": user.id,
                 "checksum": version["profile_checksum"], "sha": version["file_sha256"], "schema": RECORDS_SCHEMA,
                 "summary": json.dumps(summary)})
    except DBAPIError as exc:
        raise _db_problem(exc) from exc
    append_audit(connection, user=user, action="ml.external_datasets.infrastructure_review.submit",
                 object_type="ml_external_dataset_version", object_id=version_id, result="success",
                 correlation_id=correlation_id, after_hash=version["profile_checksum"],
                 details={"review_id": str(review_id), "purpose": PURPOSE, "records": summary})
    return state(connection, user, version_id)


def decide(connection: Connection, user: AuthenticatedUser, version_id: UUID, decision: str, rationale: str,
           correlation_id: str) -> dict[str, Any]:
    _version(connection, version_id, user, lock=True)
    review = connection.execute(text("""
        SELECT id, profile_checksum FROM ml_dataset_infrastructure_review
         WHERE dataset_version_id = :id AND organization_id = :org AND status = 'pending' FOR UPDATE"""),
        {"id": version_id, "org": user.organization_id}).mappings().one_or_none()
    if review is None:
        raise _problem(409, "infrastructure_dataset.no_pending_review", "No pending infrastructure review",
                       "Submit the dataset version for infrastructure_model first")
    final = "pending"
    try:
        with connection.begin_nested():
            connection.execute(text("""
                INSERT INTO ml_dataset_infrastructure_decision(id, organization_id, review_id, dataset_version_id,
                    decided_by, decision, rationale, profile_checksum)
                VALUES (:id, :org, :review, :version, :user, :decision, :rationale, :checksum)"""),
                {"id": uuid4(), "org": user.organization_id, "review": review["id"], "version": version_id,
                 "user": user.id, "decision": decision, "rationale": rationale, "checksum": review["profile_checksum"]})
            if decision == "rejected":
                connection.execute(text("UPDATE ml_dataset_infrastructure_review SET status = 'rejected', decided_at = clock_timestamp() WHERE id = :id"),
                                   {"id": review["id"]})
                final = "rejected"
            else:
                approvals = connection.execute(text("""
                    SELECT count(DISTINCT decided_by) FROM ml_dataset_infrastructure_decision
                     WHERE review_id = :id AND decision = 'approved' AND profile_checksum = :checksum"""),
                    {"id": review["id"], "checksum": review["profile_checksum"]}).scalar_one()
                if approvals >= 2:
                    connection.execute(text("UPDATE ml_dataset_infrastructure_review SET status = 'approved', decided_at = clock_timestamp() WHERE id = :id"),
                                       {"id": review["id"]})
                    final = "approved"
    except DBAPIError as exc:
        raise _db_problem(exc) from exc
    append_audit(connection, user=user, action=f"ml.external_datasets.infrastructure_review.{decision}",
                 object_type="ml_external_dataset_version", object_id=version_id, result="success",
                 correlation_id=correlation_id, after_hash=review["profile_checksum"],
                 details={"review_id": str(review["id"]), "purpose": PURPOSE, "decision": decision, "status": final})
    return state(connection, user, version_id)


def revoke(connection: Connection, user: AuthenticatedUser, version_id: UUID, reason: str, correlation_id: str) -> dict[str, Any]:
    _version(connection, version_id, user, lock=True)
    review = connection.execute(text("""
        SELECT id FROM ml_dataset_infrastructure_review
         WHERE dataset_version_id = :id AND organization_id = :org AND status = 'approved' FOR UPDATE"""),
        {"id": version_id, "org": user.organization_id}).mappings().one_or_none()
    if review is None:
        raise _problem(409, "infrastructure_dataset.not_approved", "No approval to revoke",
                       "The dataset version has no approval for infrastructure_model")
    try:
        with connection.begin_nested():
            connection.execute(text("""
                UPDATE ml_dataset_infrastructure_review
                   SET status = 'revoked', revoked_at = clock_timestamp(), revoked_by = :user, revoke_reason = :reason
                 WHERE id = :id"""), {"id": review["id"], "user": user.id, "reason": reason})
    except DBAPIError as exc:
        raise _db_problem(exc) from exc
    append_audit(connection, user=user, action="ml.external_datasets.infrastructure_review.revoke",
                 object_type="ml_external_dataset_version", object_id=version_id, result="success",
                 correlation_id=correlation_id, details={"review_id": str(review["id"]), "purpose": PURPOSE})
    return state(connection, user, version_id)


def source_ref(version_id: UUID, sha: str) -> str:
    return f"external-dataset-version:{version_id};sha256:{sha}"


def create_import(user: AuthenticatedUser, version_id: UUID, model_name: str | None, correlation_id: str,
                  engine) -> dict[str, Any]:
    """A regular JSON import package built from the approved dataset version (validate/preview/commit follow)."""
    settings = get_settings()
    with engine.connect() as connection:
        version = _version(connection, version_id, user)
        active = connection.execute(text("SELECT ml_dataset_infrastructure_approval(:id, :org)"),
                                    {"id": version_id, "org": user.organization_id}).scalar_one()
    if active is None:
        raise not_approved()
    content = read_file(version)
    sections = parse_records(content)
    observed = datetime.now(UTC).isoformat()
    note = (f"Dataset version v{version['version_no']} (approved for {PURPOSE}, review {active}); "
            f"records schema {RECORDS_SCHEMA}")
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
                              model_description=f"Imported from an external dataset version approved for {PURPOSE}",
                              provenance=provenance)
    report = validate_envelope(envelope)
    if report["status"] != "valid":
        raise schema_invalid("the dataset no longer forms a valid import package")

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
                connection.execute(text("""
                    INSERT INTO import_job (id, organization_id, requested_by, format, original_filename,
                        stored_object_ref, content_sha256, size_bytes, status,
                        source_dataset_version_id, source_infrastructure_review_id, source_sha256)
                    VALUES (:id, :org, :user, 'json', :filename, :ref, :hash, :size, 'uploaded',
                        :version, :review, :sha)"""),
                    {"id": import_id, "org": user.organization_id, "user": user.id, "filename": filename,
                     "ref": str(import_id), "hash": content_hash, "size": size, "version": version_id,
                     "review": active, "sha": version["file_sha256"]})
            except DBAPIError as exc:
                problem = _db_problem(exc)
                if problem.code == "infrastructure_dataset.policy_violation":
                    raise not_approved() from exc
                raise problem from exc
            append_audit(connection, user=user, action="imports.from_dataset_version", object_type="import_job",
                         object_id=import_id, result="success", correlation_id=correlation_id,
                         details={"dataset_version_id": str(version_id), "review_id": str(active),
                                  "source_sha256": version["file_sha256"], "content_sha256": content_hash,
                                  "records": {k: len(v) for k, v in sections.items()}})
    except Exception:
        if temporary.exists():
            shutil.rmtree(temporary)
        if final_path.exists():
            shutil.rmtree(final_path)
        raise
    return {"import_id": import_id, "format": "json", "status": "uploaded", "size_bytes": size,
            "content_sha256": content_hash, "source_dataset_version_id": version_id, "source_review_id": active,
            "source_sha256": version["file_sha256"], "validate_url": f"/api/v1/imports/{import_id}/validate",
            "preview_url": f"/api/v1/imports/{import_id}/preview"}
