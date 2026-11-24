"""Detector tests: true positives, known false positives avoided, documented false negatives.

Secret-shaped strings are assembled at runtime so that repository secret
scanning does not flag synthetic test fixtures.
"""

import base64
import json

import pytest

from aegis_nexus.external_dataset_detectors import (
    DETECTOR_RULESET,
    RULES,
    column_name_codes,
    expected_range,
    is_valid_iban,
    is_valid_kz_iin,
    luhn_valid,
    outcome_like,
    value_codes,
)
from aegis_nexus.external_dataset_validation import profile_records


def make_iin(prefix: str) -> str:
    digits = [int(character) for character in prefix]
    control = sum(weight * digit for weight, digit in zip(range(1, 12), digits)) % 11
    if control == 10:
        control = sum(w * d for w, d in zip((3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2), digits)) % 11
    return prefix + str(control)


VALID_IIN = make_iin("85123140123")


def codes(text: str) -> set[str]:
    return set(value_codes(text))


def fake_jwt() -> str:
    def part(document: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(document).encode()).decode().rstrip("=")

    return ".".join([part({"alg": "HS256", "typ": "JWT"}), part({"sub": "synthetic-user-1"}), "c2lnbmF0dXJlLXZhbHVlLTEyMzQ"])


# ----------------------------------------------------------------- personal data


def test_kz_iin_requires_checksum_and_birth_date() -> None:
    assert is_valid_kz_iin(VALID_IIN)
    assert "pii.kz_iin" in codes(f"client {VALID_IIN}")
    wrong_check = VALID_IIN[:-1] + str((int(VALID_IIN[-1]) + 1) % 10)
    assert not is_valid_kz_iin(wrong_check)
    assert not is_valid_kz_iin(make_iin("85133140123"))  # month 13
    assert not is_valid_kz_iin(make_iin("85123170123"))  # century digit 7
    # false-positive control: arbitrary 12-digit metrics are not IINs
    assert "pii.kz_iin" not in codes("202611091234")


@pytest.mark.parametrize("text", ["+7 701 123 45 67", "8(777)1234567", "+49 30 1234 5678"])
def test_phone_numbers(text: str) -> None:
    assert "pii.phone" in codes(text)


@pytest.mark.parametrize("text", ["version 10.2.3", "2026-11-09", "port 8080", "1234567"])
def test_phone_false_positive_controls(text: str) -> None:
    assert "pii.phone" not in codes(text)


def test_email_card_and_iban() -> None:
    assert "pii.email" in codes("Contact: analyst.one@bank.example.kz")
    assert "pii.email" not in codes("user at example dot kz")
    card = "4111 1111 1111 1111"
    assert luhn_valid(card.replace(" ", "")) and "pii.payment_card" in codes(card)
    assert "pii.payment_card" not in codes("4111 1111 1111 1112")  # Luhn fails
    assert is_valid_iban("KZ86125KZT5004100100") and "pii.iban" in codes("KZ86125KZT5004100100")
    assert "pii.iban" not in codes("KZ00125KZT5004100100")


# ----------------------------------------------------------------------- secrets


def test_secret_value_detectors() -> None:
    assert "secret.private_key" in codes("-----BEGIN " + "RSA PRIVATE KEY-----\nMIIB")
    assert "secret.jwt" in codes(fake_jwt())
    assert "secret.jwt" not in codes("eyJub3Rqc29u.payloadpayload.signaturesig")  # header is not JSON
    assert "secret.aws_access_key" in codes("AK" + "IA" + "Q" * 16)
    assert "secret.github_token" in codes("gh" + "p_" + "a" * 36)
    assert "secret.slack_token" in codes("xo" + "xb-" + "1" * 12)
    assert "secret.stripe_key" in codes("sk" + "_live_" + "b" * 24)
    assert "secret.google_api_key" in codes("AI" + "za" + "c" * 35)
    assert "secret.password_assignment" in codes("db_" + "password=" + "Hunter2!x")
    assert "secret.url_credentials" in codes("postgres://svc:" + "s3cr3t" + "@db.internal/app")
    assert not codes("password policy requires 12 characters")


def test_high_entropy_secret_needs_secret_like_column() -> None:
    token = "Zx9" + "Qw7Lp2Rt5Vb8Nm1Kj4Hg6Fd3"
    flagged = profile_records([{"api_key": token}])
    assert "secret.high_entropy" in {f["code"] for f in flagged["findings"]}
    plain = profile_records([{"component_ref": token}])
    assert "secret.high_entropy" not in {f["code"] for f in plain["findings"]}


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("client_iin", {"pii.column_name"}),
        ("ClientPhone", {"pii.column_name"}),
        ("api_key", {"secret.column_name"}),
        ("password", {"secret.column_name"}),
        ("token_count", set()),
        ("service_name", set()),
        ("availability", set()),
    ],
)
def test_column_name_heuristics(name: str, expected: set[str]) -> None:
    assert set(column_name_codes(name)) == expected


def test_documented_false_negatives() -> None:
    # Heuristics are not complete: names in free text and obfuscated values are missed.
    assert codes("Askarov Nurlan Serikovich") == set()
    assert codes("phone: seven-oh-one ...") == set()


# ------------------------------------------------------------------ quality


def test_quality_findings() -> None:
    rows = [
        {"availability": 0.5 if i else 1.7, "cpu_percent": 50, "count": -1 if i == 3 else i, "mixed": i if i % 2 else "x", "constant": "a"}
        for i in range(40)
    ]
    report = profile_records(rows)
    found = {(f["code"], f["column_name"]) for f in report["findings"]}
    assert ("quality.out_of_range", "availability") in found
    assert ("quality.out_of_range", "count") in found
    assert ("quality.out_of_range", "cpu_percent") not in found
    assert ("quality.mixed_types", "mixed") in found
    assert ("quality.constant_column", "constant") in found
    assert ("quality.small_sample", None) not in found
    columns = {c["name"]: c for c in report["columns"]}
    assert columns["availability"]["expected_range"] == [0.0, 1.0]
    assert columns["count"]["out_of_range_count"] == 1
    assert expected_range("component_id") is None


def test_potential_identifier_and_duplicates() -> None:
    rows = [{"record_ref": f"R-{i:05d}", "zone": i % 3} for i in range(25)] + [{"record_ref": "R-00000", "zone": 0}]
    report = profile_records(rows)
    found = {f["code"] for f in report["findings"]}
    assert "quality.duplicate_rows" in found
    assert "pii.potential_identifier" not in found  # one duplicate breaks uniqueness
    unique = profile_records([{"record_ref": f"R-{i:05d}"} for i in range(25)])
    assert "pii.potential_identifier" in {f["code"] for f in unique["findings"]}


# ------------------------------------------------------------------ leakage


def test_target_leakage_checks() -> None:
    rows = [
        {
            "load": i,
            "load_copy_of_outcome": i % 2,
            "zone": i % 4,
            "noise": (i * 7919) % 13,
            "incident": i % 2,
        }
        for i in range(60)
    ]
    report = profile_records(rows, target_column="incident")
    found = {(f["code"], f["column_name"]) for f in report["findings"]}
    assert ("leakage.target_copy", "load_copy_of_outcome") in found
    assert ("leakage.deterministic", "zone") in found  # zone (4 values) determines parity
    assert ("leakage.correlation", "load") not in found
    assert not any(code.startswith("leakage.") and column == "noise" for code, column in found)
    assert report["target_column"] == "incident"

    correlated = profile_records([{"x": float(i), "y": 2.0 * i + 1} for i in range(30)], target_column="y")
    assert "leakage.correlation" in {f["code"] for f in correlated["findings"]}

    missing = profile_records([{"a": 1}], target_column="absent")
    assert "leakage.target_missing" in {f["code"] for f in missing["findings"]}


# ------------------------------------------------------------------ report


def test_report_is_reproducible_and_value_free() -> None:
    secret = "db_" + "password=" + "Hunter2!x"
    rows = [{"client_iin": VALID_IIN, "note": secret, "load": i} for i in range(5)]
    first = profile_records(rows, fingerprint_key=b"a" * 32)
    second = profile_records(rows, fingerprint_key=b"b" * 32)
    assert first["checksum"] == second["checksum"]
    assert first["report_format"] == "aegis-dataset-report/2"
    dumped = json.dumps(first)
    assert VALID_IIN not in dumped and "Hunter2" not in dumped
    assert all(f["code"] in RULES for f in first["findings"])
    severities = {f["code"]: f["severity"] for f in first["findings"]}
    assert severities["secret.password_assignment"] == "critical"
    assert severities["pii.kz_iin"] == "warning"


def test_every_rule_has_valid_type_and_severity() -> None:
    allowed_types = {"personal_data", "secret", "duplicate", "missing_value", "schema", "quality", "target_leakage"}
    for definition in RULES.values():
        assert definition.finding_type in allowed_types
        assert definition.severity in {"info", "warning", "critical"}
        if definition.finding_type == "secret":
            assert not definition.acceptable


# ------------------------------------------------- issue #39: service-level "target"


@pytest.mark.parametrize(
    "name",
    [
        "mean_rto_target_minutes", "mean_rpo_target_minutes", "sla_target_ms", "rto_target",
        "rpo_target", "slo_target", "target_rto", "availability_slo_target", "meanRtoTargetMinutes",
        "recovery_target_hours", "recovery_target_seconds",
    ],
)
def test_service_level_target_names_are_not_outcome_like(name: str) -> None:
    assert outcome_like(name, "incident") is False


@pytest.mark.parametrize(
    "name",
    [
        "target_label", "impact_target", "label_status", "actual_loss", "result_code", "outcome",
        "target", "target_flag", "rto_target_label", "rto_actual_minutes",
        "target_result_minutes", "target_outcome", "rto_target_target_label",
    ],
)
def test_real_outcome_names_stay_outcome_like(name: str) -> None:
    assert outcome_like(name, "incident") is True


def test_declared_target_tokens_still_flag_service_level_names() -> None:
    # A column that contains every token of the declared target keeps the old behaviour.
    assert outcome_like("mean_rto_target_minutes", "rto_target_minutes") is True


def test_profile_flags_target_label_but_not_rto_rpo_targets() -> None:
    rows = [
        {
            "mean_rto_target_minutes": 30 + i % 3,
            "mean_rpo_target_minutes": 5 + i % 2,
            "target_label": (i * 7) % 5,
            "incident": i % 2,
        }
        for i in range(60)
    ]
    report = profile_records(rows, target_column="incident")
    names = {f["column_name"] for f in report["findings"] if f["code"] == "leakage.name"}
    assert names == {"target_label"}


def test_detector_ruleset_version_is_bumped() -> None:
    assert DETECTOR_RULESET == "aegis-detectors-2026.11.1"
    assert profile_records([{"a": 1, "b": 0}], target_column="b")["detector_ruleset"] == DETECTOR_RULESET
