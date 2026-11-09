from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "migrations" / "0005_external_ml_dataset_foundation.sql"


def test_v14_external_dataset_migration_is_forward_only_foundation() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    for table in (
        "ml_dataset_asset",
        "ml_external_dataset_version",
        "ml_dataset_column",
        "ml_dataset_profile",
        "ml_data_finding",
        "ml_dataset_provenance",
        "ml_dataset_approval",
        "ml_training_run",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in text

    assert "VALUES ('0005'," in text
    assert "ON CONFLICT (version) DO NOTHING" in text
    assert "DROP TABLE" not in text
    assert "DROP TYPE" not in text


def test_v14_migration_enforces_governance_boundaries() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert "dataset_mode = 'external'" in text
    assert "submitted_by <> decided_by" in text
    assert "location_document ? 'raw_value' = false" in text
    assert "UNIQUE (organization_id, sha256)" in text
    assert "CHECK (position('/' in original_filename) = 0)" in text
    assert "byte_size <= 1073741824" in text
