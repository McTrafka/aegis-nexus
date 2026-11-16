"""Static checks of the V14.6a release package: upgrade installer, release smoke,
read-only database checks and the resilient frontend dependency install."""

from pathlib import Path
import re
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "install_v14_6a.sh"
CHECKS = ROOT / "scripts" / "v14_6a_release_checks.sql"
SMOKE = ROOT / "scripts" / "v14_6a_release_smoke.py"
SMOKE_RUNNER = ROOT / "scripts" / "run_v14_6a_release_smoke.sh"


def installer() -> str:
    return INSTALLER.read_text(encoding="utf-8")


def section(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not installed")
@pytest.mark.parametrize("path", [INSTALLER, SMOKE_RUNNER])
def test_shell_scripts_parse(path: Path) -> None:
    assert subprocess.run(["bash", "-n", str(path)], capture_output=True, check=False).returncode == 0


def test_installer_targets_0_15_and_verifies_itself() -> None:
    text = installer()
    assert text.startswith("#!/usr/bin/env bash\nset -Eeuo pipefail")
    assert 'EXPECTED_API_VERSION="0.15.0-working"' in text
    assert 'EXPECTED_API_IMAGE="aegis-nexus-api:0.15.0-working"' in text
    assert 'EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.4.0-working"' in text
    assert 'git show "${RELEASE}:install_v14_6a.sh" | cmp -s - "$SELF_PATH"' in text
    assert 'git merge-base --is-ancestor "$RELEASE" origin/main' in text
    # The 0.14.x hotfix baseline lives on release/v14.x and is not an ancestor of main.
    assert "BASELINE_BRANCHES=(origin/main origin/release/v14.x)" in text
    assert 'git merge-base --is-ancestor "$BASELINE" "$RELEASE"' not in text
    assert '[[ "$HEAD_COMMIT" == "$BASELINE" ]]' in text
    assert "--preflight" in text


def test_migrations_are_sequential_idempotent_and_forward_only() -> None:
    text = installer()
    assert re.search(
        r'V14_6A_MIGRATIONS=\(\n\s+"0009:0009_external_training_mapping.sql"\n'
        r'\s+"0010:0010_external_mapping_continuous_target.sql"\n\)', text)
    assert "REQUIRED_EARLIER_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008)" in text
    assert "registered but an earlier V14.6a migration is not" in text
    block = section(text, 'section "MIGRATIONS 0009, 0010"', 'section "DATA CHECKS"')
    assert 'if registered "$version"; then' in block and "skipped" in block
    assert 'registered "$version" || fail "migration $version is not registered after apply"' in block
    assert "ON_ERROR_STOP=1" in block
    # Every migration file of the release exists and is numbered as the installer expects.
    for name in ("0009_external_training_mapping.sql", "0010_external_mapping_continuous_target.sql"):
        assert (ROOT / "migrations" / name).is_file()
    # No automatic database rollback, restore or down migration anywhere.
    rollback = section(text, "rollback_runtime() {", "\nfail() {")
    for forbidden in ("pg_restore", "aegis_restore", "DROP ", "DELETE FROM", "psql"):
        assert forbidden not in rollback
    assert "were NOT reverted" in rollback


def test_order_backup_before_checkout_tests_before_migrations_before_deploy() -> None:
    text = installer()
    order = [
        'section "PRECHECKS"', 'echo "--- approved external dataset versions ---"', 'section "BACKUPS"',
        "aegis_backup.sh", "git archive --format=tar.gz", "rollback-pre-v14-6a-", 'section "CHECKOUT RELEASE"',
        'section "BUILD"', 'section "SERVER TESTS"', 'section "MIGRATIONS 0009, 0010"', 'section "DATA CHECKS"',
        'section "DEPLOY API"', 'section "DEPLOY FRONTEND"', 'section "RUNTIME CHECKS"', 'section "RESTORE VERIFICATION"',
    ]
    positions = [text.index(marker) for marker in order]
    assert positions == sorted(positions)
    assert text.index('if [[ "$PREFLIGHT" == "1" ]]') < text.index('section "BACKUPS"')
    assert "trap 'rollback_runtime $?' ERR" in text


def test_data_checks_preserve_approved_versions_and_keep_training_disabled() -> None:
    text = installer()
    data = section(text, 'section "DATA CHECKS"', 'section "DEPLOY API"')
    assert '"$APPROVED_AFTER" != "$APPROVED_BEFORE"' in data
    assert "scripts/v14_6a_release_checks.sql" in data and 'min_approved="$1"' in data
    runtime = section(text, 'section "RUNTIME CHECKS"', 'section "RESTORE VERIFICATION"')
    assert 'assert version == "0.15.0-working"' in runtime
    assert '"training": False, "inference": False, "publication": False' in runtime
    assert "/training-eligibility" in runtime
    # The installer never creates mappings or starts training.
    for forbidden in ("/mappings\" -X POST", "INSERT INTO ml_feature_mapping", "INSERT INTO ml_training_run",
                      "/ml/models/train"):
        assert forbidden not in text.replace('"/api/v1/ml/models/train",', "")


def test_no_secret_or_row_output() -> None:
    for path in (INSTALLER, SMOKE_RUNNER, SMOKE):
        text = path.read_text(encoding="utf-8")
        for forbidden in ("set -x", 'echo "$PASSWORD', 'cat "$PROJECT_DIR/secrets', "print(body", "print(response"):
            assert forbidden not in text, (path.name, forbidden)


def test_release_checks_are_read_only() -> None:
    sql = CHECKS.read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY;" in sql and sql.rstrip().splitlines()[-2] == "ROLLBACK;"
    for statement in ("INSERT ", "UPDATE ", "DELETE ", "CREATE ", "ALTER ", "DROP ", "TRUNCATE", "COPY "):
        assert statement not in sql.upper().replace("UPDATE_DISABLED", ""), statement
    for check in ("'0009'", "'0010'", "has_table_privilege('aegis_app', 'ml_training_run', 'INSERT')",
                  "ml_external_training_blockers", "ml_feature_mapping_violations", "'continuous'"):
        assert check in sql


def test_release_smoke_never_creates_mappings_or_publishes() -> None:
    text = SMOKE.read_text(encoding="utf-8")
    assert 'EXPECTED_VERSION = "0.16.0-working"' in text
    posts = re.findall(r'"POST", ([^,)]+)[,)]', text)
    assert sorted(posts) == sorted(['API + "/auth/login"', 'API + "/ml/datasets"', 'API + "/ml/models/train"',
                                    'API + "/auth/logout"'])
    for forbidden in ("/publish", "/predictions", "/submission", "/decisions", '"PUT"', "/review-"):
        assert forbidden not in text.replace("/review-history", "")
    assert '"training": False' in text and "training_enabled" in text


def test_frontend_dependency_install_is_resilient() -> None:
    dockerfile = (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    deps = section(dockerfile, "AS deps", "AS build")
    assert "--mount=type=cache,target=/root/.npm,sharing=locked" in deps
    for setting in ("fetch-retries 6", "fetch-retry-mintimeout 20000", "fetch-retry-maxtimeout 180000",
                    "fetch-timeout 600000"):
        assert f"npm config set {setting}" in deps
    assert "npm ci --prefer-offline --no-audit --no-fund" in deps
    assert dockerfile.startswith("# syntax=docker/dockerfile:1.7")


def test_release_documentation_lists_commands_and_rollback() -> None:
    readme = (ROOT / "README_RELEASE_V14_6A.md").read_text(encoding="utf-8")
    for required in ("install_v14_6a.sh --preflight", "nohup setsid", "run_v14_6a_release_smoke.sh",
                     "Rollback", "Known limitations", "pg_restore"):
        assert required in readme
