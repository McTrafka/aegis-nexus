from uuid import UUID, uuid4

from sqlalchemy import text

from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.import_validation import ImportEnvelope, dependency_key
from aegis_nexus.permissions import Role
from aegis_nexus.problem import ProblemException


def commit_envelope(
    connection,
    *,
    envelope: ImportEnvelope,
    user: AuthenticatedUser,
) -> UUID:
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

    model_id = uuid4()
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
            "id": model_id,
            "organization_id": user.organization_id,
            "version_no": version_no,
            "name": envelope.model.name,
            "description": envelope.model.description,
            "created_by": user.id,
        },
    )

    component_ids: dict[str, UUID] = {}
    for item in envelope.components:
        entity_id = uuid4()
        component_ids[item.external_key] = entity_id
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
            {"id": entity_id, "model_id": model_id, **item.model_dump()},
        )

    service_ids: dict[str, UUID] = {}
    for item in envelope.business_services:
        entity_id = uuid4()
        service_ids[item.external_key] = entity_id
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
            {"id": entity_id, "model_id": model_id, **item.model_dump()},
        )

    dependency_ids: dict[str, UUID] = {}
    for item in envelope.dependencies:
        entity_id = uuid4()
        dependency_ids[dependency_key(item)] = entity_id
        connection.execute(
            text(
                """
                INSERT INTO dependency (
                    id, model_id, provider_id, dependent_id,
                    dependency_type, weight,
                    propagation_probability, delay_steps
                ) VALUES (
                    :id, :model_id, :provider_id, :dependent_id,
                    :dependency_type, :weight,
                    :propagation_probability, :delay_steps
                )
                """
            ),
            {
                "id": entity_id,
                "model_id": model_id,
                "provider_id": component_ids[item.provider_id],
                "dependent_id": component_ids[item.dependent_id],
                "dependency_type": item.dependency_type,
                "weight": item.weight,
                "propagation_probability": item.propagation_probability,
                "delay_steps": item.delay_steps,
            },
        )

    group_ids: dict[str, UUID] = {}
    for group in envelope.redundancy_groups:
        group_id = uuid4()
        group_ids[group.external_key] = group_id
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
            {
                "id": group_id,
                "model_id": model_id,
                "external_key": group.external_key,
                "mode": group.mode,
                "min_required": group.min_required,
                "failover_delay_steps": group.failover_delay_steps,
            },
        )
        for priority, member in enumerate(group.members):
            connection.execute(
                text(
                    """
                    INSERT INTO redundancy_group_member (
                        redundancy_group_id, component_id, model_id,
                        member_role, priority
                    ) VALUES (
                        :group_id, :component_id, :model_id,
                        'member', :priority
                    )
                    """
                ),
                {
                    "group_id": group_id,
                    "component_id": component_ids[member],
                    "model_id": model_id,
                    "priority": priority,
                },
            )

    for item in envelope.service_components:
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
                "service_id": service_ids[item.service_id],
                "component_id": component_ids[item.component_id],
                "model_id": model_id,
                "mandatory": item.mandatory,
                "weight": item.weight,
                "redundancy_group_id": (
                    group_ids[item.redundancy_group_id]
                    if item.redundancy_group_id
                    else None
                ),
            },
        )

    admin = Role.ADMIN in user.roles
    entity_maps = {
        "business_service": (service_ids, "business_service_provenance", "service_id"),
        "component": (component_ids, "component_provenance", "component_id"),
        "dependency": (dependency_ids, "dependency_provenance", "dependency_id"),
    }
    for provenance in envelope.provenance:
        if provenance.entity_type == "parameter":
            raise ProblemException(
                status=422,
                code="import.validation_changed",
                title="Import validation changed",
                detail="Parameter provenance cannot be committed as infrastructure provenance",
            )
        if provenance.verified_by_role:
            role = Role(provenance.verified_by_role)
            if not admin and role not in user.roles:
                raise ProblemException(
                    status=422,
                    code="provenance.verifier_mismatch",
                    title="Provenance verification mismatch",
                    detail="verified_by_role must match the committing user role",
                )

        provenance_id = uuid4()
        connection.execute(
            text(
                """
                INSERT INTO data_provenance (
                    id, model_id, source_type, source_ref, observed_at,
                    confidence, verified_by_user_id, verified_by_role,
                    verification_status, note
                ) VALUES (
                    :id, :model_id, CAST(:source_type AS source_type),
                    :source_ref, :observed_at, :confidence,
                    :verified_by_user_id, CAST(:verified_by_role AS app_role),
                    CAST(:verification_status AS verification_status), :note
                )
                """
            ),
            {
                "id": provenance_id,
                "model_id": model_id,
                "source_type": provenance.source_type,
                "source_ref": provenance.source_ref,
                "observed_at": provenance.observed_at,
                "confidence": provenance.confidence,
                "verified_by_user_id": user.id if provenance.verified_by_role else None,
                "verified_by_role": provenance.verified_by_role,
                "verification_status": provenance.verification_status,
                "note": provenance.note,
            },
        )
        entity_map, table_name, entity_column = entity_maps[provenance.entity_type]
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
                "model_id": model_id,
                "entity_id": entity_map[provenance.entity_key],
                "field_name": provenance.field_name or None,
                "provenance_id": provenance_id,
            },
        )

    return model_id
