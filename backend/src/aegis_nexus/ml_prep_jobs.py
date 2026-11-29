"""V14.6b prepare-job API services (enqueue, list, read, cancel).

Data preparation only: a prepare job checks the checksum chain, splits by group
and fits train-only preprocessing in the worker. It never trains a model.

* Enqueue needs the worker flag and a valid split key ID (pinned in the job
  config, so it is covered by config_checksum), an approved and supported mapping, no
  eligibility blockers and an unchanged policy snapshot; migration 0012 repeats
  these rules and writes the audit event (identifiers, statuses and checksums only).
* Read models never expose lease tokens, worker identities or quarantine paths.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.external_training import (
    _version_exists,
    mapping_not_found,
    not_eligible,
    policy_snapshot,
    training_blockers,
)
from aegis_nexus.external_dataset_validation_jobs import json_document
from aegis_nexus.ml_prepare.pipeline import build_config, unsupported_reason
from aegis_nexus.problem import ProblemException

_COLUMNS = """
    id, dataset_version_id, mapping_id, status::text AS status, attempt, max_attempts,
    mapping_checksum, profile_checksum, policy_snapshot_checksum, asset_sha256, config_checksum,
    result, result_checksum, failure_code, requested_by, created_at, updated_at, started_at, finished_at
"""


def _problem(status: int, code: str, title: str, detail: str) -> ProblemException:
    return ProblemException(status=status, code=code, title=title, detail=detail)


def prep_job_not_found() -> ProblemException:
    return _problem(404, "ml.prep_job.not_found", "Prepare job not found", "The requested prepare job was not found")


def worker_disabled() -> ProblemException:
    return _problem(403, "ml.worker.disabled", "Preparation worker disabled",
                    "Data preparation is disabled on this installation (AEGIS_ML_WORKER_ENABLED=false)")


def worker_not_configured() -> ProblemException:
    return _problem(403, "ml.worker.disabled", "Preparation worker not configured",
                    "Data preparation is disabled on this installation: the split key ID "
                    "(AEGIS_ML_SPLIT_KEY_ID) is missing or invalid")


def _row(row: Any) -> dict[str, Any]:
    body = dict(row)
    for key in ("mapping_checksum", "profile_checksum", "policy_snapshot_checksum", "asset_sha256",
                "config_checksum", "result_checksum"):
        if body.get(key) is not None:
            body[key] = body[key].strip()
    if body.get("result") is not None:
        body["result"] = json_document(body["result"])
    body["kind"] = "prepare"
    return body


def read_prep_job(connection: Connection, user: AuthenticatedUser, job_id: UUID) -> dict[str, Any]:
    row = connection.execute(
        text(f"SELECT {_COLUMNS} FROM ml_training_prep_job WHERE id = :id AND organization_id = :org"),
        {"id": job_id, "org": user.organization_id},
    ).mappings().one_or_none()
    if row is None:
        raise prep_job_not_found()
    return _row(row)


def list_prep_jobs(connection: Connection, user: AuthenticatedUser, version_id: UUID, *,
                   status: str | None, limit: int, offset: int) -> dict[str, Any]:
    _version_exists(connection, version_id, user)
    where = "organization_id = :org AND dataset_version_id = :id"
    params: dict[str, Any] = {"org": user.organization_id, "id": version_id, "limit": limit, "offset": offset}
    if status is not None:
        where += " AND status = CAST(:status AS ml_prep_job_status)"
        params["status"] = status
    rows = connection.execute(
        text(f"SELECT {_COLUMNS} FROM ml_training_prep_job WHERE {where} "
             "ORDER BY created_at DESC, id LIMIT :limit OFFSET :offset"),
        params,
    ).mappings().all()
    total = connection.execute(text(f"SELECT count(*) FROM ml_training_prep_job WHERE {where}"), params).scalar_one()
    return {"items": [_row(row) for row in rows], "total": total, "limit": limit, "offset": offset}


def _sqlstate(exc: DBAPIError) -> str | None:
    return getattr(getattr(exc, "orig", None), "sqlstate", None)


def enqueue_prep_job(connection: Connection, user: AuthenticatedUser, settings: Any, *, version_id: UUID,
                     mapping_id: UUID, correlation_id: str) -> dict[str, Any]:
    if not settings.ml_worker_enabled:
        raise worker_disabled()
    key_id = settings.ml_split_key_id_value()
    if key_id is None:
        raise worker_not_configured()
    _version_exists(connection, version_id, user)
    mapping = connection.execute(
        text(
            """
            SELECT status::text AS status, mapping_checksum, policy_snapshot_checksum, mapping_document,
                   approval_mode
              FROM ml_feature_mapping
             WHERE id = :id AND organization_id = :org AND dataset_version_id = :version
            """
        ),
        {"id": mapping_id, "org": user.organization_id, "version": version_id},
    ).mappings().one_or_none()
    if mapping is None:
        raise mapping_not_found()
    mode = mapping["approval_mode"]
    if mode == "sole_holder":
        # Issue #93: a mapping of the holder of experimental_ml is prepared by the holder only.
        from aegis_nexus.experimental_training import audit_denied, holds_right, not_granted

        if not holds_right(connection, user):
            audit_denied(user, action="ml.external_training.prep_job.enqueue", object_type="ml_feature_mapping",
                         object_id=mapping_id, code="grant.not_held", correlation_id=correlation_id,
                         details={"dataset_version_id": str(version_id)})
            raise not_granted()
    if mapping["status"] != "approved":
        raise _problem(409, "ml.prep_job.mapping_not_approved", "Mapping not approved",
                       "Only an approved feature mapping can be prepared")
    if unsupported_reason(json_document(mapping["mapping_document"])) is not None:
        raise _problem(409, "ml.prep_job.mapping_unsupported", "Mapping not supported by V14.6b",
                       "V14.6b prepares group-split mappings with numeric, categorical or boolean features only")
    blockers = training_blockers(connection, version_id, user.organization_id, mode)
    if blockers:
        raise not_eligible(blockers)
    _, current_snapshot = policy_snapshot(connection, version_id, user.organization_id, mode)
    if mapping["policy_snapshot_checksum"] is None or current_snapshot != mapping["policy_snapshot_checksum"].strip():
        raise _problem(409, "ml.prep_job.policy_snapshot_stale", "Policy snapshot changed",
                       "The dataset governance state changed after the mapping was approved")
    config, config_checksum = build_config(
        mapping_checksum=mapping["mapping_checksum"].strip(), max_rows=settings.ml_worker_max_rows,
        timeout_seconds=settings.ml_worker_timeout_seconds, split_key_id=key_id,
    )
    try:
        with connection.begin_nested():
            job_id = connection.execute(
                text(
                    "SELECT ml_prep_job_enqueue(:org, :version, :mapping, :actor, :snapshot, "
                    "CAST(:config AS jsonb), :config_checksum, :correlation)"
                ),
                {"org": user.organization_id, "version": version_id, "mapping": mapping_id, "actor": user.id,
                 "snapshot": current_snapshot, "config": json.dumps(config), "config_checksum": config_checksum,
                 "correlation": correlation_id},
            ).scalar_one()
    except DBAPIError as exc:
        state = _sqlstate(exc)
        if state == "23505":
            raise _problem(409, "ml.prep_job.active_exists", "Prepare job already active",
                           "A queued or running prepare job already exists for this mapping") from exc
        if state == "42501":
            raise _problem(403, "auth.forbidden", "Permission denied", "The requested action is not permitted") from exc
        if state == "23514":
            raise _problem(409, "ml.prep_job.policy_violation", "Prepare job policy violation",
                           "The mapping or dataset version no longer satisfies the preparation policy") from exc
        raise
    return read_prep_job(connection, user, job_id)


def cancel_prep_job(connection: Connection, user: AuthenticatedUser, job_id: UUID, *,
                    correlation_id: str) -> dict[str, Any]:
    read_prep_job(connection, user, job_id)
    cancelled = connection.execute(
        text("SELECT ml_prep_job_cancel(:id, :org, :actor, :correlation)"),
        {"id": job_id, "org": user.organization_id, "actor": user.id, "correlation": correlation_id},
    ).scalar_one()
    if not cancelled:
        raise _problem(409, "ml.prep_job.not_cancellable", "Prepare job not cancellable",
                       "Only a queued prepare job can be cancelled")
    return read_prep_job(connection, user, job_id)
