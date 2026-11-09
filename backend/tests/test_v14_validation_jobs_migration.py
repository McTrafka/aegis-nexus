from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "migrations" / "0006_external_dataset_validation_jobs.sql"


def test_0006_is_forward_only_and_registered() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert "VALUES ('0006'," in text
    assert "ON CONFLICT (version) DO NOTHING" in text
    for forbidden in ("DROP TABLE", "DROP TYPE", "DROP COLUMN", "ALTER COLUMN", "TRUNCATE", "DELETE FROM"):
        assert forbidden not in text


def test_0006_enforces_governance_in_the_database() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert "WHERE status IN ('queued', 'running', 'completed')" in text
    assert "REFERENCES ml_dataset_asset (id, organization_id)" in text
    assert "BEFORE UPDATE OF status ON ml_dataset_asset" in text
    assert "external dataset approval workflow is not enabled" in text
    assert "BEFORE INSERT ON ml_training_run" in text
    assert "(location_document - 'code' - 'detail') = '{}'::jsonb" in text


def test_earlier_v14_migration_is_unchanged_in_shape() -> None:
    text = (ROOT / "migrations" / "0005_external_ml_dataset_foundation.sql").read_text(encoding="utf-8")
    assert "VALUES ('0005'," in text
    assert "ml_dataset_validation_job" not in text
