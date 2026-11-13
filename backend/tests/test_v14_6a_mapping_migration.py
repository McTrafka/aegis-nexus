"""Static checks of migration 0009 (V14.6a); behaviour is covered by test_external_training_api.py."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "migrations"
MIGRATION = MIGRATIONS / "0009_external_training_mapping.sql"


def text() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def test_0009_is_transactional_forward_only_and_registered() -> None:
    sql = text()
    assert sql.lstrip().splitlines()[0].startswith("--")
    assert "\nBEGIN;" in sql and sql.rstrip().endswith("COMMIT;")
    assert "VALUES ('0009', 'V14.6a external training eligibility and feature mapping')" in sql
    for forbidden in ("DROP TABLE", "DROP TYPE", "DROP COLUMN", "TRUNCATE", "DELETE FROM", "ALTER TABLE"):
        assert forbidden not in sql, forbidden


def test_0009_and_0010_follow_0008_and_earlier_ones_are_untouched() -> None:
    numbered = sorted(p.name for p in MIGRATIONS.iterdir() if re.match(r"^\d{4}_", p.name))
    position = numbered.index("0009_external_training_mapping.sql")
    assert numbered[position - 1:position + 2] == [
        "0008_external_dataset_approval.sql",
        "0009_external_training_mapping.sql",
        "0010_external_mapping_continuous_target.sql",
    ]
    for earlier in ("0005", "0006", "0007", "0008"):
        assert earlier not in re.findall(r"VALUES \('(\d{4})'", text())


def test_0009_creates_only_eligibility_and_mapping_objects() -> None:
    sql = text()
    tables = set(re.findall(r"CREATE TABLE (\w+)", sql))
    assert tables == {"ml_feature_mapping", "ml_feature_mapping_decision"}
    for name in (
        "ml_external_training_blockers",
        "ml_column_training_class",
        "ml_finding_verified_false_positive",
        "ml_feature_mapping_violations",
        "ml_feature_mapping_revoke",
    ):
        assert f"FUNCTION {name}(" in sql
    for name in ("training_job", "ml_model_artifact", "worker", "lease"):
        assert f"CREATE TABLE {name}" not in sql


def test_0009_closes_training_and_enforces_governance() -> None:
    sql = text()
    assert "REVOKE INSERT, UPDATE, DELETE ON ml_training_run FROM aegis_app;" in sql
    assert "external training is disabled until V14.6b" in sql
    assert "'model_training' = ANY" in sql
    assert "policy.retention_expired" in sql and "policy.target_not_profiled" in sql
    assert "policy.asset_checksum_mismatch" in sql and "policy.review_checksum_mismatch" in sql
    assert "UNIQUE (mapping_id, voter_id)" in sql
    assert "WHERE status = 'approved'" in sql
    assert "mapping author and dataset creator cannot decide" in sql
    assert "SECURITY DEFINER" in sql and "REVOKE ALL ON FUNCTION ml_feature_mapping_revoke" in sql
    # Every new foreign key carries organization_id.
    for match in re.finditer(r"FOREIGN KEY \(([^)]*)\)", sql):
        assert "organization_id" in match.group(1), match.group(0)
    assert "GRANT UPDATE" in sql and "revoked_at" not in sql.split("GRANT UPDATE (")[1].split(")")[0]


MIGRATION_0010 = MIGRATIONS / "0010_external_mapping_continuous_target.sql"


def test_0010_adds_continuous_targets_forward_only() -> None:
    sql = MIGRATION_0010.read_text(encoding="utf-8")
    assert "\nBEGIN;" in sql and sql.rstrip().endswith("COMMIT;")
    assert "VALUES ('0010', 'V14.6a continuous mapping targets')" in sql
    for forbidden in ("DROP TABLE", "DROP TYPE", "DROP COLUMN", "TRUNCATE", "DELETE FROM", "CREATE TABLE"):
        assert forbidden not in sql, forbidden
    assert "CHECK (target_kind IN ('binary', 'continuous'))" in sql
    assert "(target_kind = 'continuous' AND positive_label IS NULL)" in sql
    assert "mapping.target_type_incompatible" in sql and "mapping.sensitive_column_role" in sql
    # 0009 remains byte-identical in intent: still declares only the binary target.
    assert "CHECK (target_kind = 'binary')" in text()
