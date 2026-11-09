"""Finding resolutions and provenance for external dataset versions (V14.4).

Policy enforcement lives in the database (migration 0007); this module maps
requests onto it and translates policy violations into problem responses.
Audit events carry identifiers and codes only, never rationales or values.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.external_dataset_validation_jobs import json_document, not_found
from aegis_nexus.problem import ProblemException


LAWFUL_BASES = (
    "consent",
    "contract",
    "legal_obligation",
    "vital_interests",
    "public_task",
    "legitimate_interests",
    "no_personal_data",
)
PERMITTED_PURPOSES = (
    "cyber_risk_modelling",
    "model_training",
    "model_validation",
    "reporting",
    "research",
)

_POLICY_VIOLATION = "23514"  # check_violation raised by the 0007 guards


def _policy_problem(exc: DBAPIError) -> ProblemException:
    diagnostic = getattr(getattr(exc, "orig", None), "diag", None)
    message = getattr(diagnostic, "message_primary", None) or "The request violates the dataset policy"
    # Guard messages are authored in migration 0007 and contain no data values.
    return ProblemException(
        status=409,
        code="ml.dataset.policy_violation",
        title="Dataset policy violation",
        detail=message[:300],
    )


def _sqlstate(exc: DBAPIError) -> str | None:
    return getattr(getattr(exc, "orig", None), "sqlstate", None)


def _translate(exc: DBAPIError, *, duplicate: ProblemException, missing: str) -> ProblemException | None:
    state = _sqlstate(exc)
    if state == _POLICY_VIOLATION:
        return _policy_problem(exc)
    if state == "23505":
        return duplicate
    if state == "23503":
        return not_found(missing)
    return None


def lock_version(connection: Connection, version_id: UUID, user: AuthenticatedUser):
    row = connection.execute(
        text(
            """
            SELECT id, status::text AS status
            FROM ml_external_dataset_version
            WHERE id = :id AND organization_id = :organization_id
            FOR UPDATE
            """
        ),
        {"id": version_id, "organization_id": user.organization_id},
    ).mappings().one_or_none()
    if row is None:
        raise not_found("version")
    return row


def resolve_finding(
    connection: Connection,
    *,
    user: AuthenticatedUser,
    version_id: UUID,
    finding_id: UUID,
    decision: str,
    rationale: str,
    correlation_id: str,
) -> None:
    lock_version(connection, version_id, user)
    finding = connection.execute(
        text(
            """
            SELECT id, finding_type, location_document
            FROM ml_data_finding
            WHERE id = :id AND dataset_version_id = :version_id
            """
        ),
        {"id": finding_id, "version_id": version_id},
    ).mappings().one_or_none()
    if finding is None:
        raise not_found("finding")
    try:
        with connection.begin_nested():
            connection.execute(
                text(
                    """
                    INSERT INTO ml_data_finding_resolution (
                        id, organization_id, finding_id, decision, rationale, decided_by
                    ) VALUES (
                        :id, :organization_id, :finding_id, :decision, :rationale, :decided_by
                    )
                    """
                ),
                {
                    "id": uuid4(),
                    "organization_id": user.organization_id,
                    "finding_id": finding_id,
                    "decision": decision,
                    "rationale": rationale,
                    "decided_by": user.id,
                },
            )
    except DBAPIError as exc:
        problem = _translate(
            exc,
            duplicate=ProblemException(
                status=409,
                code="ml.dataset.finding_already_resolved",
                title="Finding already resolved",
                detail="This finding already has a recorded resolution",
            ),
            missing="finding",
        )
        if problem is None:
            raise
        raise problem from exc
    append_audit(
        connection,
        user=user,
        action="ml.external_datasets.finding.resolve",
        object_type="ml_data_finding",
        object_id=finding_id,
        result="success",
        correlation_id=correlation_id,
        details={
            "dataset_version_id": str(version_id),
            "code": json_document(finding["location_document"]).get("code"),
            "finding_type": finding["finding_type"],
            "decision": decision,
        },
    )


PROVENANCE_COLUMNS = """
    source_owner, source_uri, lawful_basis, permitted_purpose, license_or_terms,
    contains_personal_data, retention_until, recorded_by, recorded_at
"""


def provenance_row(connection: Connection, version_id: UUID, user: AuthenticatedUser):
    owned = connection.execute(
        text("SELECT 1 FROM ml_external_dataset_version WHERE id = :id AND organization_id = :org"),
        {"id": version_id, "org": user.organization_id},
    ).one_or_none()
    if owned is None:
        raise not_found("version")
    return connection.execute(
        text(f"SELECT {PROVENANCE_COLUMNS} FROM ml_dataset_provenance WHERE dataset_version_id = :id"),
        {"id": version_id},
    ).mappings().one_or_none()


def provenance_document(row) -> dict[str, Any]:
    return {
        "source_owner": row["source_owner"],
        "source_uri": row["source_uri"],
        "lawful_basis": row["lawful_basis"],
        "permitted_purposes": [item for item in row["permitted_purpose"].split(",") if item],
        "license_or_terms": row["license_or_terms"],
        "contains_personal_data": row["contains_personal_data"],
        "retention_until": row["retention_until"],
        "recorded_by": row["recorded_by"],
        "recorded_at": row["recorded_at"],
    }


def record_provenance(
    connection: Connection,
    *,
    user: AuthenticatedUser,
    version_id: UUID,
    source_owner: str,
    source_uri: str | None,
    lawful_basis: str,
    permitted_purposes: list[str],
    license_or_terms: str,
    contains_personal_data: bool,
    retention_until: date | None,
    correlation_id: str,
):
    lock_version(connection, version_id, user)
    try:
        with connection.begin_nested():
            connection.execute(
                text(
                    """
                    INSERT INTO ml_dataset_provenance (
                        dataset_version_id, source_owner, source_uri, lawful_basis,
                        permitted_purpose, license_or_terms, contains_personal_data,
                        retention_until, recorded_by
                    ) VALUES (
                        :version_id, :source_owner, :source_uri, :lawful_basis,
                        :permitted_purpose, :license_or_terms, :contains_personal_data,
                        :retention_until, :recorded_by
                    )
                    """
                ),
                {
                    "version_id": version_id,
                    "source_owner": source_owner,
                    "source_uri": source_uri,
                    "lawful_basis": lawful_basis,
                    "permitted_purpose": ",".join(sorted(set(permitted_purposes))),
                    "license_or_terms": license_or_terms,
                    "contains_personal_data": contains_personal_data,
                    "retention_until": retention_until,
                    "recorded_by": user.id,
                },
            )
    except DBAPIError as exc:
        problem = _translate(
            exc,
            duplicate=ProblemException(
                status=409,
                code="ml.dataset.provenance_exists",
                title="Provenance already recorded",
                detail="Provenance is immutable once recorded; profile a new dataset version to change it",
            ),
            missing="version",
        )
        if problem is None:
            raise
        raise problem from exc
    append_audit(
        connection,
        user=user,
        action="ml.external_datasets.provenance.record",
        object_type="ml_external_dataset_version",
        object_id=version_id,
        result="success",
        correlation_id=correlation_id,
        details={
            "lawful_basis": lawful_basis,
            "permitted_purposes": sorted(set(permitted_purposes)),
            "contains_personal_data": contains_personal_data,
            "retention_set": retention_until is not None,
        },
    )
    return connection.execute(
        text(f"SELECT {PROVENANCE_COLUMNS} FROM ml_dataset_provenance WHERE dataset_version_id = :id"),
        {"id": version_id},
    ).mappings().one()
