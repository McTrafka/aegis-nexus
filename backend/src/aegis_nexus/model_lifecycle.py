from __future__ import annotations

from hashlib import sha256
import json
from typing import Any
from uuid import UUID, uuid4

from fastapi import Response
from sqlalchemy import text

from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.graph_validation import GraphEdge, validate_dag
from aegis_nexus.problem import ProblemException


def _json_hash(value: object) -> str:
    encoded = json.dumps(
        value,
        default=str,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _rows(connection, statement: str, model_id: UUID) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in connection.execute(
            text(statement),
            {"model_id": model_id},
        ).mappings()
    ]


def model_snapshot(connection, model_id: UUID) -> dict[str, object]:
    model = connection.execute(
        text(
            """
            SELECT id, organization_id, version_no, status::text AS status,
                   name, description, checksum, created_by,
                   created_at, updated_at, published_at, archived_at
            FROM infrastructure_model
            WHERE id = :model_id
            """
        ),
        {"model_id": model_id},
    ).mappings().one()

    return {
        "model": dict(model),
        "business_services": _rows(
            connection,
            "SELECT * FROM business_service WHERE model_id = :model_id ORDER BY id",
            model_id,
        ),
        "components": _rows(
            connection,
            "SELECT * FROM technical_component WHERE model_id = :model_id ORDER BY id",
            model_id,
        ),
        "dependencies": _rows(
            connection,
            "SELECT * FROM dependency WHERE model_id = :model_id ORDER BY id",
            model_id,
        ),
        "redundancy_groups": _rows(
            connection,
            "SELECT * FROM redundancy_group WHERE model_id = :model_id ORDER BY id",
            model_id,
        ),
        "redundancy_group_members": _rows(
            connection,
            """
            SELECT * FROM redundancy_group_member
            WHERE model_id = :model_id
            ORDER BY redundancy_group_id, component_id
            """,
            model_id,
        ),
        "service_components": _rows(
            connection,
            """
            SELECT * FROM service_component
            WHERE model_id = :model_id
            ORDER BY service_id, component_id
            """,
            model_id,
        ),
        "provenance": _rows(
            connection,
            "SELECT * FROM data_provenance WHERE model_id = :model_id ORDER BY id",
            model_id,
        ),
        "component_provenance": _rows(
            connection,
            "SELECT * FROM component_provenance WHERE model_id = :model_id ORDER BY id",
            model_id,
        ),
        "dependency_provenance": _rows(
            connection,
            "SELECT * FROM dependency_provenance WHERE model_id = :model_id ORDER BY id",
            model_id,
        ),
        "business_service_provenance": _rows(
            connection,
            "SELECT * FROM business_service_provenance WHERE model_id = :model_id ORDER BY id",
            model_id,
        ),
    }


def model_etag(connection, model_id: UUID) -> str:
    return f'"{_json_hash(model_snapshot(connection, model_id))}"'


def model_content_checksum(connection, model_id: UUID) -> str:
    snapshot = model_snapshot(connection, model_id)
    model = dict(snapshot["model"])
    for field in (
        "status",
        "checksum",
        "updated_at",
        "published_at",
        "archived_at",
    ):
        model.pop(field, None)
    snapshot["model"] = model
    return _json_hash(snapshot)


def set_etag(response: Response, etag: str) -> None:
    response.headers["ETag"] = etag


def require_if_match(supplied: str | None, current_etag: str) -> None:
    if not supplied:
        raise ProblemException(
            status=428,
            code="resource.precondition_required",
            title="If-Match required",
            detail="Supply the current model ETag before changing this resource",
        )
    candidates = {item.strip() for item in supplied.split(",")}
    if "*" not in candidates and current_etag not in candidates:
        raise ProblemException(
            status=409,
            code="resource.version_conflict",
            title="Resource version conflict",
            detail="The model changed after it was read",
            extra={"current_etag": current_etag},
        )


def validate_model(connection, model_id: UUID) -> dict[str, object]:
    counts = {
        "components": connection.execute(
            text("SELECT count(*) FROM technical_component WHERE model_id = :model_id"),
            {"model_id": model_id},
        ).scalar_one(),
        "dependencies": connection.execute(
            text("SELECT count(*) FROM dependency WHERE model_id = :model_id"),
            {"model_id": model_id},
        ).scalar_one(),
        "business_services": connection.execute(
            text("SELECT count(*) FROM business_service WHERE model_id = :model_id"),
            {"model_id": model_id},
        ).scalar_one(),
        "redundancy_groups": connection.execute(
            text("SELECT count(*) FROM redundancy_group WHERE model_id = :model_id"),
            {"model_id": model_id},
        ).scalar_one(),
        "provenance_records": connection.execute(
            text("SELECT count(*) FROM data_provenance WHERE model_id = :model_id"),
            {"model_id": model_id},
        ).scalar_one(),
    }

    issues: list[dict[str, object]] = []
    if counts["components"] == 0:
        issues.append(
            {
                "code": "model.components_required",
                "severity": "error",
                "message": "At least one technical component is required before publication",
            }
        )
    if counts["business_services"] == 0:
        issues.append(
            {
                "code": "model.business_services_missing",
                "severity": "warning",
                "message": "No business services are linked; publication remains allowed in Demo MVP+",
            }
        )

    graph_rows = connection.execute(
        text(
            "SELECT id, provider_id, dependent_id "
            "FROM dependency WHERE model_id = :model_id ORDER BY id"
        ),
        {"model_id": model_id},
    ).mappings()
    graph_report = validate_dag(GraphEdge(**row) for row in graph_rows)
    issues.extend(graph_report["issues"])
    status = "invalid" if any(item["severity"] == "error" for item in issues) else "valid"
    return {
        "status": status,
        "model_id": str(model_id),
        "counts": counts,
        "issues": issues,
    }


def _copy_rows(connection, query: str, model_id: UUID):
    return connection.execute(text(query), {"model_id": model_id}).mappings().all()


def clone_model_version(
    connection,
    *,
    source_model_id: UUID,
    user: AuthenticatedUser,
    name: str | None,
    description: str | None,
    description_supplied: bool,
) -> tuple[UUID, dict[str, int]]:
    source = connection.execute(
        text(
            """
            SELECT id, organization_id, status::text AS status, name, description
            FROM infrastructure_model
            WHERE id = :model_id AND organization_id = :organization_id
            FOR UPDATE
            """
        ),
        {"model_id": source_model_id, "organization_id": user.organization_id},
    ).mappings().one()
    if source["status"] not in {"published", "archived"}:
        raise ProblemException(
            status=409,
            code="model.version_source_invalid",
            title="Published model required",
            detail="A new version can be created only from a published or archived model",
        )

    connection.execute(
        text("SELECT id FROM organization WHERE id = :id FOR UPDATE"),
        {"id": user.organization_id},
    )
    version_no = connection.execute(
        text(
            "SELECT coalesce(max(version_no), 0) + 1 "
            "FROM infrastructure_model WHERE organization_id = :organization_id"
        ),
        {"organization_id": user.organization_id},
    ).scalar_one()
    new_model_id = uuid4()
    connection.execute(
        text(
            """
            INSERT INTO infrastructure_model (
                id, organization_id, version_no, status,
                name, description, created_by
            ) VALUES (
                :id, :organization_id, :version_no, 'draft',
                :name, :description, :created_by
            )
            """
        ),
        {
            "id": new_model_id,
            "organization_id": user.organization_id,
            "version_no": version_no,
            "name": name if name is not None else source["name"],
            "description": description if description_supplied else source["description"],
            "created_by": user.id,
        },
    )

    component_map: dict[UUID, UUID] = {}
    for row in _copy_rows(
        connection,
        """
        SELECT id, external_key, name, component_type, criticality, capacity
        FROM technical_component WHERE model_id = :model_id ORDER BY id
        """,
        source_model_id,
    ):
        new_id = uuid4()
        component_map[row["id"]] = new_id
        connection.execute(
            text(
                """
                INSERT INTO technical_component (
                    id, model_id, external_key, name,
                    component_type, criticality, capacity
                ) VALUES (
                    :id, :model_id, :external_key, :name,
                    :component_type, :criticality, :capacity
                )
                """
            ),
            {**dict(row), "id": new_id, "model_id": new_model_id},
        )

    service_map: dict[UUID, UUID] = {}
    for row in _copy_rows(
        connection,
        """
        SELECT id, external_key, name, criticality,
               rto_target_minutes, rpo_target_minutes
        FROM business_service WHERE model_id = :model_id ORDER BY id
        """,
        source_model_id,
    ):
        new_id = uuid4()
        service_map[row["id"]] = new_id
        connection.execute(
            text(
                """
                INSERT INTO business_service (
                    id, model_id, external_key, name, criticality,
                    rto_target_minutes, rpo_target_minutes
                ) VALUES (
                    :id, :model_id, :external_key, :name, :criticality,
                    :rto_target_minutes, :rpo_target_minutes
                )
                """
            ),
            {**dict(row), "id": new_id, "model_id": new_model_id},
        )

    dependency_map: dict[UUID, UUID] = {}
    for row in _copy_rows(
        connection,
        """
        SELECT id, provider_id, dependent_id, dependency_type,
               weight, propagation_probability, delay_steps
        FROM dependency WHERE model_id = :model_id ORDER BY id
        """,
        source_model_id,
    ):
        new_id = uuid4()
        dependency_map[row["id"]] = new_id
        connection.execute(
            text(
                """
                INSERT INTO dependency (
                    id, model_id, provider_id, dependent_id,
                    dependency_type, weight, propagation_probability, delay_steps
                ) VALUES (
                    :id, :model_id, :provider_id, :dependent_id,
                    :dependency_type, :weight, :propagation_probability, :delay_steps
                )
                """
            ),
            {
                "id": new_id,
                "model_id": new_model_id,
                "provider_id": component_map[row["provider_id"]],
                "dependent_id": component_map[row["dependent_id"]],
                "dependency_type": row["dependency_type"],
                "weight": row["weight"],
                "propagation_probability": row["propagation_probability"],
                "delay_steps": row["delay_steps"],
            },
        )

    group_map: dict[UUID, UUID] = {}
    for row in _copy_rows(
        connection,
        """
        SELECT id, external_key, mode, min_required, failover_delay_steps
        FROM redundancy_group WHERE model_id = :model_id ORDER BY id
        """,
        source_model_id,
    ):
        new_id = uuid4()
        group_map[row["id"]] = new_id
        connection.execute(
            text(
                """
                INSERT INTO redundancy_group (
                    id, model_id, external_key, mode,
                    min_required, failover_delay_steps
                ) VALUES (
                    :id, :model_id, :external_key, :mode,
                    :min_required, :failover_delay_steps
                )
                """
            ),
            {**dict(row), "id": new_id, "model_id": new_model_id},
        )

    for row in _copy_rows(
        connection,
        """
        SELECT redundancy_group_id, component_id, member_role, priority
        FROM redundancy_group_member WHERE model_id = :model_id
        ORDER BY redundancy_group_id, component_id
        """,
        source_model_id,
    ):
        connection.execute(
            text(
                """
                INSERT INTO redundancy_group_member (
                    redundancy_group_id, component_id, model_id,
                    member_role, priority
                ) VALUES (
                    :group_id, :component_id, :model_id,
                    :member_role, :priority
                )
                """
            ),
            {
                "group_id": group_map[row["redundancy_group_id"]],
                "component_id": component_map[row["component_id"]],
                "model_id": new_model_id,
                "member_role": row["member_role"],
                "priority": row["priority"],
            },
        )

    for row in _copy_rows(
        connection,
        """
        SELECT service_id, component_id, mandatory, weight, redundancy_group_id
        FROM service_component WHERE model_id = :model_id
        ORDER BY service_id, component_id
        """,
        source_model_id,
    ):
        connection.execute(
            text(
                """
                INSERT INTO service_component (
                    service_id, component_id, model_id,
                    mandatory, weight, redundancy_group_id
                ) VALUES (
                    :service_id, :component_id, :model_id,
                    :mandatory, :weight, :redundancy_group_id
                )
                """
            ),
            {
                "service_id": service_map[row["service_id"]],
                "component_id": component_map[row["component_id"]],
                "model_id": new_model_id,
                "mandatory": row["mandatory"],
                "weight": row["weight"],
                "redundancy_group_id": (
                    group_map[row["redundancy_group_id"]]
                    if row["redundancy_group_id"] is not None
                    else None
                ),
            },
        )

    provenance_map: dict[UUID, UUID] = {}
    for row in _copy_rows(
        connection,
        """
        SELECT id, source_type::text AS source_type, source_ref, observed_at,
               confidence, verified_by_user_id,
               verified_by_role::text AS verified_by_role,
               verification_status::text AS verification_status, note
        FROM data_provenance WHERE model_id = :model_id ORDER BY id
        """,
        source_model_id,
    ):
        new_id = uuid4()
        provenance_map[row["id"]] = new_id
        connection.execute(
            text(
                """
                INSERT INTO data_provenance (
                    id, model_id, source_type, source_ref, observed_at,
                    confidence, verified_by_user_id, verified_by_role,
                    verification_status, note
                ) VALUES (
                    :id, :model_id, CAST(:source_type AS source_type),
                    :source_ref, :observed_at, :confidence, :verified_by_user_id,
                    CAST(:verified_by_role AS app_role),
                    CAST(:verification_status AS verification_status), :note
                )
                """
            ),
            {**dict(row), "id": new_id, "model_id": new_model_id},
        )

    link_specs = (
        ("component_provenance", "component_id", component_map),
        ("dependency_provenance", "dependency_id", dependency_map),
        ("business_service_provenance", "service_id", service_map),
    )
    for table_name, entity_column, entity_map in link_specs:
        for row in _copy_rows(
            connection,
            f"""
            SELECT {entity_column} AS entity_id, field_name, provenance_id
            FROM {table_name} WHERE model_id = :model_id ORDER BY id
            """,
            source_model_id,
        ):
            connection.execute(
                text(
                    f"""
                    INSERT INTO {table_name} (
                        id, model_id, {entity_column}, field_name, provenance_id
                    ) VALUES (
                        :id, :model_id, :entity_id, :field_name, :provenance_id
                    )
                    """
                ),
                {
                    "id": uuid4(),
                    "model_id": new_model_id,
                    "entity_id": entity_map[row["entity_id"]],
                    "field_name": row["field_name"],
                    "provenance_id": provenance_map[row["provenance_id"]],
                },
            )

    counts = {
        "components": len(component_map),
        "dependencies": len(dependency_map),
        "business_services": len(service_map),
        "redundancy_groups": len(group_map),
        "provenance_records": len(provenance_map),
    }
    return new_model_id, counts
