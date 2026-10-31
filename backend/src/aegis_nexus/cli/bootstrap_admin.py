from getpass import getpass
from uuid import uuid4

from sqlalchemy import text

from aegis_nexus.database import get_engine
from aegis_nexus.security import hash_password
from aegis_nexus.settings import get_settings


def _prompt(label: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{label}{suffix}: ").strip()
    return value or (default or "")


def main() -> None:
    settings = get_settings()
    organization_name = _prompt("Organization name", "AEGIS Synthetic Bank")
    organization_type = _prompt("Organization type", "synthetic_commercial_bank")
    timezone = _prompt("Timezone", "Asia/Oral")
    username = _prompt("Admin username", "admin")
    password = getpass("Admin password: ")
    confirmation = getpass("Confirm password: ")

    if password != confirmation:
        raise SystemExit("Passwords do not match")
    if len(password) < settings.password_min_length:
        raise SystemExit(
            f"Password must contain at least {settings.password_min_length} characters"
        )

    organization_id = uuid4()
    user_id = uuid4()
    correlation_id = f"bootstrap-{uuid4()}"

    with get_engine().begin() as connection:
        existing = connection.execute(
            text("SELECT count(*) FROM organization")
        ).scalar_one()
        if existing:
            raise SystemExit("Bootstrap refused: organization already exists")

        connection.execute(
            text(
                """
                INSERT INTO organization (
                    id, name, organization_type, timezone, status
                ) VALUES (
                    :id, :name, :organization_type, :timezone, 'active'
                )
                """
            ),
            {
                "id": organization_id,
                "name": organization_name,
                "organization_type": organization_type,
                "timezone": timezone,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO app_user (
                    id, organization_id, username, password_hash, status
                ) VALUES (
                    :id, :organization_id, :username, :password_hash, 'active'
                )
                """
            ),
            {
                "id": user_id,
                "organization_id": organization_id,
                "username": username,
                "password_hash": hash_password(password),
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO user_role (user_id, role, assigned_by)
                VALUES (:user_id, 'Admin', :user_id)
                """
            ),
            {"user_id": user_id},
        )
        connection.execute(
            text(
                """
                INSERT INTO audit_event (
                    id, organization_id, actor_user_id, actor_role,
                    action, object_type, object_id, result,
                    correlation_id, details
                ) VALUES (
                    :event_id, :organization_id, :user_id, 'Admin',
                    'users.bootstrap_admin', 'app_user', :user_id, 'success',
                    :correlation_id, '{"source":"local_cli"}'::jsonb
                )
                """
            ),
            {
                "event_id": uuid4(),
                "organization_id": organization_id,
                "user_id": user_id,
                "correlation_id": correlation_id,
            },
        )

    print("Bootstrap completed")
    print(f"organization_id={organization_id}")
    print(f"user_id={user_id}")
    print(f"username={username}")


if __name__ == "__main__":
    main()
