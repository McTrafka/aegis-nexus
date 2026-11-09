from pathlib import Path
import re

from aegis_nexus.external_dataset_detectors import RULES


ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "migrations" / "0007_dataset_privacy_quality_provenance.sql"


def test_0007_is_forward_only_and_registered() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert "VALUES ('0007'," in text
    for forbidden in ("DROP TABLE", "DROP TYPE", "DROP COLUMN", "ALTER COLUMN", "TRUNCATE", "DELETE FROM"):
        assert forbidden not in text


def test_sql_acceptability_matches_detector_catalogue() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    body = re.search(r"ml_finding_acceptable\(p_finding_type text, p_code text\).*?\$\$(.*?)\$\$", text, re.S).group(1)
    assert "p_finding_type IN ('secret', 'schema')" in body and "p_code = 'pii.payment_card'" in body
    for rule in RULES.values():
        sql_acceptable = not (rule.finding_type in {"secret", "schema"} or rule.code == "pii.payment_card")
        assert rule.acceptable == sql_acceptable, rule.code


def test_0007_enforces_approval_policy() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    for reason in (
        "policy.provenance_missing",
        "policy.retention_expired",
        "policy.finding_unresolved",
        "policy.finding_not_acceptable",
        "policy.personal_data_undeclared",
    ):
        assert reason in text
    assert "approval requires two different people" in text
    assert "approved dataset versions are immutable" in text
    assert "requires a recorded resolution" in text
