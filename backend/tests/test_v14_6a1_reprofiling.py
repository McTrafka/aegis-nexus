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


# ------------------------------------------- applied migrations are never rewritten
#
# Every migration file that exists in the base revision of the change under test is
# immutable: it may not be modified, deleted, renamed, have its type or mode changed.
# Only new regular files may be added (forward-only migrations).
#
# Base revision:
#   * AEGIS_MIGRATION_BASE_SHA, when set and not all zeros — CI sets it to the PR base
#     SHA (pull_request) or to the previous SHA of the push (push);
#   * in CI without it (workflow_dispatch, first push of a branch): the first parent
#     of HEAD;
#   * locally without it: the merge-base of HEAD and origin/main.
# In CI a missing Git repository, base commit or history is a failure, never a skip.
# Outside CI the check is skipped only when there is no Git repository at all (a
# release tree or an image).

MIGRATION_BASE_ENV = "AEGIS_MIGRATION_BASE_SHA"
_REGULAR_FILE_MODES = {"100644", "100755"}


class MigrationGuardFailure(AssertionError):
    """The immutability of existing migrations could not be proven."""


def _in_ci(env: dict[str, str]) -> bool:
    return env.get("GITHUB_ACTIONS", "").lower() == "true" or env.get("CI", "").lower() in {"true", "1"}


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "core.quotepath=false", *args],
        capture_output=True, text=True, check=False,
    )


def _no_git_repository(root: Path) -> str | None:
    if shutil.which("git") is None:
        return "git is not installed"
    if not (root / ".git").exists():
        return f"{root} is not a Git repository (release tree / image)"
    if _git(root, "rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
        return f"{root} is not a Git work tree"
    return None


def resolve_migration_base(root: Path, env: dict[str, str]) -> str:
    explicit = env.get(MIGRATION_BASE_ENV, "").strip()
    if explicit and not re.fullmatch(r"0+", explicit):
        candidate, source = explicit, MIGRATION_BASE_ENV
    elif _in_ci(env):
        candidate, source = "HEAD^1", "first parent of HEAD"
    else:
        if _git(root, "rev-parse", "--verify", "-q", "refs/remotes/origin/main^{commit}").returncode != 0:
            raise MigrationGuardFailure(
                f"origin/main is not available: run `git fetch origin main` or set {MIGRATION_BASE_ENV}")
        merge_base = _git(root, "merge-base", "HEAD", "refs/remotes/origin/main")
        if merge_base.returncode != 0:
            raise MigrationGuardFailure(
                "HEAD and origin/main have no merge-base in this clone (shallow history?): "
                f"fetch more history or set {MIGRATION_BASE_ENV}")
        candidate, source = merge_base.stdout.strip(), "merge-base of HEAD and origin/main"
    resolved = _git(root, "rev-parse", "--verify", "-q", f"{candidate}^{{commit}}")
    if resolved.returncode != 0:
        raise MigrationGuardFailure(
            f"base revision {candidate} ({source}) is not available in this clone: "
            "the checkout needs the Git history of the change (fetch-depth: 0)")
    base = resolved.stdout.strip()
    if _git(root, "merge-base", "--is-ancestor", base, "HEAD").returncode != 0:
        raise MigrationGuardFailure(f"base revision {base} ({source}) is not an ancestor of HEAD")
    return base


def migration_violations(root: Path, base: str) -> list[str]:
    """Changes to `migrations/` since `base` other than added regular files.

    Checks both the committed state (base..HEAD) and the work tree, renames are not
    detected on purpose (a rename is a deletion of an existing migration).
    """
    violations: set[str] = set()
    for revisions in ((base, "HEAD"), (base,)):
        diff = _git(root, "diff", "--raw", "-z", "--no-renames", "--no-ext-diff", "--no-textconv",
                    *revisions, "--", "migrations")
        if diff.returncode != 0:
            raise MigrationGuardFailure(f"git diff {' '.join(revisions)} failed: {diff.stderr.strip()}")
        fields = diff.stdout.split("\0")
        for meta, path in zip(fields[0::2], fields[1::2]):
            old_mode, new_mode, _old, _new, status = meta.lstrip(":").split()
            if status == "A" and new_mode in _REGULAR_FILE_MODES:
                continue
            violations.add(f"{status} {path} (mode {old_mode} -> {new_mode})")
    return sorted(violations)


def check_existing_migrations(root: Path, env: dict[str, str]) -> tuple[str, str]:
    """("skip", reason) or ("pass", base); raises MigrationGuardFailure otherwise."""
    missing = _no_git_repository(root)
    if missing:
        if _in_ci(env):
            raise MigrationGuardFailure(f"{missing}: in CI the migration immutability check must run")
        return "skip", missing
    base = resolve_migration_base(root, env)
    violations = migration_violations(root, base)
    if violations:
        raise MigrationGuardFailure(
            f"existing migrations changed since {base}; add a new forward-only migration instead:\n  "
            + "\n  ".join(violations))
    return "pass", base


def test_existing_migrations_are_never_rewritten() -> None:
    outcome, detail = check_existing_migrations(ROOT, dict(os.environ))
    if outcome == "skip":
        pytest.skip(detail)


def _repo(tmp_path: Path) -> Path:
    """A throw-away repository: base commit with 0001/0002, origin/main at the base."""
    repo = tmp_path / "repo"
    (repo / "migrations").mkdir(parents=True)
    _run_git(repo, "init", "-q", "-b", "main")
    (repo / "migrations" / "0001_init.sql").write_text("BEGIN;\nSELECT 1;\nCOMMIT;\n", encoding="utf-8")
    (repo / "migrations" / "0002_next.sql").write_text("BEGIN;\nSELECT 2;\nCOMMIT;\n", encoding="utf-8")
    (repo / "README.md").write_text("synthetic\n", encoding="utf-8")
    _commit(repo, "base")
    _run_git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _run_git(repo, "switch", "-q", "-c", "change")
    return repo


def _run_git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=ci", "-c", "user.email=ci@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        capture_output=True, text=True, check=True,
    )
    return done.stdout.strip()


def _commit(repo: Path, message: str) -> str:
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _run_git(repo, "rev-parse", "HEAD")


def _base(repo: Path) -> str:
    return _run_git(repo, "rev-parse", "refs/remotes/origin/main")


LOCAL: dict[str, str] = {}
CI_PUSH: dict[str, str] = {"GITHUB_ACTIONS": "true"}

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


@requires_git
def test_guard_passes_when_migrations_are_unchanged(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "README.md").write_text("changed outside migrations\n", encoding="utf-8")
    _commit(repo, "docs only")
    assert check_existing_migrations(repo, LOCAL) == ("pass", _base(repo))
    assert check_existing_migrations(repo, {**CI_PUSH, MIGRATION_BASE_ENV: _base(repo)}) == ("pass", _base(repo))


@requires_git
def test_guard_passes_for_a_new_migration(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "migrations" / "0003_new.sql").write_text("BEGIN;\nSELECT 3;\nCOMMIT;\n", encoding="utf-8")
    _commit(repo, "add 0003")
    # pull_request / push: the explicit base SHA; workflow_dispatch: the first parent of HEAD
    assert check_existing_migrations(repo, {**CI_PUSH, MIGRATION_BASE_ENV: _base(repo)})[0] == "pass"
    assert check_existing_migrations(repo, {**CI_PUSH, MIGRATION_BASE_ENV: "0" * 40})[0] == "pass"
    assert check_existing_migrations(repo, CI_PUSH)[0] == "pass"
    assert check_existing_migrations(repo, LOCAL)[0] == "pass"


@requires_git
def test_guard_fails_when_an_existing_migration_is_modified(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "migrations" / "0002_next.sql").write_text("BEGIN;\nSELECT 22;\nCOMMIT;\n", encoding="utf-8")
    _commit(repo, "rewrite 0002")
    with pytest.raises(MigrationGuardFailure, match=r"M migrations/0002_next\.sql"):
        check_existing_migrations(repo, {**CI_PUSH, MIGRATION_BASE_ENV: _base(repo)})


@requires_git
def test_guard_fails_when_an_existing_migration_is_deleted(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "migrations" / "0001_init.sql").unlink()
    _commit(repo, "delete 0001")
    with pytest.raises(MigrationGuardFailure, match=r"D migrations/0001_init\.sql"):
        check_existing_migrations(repo, LOCAL)


@requires_git
def test_guard_fails_when_an_existing_migration_is_renamed(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _run_git(repo, "mv", "migrations/0002_next.sql", "migrations/0003_next.sql")
    _commit(repo, "rename 0002 -> 0003")
    with pytest.raises(MigrationGuardFailure, match=r"D migrations/0002_next\.sql"):
        check_existing_migrations(repo, {**CI_PUSH, MIGRATION_BASE_ENV: _base(repo)})


@requires_git
def test_guard_fails_on_type_or_mode_change_and_on_uncommitted_rewrites(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    target = repo / "migrations" / "0002_next.sql"
    target.unlink()
    target.symlink_to("0001_init.sql")
    _commit(repo, "0002 becomes a symlink")
    with pytest.raises(MigrationGuardFailure, match=r"T migrations/0002_next\.sql"):
        check_existing_migrations(repo, LOCAL)

    repo = _repo(tmp_path / "mode")
    (repo / "migrations" / "0001_init.sql").chmod(0o755)
    _commit(repo, "0001 becomes executable")
    with pytest.raises(MigrationGuardFailure, match=r"0001_init\.sql \(mode 100644 -> 100755\)"):
        check_existing_migrations(repo, LOCAL)

    repo = _repo(tmp_path / "worktree")
    (repo / "migrations" / "0001_init.sql").write_text("-- edited, not committed\n", encoding="utf-8")
    with pytest.raises(MigrationGuardFailure, match=r"M migrations/0001_init\.sql"):
        check_existing_migrations(repo, LOCAL)


@requires_git
def test_guard_fails_in_ci_when_the_base_commit_is_unavailable(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "change")
    with pytest.raises(MigrationGuardFailure, match="is not available in this clone"):
        check_existing_migrations(repo, {**CI_PUSH, MIGRATION_BASE_ENV: "1" * 40})
    # a shallow clone without the parent: the first-parent fallback cannot be resolved
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--no-local", "--branch", "change",
                    repo.as_uri(), str(shallow)], capture_output=True, text=True, check=True)
    with pytest.raises(MigrationGuardFailure, match="is not available in this clone"):
        check_existing_migrations(shallow, CI_PUSH)
    with pytest.raises(MigrationGuardFailure, match="is not available in this clone"):
        check_existing_migrations(shallow, {**CI_PUSH, MIGRATION_BASE_ENV: _base(repo)})
    # an unrelated commit is not a base
    other = _repo(tmp_path / "other")
    (other / "README.md").write_text("another history\n", encoding="utf-8")
    _run_git(other, "commit", "-q", "--amend", "-a", "-m", "unrelated root")
    _run_git(other, "branch", "-f", "main", "HEAD")
    _run_git(repo, "fetch", "-q", other.as_uri(), "main")
    with pytest.raises(MigrationGuardFailure, match="not an ancestor of HEAD"):
        check_existing_migrations(repo, {**CI_PUSH, MIGRATION_BASE_ENV: _run_git(repo, "rev-parse", "FETCH_HEAD")})


@requires_git
def test_guard_requires_a_repository_in_ci_and_skips_only_outside_ci(tmp_path: Path) -> None:
    tree = tmp_path / "release-tree"
    (tree / "migrations").mkdir(parents=True)
    outcome, reason = check_existing_migrations(tree, LOCAL)
    assert outcome == "skip" and "not a Git repository" in reason
    with pytest.raises(MigrationGuardFailure, match="must run"):
        check_existing_migrations(tree, CI_PUSH)
    with pytest.raises(MigrationGuardFailure, match="must run"):
        check_existing_migrations(tree, {"CI": "true"})


@requires_git
def test_guard_fails_locally_without_origin_main(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _run_git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    with pytest.raises(MigrationGuardFailure, match="origin/main is not available"):
        check_existing_migrations(repo, LOCAL)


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
