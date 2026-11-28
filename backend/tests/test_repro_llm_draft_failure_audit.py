"""REPRODUCTION (not a fix): the LLM draft writes failure audits with result="failure", which the
audit_event CHECK (result IN ('success', 'denied', 'failed')) rejects on PostgreSQL.

routers/llm_draft.py, failure path of the draft job: ``_audit(..., result="failure", ...)`` inside a
``try`` whose ``except`` only logs "failure audit could not be written". So every failed LLM draft
(model unavailable, invalid output, ...) leaves NO audit record.

This test runs the router's own ``_audit`` against a real PostgreSQL 17 with migrations 0001-0014
(``AEGIS_TEST_PG_DSN``, provided by CI) and passes while the defect exists:
  1. the exact failure-path call is rejected with a CHECK violation on audit_event;
  2. the same call with result="failed" (an allowed value) is stored;
  3. after the failure-path call there is no failure audit row for the job.
"""

from __future__ import annotations

import inspect
import os
import secrets
from uuid import uuid4

import pytest

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")


@pytest.fixture(scope="module")
def engine():
    import psycopg
    from psycopg.conninfo import make_conninfo
    from sqlalchemy import create_engine

    from test_external_dataset_validation_api import MIGRATIONS, ROOT

    db_name = "aegis_repro_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
    dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))
    yield create_engine("postgresql+psycopg://", creator=lambda: psycopg.connect(dsn))
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')


@pytest.fixture()
def user(engine):
    from sqlalchemy import text

    from aegis_nexus.auth import AuthenticatedUser
    from aegis_nexus.permissions import Role
    from aegis_nexus.security import hash_password

    org, user_id = uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM organization WHERE status = 'active' AND name = 'Repro org'"))
        if connection.execute(text("SELECT count(*) FROM organization WHERE status = 'active'")).scalar_one() == 0:
            connection.execute(text("INSERT INTO organization (id, name, organization_type, timezone, status) "
                                    "VALUES (:id, 'Repro org', 'bank', 'UTC', 'active')"), {"id": org})
        else:
            org = connection.execute(text("SELECT id FROM organization WHERE status = 'active'")).scalar_one()
        connection.execute(text("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                                "VALUES (:id, :org, :name, :hash, 'active')"),
                           {"id": user_id, "org": org, "name": "repro-" + secrets.token_hex(3),
                            "hash": hash_password(secrets.token_urlsafe(18))})
    return AuthenticatedUser(id=user_id, organization_id=org, username="repro", roles=frozenset({Role.MODELER}),
                             session_id=uuid4(), csrf_token_hash="x")


def test_failure_path_of_the_llm_draft_uses_result_failure() -> None:
    from aegis_nexus.routers import llm_draft

    source = inspect.getsource(llm_draft)
    assert 'object_id=job.id, result="failure"' in source


def test_failure_audit_of_the_llm_draft_is_rejected_by_the_audit_check(engine, user, monkeypatch) -> None:
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from aegis_nexus.routers import llm_draft

    monkeypatch.setattr(llm_draft, "get_engine", lambda: engine)
    job_id = uuid4()
    details = {"llm_model": "qwen2.5:7b-instruct", "error": "llm_draft.unavailable", "input_chars": 120}

    # 1. exactly the call of the failure path in routers/llm_draft.py
    with pytest.raises(IntegrityError) as caught:
        llm_draft._audit(user, "repro-correlation-1", action="imports.llm_draft", object_type="import_draft",
                         object_id=job_id, result="failure", details=details)
    assert "audit_event_result_check" in str(caught.value) or "check constraint" in str(caught.value).lower()

    # 2. the same record with an allowed value is stored
    llm_draft._audit(user, "repro-correlation-2", action="imports.llm_draft", object_type="import_draft",
                     object_id=job_id, result="failed", details=details)

    # 3. the failure-path call left no record; only the allowed-value record exists
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT result, correlation_id FROM audit_event WHERE object_id = :id ORDER BY occurred_at"),
                                  {"id": job_id}).all()
    assert [tuple(row) for row in rows] == [("failed", "repro-correlation-2")]
