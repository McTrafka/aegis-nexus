from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
from secrets import compare_digest
from typing import Any
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import text

from aegis_nexus.database import get_engine
from aegis_nexus.permissions import Role
from aegis_nexus.problem import ProblemException
from aegis_nexus.security import (
    hash_password,
    hash_token,
    new_csrf_token,
    new_session_token,
    password_needs_rehash,
    verify_password,
)
from aegis_nexus.settings import get_settings


@dataclass(frozen=True)
class AuthenticatedUser:
    id: UUID
    organization_id: UUID
    username: str
    roles: frozenset[Role]
    session_id: UUID
    csrf_token_hash: str


@dataclass(frozen=True)
class LoginResult:
    session_token: str
    csrf_token: str
    expires_at: datetime


def _actor_role(roles: set[Role] | frozenset[Role]) -> str | None:
    for role in (Role.ADMIN, Role.MODELER, Role.ANALYST, Role.VIEWER):
        if role in roles:
            return role.value
    return None


def _audit(
    connection: Any,
    *,
    organization_id: UUID,
    actor_user_id: UUID | None,
    actor_role: str | None,
    action: str,
    result: str,
    correlation_id: str,
    object_type: str = "auth_session",
    object_id: UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    connection.execute(
        text(
            """
            INSERT INTO audit_event (
                id, organization_id, actor_user_id, actor_role,
                action, object_type, object_id, result,
                correlation_id, details
            ) VALUES (
                :id, :organization_id, :actor_user_id, CAST(:actor_role AS app_role),
                :action, :object_type, :object_id, :result,
                :correlation_id, CAST(:details AS jsonb)
            )
            """
        ),
        {
            "id": uuid4(),
            "organization_id": organization_id,
            "actor_user_id": actor_user_id,
            "actor_role": actor_role,
            "action": action,
            "object_type": object_type,
            "object_id": object_id,
            "result": result,
            "correlation_id": correlation_id,
            "details": json.dumps(details or {}),
        },
    )


def authenticate(
    *,
    username: str,
    password: str,
    correlation_id: str,
    client_ip: str | None,
    user_agent: str | None,
) -> LoginResult:
    settings = get_settings()
    now = datetime.now(UTC)

    with get_engine().connect() as connection:
        active_org_id = connection.execute(
            text("SELECT id FROM organization WHERE status = 'active' LIMIT 1")
        ).scalar_one_or_none()
        if active_org_id is None:
            raise ProblemException(
                status=503,
                code="auth.not_configured",
                title="Authentication unavailable",
                detail="Local authentication is not configured",
            )

        user = connection.execute(
            text(
                """
                SELECT id, organization_id, username, password_hash, status,
                       failed_login_count, locked_until
                FROM app_user
                WHERE organization_id = :organization_id
                  AND lower(username) = lower(:username)
                FOR UPDATE
                """
            ),
            {"organization_id": active_org_id, "username": username},
        ).mappings().one_or_none()

        if user is None:
            hash_password(password)
            _audit(
                connection,
                organization_id=active_org_id,
                actor_user_id=None,
                actor_role=None,
                action="auth.login",
                result="denied",
                correlation_id=correlation_id,
                details={"reason": "invalid_credentials"},
            )
            connection.commit()
            raise ProblemException(
                status=401,
                code="auth.invalid_credentials",
                title="Authentication failed",
                detail="Invalid username or password",
            )

        roles = {
            Role(value)
            for value in connection.execute(
                text("SELECT role::text FROM user_role WHERE user_id = :user_id"),
                {"user_id": user["id"]},
            ).scalars()
        }

        locked_until = user["locked_until"]
        if user["status"] != "active" or (locked_until and locked_until > now):
            _audit(
                connection,
                organization_id=user["organization_id"],
                actor_user_id=user["id"],
                actor_role=_actor_role(roles),
                action="auth.login",
                result="denied",
                correlation_id=correlation_id,
                details={"reason": "account_unavailable"},
            )
            connection.commit()
            raise ProblemException(
                status=401,
                code="auth.invalid_credentials",
                title="Authentication failed",
                detail="Invalid username or password",
            )

        if not verify_password(user["password_hash"], password):
            failure_count = user["failed_login_count"] + 1
            new_locked_until = None
            if failure_count >= settings.login_max_attempts:
                new_locked_until = now + timedelta(minutes=settings.login_lock_minutes)
            connection.execute(
                text(
                    """
                    UPDATE app_user
                    SET failed_login_count = :failure_count,
                        locked_until = :locked_until
                    WHERE id = :user_id
                    """
                ),
                {
                    "failure_count": failure_count,
                    "locked_until": new_locked_until,
                    "user_id": user["id"],
                },
            )
            _audit(
                connection,
                organization_id=user["organization_id"],
                actor_user_id=user["id"],
                actor_role=_actor_role(roles),
                action="auth.login",
                result="denied",
                correlation_id=correlation_id,
                details={"reason": "invalid_credentials"},
            )
            connection.commit()
            raise ProblemException(
                status=401,
                code="auth.invalid_credentials",
                title="Authentication failed",
                detail="Invalid username or password",
            )

        if not roles:
            _audit(
                connection,
                organization_id=user["organization_id"],
                actor_user_id=user["id"],
                actor_role=None,
                action="auth.login",
                result="denied",
                correlation_id=correlation_id,
                details={"reason": "no_role"},
            )
            connection.commit()
            raise ProblemException(
                status=403,
                code="auth.forbidden",
                title="Permission denied",
                detail="User has no assigned role",
            )

        new_hash = user["password_hash"]
        if password_needs_rehash(new_hash):
            new_hash = hash_password(password)

        session_token = new_session_token()
        csrf_token = new_csrf_token()
        session_id = uuid4()
        expires_at = now + timedelta(minutes=settings.session_ttl_minutes)

        connection.execute(
            text(
                """
                UPDATE app_user
                SET password_hash = :password_hash,
                    failed_login_count = 0,
                    locked_until = NULL,
                    last_login_at = :now
                WHERE id = :user_id
                """
            ),
            {"password_hash": new_hash, "now": now, "user_id": user["id"]},
        )
        connection.execute(
            text(
                """
                INSERT INTO auth_session (
                    id, user_id, token_hash, csrf_token_hash,
                    expires_at, client_ip, user_agent
                ) VALUES (
                    :id, :user_id, :token_hash, :csrf_token_hash,
                    :expires_at, CAST(:client_ip AS inet), :user_agent
                )
                """
            ),
            {
                "id": session_id,
                "user_id": user["id"],
                "token_hash": hash_token(session_token),
                "csrf_token_hash": hash_token(csrf_token),
                "expires_at": expires_at,
                "client_ip": client_ip,
                "user_agent": (user_agent or "")[:512] or None,
            },
        )
        connection.execute(
            text(
                """
                UPDATE auth_session
                SET revoked_at = :now
                WHERE user_id = :user_id
                  AND id <> :session_id
                  AND revoked_at IS NULL
                  AND expires_at <= :now
                """
            ),
            {"now": now, "user_id": user["id"], "session_id": session_id},
        )
        _audit(
            connection,
            organization_id=user["organization_id"],
            actor_user_id=user["id"],
            actor_role=_actor_role(roles),
            action="auth.login",
            result="success",
            correlation_id=correlation_id,
            object_id=session_id,
        )
        connection.commit()

    return LoginResult(
        session_token=session_token,
        csrf_token=csrf_token,
        expires_at=expires_at,
    )


def current_user_from_request(request: Request) -> AuthenticatedUser:
    settings = get_settings()
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise ProblemException(
            status=401,
            code="auth.required",
            title="Authentication required",
            detail="A valid session is required",
        )

    with get_engine().begin() as connection:
        row = connection.execute(
            text(
                """
                SELECT s.id AS session_id, s.csrf_token_hash,
                       u.id AS user_id, u.organization_id, u.username
                FROM auth_session s
                JOIN app_user u ON u.id = s.user_id
                JOIN organization o ON o.id = u.organization_id
                WHERE s.token_hash = :token_hash
                  AND s.revoked_at IS NULL
                  AND s.expires_at > clock_timestamp()
                  AND u.status = 'active'
                  AND o.status = 'active'
                FOR UPDATE OF s
                """
            ),
            {"token_hash": hash_token(raw_token)},
        ).mappings().one_or_none()
        if row is None:
            raise ProblemException(
                status=401,
                code="auth.required",
                title="Authentication required",
                detail="A valid session is required",
            )

        roles = frozenset(
            Role(value)
            for value in connection.execute(
                text("SELECT role::text FROM user_role WHERE user_id = :user_id"),
                {"user_id": row["user_id"]},
            ).scalars()
        )
        connection.execute(
            text("UPDATE auth_session SET last_seen_at = clock_timestamp() WHERE id = :id"),
            {"id": row["session_id"]},
        )

    if not roles:
        raise ProblemException(
            status=403,
            code="auth.forbidden",
            title="Permission denied",
            detail="User has no assigned role",
        )
    return AuthenticatedUser(
        id=row["user_id"],
        organization_id=row["organization_id"],
        username=row["username"],
        roles=roles,
        session_id=row["session_id"],
        csrf_token_hash=row["csrf_token_hash"],
    )


def validate_csrf(request: Request, user: AuthenticatedUser) -> None:
    settings = get_settings()
    cookie_token = request.cookies.get(settings.csrf_cookie_name, "")
    header_token = request.headers.get("X-CSRF-Token", "")
    if (
        not cookie_token
        or not header_token
        or not compare_digest(cookie_token, header_token)
        or not compare_digest(hash_token(header_token), user.csrf_token_hash)
    ):
        raise ProblemException(
            status=403,
            code="auth.csrf_invalid",
            title="CSRF validation failed",
            detail="A valid CSRF token is required",
        )


def revoke_session(*, user: AuthenticatedUser, correlation_id: str) -> None:
    with get_engine().begin() as connection:
        connection.execute(
            text(
                "UPDATE auth_session SET revoked_at = clock_timestamp() "
                "WHERE id = :session_id AND revoked_at IS NULL"
            ),
            {"session_id": user.session_id},
        )
        _audit(
            connection,
            organization_id=user.organization_id,
            actor_user_id=user.id,
            actor_role=_actor_role(user.roles),
            action="auth.logout",
            result="success",
            correlation_id=correlation_id,
            object_id=user.session_id,
        )


def audit_permission_denied(
    *,
    user: AuthenticatedUser,
    correlation_id: str,
    permission: str,
) -> None:
    with get_engine().begin() as connection:
        _audit(
            connection,
            organization_id=user.organization_id,
            actor_user_id=user.id,
            actor_role=_actor_role(user.roles),
            action="authorization.check",
            result="denied",
            correlation_id=correlation_id,
            object_type="permission",
            details={"permission": permission},
        )
