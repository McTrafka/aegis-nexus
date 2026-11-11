"""List administrators or add another administrator to an existing organization.

Local administrative procedure, deliberately not exposed through the HTTP API
(the OpenAPI contract has no user-management routes). ``bootstrap_admin`` only
creates the very first administrator and refuses to run again; this command
covers additional administrators, e.g. the second and third approvers required
by the two-person governance steps.

Usage (inside the API container)::

    # who holds the Admin role
    python -m aegis_nexus.cli.create_admin --list

    # add an administrator; the actor must be an active Admin of the same organization
    python -m aegis_nexus.cli.create_admin --actor aegisadmin --username admin2

The password is read interactively (or from standard input when it is not a
terminal) so it never appears in the process list or shell history. The new
user gets exactly one role, ``Admin``; an audit event ``users.create_admin`` is
written in the same transaction. The password is never written to the audit.
"""

from __future__ import annotations

import argparse
from getpass import getpass
import sys
from uuid import uuid4

from sqlalchemy import text

from aegis_nexus.database import get_engine
from aegis_nexus.permissions import Permission, Role, has_permission
from aegis_nexus.settings import get_settings


def _read_password() -> str | None:
    if sys.stdin.isatty():
        password = getpass("New admin password: ")
        if password != getpass("Confirm password: "):
            print("FAIL: passwords do not match", file=sys.stderr)
            return None
        return password
    return sys.stdin.readline().rstrip("\r\n")


def _list_admins() -> int:
    with get_engine().connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT o.name AS organization, u.username, u.status, u.last_login_at
                  FROM app_user u
                  JOIN user_role r ON r.user_id = u.id AND r.role = 'Admin'
                  JOIN organization o ON o.id = u.organization_id
                 ORDER BY o.name, u.created_at
                """
            )
        ).mappings().all()
    for row in rows:
        print(f"{row['organization']}\t{row['username']}\t{row['status']}\tlast_login={row['last_login_at']}")
    active = sum(1 for row in rows if row["status"] == "active")
    print(f"admins_total={len(rows)} admins_active={active}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List administrators or add another administrator")
    parser.add_argument("--list", action="store_true", help="print users holding the Admin role and exit")
    parser.add_argument("--actor", help="username of an active administrator performing the change")
    parser.add_argument("--username", help="username of the new administrator (1-128 characters)")
    args = parser.parse_args(argv)

    if args.list:
        return _list_admins()
    if not args.actor or not args.username:
        parser.error("--actor and --username are required unless --list is given")

    username = args.username.strip()
    if not 1 <= len(username) <= 128:
        print("FAIL: username must contain 1-128 characters", file=sys.stderr)
        return 2
    password = _read_password()
    if password is None:
        return 2
    min_length = get_settings().password_min_length
    if len(password) < min_length:
        print(f"FAIL: password must contain at least {min_length} characters", file=sys.stderr)
        return 2

    from aegis_nexus.security import hash_password

    with get_engine().begin() as connection:
        actor = connection.execute(
            text(
                """
                SELECT u.id, u.organization_id, array_agg(r.role::text) AS roles
                  FROM app_user u
                  JOIN user_role r ON r.user_id = u.id
                 WHERE u.username = :username AND u.status = 'active'
                 GROUP BY u.id, u.organization_id
                """
            ),
            {"username": args.actor},
        ).mappings().all()
        if len(actor) != 1:
            print("FAIL: active actor not found (or ambiguous across organizations)", file=sys.stderr)
            return 1
        actor = actor[0]
        if not has_permission({Role(role) for role in actor["roles"]}, Permission.USERS_MANAGE):
            print("FAIL: the actor lacks users:manage", file=sys.stderr)
            return 1
        exists = connection.execute(
            text("SELECT 1 FROM app_user WHERE organization_id = :org AND username = :username"),
            {"org": actor["organization_id"], "username": username},
        ).first()
        if exists:
            print("FAIL: a user with this username already exists in the organization", file=sys.stderr)
            return 1

        user_id = uuid4()
        connection.execute(
            text(
                """
                INSERT INTO app_user (id, organization_id, username, password_hash, status)
                VALUES (:id, :org, :username, :password_hash, 'active')
                """
            ),
            {"id": user_id, "org": actor["organization_id"], "username": username,
             "password_hash": hash_password(password)},
        )
        connection.execute(
            text("INSERT INTO user_role (user_id, role, assigned_by) VALUES (:user_id, 'Admin', :actor)"),
            {"user_id": user_id, "actor": actor["id"]},
        )
        connection.execute(
            text(
                """
                INSERT INTO audit_event (
                    id, organization_id, actor_user_id, actor_role,
                    action, object_type, object_id, result, correlation_id, details
                ) VALUES (
                    :event_id, :org, :actor, 'Admin',
                    'users.create_admin', 'app_user', :user_id, 'success', :correlation,
                    '{"source":"local_cli"}'::jsonb
                )
                """
            ),
            {"event_id": uuid4(), "org": actor["organization_id"], "actor": actor["id"],
             "user_id": user_id, "correlation": f"cli-create-admin-{uuid4()}"},
        )

    print(f"OK: administrator created username={username} user_id={user_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
