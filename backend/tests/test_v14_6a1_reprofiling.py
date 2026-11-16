"""V14.6a.1 static checks and the 0011 upgrade path.

The API behaviour (regression for the target column, re-profiling into v2, RBAC,
CSRF, guards) is covered on a real PostgreSQL by test_external_training_api.py.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "migrations"
MIGRATION = MIGRATIONS / "0011_external_dataset_reprofiling.sql"
INSTALLER = ROOT / "install_v14_6a1.sh"
PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")


def text() -> str:
    return MIGRATION.read_text(encoding="utf-8")


# ----------------------------------------------------------------- migration 0011


def test_0011_is_transactional_forward_only_and_registered() -> None:
    numbered = sorted(p.name for p in MIGRATIONS.iterdir() if re.match(r"^\d{4}_", p.name))
    # 0012 (V14.6b prepare worker) follows; 0011 itself stays unchanged.
    assert numbered[numbered.index("0011_external_dataset_reprofiling.sql") + 1] == "0012_external_training_prep_worker.sql"
    sql = text()
    assert "\nBEGIN;" in sql and sql.rstrip().endswith("COMMIT;")
    assert "VALUES ('0011', 'V14.6a.1 external dataset re-profiling into a new version')" in sql
    for forbidden in ("DROP TABLE", "DROP COLUMN", "TRUNCATE", "DELETE FROM", "UPDATE ", "CREATE TABLE",
                      "ml_external_dataset_version SET", "ml_dataset_approval", "ml_dataset_provenance",
                      "ml_training_run", "GRANT ", "REVOKE "):
        assert forbidden not in sql, forbidden


def test_0011_keeps_initial_idempotency_and_limits_active_jobs() -> None:
    sql = text()
    assert "DROP INDEX ux_ml_validation_job_effective;" in sql
    assert re.search(r"ux_ml_validation_job_initial\s+ON ml_dataset_validation_job \(asset_id, profiler_version\)\s+"
                     r"WHERE status IN \('queued', 'running', 'completed'\) AND based_on_version_id IS NULL", sql)
    assert re.search(r"ux_ml_validation_job_one_active_per_asset\s+ON ml_dataset_validation_job \(asset_id\)\s+"
                     r"WHERE status IN \('queued', 'running'\)", sql)
    assert "CHECK (based_on_version_id IS NULL OR target_column IS NOT NULL)" in sql
    assert "REFERENCES ml_external_dataset_version (id, organization_id)" in sql
    assert "base version does not belong to the asset" in sql
    assert "target column is not a profiled column of the base version" in sql


def test_earlier_migrations_are_untouched_by_this_release() -> None:
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("git history is not available (release tree / image)")
    changed = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--name-only", "1fd92ac2e8b43863e4a8f4aef5bfba425b1c90c0", "--", "migrations"],
        capture_output=True, text=True, check=False,
    )
    if changed.returncode != 0:
        pytest.skip("git history is not available")
    assert changed.stdout.split() in ([], ["migrations/0011_external_dataset_reprofiling.sql"])


# ------------------------------------------------------------------------ API code


def test_reprofile_never_copies_governance_or_touches_the_base() -> None:
    source = (ROOT / "backend" / "src" / "aegis_nexus" / "external_dataset_validation_jobs.py").read_text(encoding="utf-8")
    block = source.split("def create_reprofile_job(", 1)[1].split("\ndef ", 1)[0]
    for forbidden in ("ml_dataset_provenance", "ml_dataset_approval", "ml_dataset_review_submission",
                      "ml_data_finding_resolution", "UPDATE ml_external_dataset_version", "INSERT INTO ml_external_dataset_version"):
        assert forbidden not in block, forbidden
    assert "ml.external_datasets.validation_job.reprofile" in source
    assert '"based_on_version_id"' in source
    router = (ROOT / "backend" / "src" / "aegis_nexus" / "routers" / "external_datasets.py").read_text(encoding="utf-8")
    endpoint = router.split('"/versions/{version_id}/reprofiling-jobs"', 1)[1].split("\n@router", 1)[0]
    assert "validate_csrf(request, user)" in endpoint and "user: ExternalDatasetValidator" in endpoint


# ---------------------------------------------------------------------- installer


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not installed")
def test_installer_parses() -> None:
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True, check=False).returncode == 0


def test_installer_targets_0_15_1_with_migration_0011_only() -> None:
    installer = INSTALLER.read_text(encoding="utf-8")
    assert installer.startswith("#!/usr/bin/env bash\nset -Eeuo pipefail")
    assert 'EXPECTED_API_VERSION="0.15.1-working"' in installer
    assert 'EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.4.1-working"' in installer
    assert 'V14_6A_MIGRATIONS=(\n    "0011:0011_external_dataset_reprofiling.sql"\n)' in installer
    assert "REQUIRED_EARLIER_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008 0009 0010)" in installer
    assert 'git show "${RELEASE}:install_v14_6a1.sh" | cmp -s - "$SELF_PATH"' in installer
    assert "BASELINE_BRANCHES=(origin/main)" in installer
    assert "ux_ml_validation_job_effective" in installer and "0011 job indexes are not in place" in installer
    assert '"$APPROVED_AFTER" != "$APPROVED_BEFORE"' in installer
    assert "/reprofiling-jobs" in installer and 'assert version == "0.15.1-working"' in installer
    rollback = installer.split("rollback_runtime() {", 1)[1].split("\nfail() {", 1)[0]
    for forbidden in ("pg_restore", "psql", "DROP "):
        assert forbidden not in rollback
    for secret_output in ("set -x", 'echo "$PASSWORD', 'cat "$PROJECT_DIR/secrets'):
        assert secret_output not in installer


def test_release_documentation() -> None:
    readme = (ROOT / "README_RELEASE_V14_6A1.md").read_text(encoding="utf-8")
    for required in ("install_v14_6a1.sh --preflight", "nohup setsid", "Root cause", "Rollback",
                     "Known limitations", "reprofiling-jobs", "0011"):
        assert required in readme, required


# ----------------------------------------------------------------- upgrade 0010 -> 0011


@pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")
def test_upgrade_0010_to_0011_keeps_jobs_versions_and_approvals() -> None:
    import psycopg
    from psycopg.conninfo import make_conninfo

    before = [
        "0001_foundation/0001_foundation.up.sql", "0002_simulation/0002_simulation.up.sql",
        "0002_ml_foundation.sql", "0003_risk_response.sql", "0004_migration_registry_repair.sql",
        "0005_external_ml_dataset_foundation.sql", "0006_external_dataset_validation_jobs.sql",
        "0007_dataset_privacy_quality_provenance.sql", "0008_external_dataset_approval.sql",
    ]
    name = "aegis_upgrade11_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
    dsn = make_conninfo(PG_DSN, dbname=name)
    snapshot_sql = ("SELECT d.id::text, d.status::text, d.normalized_checksum, d.target_column, "
                    "(SELECT count(*) FROM ml_dataset_approval a WHERE a.dataset_version_id = d.id) "
                    "FROM ml_external_dataset_version d ORDER BY d.id")
    try:
        with psycopg.connect(dsn, autocommit=True) as connection:
            for migration in before:
                connection.execute((MIGRATIONS / migration).read_text(encoding="utf-8"))
            connection.execute((Path(__file__).parent / "fixtures" / "v14_6a_upgrade_seed.sql").read_text(encoding="utf-8"))
            for migration in ("0009_external_training_mapping.sql", "0010_external_mapping_continuous_target.sql"):
                connection.execute((MIGRATIONS / migration).read_text(encoding="utf-8"))
            # One completed initial job per seeded version, as on the server.
            connection.execute("""
                SET session_replication_role = replica;
                INSERT INTO ml_dataset_validation_job (id, organization_id, asset_id, dataset_name, status,
                    profiler_version, max_rows, asset_status_before, dataset_version_id, outcome, requested_by,
                    started_at, completed_at)
                SELECT gen_random_uuid(), d.organization_id, d.asset_id, d.name, 'completed', 'external-profiler-2.0',
                       500000, 'quarantined', d.id, 'review_required', d.created_by, now(), now()
                  FROM ml_external_dataset_version d;
                SET session_replication_role = origin;
            """)
            versions_before = connection.execute(snapshot_sql).fetchall()
            jobs_before = connection.execute("SELECT count(*) FROM ml_dataset_validation_job").fetchone()[0]
            connection.execute(MIGRATION.read_text(encoding="utf-8"))
            assert connection.execute(snapshot_sql).fetchall() == versions_before
            assert connection.execute("SELECT count(*) FROM ml_dataset_validation_job").fetchone()[0] == jobs_before == 3
            assert connection.execute(
                "SELECT count(*) FROM ml_dataset_validation_job WHERE based_on_version_id IS NOT NULL").fetchone()[0] == 0
            assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == "0011"
            job = connection.execute(
                "SELECT organization_id, asset_id, requested_by FROM ml_dataset_validation_job "
                "WHERE dataset_version_id = 'a0000000-0000-4000-8000-000000000202'").fetchone()
            insert = ("INSERT INTO ml_dataset_validation_job (id, organization_id, asset_id, dataset_name, target_column, "
                      "status, profiler_version, max_rows, asset_status_before, requested_by, based_on_version_id) "
                      "VALUES (gen_random_uuid(), %s, %s, 'synthetic_2', %s, 'queued', 'external-profiler-2.0', 10, "
                      "'profiled', %s, %s)")
            # The initial job still blocks a second initial validation of the file ...
            with pytest.raises(psycopg.errors.UniqueViolation):
                connection.execute(insert, (job[0], job[1], None, job[2], None))
            # ... but a re-profiling job of the approved version with its numeric score target is accepted.
            connection.execute(insert, (job[0], job[1], "impact_score", job[2], "a0000000-0000-4000-8000-000000000202"))
            assert connection.execute(snapshot_sql).fetchall() == versions_before
            with pytest.raises(psycopg.errors.DuplicateColumn):
                connection.execute(MIGRATION.read_text(encoding="utf-8"))
            connection.execute("ROLLBACK")
    finally:
        with psycopg.connect(PG_DSN, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
