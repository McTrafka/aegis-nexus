"""Issue #93: experimental training on an external dataset version under the holder of ``experimental_ml``.

Project Lead decision 2026-11-29: one stable account (aegisadmin on the first pilot) alone formulates the
feature mapping, starts the data preparation and the experimental training. The right is the separate
server-side grant ``dataset_use_grant`` (purpose ``experimental_ml``, migration 0017) bound to the account
id; other administrators do not inherit it and no username is compared in code. The database checks the
right, the data state and the switch again on every write (docs/experimental_training/DESIGN.md).

The result is ``experimental_external``: it is not a model of ``ml_model_version`` (CHECK synthetic_only),
it is not used by inference, simulation or risks. Responses and audit carry ids, codes, checksums and
aggregate metrics only, never dataset values.
"""

from __future__ import annotations

from decimal import Decimal
import json
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from aegis_nexus import canonical
from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.database import get_engine
from aegis_nexus.external_training import (
    _audit,
    _validated,
    _version_exists,
    experimental_training_enabled,
    json_document,
    mapping_not_found,
    not_eligible,
    policy_snapshot,
    read_mapping,
    training_blockers,
)
from aegis_nexus.ml_prepare.pipeline import unsupported_reason
from aegis_nexus.ml_prepare.train import ALGORITHM, build_train_config
from aegis_nexus.problem import ProblemException

PURPOSE = "experimental_ml"
MODE = "sole_holder"
VALIDATION_STATUS = "experimental_external"
LABEL = "Эксперимент · внешние данные · не проверено"

RUN_COLUMNS = """
    r.id, r.external_dataset_version_id, r.mapping_id, r.prep_job_id, r.status::text AS status,
    r.validation_status, r.algorithm, r.random_seed, r.hyperparameters::text AS hyperparameters,
    r.metrics::text AS metrics, r.artifact_checksum, r.result_checksum, r.config_checksum,
    r.mapping_checksum, r.policy_snapshot_checksum, r.asset_sha256, r.prep_result_checksum,
    r.attempt, r.max_attempts, r.failure_code, r.created_by, r.created_at, r.updated_at,
    r.started_at, r.completed_at, r.result::text AS result
"""


# ------------------------------------------------------------------- problems


def _problem(status: int, code: str, title: str, detail: str, **extra: Any) -> ProblemException:
    return ProblemException(status=status, code=code, title=title, detail=detail, extra=extra or None)


def not_granted() -> ProblemException:
    return _problem(403, "ml.experimental_training.not_granted", "Experimental training not permitted",
                    "Only the account holding the separate right experimental_ml may use this path")


def disabled() -> ProblemException:
    return _problem(503, "ml.experimental_training.disabled", "Experimental training disabled",
                    "Experimental training is disabled on this server (AEGIS_ML_EXTERNAL_TRAINING_ENABLED) "
                    "or in the database (operator switch)")


def run_not_found() -> ProblemException:
    return _problem(404, "ml.experimental_training.run_not_found", "Training run not found",
                    "The requested training run was not found")


def _sqlstate(exc: DBAPIError) -> str | None:
    return getattr(getattr(exc, "orig", None), "sqlstate", None)


# ---------------------------------------------------------------------- helpers


def holds_right(connection: Connection, user: AuthenticatedUser) -> bool:
    return bool(connection.execute(
        text("SELECT dataset_use_allowed(:user, :org, 'experimental_ml')"),
        {"user": user.id, "org": user.organization_id},
    ).scalar_one())


def audit_denied(user: AuthenticatedUser, *, action: str, object_type: str, object_id: UUID | None,
                 code: str, correlation_id: str, details: dict[str, Any] | None = None) -> None:
    """A refusal is audited in its own transaction: the refused request itself is rolled back."""
    with get_engine().begin() as connection:
        append_audit(connection, user=user, action=action, object_type=object_type, object_id=object_id,
                     result="denied", correlation_id=correlation_id,
                     details={"code": code, "purpose": PURPOSE, **(details or {})})


def _approved_holder_mapping(connection: Connection, user: AuthenticatedUser, version_id: UUID):
    return connection.execute(
        text(
            """
            SELECT id, version_no, mapping_checksum, policy_snapshot_checksum, created_by, mapping_document::text AS document
              FROM ml_feature_mapping
             WHERE organization_id = :org AND dataset_version_id = :v AND status = 'approved'
               AND approval_mode = 'sole_holder'
            """
        ),
        {"org": user.organization_id, "v": version_id},
    ).mappings().one_or_none()


def _latest_preparation(connection: Connection, mapping_id: UUID):
    return connection.execute(
        text(
            """
            SELECT id, status::text AS status, config_checksum, result_checksum
              FROM ml_training_prep_job WHERE mapping_id = :m
             ORDER BY created_at DESC, id DESC LIMIT 1
            """
        ),
        {"m": mapping_id},
    ).mappings().one_or_none()


# -------------------------------------------------------------------- readiness


def readiness(connection: Connection, user: AuthenticatedUser, version_id: UUID) -> dict[str, Any]:
    _version_exists(connection, version_id, user)
    granted = holds_right(connection, user)
    enabled = experimental_training_enabled(connection)
    blockers = training_blockers(connection, version_id, user.organization_id, MODE)
    mapping = _approved_holder_mapping(connection, user, version_id)
    preparation = _latest_preparation(connection, mapping["id"]) if mapping is not None else None
    prepared = preparation is not None and preparation["status"] == "succeeded"
    return {
        "dataset_version_id": version_id,
        "purpose": PURPOSE,
        "label": LABEL,
        "granted": granted,
        "experimental_training_enabled": enabled,
        "eligible": not blockers,
        "blockers": [{"code": code} for code in blockers],
        "approved_mapping_id": None if mapping is None else mapping["id"],
        "preparation_id": None if preparation is None else preparation["id"],
        "preparation_status": None if preparation is None else preparation["status"],
        "can_create_mapping": granted and not blockers and mapping is None,
        "can_prepare": granted and not blockers and mapping is not None and not prepared,
        "can_train": granted and enabled and not blockers and prepared,
    }


# ---------------------------------------------------------- mapping of the holder


def create_holder_mapping(connection: Connection, *, user: AuthenticatedUser, version_id: UUID,
                          payload: dict[str, Any], correlation_id: str) -> tuple[dict[str, Any], str]:
    """Create, submit and approve a mapping of the holder in one transaction (no second approver)."""
    _version_exists(connection, version_id, user)
    action = "ml.external_mapping.holder_approve"
    if not holds_right(connection, user):
        audit_denied(user, action=action, object_type="ml_external_dataset_version", object_id=version_id,
                     code="grant.not_held", correlation_id=correlation_id)
        raise not_granted()
    blockers = training_blockers(connection, version_id, user.organization_id, MODE)
    if blockers:
        audit_denied(user, action=action, object_type="ml_external_dataset_version", object_id=version_id,
                     code="dataset.not_eligible", correlation_id=correlation_id,
                     details={"blockers": blockers})
        raise not_eligible(blockers)
    if _approved_holder_mapping(connection, user, version_id) is not None or connection.execute(
        text("SELECT 1 FROM ml_feature_mapping WHERE organization_id = :o AND dataset_version_id = :v "
             "AND status IN ('approved', 'submitted')"),
        {"o": user.organization_id, "v": version_id},
    ).first() is not None:
        raise _problem(409, "ml.experimental_training.mapping_exists", "Mapping already exists",
                       "This dataset version already has an approved or submitted mapping")
    document, checksum = _validated(connection, version_id, payload)
    mapping_id = uuid4()
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('ml_feature_mapping:' || CAST(:v AS text), 0))"),
        {"v": version_id},
    )
    version_no = connection.execute(
        text("SELECT coalesce(max(version_no), 0) + 1 FROM ml_feature_mapping "
             "WHERE organization_id = :org AND dataset_version_id = :v"),
        {"org": user.organization_id, "v": version_id},
    ).scalar_one()
    snapshot, snapshot_checksum = policy_snapshot(connection, version_id, user.organization_id, MODE)
    try:
        with connection.begin_nested():
            connection.execute(
                text(
                    """
                    INSERT INTO ml_feature_mapping (
                        id, organization_id, dataset_version_id, version_no, feature_schema_version,
                        split_strategy, target_column, target_kind, positive_label, mapping_document,
                        mapping_checksum, profile_checksum, created_by, approval_mode
                    ) VALUES (
                        :id, :org, :v, :version_no, :fsv, :strategy, :target, :kind, :label,
                        CAST(:document AS jsonb), :checksum, :profile_checksum, :user_id, 'sole_holder'
                    )
                    """
                ),
                {"id": mapping_id, "org": user.organization_id, "v": version_id, "version_no": version_no,
                 "fsv": document["feature_schema_version"], "strategy": document["split"]["strategy"],
                 "target": document["target"]["column"], "kind": document["target"]["kind"],
                 "label": document["target"]["positive_label"],
                 "document": canonical.canonical_bytes(document).decode("utf-8"), "checksum": checksum,
                 "profile_checksum": document["profile_checksum"], "user_id": user.id},
            )
            connection.execute(
                text(
                    """
                    UPDATE ml_feature_mapping
                       SET status = 'submitted', submitted_by = :user_id, submitted_at = clock_timestamp(),
                           provenance_checksum = :provenance, policy_snapshot = CAST(:snapshot AS jsonb),
                           policy_snapshot_checksum = :snapshot_checksum,
                           row_version = row_version + 1, updated_at = clock_timestamp()
                     WHERE id = :id
                    """
                ),
                {"id": mapping_id, "user_id": user.id, "provenance": snapshot["provenance_checksum"],
                 "snapshot": json.dumps(snapshot, sort_keys=True), "snapshot_checksum": snapshot_checksum},
            )
            connection.execute(
                text("UPDATE ml_feature_mapping SET status = 'approved', holder_approved_by = :user_id, "
                     "decided_at = clock_timestamp(), updated_at = clock_timestamp() WHERE id = :id"),
                {"id": mapping_id, "user_id": user.id},
            )
    except DBAPIError as exc:
        state = _sqlstate(exc)
        if state == "42501":
            raise not_granted() from exc
        if state == "23505":
            raise _problem(409, "ml.experimental_training.mapping_exists", "Mapping already exists",
                           "Another mapping of this dataset version was approved concurrently") from exc
        if state == "23514":
            raise not_eligible(["policy.database_guard"]) from exc
        raise
    details = {"mapping_id": str(mapping_id), "dataset_version_id": str(version_id), "version_no": version_no,
               "approval_mode": MODE, "mapping_checksum": checksum, "policy_snapshot_checksum": snapshot_checksum}
    _audit(connection, user, "ml.external_mapping.create", mapping_id, correlation_id, after=checksum,
           details={**details, "status": "draft"})
    _audit(connection, user, "ml.external_mapping.submit", mapping_id, correlation_id, after=snapshot_checksum,
           details={**details, "status": "submitted"})
    _audit(connection, user, "ml.external_mapping.holder_approve", mapping_id, correlation_id, after=checksum,
           details={**details, "status": "approved", "purpose": PURPOSE})
    return read_mapping(connection, user, mapping_id)


# ------------------------------------------------------------------ training runs


def _metrics(value: str | None) -> dict[str, Any] | None:
    return None if value is None else json.loads(value)


def run_view(row) -> dict[str, Any]:
    result = None if row["result"] is None else json.loads(row["result"])
    return {
        "id": row["id"],
        "dataset_version_id": row["external_dataset_version_id"],
        "mapping_id": row["mapping_id"],
        "preparation_id": row["prep_job_id"],
        "status": row["status"],
        "validation_status": row["validation_status"],
        "label": LABEL,
        "algorithm": row["algorithm"],
        "seed": int(row["random_seed"]),
        "hyperparameters": json.loads(row["hyperparameters"]),
        "metrics": _metrics(row["metrics"]),
        "rows": None if result is None else result.get("rows"),
        "design_width": None if result is None else result.get("design_width"),
        "artifact_checksum": None if row["artifact_checksum"] is None else row["artifact_checksum"].strip(),
        "result_checksum": None if row["result_checksum"] is None else row["result_checksum"].strip(),
        "config_checksum": row["config_checksum"].strip(),
        "mapping_checksum": row["mapping_checksum"].strip(),
        "policy_snapshot_checksum": row["policy_snapshot_checksum"].strip(),
        "asset_sha256": row["asset_sha256"].strip(),
        "preparation_result_checksum": row["prep_result_checksum"].strip(),
        "attempt": row["attempt"],
        "max_attempts": row["max_attempts"],
        "failure_code": row["failure_code"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
    }


def read_run(connection: Connection, user: AuthenticatedUser, run_id: UUID) -> dict[str, Any]:
    row = connection.execute(
        text(f"SELECT {RUN_COLUMNS} FROM ml_training_run r WHERE r.id = :id AND r.organization_id = :org"),
        {"id": run_id, "org": user.organization_id},
    ).mappings().one_or_none()
    if row is None:
        raise run_not_found()
    return run_view(row)


def list_runs(connection: Connection, user: AuthenticatedUser, version_id: UUID, *, limit: int,
              offset: int) -> dict[str, Any]:
    _version_exists(connection, version_id, user)
    params = {"org": user.organization_id, "v": version_id, "limit": limit, "offset": offset}
    rows = connection.execute(
        text(f"SELECT {RUN_COLUMNS} FROM ml_training_run r WHERE r.organization_id = :org "
             "AND r.external_dataset_version_id = :v ORDER BY r.created_at DESC, r.id DESC LIMIT :limit OFFSET :offset"),
        params,
    ).mappings().all()
    total = connection.execute(
        text("SELECT count(*) FROM ml_training_run WHERE organization_id = :org AND external_dataset_version_id = :v"),
        params,
    ).scalar_one()
    return {"items": [run_view(row) for row in rows], "total": total, "limit": limit, "offset": offset}


def enqueue_run(connection: Connection, user: AuthenticatedUser, settings: Any, *, version_id: UUID,
                mapping_id: UUID, preparation_id: UUID, seed: int, alpha: Decimal,
                correlation_id: str) -> dict[str, Any]:
    action = "ml.external_training.run.create"

    def refuse(problem: ProblemException, code: str, **details: Any) -> ProblemException:
        audit_denied(user, action=action, object_type="ml_external_dataset_version", object_id=version_id,
                     code=code, correlation_id=correlation_id,
                     details={"mapping_id": str(mapping_id), "preparation_id": str(preparation_id), **details})
        return problem

    _version_exists(connection, version_id, user)
    if not settings.ml_external_training_enabled:
        raise refuse(disabled(), "switch.api_disabled")
    if not holds_right(connection, user):
        raise refuse(not_granted(), "grant.not_held")
    key_id = settings.ml_split_key_id_value()
    if key_id is None:
        raise refuse(_problem(503, "ml.experimental_training.worker_not_configured", "Worker not configured",
                              "The split key ID of the worker is not configured"), "worker.not_configured")
    if not experimental_training_enabled(connection):
        raise refuse(disabled(), "switch.database_disabled")
    blockers = training_blockers(connection, version_id, user.organization_id, MODE)
    if blockers:
        raise refuse(not_eligible(blockers), "dataset.not_eligible", blockers=blockers)
    mapping = _approved_holder_mapping(connection, user, version_id)
    if mapping is None or mapping["id"] != mapping_id:
        raise refuse(mapping_not_found(), "mapping.not_approved")
    if mapping["created_by"] != user.id:
        raise refuse(not_granted(), "mapping.other_holder")
    if unsupported_reason(json_document(mapping["document"])) is not None:
        raise refuse(_problem(409, "ml.experimental_training.mapping_unsupported", "Mapping not supported",
                              "Group-split mappings with numeric, categorical or boolean features only"),
                     "mapping.unsupported")
    prep = connection.execute(
        text("SELECT id, status::text AS status, config_checksum, result_checksum FROM ml_training_prep_job "
             "WHERE id = :id AND organization_id = :org AND mapping_id = :m"),
        {"id": preparation_id, "org": user.organization_id, "m": mapping_id},
    ).mappings().one_or_none()
    if prep is None or prep["status"] != "succeeded":
        raise refuse(_problem(409, "ml.experimental_training.preparation_required", "Preparation required",
                              "A succeeded preparation of the approved mapping is required"), "preparation.required")
    _, current_snapshot = policy_snapshot(connection, version_id, user.organization_id, MODE)
    if current_snapshot != mapping["policy_snapshot_checksum"].strip():
        raise refuse(_problem(409, "ml.experimental_training.policy_snapshot_stale", "Policy snapshot changed",
                              "The dataset governance state changed after the mapping was approved"),
                     "policy.snapshot_stale")
    config, config_checksum = build_train_config(
        mapping_checksum=mapping["mapping_checksum"].strip(), prep_config_checksum=prep["config_checksum"].strip(),
        prep_result_checksum=prep["result_checksum"].strip(), seed=seed, alpha=alpha, split_key_id=key_id,
    )
    try:
        with connection.begin_nested():
            run_id = connection.execute(
                text(
                    "SELECT ml_train_job_enqueue(:org, :v, :m, :p, :actor, :seed, CAST(:hyper AS jsonb), "
                    "CAST(:config AS jsonb), :checksum, :correlation)"
                ),
                {"org": user.organization_id, "v": version_id, "m": mapping_id, "p": preparation_id,
                 "actor": user.id, "seed": seed, "hyper": json.dumps({"alpha": str(alpha)}),
                 "config": json.dumps(config), "checksum": config_checksum, "correlation": correlation_id},
            ).scalar_one()
    except DBAPIError as exc:
        state = _sqlstate(exc)
        if state == "42501":
            raise refuse(not_granted(), "database.not_granted") from exc
        if state == "55000":
            raise refuse(disabled(), "database.disabled") from exc
        if state == "23505":
            raise refuse(_problem(409, "ml.experimental_training.active_exists", "Training run already active",
                                  "A queued or running training run already exists for this mapping"),
                         "run.active_exists") from exc
        if state in {"23514", "P0002"}:
            raise refuse(_problem(409, "ml.experimental_training.policy_violation", "Training policy violation",
                                  "The mapping, preparation or dataset version no longer satisfies the policy"),
                         "database.policy_violation") from exc
        raise
    return read_run(connection, user, run_id)


def algorithm() -> str:
    return ALGORITHM
