"""V14.6a upgrade path on a real PostgreSQL: a V14.5-era database (0001-0008)
with three approved external dataset versions is upgraded with 0009 and 0010.

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection (CI
provides one). The seed is synthetic (tests/fixtures/v14_6a_upgrade_seed.sql).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess

import pytest


PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

ROOT = Path(__file__).resolve().parents[2]
BEFORE = [
    "0001_foundation/0001_foundation.up.sql",
    "0002_simulation/0002_simulation.up.sql",
    "0002_ml_foundation.sql",
    "0003_risk_response.sql",
    "0004_migration_registry_repair.sql",
    "0005_external_ml_dataset_foundation.sql",
    "0006_external_dataset_validation_jobs.sql",
    "0007_dataset_privacy_quality_provenance.sql",
    "0008_external_dataset_approval.sql",
]
UPGRADE = ["0009_external_training_mapping.sql", "0010_external_mapping_continuous_target.sql"]
SEED = Path(__file__).parent / "fixtures" / "v14_6a_upgrade_seed.sql"
CHECKS = ROOT / "scripts" / "v14_6a_release_checks.sql"
SCORE_VERSION = "a0000000-0000-4000-8000-000000000202"

# Same identity the installer snapshots before and compares after the migrations.
SNAPSHOT = """
SELECT d.id::text, d.version_no, d.status::text, d.normalized_checksum, p.checksum, d.target_column,
       (SELECT count(*) FROM ml_dataset_approval a
         WHERE a.dataset_version_id = d.id AND a.review_submission_id IS NOT NULL),
       (SELECT s.status || ':' || s.profile_checksum FROM ml_dataset_review_submission s
         WHERE s.dataset_version_id = d.id),
       (SELECT count(*) FROM ml_dataset_column c WHERE c.dataset_version_id = d.id),
       (SELECT permitted_purpose || '/' || coalesce(retention_until::text, '-')
          FROM ml_dataset_provenance v WHERE v.dataset_version_id = d.id)
  FROM ml_external_dataset_version d LEFT JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
 WHERE d.status = 'approved' ORDER BY d.id
"""


@pytest.fixture(scope="module")
def upgraded():
    import psycopg
    from psycopg.conninfo import make_conninfo

    name = "aegis_upgrade_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
    dsn = make_conninfo(PG_DSN, dbname=name)
    with psycopg.connect(dsn, autocommit=True) as connection:
        for migration in BEFORE:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))
        connection.execute(SEED.read_text(encoding="utf-8"))
        before = connection.execute(SNAPSHOT).fetchall()
        registered_before = {r[0] for r in connection.execute("SELECT version FROM schema_migrations")}
        for migration in UPGRADE:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))
        after = connection.execute(SNAPSHOT).fetchall()
    yield {"dsn": dsn, "before": before, "after": after, "registered_before": registered_before}
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def query(env, sql: str, params=()):
    import psycopg

    with psycopg.connect(env["dsn"], autocommit=True) as connection:
        return connection.execute(sql, params).fetchall()


def test_upgrade_starts_from_v14_5_state(upgraded) -> None:
    assert {"0008"} <= upgraded["registered_before"]
    assert not {"0009", "0010"} & upgraded["registered_before"]
    assert len(upgraded["before"]) == 3


def test_migrations_register_in_order_and_preserve_approved_versions(upgraded) -> None:
    registered = [r[0] for r in query(upgraded, "SELECT version FROM schema_migrations ORDER BY applied_at, version")]
    assert registered[-2:] == ["0009", "0010"]
    assert upgraded["after"] == upgraded["before"]
    assert all(row[2] == "approved" and row[6] == 2 for row in upgraded["after"])


def test_eligibility_is_evaluated_for_every_approved_version(upgraded) -> None:
    rows = query(upgraded, """
        SELECT d.id::text, coalesce(array_agg(b.reason ORDER BY b.reason) FILTER (WHERE b.reason IS NOT NULL), '{}')
          FROM ml_external_dataset_version d
          LEFT JOIN LATERAL ml_external_training_blockers(d.id, d.organization_id) b ON true
         WHERE d.status = 'approved' GROUP BY d.id ORDER BY d.id""")
    blockers = dict(rows)
    assert len(blockers) == 3
    # Approved under 0.14 without a recorded validation job: honest blockers, no error.
    assert all("policy.validation_incomplete" in codes for codes in blockers.values())
    assert "policy.retention_missing" in blockers[SCORE_VERSION]
    assert "policy.provenance_missing" in blockers["a0000000-0000-4000-8000-000000000203"]
    for codes in blockers.values():
        assert "policy.version_not_found" not in codes and "policy.version_not_approved" not in codes


def test_score_dataset_admits_a_continuous_target_and_rejects_binary(upgraded) -> None:
    def violations(kind: str, positive_label=None) -> set[str]:
        columns = query(upgraded, "SELECT normalized_name FROM ml_dataset_column WHERE dataset_version_id = %s "
                                  "ORDER BY ordinal_no", (SCORE_VERSION,))
        roles = {"impact_score": "target", "run_id": "identifier", "split_group_id": "group",
                 "scenario_type": "feature", "likelihood": "feature"}
        document = {
            "target": {"column": "impact_score", "kind": kind, "positive_label": positive_label},
            "columns": [{"column": c, "role": roles.get(c, "ignore")} for (c,) in columns],
        }
        return {r[0] for r in query(upgraded, "SELECT code FROM ml_feature_mapping_violations(%s, %s::jsonb, %s)",
                                    (SCORE_VERSION, json.dumps(document), "impact_score"))}

    assert violations("continuous") == set()
    assert "mapping.target_type_incompatible" in violations("binary", "1")
    assert "mapping.target_kind_invalid" in violations("multiclass")


def test_no_mapping_or_training_row_is_created_by_the_upgrade(upgraded) -> None:
    assert query(upgraded, "SELECT count(*) FROM ml_feature_mapping")[0][0] == 0
    assert query(upgraded, "SELECT count(*) FROM ml_training_run")[0][0] == 0
    assert query(upgraded, "SELECT has_table_privilege('aegis_app', 'ml_training_run', 'INSERT'), "
                           "has_table_privilege('aegis_app', 'ml_training_run', 'UPDATE')")[0] == (False, False)


def test_registered_migrations_are_not_reapplied(upgraded) -> None:
    """Applying 0009 again fails: the installer must (and does) skip registered versions."""
    import psycopg

    with psycopg.connect(upgraded["dsn"], autocommit=True) as connection:
        with pytest.raises(psycopg.errors.DuplicateTable):
            connection.execute((ROOT / "migrations" / UPGRADE[0]).read_text(encoding="utf-8"))
        connection.execute("ROLLBACK")
        # The failed transaction left nothing behind.
        assert connection.execute("SELECT count(*) FROM schema_migrations WHERE version IN ('0009', '0010')").fetchone()[0] == 2


@pytest.mark.skipif(shutil.which("psql") is None, reason="psql is not installed")
def test_release_checks_script_passes_and_fails_closed(upgraded) -> None:
    def run(*variables: str) -> subprocess.CompletedProcess:
        command = ["psql", upgraded["dsn"], "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(CHECKS)]
        for variable in variables:
            command[1:1] = ["-v", variable]
        return subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)

    passed = run("min_approved=3", "require_score=1")
    assert passed.returncode == 0, passed.stderr[-2000:]
    assert "V14.6a release checks: PASS" in passed.stdout
    assert f"PASS: version {SCORE_VERSION} accepts a continuous target" in passed.stderr
    too_few = run("min_approved=4")
    assert too_few.returncode != 0 and "CHECK FAILED: 3 approved versions" in too_few.stderr
    missing_score = run("score_target=no_such_column", "require_score=1")
    assert missing_score.returncode != 0 and "no approved version with target column" in missing_score.stderr
