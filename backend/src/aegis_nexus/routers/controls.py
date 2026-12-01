from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import json
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.simulation_foundation import ControlEffect, validate_control_effects
from aegis_nexus.simulation_service import canonical_hash


router = APIRouter(tags=["Controls"])

ControlEditor = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.CONTROL_DRAFT_MANAGE)),
]
ControlPublisher = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.CONTROL_PUBLISH)),
]
ControlReader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.CONTROL_PUBLISHED_READ)),
]
IfMatch = Annotated[str | None, Header(alias="If-Match")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProtectiveControlCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    control_type: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)


class ProtectiveControlRead(StrictModel):
    id: UUID
    organization_id: UUID
    name: str
    control_type: str
    version_no: int
    status: str
    description: str | None
    checksum: str | None
    created_at: datetime
    published_at: datetime | None


class ControlEffectCreate(StrictModel):
    protective_control_id: UUID
    target_type: Literal["component", "dependency", "redundancy_group"]
    target_id: UUID
    parameter_name: Literal[
        "failure_probability_multiplier",
        "propagation_probability_multiplier",
        "recovery_time_multiplier",
    ]
    multiplier: Decimal = Field(ge=0, le=10)

    @model_validator(mode="after")
    def validate_compatibility(self) -> "ControlEffectCreate":
        if (
            self.parameter_name == "failure_probability_multiplier"
            and self.target_type != "component"
        ):
            raise ValueError("failure probability controls require a component target")
        if (
            self.parameter_name == "propagation_probability_multiplier"
            and self.target_type != "dependency"
        ):
            raise ValueError("propagation controls require a dependency target")
        if (
            self.parameter_name == "recovery_time_multiplier"
            and self.target_type not in {"component", "redundancy_group"}
        ):
            raise ValueError("recovery controls require a component or redundancy-group target")
        return self


class ControlSetCreate(StrictModel):
    model_id: UUID
    name: str = Field(min_length=1, max_length=200)
    effects: list[ControlEffectCreate] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def unique_effects(self) -> "ControlSetCreate":
        typed = [
            ControlEffect(
                target_type=item.target_type,
                target_id=str(item.target_id),
                parameter_name=item.parameter_name,
                override_value=item.multiplier,
            )
            for item in self.effects
        ]
        validate_control_effects(typed)
        return self


class ControlSetRead(StrictModel):
    id: UUID
    organization_id: UUID
    model_id: UUID
    name: str
    version_no: int
    status: str
    checksum: str | None
    effect_count: int
    created_at: datetime
    published_at: datetime | None


class ProtectiveControlPage(StrictModel):
    items: list[ProtectiveControlRead]
    total: int
    limit: int
    offset: int


class ControlEffectRead(StrictModel):
    """0.22.0: one effect of a control set (which control, which target, which multiplier)."""

    protective_control_id: UUID
    target_type: Literal["component", "dependency", "redundancy_group"]
    target_id: UUID
    parameter_name: str
    multiplier: Decimal


class ControlEffectPage(StrictModel):
    items: list[ControlEffectRead]
    total: int


class ControlSetPage(StrictModel):
    items: list[ControlSetRead]
    total: int
    limit: int
    offset: int


def _etag(value: object) -> str:
    return f'"{canonical_hash(value)}"'


def _require_if_match(supplied: str | None, current: str) -> None:
    if not supplied:
        raise ProblemException(
            status=428,
            code="resource.precondition_required",
            title="If-Match required",
            detail="Supply the current ETag before publishing this resource",
        )
    candidates = {item.strip() for item in supplied.split(",")}
    if "*" not in candidates and current not in candidates:
        raise ProblemException(
            status=409,
            code="resource.version_conflict",
            title="Resource version conflict",
            detail="The resource changed after it was read",
            extra={"current_etag": current},
        )


def _protective_control_row(connection, control_id: UUID, organization_id: UUID, *, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    return connection.execute(
        text(
            """
            SELECT id, organization_id, name, control_type, version_no,
                   status::text AS status, description, checksum,
                   created_at, published_at
            FROM protective_control
            WHERE id = :id AND organization_id = :organization_id
            """ + suffix
        ),
        {"id": control_id, "organization_id": organization_id},
    ).mappings().one_or_none()


def _control_set_row(connection, control_set_id: UUID, organization_id: UUID, *, lock=False):
    if lock:
        connection.execute(
            text(
                "SELECT id FROM control_set "
                "WHERE id = :id AND organization_id = :organization_id FOR UPDATE"
            ),
            {"id": control_set_id, "organization_id": organization_id},
        )
    return connection.execute(
        text(
            """
            SELECT cs.id, cs.organization_id, cs.model_id, cs.name,
                   cs.version_no, cs.status::text AS status, cs.checksum,
                   cs.created_at, cs.published_at,
                   count(csi.id)::integer AS effect_count
            FROM control_set cs
            LEFT JOIN control_set_item csi ON csi.control_set_id = cs.id
            WHERE cs.id = :id AND cs.organization_id = :organization_id
            GROUP BY cs.id
            """
        ),
        {"id": control_set_id, "organization_id": organization_id},
    ).mappings().one_or_none()


def _control_set_snapshot(connection, control_set_id: UUID, organization_id: UUID):
    row = _control_set_row(connection, control_set_id, organization_id)
    if row is None:
        raise ProblemException(
            status=404,
            code="control_set.not_found",
            title="Control set not found",
            detail="The requested control set was not found",
        )
    effects = [
        dict(item)
        for item in connection.execute(
            text(
                """
                SELECT csi.id, csi.protective_control_id,
                       CASE
                         WHEN ct.component_id IS NOT NULL THEN 'component'
                         WHEN ct.dependency_id IS NOT NULL THEN 'dependency'
                         ELSE 'redundancy_group'
                       END AS target_type,
                       coalesce(ct.component_id, ct.dependency_id, ct.redundancy_group_id)
                         AS target_id,
                       csi.parameter_name, csi.override_value
                FROM control_set_item csi
                JOIN control_target ct ON ct.id = csi.control_target_id
                WHERE csi.control_set_id = :id
                ORDER BY csi.id
                """
            ),
            {"id": control_set_id},
        ).mappings()
    ]
    return {"control_set": dict(row), "effects": effects}


@router.post("/protective-controls", response_model=ProtectiveControlRead, status_code=201)
def create_protective_control(
    payload: ProtectiveControlCreate,
    request: Request,
    response: Response,
    user: ControlEditor,
) -> ProtectiveControlRead:
    validate_csrf(request, user)
    control_id = uuid4()
    with get_engine().begin() as connection:
        connection.execute(
            text("SELECT id FROM organization WHERE id = :id FOR UPDATE"),
            {"id": user.organization_id},
        )
        version_no = connection.execute(
            text(
                """
                SELECT coalesce(max(version_no), 0) + 1
                FROM protective_control
                WHERE organization_id = :organization_id AND name = :name
                """
            ),
            {"organization_id": user.organization_id, "name": payload.name},
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO protective_control (
                    id, organization_id, name, control_type, version_no,
                    status, description, created_by
                ) VALUES (
                    :id, :organization_id, :name, :control_type, :version_no,
                    'draft', :description, :created_by
                )
                """
            ),
            {
                "id": control_id,
                "organization_id": user.organization_id,
                "version_no": version_no,
                "created_by": user.id,
                **payload.model_dump(),
            },
        )
        row = _protective_control_row(connection, control_id, user.organization_id)
        current_etag = _etag(dict(row))
        append_audit(
            connection,
            user=user,
            action="protective_controls.create",
            object_type="protective_control",
            object_id=control_id,
            result="success",
            correlation_id=request.state.correlation_id,
            after_hash=current_etag.strip('"'),
            details={"control_type": payload.control_type},
        )
    response.headers["ETag"] = current_etag
    return ProtectiveControlRead(**row)


@router.get("/protective-controls", response_model=ProtectiveControlPage)
def list_protective_controls(
    user: ControlReader,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProtectiveControlPage:
    """0.22.0: published protective controls of the organization (as the control-set list)."""
    parameters = {"organization_id": user.organization_id, "limit": limit, "offset": offset}
    with get_engine().connect() as connection:
        total = connection.execute(
            text(
                "SELECT count(*) FROM protective_control "
                "WHERE organization_id = :organization_id AND status = 'published'"
            ),
            parameters,
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT id, organization_id, name, control_type, version_no,
                       status::text AS status, description, checksum,
                       created_at, published_at
                FROM protective_control
                WHERE organization_id = :organization_id AND status = 'published'
                ORDER BY name, version_no DESC, id
                LIMIT :limit OFFSET :offset
                """
            ),
            parameters,
        ).mappings().all()
    return ProtectiveControlPage(
        items=[ProtectiveControlRead(**row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/protective-controls/{control_id}", response_model=ProtectiveControlRead)
def get_protective_control(control_id: UUID, user: ControlReader) -> ProtectiveControlRead:
    with get_engine().connect() as connection:
        row = _protective_control_row(connection, control_id, user.organization_id)
    if row is None:
        raise ProblemException(
            status=404,
            code="protective_control.not_found",
            title="Protective control not found",
            detail="The requested protective control was not found",
        )
    return ProtectiveControlRead(**row)


@router.post(
    "/protective-controls/{control_id}/publish",
    response_model=ProtectiveControlRead,
)
def publish_protective_control(
    control_id: UUID,
    request: Request,
    response: Response,
    user: ControlPublisher,
    if_match: IfMatch = None,
) -> ProtectiveControlRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        before = _protective_control_row(connection, control_id, user.organization_id, lock=True)
        if before is None:
            raise ProblemException(
                status=404,
                code="protective_control.not_found",
                title="Protective control not found",
                detail="The requested protective control was not found",
            )
        current_etag = _etag(dict(before))
        _require_if_match(if_match, current_etag)
        if before["status"] != "draft":
            raise ProblemException(
                status=409,
                code="protective_control.immutable",
                title="Protective control is immutable",
                detail="Only a draft protective control can be published",
            )
        checksum = canonical_hash(dict(before))
        connection.execute(
            text(
                """
                UPDATE protective_control
                SET status = 'published', checksum = :checksum,
                    published_at = clock_timestamp()
                WHERE id = :id
                """
            ),
            {"id": control_id, "checksum": checksum},
        )
        after = _protective_control_row(connection, control_id, user.organization_id)
        new_etag = _etag(dict(after))
        append_audit(
            connection,
            user=user,
            action="protective_controls.publish",
            object_type="protective_control",
            object_id=control_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=current_etag.strip('"'),
            after_hash=new_etag.strip('"'),
            details={"checksum": checksum},
        )
    response.headers["ETag"] = new_etag
    return ProtectiveControlRead(**after)


@router.post("/control-sets", response_model=ControlSetRead, status_code=201)
def create_control_set(
    payload: ControlSetCreate,
    request: Request,
    response: Response,
    user: ControlEditor,
) -> ControlSetRead:
    validate_csrf(request, user)
    control_set_id = uuid4()
    with get_engine().begin() as connection:
        model_status = connection.execute(
            text(
                "SELECT status::text FROM infrastructure_model "
                "WHERE id = :id AND organization_id = :organization_id"
            ),
            {"id": payload.model_id, "organization_id": user.organization_id},
        ).scalar_one_or_none()
        if model_status != "published":
            raise ProblemException(
                status=409,
                code="control_set.model_not_published",
                title="Published model required",
                detail="A control set requires a published infrastructure model",
            )
        control_ids = {item.protective_control_id for item in payload.effects}
        published_controls = set(
            connection.execute(
                text(
                    """
                    SELECT id FROM protective_control
                    WHERE organization_id = :organization_id
                      AND status = 'published'
                      AND id = ANY(CAST(:ids AS uuid[]))
                    """
                ),
                {"organization_id": user.organization_id, "ids": list(control_ids)},
            ).scalars()
        )
        if published_controls != control_ids:
            raise ProblemException(
                status=409,
                code="control_set.control_not_published",
                title="Published protective control required",
                detail="Every effect must reference a published protective control",
            )

        connection.execute(
            text("SELECT id FROM organization WHERE id = :id FOR UPDATE"),
            {"id": user.organization_id},
        )
        version_no = connection.execute(
            text(
                """
                SELECT coalesce(max(version_no), 0) + 1 FROM control_set
                WHERE organization_id = :organization_id AND name = :name
                """
            ),
            {"organization_id": user.organization_id, "name": payload.name},
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO control_set (
                    id, organization_id, model_id, name, version_no,
                    status, created_by
                ) VALUES (
                    :id, :organization_id, :model_id, :name, :version_no,
                    'draft', :created_by
                )
                """
            ),
            {
                "id": control_set_id,
                "organization_id": user.organization_id,
                "model_id": payload.model_id,
                "name": payload.name,
                "version_no": version_no,
                "created_by": user.id,
            },
        )

        table_by_type = {
            "component": ("technical_component", "component_id"),
            "dependency": ("dependency", "dependency_id"),
            "redundancy_group": ("redundancy_group", "redundancy_group_id"),
        }
        for effect in payload.effects:
            table, target_column = table_by_type[effect.target_type]
            exists = connection.execute(
                text(f"SELECT 1 FROM {table} WHERE id = :id AND model_id = :model_id"),
                {"id": effect.target_id, "model_id": payload.model_id},
            ).scalar_one_or_none()
            if exists is None:
                raise ProblemException(
                    status=422,
                    code="control_set.target_not_found",
                    title="Control target not found",
                    detail="Every effect target must belong to the selected model",
                )
            target_id = uuid4()
            connection.execute(
                text(
                    f"""
                    INSERT INTO control_target (id, model_id, {target_column})
                    VALUES (:id, :model_id, :target_id)
                    """
                ),
                {"id": target_id, "model_id": payload.model_id, "target_id": effect.target_id},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO control_set_item (
                        id, control_set_id, protective_control_id,
                        control_target_id, organization_id, model_id,
                        parameter_name, override_value
                    ) VALUES (
                        :id, :control_set_id, :protective_control_id,
                        :control_target_id, :organization_id, :model_id,
                        :parameter_name, CAST(:override_value AS jsonb)
                    )
                    """
                ),
                {
                    "id": uuid4(),
                    "control_set_id": control_set_id,
                    "protective_control_id": effect.protective_control_id,
                    "control_target_id": target_id,
                    "organization_id": user.organization_id,
                    "model_id": payload.model_id,
                    "parameter_name": effect.parameter_name,
                    "override_value": json.dumps(str(effect.multiplier)),
                },
            )

        row = _control_set_row(connection, control_set_id, user.organization_id)
        snapshot = _control_set_snapshot(connection, control_set_id, user.organization_id)
        current_etag = _etag(snapshot)
        append_audit(
            connection,
            user=user,
            action="control_sets.create",
            object_type="control_set",
            object_id=control_set_id,
            result="success",
            correlation_id=request.state.correlation_id,
            after_hash=current_etag.strip('"'),
            details={"model_id": str(payload.model_id), "effect_count": len(payload.effects)},
        )
    response.headers["ETag"] = current_etag
    return ControlSetRead(**row)


@router.get("/control-sets", response_model=ControlSetPage)
def list_control_sets(
    user: ControlReader,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ControlSetPage:
    parameters = {
        "organization_id": user.organization_id,
        "limit": limit,
        "offset": offset,
    }
    with get_engine().connect() as connection:
        total = connection.execute(
            text(
                "SELECT count(*) FROM control_set "
                "WHERE organization_id = :organization_id AND status = 'published'"
            ),
            parameters,
        ).scalar_one()
        rows = connection.execute(
            text(
                """
                SELECT cs.id, cs.organization_id, cs.model_id, cs.name,
                       cs.version_no, cs.status::text AS status, cs.checksum,
                       count(csi.id)::integer AS effect_count,
                       cs.created_at, cs.published_at
                FROM control_set cs
                LEFT JOIN control_set_item csi ON csi.control_set_id = cs.id
                WHERE cs.organization_id = :organization_id
                  AND cs.status = 'published'
                GROUP BY cs.id
                ORDER BY cs.created_at DESC, cs.id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            parameters,
        ).mappings().all()
    return ControlSetPage(
        items=[ControlSetRead(**row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/control-sets/{control_set_id}", response_model=ControlSetRead)
def get_control_set(control_set_id: UUID, user: ControlReader) -> ControlSetRead:
    with get_engine().connect() as connection:
        row = _control_set_row(connection, control_set_id, user.organization_id)
    if row is None:
        raise ProblemException(
            status=404,
            code="control_set.not_found",
            title="Control set not found",
            detail="The requested control set was not found",
        )
    return ControlSetRead(**row)


@router.get("/control-sets/{control_set_id}/effects", response_model=ControlEffectPage)
def list_control_set_effects(control_set_id: UUID, user: ControlReader) -> ControlEffectPage:
    """0.22.0: the effects of a control set, so a reader sees which controls act on which targets."""
    with get_engine().connect() as connection:
        snapshot = _control_set_snapshot(connection, control_set_id, user.organization_id)
    items = [
        ControlEffectRead(
            protective_control_id=effect["protective_control_id"],
            target_type=effect["target_type"],
            target_id=effect["target_id"],
            parameter_name=effect["parameter_name"],
            multiplier=effect["override_value"],
        )
        for effect in snapshot["effects"]
    ]
    return ControlEffectPage(items=items, total=len(items))


@router.post("/control-sets/{control_set_id}/publish", response_model=ControlSetRead)
def publish_control_set(
    control_set_id: UUID,
    request: Request,
    response: Response,
    user: ControlPublisher,
    if_match: IfMatch = None,
) -> ControlSetRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        before = _control_set_row(connection, control_set_id, user.organization_id, lock=True)
        if before is None:
            raise ProblemException(
                status=404,
                code="control_set.not_found",
                title="Control set not found",
                detail="The requested control set was not found",
            )
        snapshot = _control_set_snapshot(connection, control_set_id, user.organization_id)
        current_etag = _etag(snapshot)
        _require_if_match(if_match, current_etag)
        if before["status"] != "draft":
            raise ProblemException(
                status=409,
                code="control_set.immutable",
                title="Control set is immutable",
                detail="Only a draft control set can be published",
            )
        if before["effect_count"] < 1:
            raise ProblemException(
                status=422,
                code="control_set.effect_required",
                title="Control effect required",
                detail="At least one effect is required before publication",
            )
        checksum = canonical_hash(snapshot)
        connection.execute(
            text(
                """
                UPDATE control_set SET status = 'published', checksum = :checksum,
                    published_at = clock_timestamp() WHERE id = :id
                """
            ),
            {"id": control_set_id, "checksum": checksum},
        )
        after = _control_set_row(connection, control_set_id, user.organization_id)
        new_etag = _etag(_control_set_snapshot(connection, control_set_id, user.organization_id))
        append_audit(
            connection,
            user=user,
            action="control_sets.publish",
            object_type="control_set",
            object_id=control_set_id,
            result="success",
            correlation_id=request.state.correlation_id,
            before_hash=current_etag.strip('"'),
            after_hash=new_etag.strip('"'),
            details={"checksum": checksum, "effect_count": before["effect_count"]},
        )
    response.headers["ETag"] = new_etag
    return ControlSetRead(**after)
