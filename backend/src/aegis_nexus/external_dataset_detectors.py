"""Heuristic privacy, secret and range detectors for external datasets (V14.4).

These detectors are heuristics. They reduce, but cannot eliminate, both false
positives (e.g. a 12-digit metric that happens to pass the IIN checksum) and
false negatives (e.g. personal data in free text or unusual formats). Their
findings feed a human review and an approval policy; they are not a guarantee
that a dataset is free of personal data or secrets.

No function here returns or stores the inspected value.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from datetime import date
import json
from math import log2
import re
from typing import Any, Iterator


DETECTOR_RULESET = "aegis-detectors-2026.11.1"


@dataclass(frozen=True)
class Rule:
    code: str
    finding_type: str
    severity: str
    title: str
    acceptable: bool  # may a reviewer accept it (instead of marking false positive)?


RULES: dict[str, Rule] = {
    rule.code: rule
    for rule in (
        # personal data, value based
        Rule("pii.kz_iin", "personal_data", "warning", "Kazakhstan IIN (checksum and birth date valid)", True),
        Rule("pii.phone", "personal_data", "warning", "Phone number", True),
        Rule("pii.email", "personal_data", "warning", "E-mail address", True),
        Rule("pii.iban", "personal_data", "warning", "IBAN (mod-97 valid)", True),
        Rule("pii.payment_card", "personal_data", "critical", "Payment card number (Luhn valid)", False),
        # personal data, column based
        Rule("pii.column_name", "personal_data", "warning", "Column name suggests personal data", True),
        Rule("pii.potential_identifier", "personal_data", "info", "Near-unique column may identify records", True),
        # secrets
        Rule("secret.private_key", "secret", "critical", "Private key block", False),
        Rule("secret.jwt", "secret", "critical", "JSON Web Token", False),
        Rule("secret.aws_access_key", "secret", "critical", "AWS access key id", False),
        Rule("secret.github_token", "secret", "critical", "GitHub token", False),
        Rule("secret.slack_token", "secret", "critical", "Slack token", False),
        Rule("secret.stripe_key", "secret", "critical", "Stripe live key", False),
        Rule("secret.google_api_key", "secret", "critical", "Google API key", False),
        Rule("secret.password_assignment", "secret", "critical", "Password or key assignment", False),
        Rule("secret.url_credentials", "secret", "critical", "Credentials embedded in a URL", False),
        Rule("secret.high_entropy", "secret", "critical", "High-entropy value in a secret-like column", False),
        Rule("secret.column_name", "secret", "warning", "Column name suggests secrets", False),
        # quality
        Rule("quality.missing_partial", "missing_value", "info", "Column has missing values", True),
        Rule("quality.missing_all", "missing_value", "warning", "Column is entirely missing", True),
        Rule("quality.duplicate_rows", "duplicate", "warning", "Duplicate rows (>= 1 %)", True),
        Rule("quality.duplicate_rows_minor", "duplicate", "info", "Duplicate rows (< 1 %)", True),
        Rule("quality.mixed_types", "quality", "warning", "Column mixes incompatible value types", True),
        Rule("quality.out_of_range", "quality", "warning", "Values outside the range implied by the column name", True),
        Rule("quality.constant_column", "quality", "info", "Column has a single distinct value", True),
        Rule("quality.small_sample", "quality", "info", "Fewer than 30 rows", True),
        # target leakage
        Rule("leakage.target_copy", "target_leakage", "critical", "Feature equals the target in every row", True),
        Rule("leakage.deterministic", "target_leakage", "warning", "Feature value determines the target", True),
        Rule("leakage.correlation", "target_leakage", "warning", "Numeric feature almost perfectly correlated with target", True),
        Rule("leakage.name", "target_leakage", "info", "Feature name references the target or an outcome", True),
        Rule("leakage.target_missing", "schema", "critical", "Declared target column is not in the dataset", False),
        # schema failure (validation error)
        Rule("schema.validation_failed", "schema", "critical", "Dataset failed schema validation", False),
    )
}

# --------------------------------------------------------------------- patterns

_EMAIL = re.compile(r"(?i)(?<![A-Z0-9._%+-])[A-Z0-9._%+-]{1,64}@[A-Z0-9.-]{1,253}\.[A-Z]{2,24}(?![A-Z0-9])")
_IIN_CANDIDATE = re.compile(r"(?<!\d)\d{12}(?!\d)")
_KZ_PHONE = re.compile(r"(?<![\d+])(?:\+7|8)[\s(-]*[67]\d{2}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)")
_INTL_PHONE = re.compile(r"(?<![\w+])\+(?:[1-689]\d{0,2})[\s-]?\(?\d{1,4}\)?(?:[\s-]?\d{2,4}){2,4}(?!\d)")
_CARD_CANDIDATE = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")
_IBAN_CANDIDATE = re.compile(r"(?i)\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]){11,30}\b")

_PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
_JWT = re.compile(r"\b(eyJ[A-Za-z0-9_-]{8,})\.([A-Za-z0-9_-]{8,})\.([A-Za-z0-9_-]{8,})\b")
_SECRET_PATTERNS = (
    ("secret.aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("secret.github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("secret.slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("secret.stripe_key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{16,}\b")),
    ("secret.google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("secret.password_assignment", re.compile(
        r"(?i)(?<![a-z])(?:password|passwd|pwd|pass|secret|api[_-]?key|access[_-]?token|auth[_-]?token)(?![a-z])\s*[:=]\s*[\"']?[^\s\"']{4,}"
    )),
    ("secret.url_credentials", re.compile(r"(?i)\b[a-z][a-z0-9+.-]{1,20}://[^\s/:@]{1,64}:[^\s/@]{1,128}@[^\s/]+")),
)

_SECRET_COLUMN_TOKENS = {"password", "passwd", "pwd", "secret", "token", "apikey", "privatekey", "credential", "credentials"}
_SECRET_COLUMN_PHRASES = ("api_key", "api-key", "private_key", "private-key", "access_key", "client_secret")
_SECRET_COLUMN_EXCEPTIONS = {"count", "length", "len", "type", "expires", "expiry", "id", "count_total", "hash"}
_PII_COLUMN_TOKENS = {
    "iin", "иин", "passport", "паспорт", "email", "mail", "phone", "телефон", "mobile",
    "фио", "fio", "surname", "фамилия", "firstname", "lastname", "address", "адрес", "birth",
    "birthdate", "dob", "рождения", "card", "pan", "iban", "account", "счет", "счёт", "snils",
    "inn", "ssn",
}
_PII_COLUMN_PHRASES = ("full_name", "first_name", "last_name", "date_of_birth", "card_number", "e-mail")

_RATIO_TOKENS = {"ratio", "rate", "probability", "prob", "share", "availability", "fraction"}
_PERCENT_TOKENS = {"percent", "pct", "percentage"}
_NON_NEGATIVE_TOKENS = {
    "count", "qty", "quantity", "amount", "size", "duration", "age", "capacity",
    "latency", "bytes", "total", "price", "cost", "rto", "rpo",
}
_OUTCOME_TOKENS = {"label", "outcome", "result", "target", "actual", "ground_truth"}
# Closed list of service-level "target" phrases (issue #39). There "target" means a
# configured goal (RTO/RPO/SLA/SLO), not a model target or an outcome. Only the
# "target" token is exempted, and only when it sits next to one of these tokens.
_SERVICE_LEVEL_TOKENS = {"rto", "rpo", "sla", "slo"}
_DURATION_UNIT_TOKENS = {"minutes", "hours", "seconds", "ms"}

_TOKEN_SPLIT = re.compile(r"[^0-9a-zа-яё]+")


def column_tokens(name: str) -> set[str]:
    lowered = name.strip().lower()
    camel = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", name.strip()).lower()
    return {token for token in _TOKEN_SPLIT.split(lowered + " " + camel) if token}


# ------------------------------------------------------------------ validators


def is_valid_kz_iin(candidate: str) -> bool:
    """IIN: YYMMDD, century/sex digit 1-6, 4-digit serial, check digit (two-pass mod 11)."""
    if len(candidate) != 12 or not candidate.isdigit():
        return False
    digits = [int(character) for character in candidate]
    century_digit = digits[6]
    if century_digit not in range(1, 7):
        return False
    century = {1: 1800, 2: 1800, 3: 1900, 4: 1900, 5: 2000, 6: 2000}[century_digit]
    try:
        date(century + digits[0] * 10 + digits[1], digits[2] * 10 + digits[3], digits[4] * 10 + digits[5])
    except ValueError:
        return False
    control = sum(weight * digit for weight, digit in zip(range(1, 12), digits)) % 11
    if control == 10:
        weights = (3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2)
        control = sum(weight * digit for weight, digit in zip(weights, digits)) % 11
        if control == 10:
            return False
    return control == digits[11]


def luhn_valid(number: str) -> bool:
    total = 0
    for index, character in enumerate(reversed(number)):
        digit = int(character)
        if index % 2:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def is_valid_iban(candidate: str) -> bool:
    compact = candidate.replace(" ", "").upper()
    if not 15 <= len(compact) <= 34:
        return False
    rearranged = compact[4:] + compact[:4]
    try:
        numeric = "".join(str(int(character, 36)) for character in rearranged)
    except ValueError:
        return False
    return int(numeric) % 97 == 1


def _is_jwt(match: re.Match[str]) -> bool:
    header = match.group(1)
    try:
        decoded = base64.urlsafe_b64decode(header + "=" * (-len(header) % 4))
        document = json.loads(decoded)
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return False
    return isinstance(document, dict) and "alg" in document


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for character in value:
        counts[character] = counts.get(character, 0) + 1
    length = len(value)
    return -sum(count / length * log2(count / length) for count in counts.values())


# ------------------------------------------------------------------- detectors


def value_codes(text: str) -> Iterator[str]:
    """Rule codes matched by one textual cell value."""
    if _PRIVATE_KEY.search(text):
        yield "secret.private_key"
    for match in _JWT.finditer(text):
        if _is_jwt(match):
            yield "secret.jwt"
            break
    for code, pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            yield code
    if "@" in text and _EMAIL.search(text):
        yield "pii.email"
    if any(is_valid_kz_iin(match.group(0)) for match in _IIN_CANDIDATE.finditer(text)):
        yield "pii.kz_iin"
    if _KZ_PHONE.search(text) or _INTL_PHONE.search(text):
        yield "pii.phone"
    for match in _CARD_CANDIDATE.finditer(text):
        digits = re.sub(r"[ -]", "", match.group(0))
        if 13 <= len(digits) <= 19 and digits[0] in "23456" and luhn_valid(digits):
            yield "pii.payment_card"
            break
    for match in _IBAN_CANDIDATE.finditer(text):
        if is_valid_iban(match.group(0)):
            yield "pii.iban"
            break


def secret_like_column(name: str) -> bool:
    tokens = column_tokens(name)
    lowered = name.lower()
    if any(phrase in lowered for phrase in _SECRET_COLUMN_PHRASES):
        return True
    return bool(tokens & _SECRET_COLUMN_TOKENS) and not (tokens & _SECRET_COLUMN_EXCEPTIONS)


def high_entropy_secret(column: str, text: str) -> bool:
    return (
        len(text) >= 16
        and " " not in text
        and secret_like_column(column)
        and shannon_entropy(text) >= 3.5
    )


def column_name_codes(name: str) -> list[str]:
    codes = []
    if secret_like_column(name):
        codes.append("secret.column_name")
    tokens = column_tokens(name)
    lowered = name.lower()
    if tokens & _PII_COLUMN_TOKENS or any(phrase in lowered for phrase in _PII_COLUMN_PHRASES):
        codes.append("pii.column_name")
    return codes


def expected_range(name: str) -> tuple[float | None, float | None] | None:
    tokens = column_tokens(name)
    if tokens & _PERCENT_TOKENS:
        return (0.0, 100.0)
    if tokens & _RATIO_TOKENS:
        return (0.0, 1.0)
    if "age" in tokens:
        return (0.0, 150.0)
    if tokens & _NON_NEGATIVE_TOKENS:
        return (0.0, None)
    return None


def _ordered_tokens(name: str) -> list[str]:
    camel = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", name.strip()).lower()
    return [token for token in _TOKEN_SPLIT.split(camel) if token]


def _is_service_level_target(name: str) -> bool:
    """True when every "target" token in the name is a service-level goal phrase.

    Matches `rto_target`, `target_rpo`, `sla_target_ms`, `*_target_minutes|hours|seconds|ms`.
    `impact_target` or `target_label` do not match.
    """
    ordered = _ordered_tokens(name)
    positions = [i for i, token in enumerate(ordered) if token == "target"]
    if not positions:
        return False
    for i in positions:
        neighbours = set(ordered[max(i - 1, 0):i]) | set(ordered[i + 1:i + 2])
        if not (neighbours & (_SERVICE_LEVEL_TOKENS | _DURATION_UNIT_TOKENS)):
            return False
    return True


def outcome_like(feature: str, target: str) -> bool:
    feature_tokens = column_tokens(feature)
    target_tokens = column_tokens(target) - {"is", "has", "the"}
    outcome_tokens = feature_tokens & _OUTCOME_TOKENS
    if outcome_tokens == {"target"} and _is_service_level_target(feature):
        outcome_tokens = set()
    return bool(outcome_tokens) or (
        bool(target_tokens) and target_tokens <= feature_tokens
    )


def rule(code: str) -> Rule:
    return RULES[code]


def describe_rules() -> list[dict[str, Any]]:
    return [
        {
            "code": item.code,
            "finding_type": item.finding_type,
            "severity": item.severity,
            "title": item.title,
            "acceptable": item.acceptable,
        }
        for item in RULES.values()
    ]
