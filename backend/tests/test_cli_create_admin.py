"""Local CLI for additional administrators on a real PostgreSQL.

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection (CI
provides one). All users and passwords are synthetic and generated here.
"""

from __future__ import annotations

import io
import os
from pathlib import Path
import secrets
from uuid import uuid4

import pytest


PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "it-" + secrets.token_hex(12)


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_it_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute(
            "DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$"
        )
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute(
            (ROOT / "migrations/0001_foundation/0001_foundation.up.sql").read_text(encoding="utf-8")
        )

    work = tmp_path_factory.mktemp("cli-create-admin")
    # CI uses trust auth; the settings only require a non-empty password file.
    (work / "db_password").write_text(params.get("password") or "trust-auth-unused", encoding="utf-8")
    overrides = {
        "AEGIS_DB_HOST": params.get("host", "localhost"),
        "AEGIS_DB_PORT": str(params.get("port", "5432")),
        "AEGIS_DB_NAME": db_name,
        "AEGIS_DB_USER": params.get("user", "postgres"),
        "AEGIS_DB_PASSWORD_FILE": str(work / "db_password"),
        "AEGIS_COOKIE_SECURE": "false",
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)

    from aegis_nexus.database import get_engine
    from aegis_nexus.security import hash_password
    from aegis_nexus.settings import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()

    org = uuid4()
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO organization (id, name, organization_type, timezone, status) "
            "VALUES (%s, 'Org A', 'bank', 'UTC', 'active')",
            (org,),
        )
        for name, role in [("aegisadmin", "Admin"), ("analyst", "Analyst")]:
            user_id = uuid4()
            connection.execute(
                "INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                "VALUES (%s, %s, %s, %s, 'active')",
                (user_id, org, name, hash_password(PASSWORD)),
            )
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role))

    yield {"db_dsn": db_dsn}

    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')


def _sql(env, query: str, params=()):
    import psycopg

    with psycopg.connect(env["db_dsn"], autocommit=True) as connection:
        return connection.execute(query, params).fetchall()


def test_create_admin_cli(env, monkeypatch, capsys) -> None:
    from aegis_nexus.cli.create_admin import main
    from aegis_nexus.security import verify_password

    new_password = "adm-" + secrets.token_hex(12)

    monkeypatch.setattr("sys.stdin", io.StringIO(new_password + "\n"))
    assert main(["--actor", "analyst", "--username", "admin2"]) == 1
    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    assert main(["--actor", "aegisadmin", "--username", "admin2"]) == 2
    monkeypatch.setattr("sys.stdin", io.StringIO(new_password + "\n"))
    assert main(["--actor", "aegisadmin", "--username", "aegisadmin"]) == 1

    for username in ("admin2", "admin3"):
        monkeypatch.setattr("sys.stdin", io.StringIO(new_password + "\n"))
        assert main(["--actor", "aegisadmin", "--username", username]) == 0

    rows = _sql(
        env,
        "SELECT u.username, u.password_hash, r.role::text, a.username FROM app_user u "
        "JOIN user_role r ON r.user_id = u.id JOIN app_user a ON a.id = r.assigned_by "
        "WHERE u.username IN ('admin2', 'admin3') ORDER BY u.username",
    )
    assert [(row[0], row[2], row[3]) for row in rows] == [
        ("admin2", "Admin", "aegisadmin"),
        ("admin3", "Admin", "aegisadmin"),
    ]
    assert all(verify_password(row[1], new_password) for row in rows)

    audit = _sql(env, "SELECT details::text FROM audit_event WHERE action = 'users.create_admin'")
    assert len(audit) == 2 and all(new_password not in row[0] for row in audit)

    capsys.readouterr()
    assert main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "admins_total=3 admins_active=3" in out
    assert new_password not in out
