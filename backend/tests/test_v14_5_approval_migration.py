from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "migrations" / "0008_external_dataset_approval.sql"

def test_0008_forward_only_and_registered() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert "VALUES('0008'" in text
    for forbidden in ("DROP TABLE", "DROP TYPE", "DROP COLUMN", "TRUNCATE", "DELETE FROM"):
        assert forbidden not in text

def test_0008_enforces_four_eyes_and_training_guard() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert "ux_ml_dataset_approval_reviewer" in text
    assert "count(DISTINCT a.decided_by)>=2" in text
    assert "u.status='active'" in text
    assert "dataset profile checksum changed after submission" in text
    assert "approved dataset versions are immutable" in text
    assert "ml_training_run_eligibility_guard" in text

