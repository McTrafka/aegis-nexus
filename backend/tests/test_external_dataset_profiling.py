from hashlib import sha256
import json
from pathlib import Path

import pytest

from aegis_nexus.external_dataset_profiling import (
    QuarantineAccessError,
    normalize_column_names,
    profile_quarantined_file,
    resolve_quarantined_path,
    verify_quarantined_file,
)
from aegis_nexus.external_dataset_validation import DatasetValidationError


def store(root: Path, key: str, content: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / key
    path.write_text(content, encoding="utf-8")
    return path


def test_clean_csv_is_profiled_without_findings(tmp_path: Path) -> None:
    path = store(tmp_path, "asset", "load,availability\n10,0.99\n20,0.98\n")
    outcome = profile_quarantined_file(path, "csv")
    assert outcome.status == "profiled"
    assert outcome.row_count == 2
    assert outcome.column_count == 2
    assert {f.code for f in outcome.findings} == {"quality.small_sample"}
    assert [column.normalized_name for column in outcome.columns] == ["load", "availability"]
    assert all(column.sensitivity == "none" for column in outcome.columns)
    assert all(column.column_role == "feature" for column in outcome.columns)
    assert outcome.checksum == outcome.summary["checksum"]


def test_sensitive_values_require_review_and_mark_columns(tmp_path: Path) -> None:
    rows = [
        {"contact": "analyst@example.kz", "api_token": "x", "score": 1},
        {"contact": "analyst@example.kz", "api_token": "x", "score": 1},
    ]
    path = store(tmp_path, "asset", "\n".join(json.dumps(row) for row in rows) + "\n")
    outcome = profile_quarantined_file(path, "ndjson")
    assert outcome.status == "review_required"
    sensitivity = {column.source_name: column.sensitivity for column in outcome.columns}
    assert sensitivity == {"contact": "personal", "api_token": "secret", "score": "none"}
    kinds = {(finding.finding_type, finding.column_name) for finding in outcome.findings}
    assert ("duplicate", None) in kinds
    assert ("secret", "api_token") in kinds
    assert ("personal_data", "contact") in kinds


def test_validation_error_becomes_failed_outcome_without_raw_values(tmp_path: Path) -> None:
    path = store(tmp_path, "asset", '{"a": 1}\n{"b": "IIN 990101300123"}\n')
    outcome = profile_quarantined_file(path, "ndjson")
    assert outcome.status == "failed"
    assert outcome.failure_code == "schema.inconsistent_columns"
    assert outcome.summary is None and outcome.row_count is None
    (finding,) = outcome.findings
    assert finding.finding_type == "schema" and finding.severity == "critical"
    assert "raw_value" not in finding.location_document
    assert "990101300123" not in json.dumps(finding.location_document)


@pytest.mark.parametrize("asset_format", ["parquet", "xlsx"])
def test_formats_without_adapters_are_rejected_before_profiling(
    tmp_path: Path, asset_format: str
) -> None:
    path = store(tmp_path, "asset", "x")
    with pytest.raises(DatasetValidationError) as error:
        profile_quarantined_file(path, asset_format)
    assert error.value.code == "profile.format_not_ready"


def test_row_limit_is_enforced(tmp_path: Path) -> None:
    path = store(tmp_path, "asset", "a\n1\n2\n3\n")
    outcome = profile_quarantined_file(path, "csv", max_rows=2)
    assert outcome.failure_code == "profile.row_limit_exceeded"


def test_column_names_are_normalized_uniquely() -> None:
    assert normalize_column_names(["Load %", "load_", " ", "ИИН клиента", "a" * 300]) == [
        "load",
        "load_2",
        "column_2",
        "иин_клиента",
        "a" * 255,
    ]


def test_quarantine_path_must_stay_inside_root(tmp_path: Path) -> None:
    root = tmp_path / "quarantine"
    store(root, "asset", "a\n1\n")
    store(tmp_path, "outside", "a\n1\n")
    assert resolve_quarantined_path(root, "asset") == (root / "asset").resolve()
    with pytest.raises(QuarantineAccessError) as error:
        resolve_quarantined_path(root, "../outside")
    assert error.value.code == "ml.dataset.storage_key_invalid"
    with pytest.raises(QuarantineAccessError) as error:
        resolve_quarantined_path(root, "missing")
    assert error.value.code == "ml.dataset.asset_unavailable"


def test_integrity_mismatch_is_detected(tmp_path: Path) -> None:
    path = store(tmp_path, "asset", "a\n1\n")
    verify_quarantined_file(path, sha256(path.read_bytes()).hexdigest())
    path.write_text("a\n2\n", encoding="utf-8")
    with pytest.raises(QuarantineAccessError) as error:
        verify_quarantined_file(path, sha256(b"a\n1\n").hexdigest())
    assert error.value.code == "ml.dataset.integrity_mismatch"


def test_nul_in_column_name_fails_validation_instead_of_reaching_database(tmp_path: Path) -> None:
    path = store(tmp_path, "asset", '{"bad\\u0000name": 1}\n')
    outcome = profile_quarantined_file(path, "ndjson")
    assert outcome.failure_code == "schema.column_name_invalid"
    assert "\x00" not in json.dumps(outcome.findings[0].location_document)


def test_csv_literals_are_typed_but_identifiers_keep_text(tmp_path: Path) -> None:
    path = store(tmp_path, "asset", "n,x,flag,code,phone\n1,0.5,true,007,+77011234567\n2,1.5,false,010,+77011234568\n")
    outcome = profile_quarantined_file(path, "csv")
    types = {column.source_name: column.inferred_type for column in outcome.columns}
    assert types == {"n": "integer", "x": "number", "flag": "boolean", "code": "string", "phone": "string"}
    assert ("personal_data", "phone") in {(f.finding_type, f.column_name) for f in outcome.findings}


def test_missing_values_produce_findings_with_graded_severity(tmp_path: Path) -> None:
    path = store(tmp_path, "asset", "a,b,c\n1,,\n2,x,\n")
    outcome = profile_quarantined_file(path, "csv")
    missing = {f.column_name: f for f in outcome.findings if f.finding_type == "missing_value"}
    assert missing["b"].severity == "info" and missing["b"].occurrence_count == 1
    assert missing["c"].severity == "warning" and missing["c"].occurrence_count == 2
    assert outcome.status == "review_required"


def test_info_only_findings_do_not_require_review(tmp_path: Path) -> None:
    path = store(tmp_path, "asset", "a,b\n1,\n2,x\n")
    outcome = profile_quarantined_file(path, "csv")
    assert {f.severity for f in outcome.findings} == {"info"}
    assert outcome.status == "profiled"


def test_unkeyed_value_fingerprints_are_never_persisted(tmp_path: Path) -> None:
    iin = "990101300122"  # checksum-valid synthetic IIN
    path = store(tmp_path, "asset", f'{{"client": "{iin}"}}\n')
    plain = sha256(iin.encode()).hexdigest()

    without_key = profile_quarantined_file(path, "ndjson")
    assert all(f.value_fingerprint is None for f in without_key.findings)
    assert plain not in json.dumps(without_key.summary)

    keyed = profile_quarantined_file(path, "ndjson", fingerprint_key=b"k" * 32)
    (finding,) = [f for f in keyed.findings if f.finding_type == "personal_data"]
    assert finding.value_fingerprint and finding.value_fingerprint != plain
    assert plain not in json.dumps(keyed.summary) and iin not in json.dumps(keyed.summary)


def test_summary_checksum_is_recomputed_over_persisted_content(tmp_path: Path) -> None:
    from aegis_nexus.external_dataset_validation import report_checksum

    path = store(tmp_path, "asset", '{"email": "a@b.kz"}\n')
    outcome = profile_quarantined_file(path, "ndjson")
    assert outcome.checksum == report_checksum(outcome.summary)


def test_distinct_budget_caps_tracking(tmp_path: Path) -> None:
    path = store(tmp_path, "asset", "a,b\n" + "".join(f"{i},{i}\n" for i in range(50)))
    outcome = profile_quarantined_file(path, "csv", distinct_budget=20)
    columns = {c["name"]: c for c in outcome.summary["columns"]}
    assert columns["a"]["distinct_count_lower_bound"] == 10
    assert columns["a"]["distinct_count_capped"] is True
