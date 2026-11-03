import csv
import io
import json

from aegis_nexus.export_service import (
    comparison_csv_export,
    content_sha256,
    json_export,
    result_csv_export,
)


def test_result_exports_are_stable_and_tabular() -> None:
    document = {
        "run_id": "run-1",
        "impact_score": "12.5",
        "validation_status": "synthetic_only",
        "seed": 99,
        "simulator": {"version": "0.10.0"},
        "monte_carlo": {"quantiles": {"p50": "10", "p90": "20", "p95": "25"}},
        "component_results": [
            {"component_id": "component-1", "final_state": "failed", "failure_frequency": "0.5"}
        ],
        "service_results": [
            {"service_id": "service-1", "availability": "0.8", "service_impact": "0.2"}
        ],
    }

    exported_json = json_export(document)
    assert json.loads(exported_json)["document"]["run_id"] == "run-1"
    assert content_sha256(exported_json) == content_sha256(json_export(document))

    rows = list(csv.DictReader(io.StringIO(result_csv_export(document).decode())))
    assert {row["record_type"] for row in rows} >= {
        "metadata",
        "summary",
        "quantile",
        "component",
        "service",
    }
    assert any(row["metric"] == "impact_score" and row["value"] == "12.5" for row in rows)


def test_comparison_csv_contains_paired_deltas() -> None:
    content = comparison_csv_export(
        {
            "method_version": "PAIRED-SEED-1.0",
            "baseline_run_id": "baseline",
            "treated_run_id": "treated",
            "impact_score": {"absolute_reduction": "25", "improved": True},
            "component_deltas": [
                {"component_id": "c1", "failure_frequency_reduction": "0.3"}
            ],
        }
    )
    rows = list(csv.DictReader(io.StringIO(content.decode())))
    assert any(row["metric"] == "baseline_run_id" and row["value"] == "baseline" for row in rows)
    assert any(row["record_type"] == "component_delta" for row in rows)
