"""V14.6a external training eligibility and governed feature mappings.

Scope: eligibility and mapping only. External training, workers, models,
inference and publication do not exist in V14.6a; migration 0009 refuses every
``ml_training_run`` write.

* ``ml_external_training_blockers()`` (migration 0009) is the single source of
  truth for eligibility; this module never re-implements it.
* Mapping validation reads profile metadata and findings from PostgreSQL only.
  The quarantined file is never opened here.
* The database repeats the structural, privacy and voting rules as the final
  authority; this module reports them first with JSON pointers.
* Audit details carry identifiers, statuses, version numbers, checksums and
  codes only - never column values, category labels, rationales or provenance
  text.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from aegis_nexus import canonical
from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.external_dataset_validation_jobs import json_document, not_found
from aegis_nexus.problem import ProblemException


RULE_VERSION = "v14.6a-1"
APPROVALS_REQUIRED = 2
MAX_FEATURES = 32

FEATURE_ROLES = ("feature", "target", "identifier", "group", "time", "ignore")
FEATURE_TYPES = ("numeric", "categorical", "boolean", "datetime")
# Mapping type -> profiled inferred types it can be read from.
TYPE_COMPATIBILITY = {
    "numeric": {"integer", "number"},
    "categorical": {"string", "integer", "boolean"},
    "boolean": {"boolean"},
    "datetime": {"date", "datetime"},
}
TARGET_INFERRED_TYPES = {"binary": {"integer", "boolean", "string"}, "continuous": {"integer", "number"}}
# Experimental threshold (Project Lead decision 6): features and the target may not be
# missing in more than half of the profiled rows.
MAX_MISSING_RATIO = 0.5
# Roles allowed per training class (design addendum section 2.2).
ALLOWED_ROLES = {
    "secret": {"ignore"},
    "restricted": {"ignore", "identifier", "group"},
    "personal": {"ignore", "identifier", "group"},
    "leakage": {"ignore", "identifier", "group"},
    "none": set(FEATURE_ROLES),
}
# Quality findings that make a column unusable as feature or target.
UNUSABLE_QUALITY_CODES = {"quality.missing_all", "quality.constant_column", "quality.mixed_types"}
PRIVACY_FINDING_TYPES = {"secret", "personal_data", "target_leakage"}
SPLIT_TIME_STRATEGIES = {"group_time", "time"}


# ------------------------------------------------------------------- problems


def mapping_not_found() -> ProblemException:
    return ProblemException(
        status=404,
        code="ml.external_mapping.not_found",
        title="Feature mapping not found",
        detail="The requested feature mapping was not found",
    )


def not_eligible(reasons: list[str]) -> ProblemException:
    return ProblemException(
        status=409,
        code="ml.external_training.not_eligible",
        title="Dataset version not eligible",
        detail="The dataset version is not eligible for external training",
        extra={"blockers": [{"code": reason} for reason in reasons]},
    )


def invalid_mapping(violations: list[dict[str, str]]) -> ProblemException:
    return ProblemException(
        status=422,
        code="ml.external_mapping.invalid",
        title="Feature mapping is invalid",
        detail="The feature mapping violates the mapping policy",
        extra={"violations": violations},
    )


def _state(code: str, title: str, detail: str, status: int = 409) -> ProblemException:
    return ProblemException(status=status, code=code, title=title, detail=detail)


def _sqlstate(exc: DBAPIError) -> str | None:
    return getattr(getattr(exc, "orig", None), "sqlstate", None)


def _db_problem(exc: DBAPIError, *, unique: ProblemException) -> ProblemException:
    state = _sqlstate(exc)
    if state == "23505":
        return unique
    if state in {"40001", "23514", "42501"}:
        diagnostic = getattr(getattr(exc, "orig", None), "diag", None)
        message = getattr(diagnostic, "message_primary", None) or "The request violates the mapping policy"
        # Guard messages are authored in migration 0009 and contain no data values.
        return _state("ml.external_mapping.policy_violation", "Feature mapping policy violation", message[:300])
    if state == "23503":
        return mapping_not_found()
    raise exc


# -------------------------------------------------------------- precondition


def mapping_etag(row) -> str:
    value = canonical.digest(
        canonical.MAPPING_ETAG_DOMAIN,
        {
            "id": row["id"],
            "mapping_checksum": row["mapping_checksum"].strip(),
            "row_version": int(row["row_version"]),
            "status": row["status"],
        },
    )
    return f'"{value}"'


def require_if_match(if_match: str | None, current: str) -> None:
    if not if_match:
        raise ProblemException(
            status=428,
            code="resource.precondition_required",
            title="Precondition required",
            detail="If-Match with the current ETag is required",
        )
    candidates = {item.strip() for item in if_match.split(",")}
    if current not in candidates and f"W/{current}" not in candidates:
        raise ProblemException(
            status=412,
            code="resource.precondition_failed",
            title="Precondition failed",
            detail="The feature mapping was changed; reload it and retry",
            extra={"current_etag": current},
        )


# ------------------------------------------------------------------ eligibility


def _version_exists(connection: Connection, version_id: UUID, user: AuthenticatedUser) -> None:
    owned = connection.execute(
        text("SELECT 1 FROM ml_external_dataset_version WHERE id = :id AND organization_id = :org"),
        {"id": version_id, "org": user.organization_id},
    ).one_or_none()
    if owned is None:
        raise not_found("version")


def training_blockers(connection: Connection, version_id: UUID, organization_id: UUID,
                      mode: str = "two_person") -> list[str]:
    """Blockers of the approval mode (0017): two_person = 0009 rules, sole_holder = without the dataset approval."""
    rows = connection.execute(
        text("SELECT DISTINCT reason FROM ml_mode_training_blockers(:id, :org, :mode) ORDER BY reason"),
        {"id": version_id, "org": organization_id, "mode": mode},
    ).scalars().all()
    return list(rows)


def experimental_training_enabled(connection: Connection) -> bool:
    """Both stages of the flag (issue #93): the setting of this process and the database switch."""
    from aegis_nexus.settings import get_settings

    if not get_settings().ml_external_training_enabled:
        return False
    return bool(connection.execute(text("SELECT ml_external_training_enabled()")).scalar_one())


def eligibility(connection: Connection, user: AuthenticatedUser, version_id: UUID) -> dict[str, Any]:
    _version_exists(connection, version_id, user)
    blockers = training_blockers(connection, version_id, user.organization_id)
    approved = connection.execute(
        text(
            """
            SELECT id, version_no, mapping_checksum, policy_snapshot_checksum, policy_snapshot::text AS snapshot
              FROM ml_feature_mapping
             WHERE organization_id = :org AND dataset_version_id = :id AND status = 'approved'
               AND approval_mode = 'two_person'
            """
        ),
        {"id": version_id, "org": user.organization_id},
    ).mappings().one_or_none()
    approved_mapping = None
    if approved is not None:
        snapshot_valid = False
        if not blockers:
            current = policy_snapshot(connection, version_id, user.organization_id)
            snapshot_valid = current[1] == approved["policy_snapshot_checksum"].strip()
        approved_mapping = {
            "id": approved["id"],
            "version_no": approved["version_no"],
            "mapping_checksum": approved["mapping_checksum"].strip(),
            "policy_snapshot_checksum": approved["policy_snapshot_checksum"].strip(),
            "snapshot_valid": snapshot_valid,
        }
    return {
        "dataset_version_id": version_id,
        "evaluated_at": datetime.now(timezone.utc),
        "rule_version": RULE_VERSION,
        "eligible": not blockers,
        "blockers": [{"code": reason} for reason in blockers],
        "approved_mapping": approved_mapping,
        "training_enabled": False,
        "experimental_training_enabled": experimental_training_enabled(connection),
    }


# ------------------------------------------------------- provenance and policy


def _provenance_digest(version_id: UUID, row: Mapping[str, Any]) -> str:
    return canonical.digest(
        canonical.PROVENANCE_DOMAIN,
        {
            "contains_personal_data": bool(row["contains_personal_data"]),
            "dataset_version_id": version_id,
            "lawful_basis": row["lawful_basis"],
            "license_or_terms": row["license_or_terms"],
            "permitted_purposes": frozenset(item for item in row["permitted_purpose"].split(",") if item),
            "recorded_at": row["recorded_at"],
            "recorded_by": row["recorded_by"],
            "retention_until": row["retention_until"],
            "source_owner": row["source_owner"],
            "source_uri": row["source_uri"],
        },
    )


def provenance_checksum(connection: Connection, version_id: UUID) -> str | None:
    row = connection.execute(
        text(
            """
            SELECT source_owner, source_uri, lawful_basis, permitted_purpose, license_or_terms,
                   contains_personal_data, retention_until, recorded_by, recorded_at
              FROM ml_dataset_provenance WHERE dataset_version_id = :id
            """
        ),
        {"id": version_id},
    ).mappings().one_or_none()
    return None if row is None else _provenance_digest(version_id, row)


def _snapshot(
    version_id: UUID, *, version_status: str, asset_sha256: str, profile_checksum: str,
    detector_ruleset: Any, submission_id: Any, approvals: list[Mapping[str, Any]],
    overrides: list[Mapping[str, Any]], blockers: list[str], provenance: str | None,
) -> tuple[dict[str, Any], str]:
    snapshot = {
        "approval_ids": frozenset(str(row["id"]) for row in approvals),
        "approvers": frozenset(str(row["decided_by"]) for row in approvals),
        "asset_sha256": asset_sha256.strip(),
        "blockers": frozenset(blockers),
        "dataset_version_id": version_id,
        "detector_ruleset": detector_ruleset,
        "false_positive_overrides": [
            {"code": row["code"], "column": row["column"], "finding_id": str(row["finding_id"])} for row in overrides
        ],
        "profile_checksum": profile_checksum.strip(),
        "provenance_checksum": provenance,
        "review_submission_id": None if submission_id is None else str(submission_id),
        "rule_version": RULE_VERSION,
        "version_status": version_status,
    }
    checksum = canonical.digest(canonical.POLICY_SNAPSHOT_DOMAIN, snapshot)
    return json.loads(canonical.canonical_bytes(snapshot)), checksum


def policy_snapshot(connection: Connection, version_id: UUID, organization_id: UUID,
                    mode: str = "two_person") -> tuple[dict[str, Any], str]:
    """Snapshot of the dataset governance state a mapping decision relies on (read by aegis_app)."""
    version = connection.execute(
        text(
            """
            SELECT d.status::text AS status, a.sha256, p.checksum AS profile_checksum, p.summary,
                   s.id AS submission_id
              FROM ml_external_dataset_version d
              JOIN ml_dataset_asset a ON a.id = d.asset_id
              JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
              LEFT JOIN ml_dataset_review_submission s ON s.dataset_version_id = d.id
             WHERE d.id = :id AND d.organization_id = :org
            """
        ),
        {"id": version_id, "org": organization_id},
    ).mappings().one()
    approvals = connection.execute(
        text(
            """
            SELECT id, decided_by FROM ml_dataset_approval
             WHERE review_submission_id = :submission AND decision = 'approved'
            """
        ),
        {"submission": version["submission_id"]},
    ).mappings().all()
    overrides = connection.execute(
        text(
            """
            SELECT f.id AS finding_id, f.location_document->>'code' AS code, f.column_name AS column
              FROM ml_data_finding f
             WHERE f.dataset_version_id = :id
               AND f.finding_type IN ('secret', 'personal_data', 'target_leakage', 'schema')
               AND ml_finding_verified_false_positive(f.id)
             ORDER BY f.id
            """
        ),
        {"id": version_id},
    ).mappings().all()
    return _snapshot(
        version_id, version_status=version["status"], asset_sha256=version["sha256"],
        profile_checksum=version["profile_checksum"],
        detector_ruleset=json_document(version["summary"]).get("detector_ruleset"),
        submission_id=version["submission_id"], approvals=list(approvals), overrides=list(overrides),
        blockers=training_blockers(connection, version_id, organization_id, mode),
        provenance=provenance_checksum(connection, version_id),
    )


def policy_snapshot_from_input(version_id: UUID, policy: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    """The same snapshot recomputed from the ``policy`` part of ml_prep_job_input (aegis_worker).

    JSON carries UUIDs and dates as strings (canonically identical); the provenance
    timestamp is parsed back so canonical encoding normalizes it to UTC as above.
    """
    provenance = policy.get("provenance")
    provenance_digest = None
    if provenance is not None:
        provenance_digest = _provenance_digest(
            version_id, {**provenance, "recorded_at": datetime.fromisoformat(provenance["recorded_at"])},
        )
    return _snapshot(
        version_id, version_status=policy["version_status"], asset_sha256=policy["asset_sha256"],
        profile_checksum=policy["profile_checksum"], detector_ruleset=policy.get("detector_ruleset"),
        submission_id=policy.get("review_submission_id"), approvals=list(policy.get("approvals") or []),
        overrides=list(policy.get("false_positive_overrides") or []), blockers=list(policy.get("blockers") or []),
        provenance=provenance_digest,
    )


# ------------------------------------------------------------- profile context


def _profile_context(connection: Connection, version_id: UUID) -> dict[str, Any]:
    version = connection.execute(
        text(
            """
            SELECT d.target_column, p.checksum AS profile_checksum, p.summary
              FROM ml_external_dataset_version d
              JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
             WHERE d.id = :id
            """
        ),
        {"id": version_id},
    ).mappings().one()
    stats = {int(item["ordinal_no"]): item for item in json_document(version["summary"]).get("columns", [])}
    columns = {}
    for row in connection.execute(
        text(
            """
            SELECT ordinal_no, source_name, normalized_name, inferred_type,
                   ml_column_training_class(dataset_version_id, normalized_name) AS training_class
              FROM ml_dataset_column WHERE dataset_version_id = :id ORDER BY ordinal_no
            """
        ),
        {"id": version_id},
    ).mappings():
        column_stats = stats.get(row["ordinal_no"], {})
        columns[row["normalized_name"]] = {
            **dict(row),
            "distinct": int(column_stats.get("distinct_count_lower_bound", 0)),
            "distinct_capped": bool(column_stats.get("distinct_count_capped", False)),
            "missing_ratio": float(column_stats.get("missing_ratio", 0.0)),
            "codes": set(),
        }
    by_source = {column["source_name"]: name for name, column in columns.items()}
    dataset_codes: set[str] = set()
    leakage_open = False
    for finding in connection.execute(
        text(
            """
            SELECT f.finding_type, f.column_name, f.location_document->>'code' AS code,
                   ml_finding_verified_false_positive(f.id) AS false_positive
              FROM ml_data_finding f WHERE f.dataset_version_id = :id
            """
        ),
        {"id": version_id},
    ).mappings():
        if finding["false_positive"]:
            continue
        code = finding["code"] or ""
        if finding["finding_type"] == "target_leakage":
            leakage_open = True
        column = finding["column_name"]
        name = column if column in columns else by_source.get(column)
        if name is None:
            dataset_codes.add(code)
        else:
            columns[name]["codes"].add(code)
    target = version["target_column"]
    if target is not None and target not in columns:
        target = by_source.get(target)
    return {
        "columns": columns,
        "target": target,
        "profile_checksum": version["profile_checksum"].strip(),
        "dataset_codes": dataset_codes,
        "leakage_open": leakage_open,
    }


# ------------------------------------------------------------------ validation


def build_document(payload: dict[str, Any], context: dict[str, Any], version_id: UUID) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Validate a mapping request against the profile and return the canonical document."""
    violations: list[dict[str, str]] = []

    def fail(pointer: str, code: str) -> None:
        violations.append({"pointer": pointer, "code": code})

    columns = context["columns"]
    seen: dict[str, int] = {}
    entries = payload["columns"]
    for index, entry in enumerate(entries):
        pointer = f"/columns/{index}"
        name = entry["column"]
        if name not in columns:
            fail(f"{pointer}/column", "mapping.column_unknown")
            continue
        if name in seen:
            fail(f"{pointer}/column", "mapping.column_duplicate")
            continue
        seen[name] = index
        profile = columns[name]
        role = entry["role"]
        feature_type = entry.get("feature_type")
        transform = entry.get("transform")
        if role not in ALLOWED_ROLES[profile["training_class"]] or (
            role == "target" and profile["training_class"] != "none"
        ):
            fail(f"{pointer}/role", "mapping.sensitive_column_role")
        if role == "feature":
            if feature_type not in {"numeric", "categorical", "boolean"}:
                fail(f"{pointer}/feature_type", "mapping.feature_type_required")
            elif profile["inferred_type"] not in TYPE_COMPATIBILITY[feature_type]:
                fail(f"{pointer}/feature_type", "mapping.type_incompatible")
            if transform is None:
                fail(f"{pointer}/transform", "mapping.transform_required")
            elif feature_type in FEATURE_TYPES and transform["kind"] != feature_type:
                fail(f"{pointer}/transform", "mapping.transform_mismatch")
            if profile["codes"] & UNUSABLE_QUALITY_CODES:
                fail(pointer, "mapping.quality_column_unusable")
            if (
                feature_type == "numeric"
                and transform is not None
                and transform.get("outliers") == "none"
                and "quality.out_of_range" in profile["codes"]
            ):
                fail(f"{pointer}/transform/outliers", "mapping.outlier_strategy_required")
        elif role == "time":
            if feature_type != "datetime":
                fail(f"{pointer}/feature_type", "mapping.feature_type_required")
            elif profile["inferred_type"] not in TYPE_COMPATIBILITY["datetime"]:
                fail(f"{pointer}/feature_type", "mapping.type_incompatible")
            if transform is not None:
                fail(f"{pointer}/transform", "mapping.transform_not_allowed")
        else:
            if feature_type is not None:
                fail(f"{pointer}/feature_type", "mapping.feature_type_not_allowed")
            if transform is not None:
                fail(f"{pointer}/transform", "mapping.transform_not_allowed")
            if role == "target":
                if profile["codes"] & UNUSABLE_QUALITY_CODES:
                    fail(pointer, "mapping.quality_column_unusable")
                kind = payload["target"]["kind"]
                if profile["inferred_type"] not in TARGET_INFERRED_TYPES[kind]:
                    fail(pointer, "mapping.target_type_incompatible")
                elif kind == "binary" and (profile["distinct"] != 2 or profile["distinct_capped"]):
                    fail(pointer, "mapping.target_not_binary")
                elif kind == "continuous" and profile["distinct"] <= 2 and not profile["distinct_capped"]:
                    fail(pointer, "mapping.target_not_continuous")
        if role in {"feature", "target"} and profile.get("missing_ratio", 0.0) > MAX_MISSING_RATIO:
            fail(pointer, "mapping.missing_ratio_excessive")
    for name in columns:
        if name not in seen:
            fail("/columns", "mapping.column_missing")
            break

    roles = [entry["role"] for entry in entries]
    if roles.count("target") != 1:
        fail("/columns", "mapping.target_count")
    if not 1 <= roles.count("feature") <= MAX_FEATURES:
        fail("/columns", "mapping.feature_count")
    if roles.count("group") > 1:
        fail("/columns", "mapping.group_count")
    if roles.count("time") > 1:
        fail("/columns", "mapping.time_count")

    target = payload["target"]
    profiled_target = context["target"]
    if profiled_target is None:
        fail("/target/column", "policy.target_not_profiled")
    elif target["column"] != profiled_target or any(
        entry["role"] == "target" and entry["column"] != profiled_target for entry in entries
    ):
        fail("/target/column", "mapping.target_mismatch")

    split = payload["split"]
    if target["kind"] == "binary" and split.get("min_positive") is None:
        fail("/split/min_positive", "mapping.split_min_positive_required")
    if target["kind"] == "continuous" and split.get("min_positive") is not None:
        fail("/split/min_positive", "mapping.split_min_positive_not_allowed")
    strategy = split["strategy"]
    fractions = split["fractions_percent"]
    if sum(fractions.values()) != 100 or min(fractions.values()) < 5:
        fail("/split/fractions_percent", "mapping.split_fractions")
    has = {role: role in roles for role in ("group", "time", "identifier")}
    required = {"group_time": ("group", "time"), "group": ("group",), "time": ("time",)}.get(strategy, ())
    if any(not has[role] for role in required):
        fail("/split/strategy", "mapping.split_columns_missing")
    if split["embargo_seconds"] and strategy not in SPLIT_TIME_STRATEGIES:
        fail("/split/embargo_seconds", "mapping.split_embargo_invalid")
    justification = split.get("justification")
    if strategy == "random_stratified":
        if has["group"] or has["time"] or has["identifier"] or context["leakage_open"] or (
            "quality.duplicate_rows" in context["dataset_codes"]
        ):
            fail("/split/strategy", "mapping.split_strategy_not_allowed")
        if justification is None:
            fail("/split/justification", "mapping.split_justification_required")
    elif justification is not None:
        fail("/split/justification", "mapping.split_justification_not_allowed")
    if "quality.duplicate_rows" in context["dataset_codes"] and not has["identifier"] and split["dedup"] != "exact":
        fail("/split/dedup", "mapping.dedup_required")

    ordinal = {name: column["ordinal_no"] for name, column in columns.items()}
    document = {
        "columns": [
            {
                "column": entry["column"],
                "feature_type": entry.get("feature_type"),
                "role": entry["role"],
                "transform": entry.get("transform"),
            }
            for entry in sorted(entries, key=lambda item: (ordinal.get(item["column"], 1 << 30), item["column"]))
        ],
        "dataset_version_id": str(version_id),
        "feature_schema_version": payload["feature_schema_version"],
        "profile_checksum": context["profile_checksum"],
        "split": split,
        "target": target,
    }
    # Deterministic order of violations for stable responses.
    unique = {(item["pointer"], item["code"]): item for item in violations}
    return document, [unique[key] for key in sorted(unique)]


def mapping_checksum(document: dict[str, Any]) -> str:
    return canonical.digest(canonical.FEATURE_MAPPING_DOMAIN, document)


def _stored_document(text_value: str) -> dict[str, Any]:
    return json.loads(text_value, parse_float=Decimal)


# ------------------------------------------------------------------------ reads

MAPPING_COLUMNS = """
    m.id, m.organization_id, m.dataset_version_id, m.version_no, m.based_on_mapping_id,
    m.status::text AS status, m.row_version, m.feature_schema_version, m.split_strategy,
    m.target_column, m.target_kind, m.positive_label, m.mapping_document::text AS mapping_document,
    m.mapping_checksum, m.profile_checksum, m.provenance_checksum,
    m.policy_snapshot::text AS policy_snapshot, m.policy_snapshot_checksum,
    m.created_by, m.created_at, m.updated_at, m.submitted_by, m.submitted_at, m.decided_at,
    m.superseded_by, m.superseded_at, m.revoked_at, m.revoked_by, m.approval_mode, m.holder_approved_by
"""


def _mapping_row(connection: Connection, mapping_id: UUID, user: AuthenticatedUser, *, lock: bool = False):
    row = connection.execute(
        text(
            f"SELECT {MAPPING_COLUMNS} FROM ml_feature_mapping m "
            "WHERE m.id = :id AND m.organization_id = :org" + (" FOR UPDATE" if lock else "")
        ),
        {"id": mapping_id, "org": user.organization_id},
    ).mappings().one_or_none()
    if row is None:
        raise mapping_not_found()
    return row


def _strip(value: str | None) -> str | None:
    return None if value is None else value.strip()


def mapping_view(connection: Connection, row) -> dict[str, Any]:
    decisions = connection.execute(
        text(
            """
            SELECT id, voter_id, decision::text AS decision, decided_at
              FROM ml_feature_mapping_decision
             WHERE mapping_id = :id ORDER BY decided_at, id
            """
        ),
        {"id": row["id"]},
    ).mappings().all()
    return {
        "id": row["id"],
        "dataset_version_id": row["dataset_version_id"],
        "version_no": row["version_no"],
        "based_on_mapping_id": row["based_on_mapping_id"],
        "status": row["status"],
        "row_version": row["row_version"],
        "feature_schema_version": row["feature_schema_version"],
        "split_strategy": row["split_strategy"],
        "target_column": row["target_column"],
        "target_kind": row["target_kind"],
        "positive_label": row["positive_label"],
        "mapping_document": _stored_document(row["mapping_document"]),
        "mapping_checksum": row["mapping_checksum"].strip(),
        "profile_checksum": row["profile_checksum"].strip(),
        "provenance_checksum": _strip(row["provenance_checksum"]),
        "policy_snapshot": None if row["policy_snapshot"] is None else json.loads(row["policy_snapshot"]),
        "policy_snapshot_checksum": _strip(row["policy_snapshot_checksum"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "submitted_by": row["submitted_by"],
        "submitted_at": row["submitted_at"],
        "decided_at": row["decided_at"],
        "superseded_by": row["superseded_by"],
        "superseded_at": row["superseded_at"],
        "revoked_at": row["revoked_at"],
        "revoked_by": row["revoked_by"],
        "approval_mode": row["approval_mode"],
        "holder_approved_by": row["holder_approved_by"],
        "approvals_required": APPROVALS_REQUIRED if row["approval_mode"] == "two_person" else 0,
        "approvals_count": len({d["voter_id"] for d in decisions if d["decision"] == "approve"}),
        "decisions": [dict(item) for item in decisions],
    }


def read_mapping(connection: Connection, user: AuthenticatedUser, mapping_id: UUID) -> tuple[dict[str, Any], str]:
    row = _mapping_row(connection, mapping_id, user)
    return mapping_view(connection, row), mapping_etag(row)


def list_mappings(connection: Connection, user: AuthenticatedUser, version_id: UUID, *,
                  status: str | None, limit: int, offset: int) -> dict[str, Any]:
    _version_exists(connection, version_id, user)
    where = "organization_id = :org AND dataset_version_id = :id"
    params: dict[str, Any] = {"org": user.organization_id, "id": version_id, "limit": limit, "offset": offset}
    if status is not None:
        where += " AND status = CAST(:status AS ml_feature_mapping_status)"
        params["status"] = status
    rows = connection.execute(
        text(
            f"""
            SELECT id, version_no, status::text AS status, row_version, mapping_checksum,
                   split_strategy, created_by, created_at, submitted_at, decided_at, approval_mode
              FROM ml_feature_mapping WHERE {where}
             ORDER BY version_no DESC LIMIT :limit OFFSET :offset
            """
        ),
        params,
    ).mappings().all()
    total = connection.execute(text(f"SELECT count(*) FROM ml_feature_mapping WHERE {where}"), params).scalar_one()
    items = [{**dict(row), "mapping_checksum": row["mapping_checksum"].strip()} for row in rows]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


# ----------------------------------------------------------------------- writes


def _audit(connection: Connection, user: AuthenticatedUser, action: str, row_id: UUID, correlation_id: str,
           *, details: dict[str, Any], before: str | None = None, after: str | None = None) -> None:
    append_audit(
        connection,
        user=user,
        action=action,
        object_type="ml_feature_mapping",
        object_id=row_id,
        result="success",
        correlation_id=correlation_id,
        before_hash=before,
        after_hash=after,
        details=details,
    )


def _validated(connection: Connection, version_id: UUID, payload: dict[str, Any]) -> tuple[dict[str, Any], str]:
    context = _profile_context(connection, version_id)
    document, violations = build_document(payload, context, version_id)
    if violations:
        raise invalid_mapping(violations)
    return document, mapping_checksum(document)


def _require_eligible(connection: Connection, version_id: UUID, organization_id: UUID) -> None:
    blockers = training_blockers(connection, version_id, organization_id)
    if blockers:
        raise not_eligible(blockers)


def create_mapping(connection: Connection, *, user: AuthenticatedUser, version_id: UUID,
                   payload: dict[str, Any], correlation_id: str) -> tuple[dict[str, Any], str]:
    _version_exists(connection, version_id, user)
    _require_eligible(connection, version_id, user.organization_id)
    based_on = payload.get("based_on_mapping_id")
    if based_on is not None:
        base = connection.execute(
            text("SELECT 1 FROM ml_feature_mapping WHERE id = :id AND organization_id = :org AND dataset_version_id = :v"),
            {"id": based_on, "org": user.organization_id, "v": version_id},
        ).one_or_none()
        if base is None:
            raise mapping_not_found()
    document, checksum = _validated(connection, version_id, payload)
    mapping_id = uuid4()
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('ml_feature_mapping:' || CAST(:v AS text), 0))"),
        {"v": version_id},
    )
    version_no = connection.execute(
        text(
            "SELECT coalesce(max(version_no), 0) + 1 FROM ml_feature_mapping "
            "WHERE organization_id = :org AND dataset_version_id = :v"
        ),
        {"org": user.organization_id, "v": version_id},
    ).scalar_one()
    try:
        with connection.begin_nested():
            connection.execute(
                text(
                    """
                    INSERT INTO ml_feature_mapping (
                        id, organization_id, dataset_version_id, version_no, based_on_mapping_id,
                        feature_schema_version, split_strategy, target_column, target_kind,
                        positive_label, mapping_document, mapping_checksum, profile_checksum, created_by
                    ) VALUES (
                        :id, :org, :v, :version_no, :based_on, :fsv, :strategy, :target, :kind,
                        :label, CAST(:document AS jsonb), :checksum, :profile_checksum, :user_id
                    )
                    """
                ),
                {
                    "id": mapping_id,
                    "org": user.organization_id,
                    "v": version_id,
                    "version_no": version_no,
                    "based_on": based_on,
                    "fsv": document["feature_schema_version"],
                    "strategy": document["split"]["strategy"],
                    "target": document["target"]["column"],
                    "kind": document["target"]["kind"],
                    "label": document["target"]["positive_label"],
                    "document": canonical.canonical_bytes(document).decode("utf-8"),
                    "checksum": checksum,
                    "profile_checksum": document["profile_checksum"],
                    "user_id": user.id,
                },
            )
    except DBAPIError as exc:
        raise _db_problem(exc, unique=_state(
            "ml.external_mapping.version_conflict", "Mapping version conflict",
            "Another mapping version was created concurrently; retry")) from exc
    _audit(connection, user, "ml.external_mapping.create", mapping_id, correlation_id, after=checksum,
           details={"mapping_id": str(mapping_id), "dataset_version_id": str(version_id),
                    "version_no": version_no, "status": "draft", "row_version": 1})
    return read_mapping(connection, user, mapping_id)


def _require_author(row, user: AuthenticatedUser) -> None:
    if row["created_by"] != user.id:
        raise _state("ml.external_mapping.not_author", "Not the mapping author",
                     "Only the mapping author may change or submit it", status=403)


def _require_draft(row) -> None:
    if row["status"] != "draft":
        raise _state("ml.external_mapping.invalid_state", "Mapping is not a draft",
                     "Submitted, decided or retired mappings are immutable; create a new mapping version")


def update_mapping(connection: Connection, *, user: AuthenticatedUser, mapping_id: UUID,
                   payload: dict[str, Any], if_match: str | None, correlation_id: str) -> tuple[dict[str, Any], str]:
    row = _mapping_row(connection, mapping_id, user, lock=True)
    require_if_match(if_match, mapping_etag(row))
    _require_author(row, user)
    _require_draft(row)
    document, checksum = _validated(connection, row["dataset_version_id"], payload)
    try:
        with connection.begin_nested():
            connection.execute(
                text(
                    """
                    UPDATE ml_feature_mapping
                       SET feature_schema_version = :fsv, split_strategy = :strategy,
                           target_column = :target, target_kind = :kind, positive_label = :label,
                           mapping_document = CAST(:document AS jsonb), mapping_checksum = :checksum,
                           profile_checksum = :profile_checksum, row_version = row_version + 1,
                           updated_at = clock_timestamp()
                     WHERE id = :id
                    """
                ),
                {
                    "id": mapping_id,
                    "fsv": document["feature_schema_version"],
                    "strategy": document["split"]["strategy"],
                    "target": document["target"]["column"],
                    "kind": document["target"]["kind"],
                    "label": document["target"]["positive_label"],
                    "document": canonical.canonical_bytes(document).decode("utf-8"),
                    "checksum": checksum,
                    "profile_checksum": document["profile_checksum"],
                },
            )
    except DBAPIError as exc:
        raise _db_problem(exc, unique=mapping_not_found()) from exc
    _audit(connection, user, "ml.external_mapping.update", mapping_id, correlation_id,
           before=row["mapping_checksum"].strip(), after=checksum,
           details={"mapping_id": str(mapping_id), "dataset_version_id": str(row["dataset_version_id"]),
                    "version_no": row["version_no"], "status": "draft", "row_version": row["row_version"] + 1})
    return read_mapping(connection, user, mapping_id)


def submit_mapping(connection: Connection, *, user: AuthenticatedUser, mapping_id: UUID,
                   if_match: str | None, correlation_id: str) -> tuple[dict[str, Any], str]:
    row = _mapping_row(connection, mapping_id, user, lock=True)
    require_if_match(if_match, mapping_etag(row))
    _require_author(row, user)
    _require_draft(row)
    if row["approval_mode"] == "sole_holder":
        raise _state("ml.external_mapping.sole_holder", "Mapping of the holder",
                     "A mapping of the holder of experimental_ml is submitted by the experimental path")
    version_id = row["dataset_version_id"]
    _require_eligible(connection, version_id, user.organization_id)
    # Re-validate against the current profile: the stored document must still hold.
    stored = _stored_document(row["mapping_document"])
    context = _profile_context(connection, version_id)
    payload = {
        "columns": stored["columns"],
        "feature_schema_version": stored["feature_schema_version"],
        "split": stored["split"],
        "target": stored["target"],
    }
    document, violations = build_document(payload, context, version_id)
    if violations:
        raise invalid_mapping(violations)
    if mapping_checksum(document) != row["mapping_checksum"].strip():
        raise _state("ml.external_mapping.checksum_mismatch", "Mapping checksum mismatch",
                     "The stored mapping no longer matches its checksum or the current profile")
    snapshot, snapshot_checksum = policy_snapshot(connection, version_id, user.organization_id)
    try:
        with connection.begin_nested():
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
                {
                    "id": mapping_id,
                    "user_id": user.id,
                    "provenance": snapshot["provenance_checksum"],
                    "snapshot": json.dumps(snapshot, sort_keys=True),
                    "snapshot_checksum": snapshot_checksum,
                },
            )
    except DBAPIError as exc:
        raise _db_problem(exc, unique=_state(
            "ml.external_mapping.submission_pending", "Another mapping is under review",
            "Another mapping of this dataset version is already submitted")) from exc
    _audit(connection, user, "ml.external_mapping.submit", mapping_id, correlation_id,
           before=row["mapping_checksum"].strip(), after=snapshot_checksum,
           details={"mapping_id": str(mapping_id), "dataset_version_id": str(version_id),
                    "version_no": row["version_no"], "status": "submitted",
                    "row_version": row["row_version"] + 1,
                    "mapping_checksum": row["mapping_checksum"].strip(),
                    "policy_snapshot_checksum": snapshot_checksum})
    return read_mapping(connection, user, mapping_id)


def decide_mapping(connection: Connection, *, user: AuthenticatedUser, mapping_id: UUID, decision: str,
                   rationale: str, mapping_checksum_value: str, snapshot_checksum_value: str,
                   correlation_id: str) -> tuple[dict[str, Any], str]:
    row = _mapping_row(connection, mapping_id, user, lock=True)
    if row["approval_mode"] == "sole_holder":
        raise _state("ml.external_mapping.sole_holder", "Mapping takes no votes",
                     "A mapping of the holder of experimental_ml is approved by its author alone")
    version = connection.execute(
        text(
            """
            SELECT d.created_by, a.uploaded_by FROM ml_external_dataset_version d
              JOIN ml_dataset_asset a ON a.id = d.asset_id WHERE d.id = :id
            """
        ),
        {"id": row["dataset_version_id"]},
    ).mappings().one()
    if user.id in {row["created_by"], row["submitted_by"]}:
        raise _state("ml.external_mapping.self_review", "Self-review is not allowed",
                     "The mapping author cannot decide on their own mapping", status=403)
    if user.id in {version["created_by"], version["uploaded_by"]}:
        raise _state("ml.external_mapping.creator_review", "Dataset creator cannot decide",
                     "The creator of the dataset version cannot decide on its mappings", status=403)
    if row["status"] != "submitted":
        raise _state("ml.external_mapping.invalid_state", "Mapping is not awaiting decisions",
                     "Only submitted mappings accept decisions")
    stored_snapshot = row["policy_snapshot_checksum"].strip()
    if mapping_checksum_value != row["mapping_checksum"].strip() or snapshot_checksum_value != stored_snapshot:
        raise _state("ml.external_mapping.checksum_mismatch", "Checksum mismatch",
                     "The decision must reference the submitted mapping and policy snapshot checksums")
    version_id = row["dataset_version_id"]
    if decision == "approve":
        _require_eligible(connection, version_id, user.organization_id)
        _, current_snapshot = policy_snapshot(connection, version_id, user.organization_id)
        if current_snapshot != stored_snapshot:
            raise _state("ml.external_mapping.policy_snapshot_mismatch", "Policy snapshot changed",
                         "The dataset governance state changed after submission; resubmit a new mapping version")
    duplicate = _state("ml.external_mapping.duplicate_decision", "Duplicate decision",
                       "This reviewer has already decided on this mapping")
    try:
        with connection.begin_nested():
            connection.execute(
                text(
                    """
                    INSERT INTO ml_feature_mapping_decision (
                        id, organization_id, mapping_id, voter_id, decision, rationale,
                        mapping_checksum, policy_snapshot_checksum
                    ) VALUES (
                        :id, :org, :mapping_id, :voter, CAST(:decision AS ml_feature_mapping_vote),
                        :rationale, :checksum, :snapshot
                    )
                    """
                ),
                {"id": uuid4(), "org": user.organization_id, "mapping_id": mapping_id, "voter": user.id,
                 "decision": decision, "rationale": rationale, "checksum": row["mapping_checksum"].strip(),
                 "snapshot": stored_snapshot},
            )
    except DBAPIError as exc:
        raise _db_problem(exc, unique=duplicate) from exc

    approvals = connection.execute(
        text(
            "SELECT count(DISTINCT voter_id) FROM ml_feature_mapping_decision "
            "WHERE mapping_id = :id AND decision = 'approve'"
        ),
        {"id": mapping_id},
    ).scalar_one()
    base_details = {"mapping_id": str(mapping_id), "dataset_version_id": str(version_id),
                    "version_no": row["version_no"], "mapping_checksum": row["mapping_checksum"].strip(),
                    "policy_snapshot_checksum": stored_snapshot}
    try:
        with connection.begin_nested():
            if decision == "reject":
                connection.execute(
                    text("UPDATE ml_feature_mapping SET status = 'rejected', decided_at = clock_timestamp(), "
                         "updated_at = clock_timestamp() WHERE id = :id"),
                    {"id": mapping_id},
                )
                _audit(connection, user, "ml.external_mapping.reject", mapping_id, correlation_id,
                       after=row["mapping_checksum"].strip(),
                       details={**base_details, "status": "rejected", "decision": "reject"})
            else:
                status = "submitted"
                superseded = None
                if approvals >= APPROVALS_REQUIRED:
                    superseded = connection.execute(
                        text(
                            "SELECT id, version_no, mapping_checksum FROM ml_feature_mapping "
                            "WHERE organization_id = :org AND dataset_version_id = :v AND status = 'approved' "
                            "FOR UPDATE"
                        ),
                        {"org": user.organization_id, "v": version_id},
                    ).mappings().one_or_none()
                    if superseded is not None:
                        connection.execute(
                            text("UPDATE ml_feature_mapping SET status = 'superseded', superseded_by = :new, "
                                 "superseded_at = clock_timestamp(), updated_at = clock_timestamp() WHERE id = :id"),
                            {"id": superseded["id"], "new": mapping_id},
                        )
                    connection.execute(
                        text("UPDATE ml_feature_mapping SET status = 'approved', decided_at = clock_timestamp(), "
                             "updated_at = clock_timestamp() WHERE id = :id"),
                        {"id": mapping_id},
                    )
                    status = "approved"
                _audit(connection, user, "ml.external_mapping.approve", mapping_id, correlation_id,
                       after=row["mapping_checksum"].strip(),
                       details={**base_details, "status": status, "decision": "approve",
                                "approvals_count": approvals})
                if superseded is not None:
                    _audit(connection, user, "ml.external_mapping.supersede", superseded["id"], correlation_id,
                           after=superseded["mapping_checksum"].strip(),
                           details={"mapping_id": str(superseded["id"]), "dataset_version_id": str(version_id),
                                    "version_no": superseded["version_no"], "status": "superseded",
                                    "superseded_by": str(mapping_id)})
    except DBAPIError as exc:
        raise _db_problem(exc, unique=duplicate) from exc
    return read_mapping(connection, user, mapping_id)
