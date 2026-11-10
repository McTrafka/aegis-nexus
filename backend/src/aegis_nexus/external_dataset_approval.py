"""V14.5 governed review workflow for external dataset versions.

Transactions lock the version/submission row and rely on migration 0008 guards as
the final authority. Audit metadata contains identifiers, decisions and counts
only; reviewer rationale and dataset values never leave the review API.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.external_dataset_governance import _policy_problem
from aegis_nexus.external_dataset_validation_jobs import not_found
from aegis_nexus.problem import ProblemException


def _state_problem(exc: DBAPIError) -> ProblemException:
    state = getattr(getattr(exc, "orig", None), "sqlstate", None)
    if state == "23505":
        return ProblemException(status=409, code="ml.dataset.review.duplicate_vote", title="Duplicate review vote", detail="This reviewer has already voted on this dataset version")
    if state in {"23503"}:
        return not_found("version")
    if state in {"23514", "40001"}:
        return _policy_problem(exc)
    raise exc


def list_uploads(connection: Connection, user: AuthenticatedUser, *,
                 status: str | None, sort: str, limit: int, offset: int) -> tuple[list[Any], int]:
    order = "ASC" if sort == "oldest" else "DESC"
    where = "organization_id = :organization_id"
    params: dict[str, Any] = {"organization_id": user.organization_id, "limit": limit, "offset": offset}
    if status is not None:
        where += " AND status = CAST(:status AS ml_ingestion_status)"
        params["status"] = status
    rows = connection.execute(text(f"""
        SELECT id, original_filename, asset_format::text AS asset_format,
               declared_media_type, detected_media_type, byte_size, sha256,
               status::text AS status, created_at
          FROM ml_dataset_asset WHERE {where}
         ORDER BY created_at {order}, id {order} LIMIT :limit OFFSET :offset
    """), params).mappings().all()
    total = connection.execute(text(f"SELECT count(*) FROM ml_dataset_asset WHERE {where}"), params).scalar_one()
    return rows, total


def submit_review(connection: Connection, *, user: AuthenticatedUser, version_id: UUID,
                  correlation_id: str):
    version = connection.execute(text("""
        SELECT v.id, v.status::text AS status, v.created_by, v.normalized_checksum,
               p.checksum AS profile_checksum
          FROM ml_external_dataset_version v
          JOIN ml_dataset_profile p ON p.dataset_version_id = v.id
         WHERE v.id = :id AND v.organization_id = :organization_id
         FOR UPDATE OF v
    """), {"id": version_id, "organization_id": user.organization_id}).mappings().one_or_none()
    if version is None:
        raise not_found("version")
    if version["created_by"] != user.id:
        raise ProblemException(status=403, code="ml.dataset.review.submit_forbidden", title="Submission forbidden", detail="Only the dataset version creator may submit it for review")
    submission_id = uuid4()
    try:
        connection.execute(text("""
            INSERT INTO ml_dataset_review_submission(
                id, organization_id, dataset_version_id, submitted_by, profile_checksum
            ) VALUES (:id, :org, :version_id, :user_id, :checksum)
        """), {"id": submission_id, "org": user.organization_id, "version_id": version_id,
               "user_id": user.id, "checksum": version["profile_checksum"]})
        connection.execute(text("""
            UPDATE ml_external_dataset_version SET status = 'review_required'
             WHERE id = :id
        """), {"id": version_id})
    except DBAPIError as exc:
        raise _state_problem(exc) from exc
    append_audit(connection, user=user, action="ml.external_datasets.review.submit",
                 object_type="ml_external_dataset_version", object_id=version_id,
                 result="success", correlation_id=correlation_id,
                 after_hash=version["profile_checksum"],
                 details={"submission_id": str(submission_id), "status": "review_required"})
    return review_history(connection, user, version_id)


def review_history(connection: Connection, user: AuthenticatedUser, version_id: UUID):
    owned = connection.execute(text("""
        SELECT 1 FROM ml_external_dataset_version
         WHERE id = :id AND organization_id = :org
    """), {"id": version_id, "org": user.organization_id}).one_or_none()
    if owned is None:
        raise not_found("version")
    submission = connection.execute(text("""
        SELECT id, dataset_version_id, submitted_by, profile_checksum, status,
               submitted_at, decided_at
          FROM ml_dataset_review_submission
         WHERE dataset_version_id = :id AND organization_id = :org
    """), {"id": version_id, "org": user.organization_id}).mappings().one_or_none()
    if submission is None:
        return {"submission": None, "decisions": []}
    decisions = connection.execute(text("""
        SELECT id, decision::text AS decision, decided_by, decided_at,
               profile_checksum
          FROM ml_dataset_approval
         WHERE review_submission_id = :id AND organization_id = :org
         ORDER BY decided_at, id
    """), {"id": submission["id"], "org": user.organization_id}).mappings().all()
    return {"submission": dict(submission), "decisions": [dict(row) for row in decisions]}


def decide_review(connection: Connection, *, user: AuthenticatedUser, version_id: UUID,
                  decision: str, rationale: str, correlation_id: str):
    row = connection.execute(text("""
        SELECT v.id, v.status::text AS version_status, s.id AS submission_id,
               s.submitted_by, s.profile_checksum
          FROM ml_external_dataset_version v
          JOIN ml_dataset_review_submission s ON s.dataset_version_id = v.id
         WHERE v.id = :id AND v.organization_id = :org
         FOR UPDATE OF v, s
    """), {"id": version_id, "org": user.organization_id}).mappings().one_or_none()
    if row is None:
        raise not_found("version")
    vote_id = uuid4()
    try:
        connection.execute(text("""
            INSERT INTO ml_dataset_approval(
                id, dataset_version_id, decision, submitted_by, decided_by,
                rationale, profile_checksum, review_submission_id, organization_id
            ) VALUES (
                :id, :version_id, CAST(:decision AS ml_approval_decision),
                :submitted_by, :decided_by, :rationale, :checksum, :submission_id, :org
            )
        """), {"id": vote_id, "version_id": version_id, "decision": decision,
               "submitted_by": row["submitted_by"], "decided_by": user.id,
               "rationale": rationale, "checksum": row["profile_checksum"],
               "submission_id": row["submission_id"], "org": user.organization_id})
        if decision == "rejected":
            connection.execute(text("""
                UPDATE ml_external_dataset_version
                   SET status = 'rejected', approved_at = NULL WHERE id = :id
            """), {"id": version_id})
            connection.execute(text("""
                UPDATE ml_dataset_review_submission
                   SET status = 'rejected', decided_at = clock_timestamp()
                 WHERE id = :id
            """), {"id": row["submission_id"]})
            final_status = "rejected"
        else:
            approvals = connection.execute(text("""
                SELECT count(DISTINCT decided_by) FROM ml_dataset_approval
                 WHERE review_submission_id = :id AND decision = 'approved'
                   AND profile_checksum = :checksum
            """), {"id": row["submission_id"], "checksum": row["profile_checksum"]}).scalar_one()
            final_status = "review_required"
            if approvals >= 2:
                connection.execute(text("""
                    UPDATE ml_external_dataset_version
                       SET status = 'approved', approved_at = clock_timestamp() WHERE id = :id
                """), {"id": version_id})
                connection.execute(text("""
                    UPDATE ml_dataset_review_submission
                       SET status = 'approved', decided_at = clock_timestamp()
                     WHERE id = :id
                """), {"id": row["submission_id"]})
                final_status = "approved"
    except DBAPIError as exc:
        raise _state_problem(exc) from exc
    append_audit(connection, user=user, action=f"ml.external_datasets.review.{decision}",
                 object_type="ml_external_dataset_version", object_id=version_id,
                 result="success", correlation_id=correlation_id,
                 after_hash=row["profile_checksum"],
                 details={"submission_id": str(row["submission_id"]), "decision": decision,
                          "status": final_status})
    return review_history(connection, user, version_id)

