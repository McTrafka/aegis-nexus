from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_v13_installer_is_versioned() -> None:
    installer = ROOT / "install_v13.sh"
    assert installer.is_file()
    text = installer.read_text(encoding="utf-8")
    assert "0003_risk_response.sql" in text
    assert "0004_migration_registry_repair.sql" in text


def test_registry_repair_is_forward_only_and_idempotent() -> None:
    migration = (
        ROOT / "migrations" / "0004_migration_registry_repair.sql"
    ).read_text(encoding="utf-8")
    for version in (
        "0002-ml-foundation",
        "0003-risk-response",
        "0004",
    ):
        assert version in migration
    assert "ON CONFLICT (version) DO NOTHING" in migration
    assert "to_regclass('public.ml_dataset')" in migration
    assert "to_regclass('public.risk_register_entry')" in migration
