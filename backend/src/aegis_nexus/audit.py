import json
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text

from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.permissions import Role


def actor_role(user: AuthenticatedUser) -> str | None:
    for role in (Role.ADMIN, Role.MODELER, Role.ANALYST, Role.VIEWER):
        if role in user.roles:
            return role.value
    return None


def append_audit(
    connection: Any,
    *,
    user: AuthenticatedUser,
    action: str,
    object_type: str,
    object_id: UUID | None,
    result: str,
    correlation_id: str,
    before_hash: str | None = None,
    after_hash: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    connection.execute(
        text(
            """
            INSERT INTO audit_event (
                id, organization_id, actor_user_id, actor_role,
                action, object_type, object_id, result,
                correlation_id, before_hash, after_hash, details
            ) VALUES (
                :id, :organization_id, :actor_user_id,
                CAST(:actor_role AS app_role),
                :action, :object_type, :object_id, :result,
                :correlation_id, :before_hash, :after_hash,
                CAST(:details AS jsonb)
            )
            """
        ),
        {
            "id": uuid4(),
            "organization_id": user.organization_id,
            "actor_user_id": user.id,
            "actor_role": actor_role(user),
            "action": action,
            "object_type": object_type,
            "object_id": object_id,
            "result": result,
            "correlation_id": correlation_id,
            "before_hash": before_hash,
            "after_hash": after_hash,
            "details": json.dumps(details or {}, sort_keys=True),
        },
    )
