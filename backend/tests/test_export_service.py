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
        "simulator": {"version": "0.11.0"},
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


def _metrics(document: dict) -> dict[tuple[str, str], str]:
    rows = csv.DictReader(io.StringIO(result_csv_export(document).decode()))
    return {(row["record_type"], row["metric"]): row["value"] for row in rows}


def test_result_csv_exports_semantics_low_quantiles_and_zero_impact_share() -> None:
    """Issue #81 (export schema 1.1)."""
    metrics = _metrics({
        "run_id": "run-mc",
        "impact_score": "21.659260",
        "execution_semantics": {"mode": "monte_carlo", "kind": "sampled_iterations"},
        "monte_carlo": {
            "quantiles": {"p05": "0.000000", "p10": "0.000000", "p50": "32.592593", "p90": "32.592593", "p95": "32.592593"},
            "zero_impact_iterations": 60,
            "zero_impact_share": "0.200000",
        },
    })
    assert metrics[("metadata", "export_schema_version")] == "1.1"
    assert metrics[("summary", "execution_mode")] == "monte_carlo"
    assert metrics[("summary", "execution_semantics")] == "sampled_iterations"
    assert [metrics[("quantile", name)] for name in ("p05", "p10", "p50")] == ["0.000000", "0.000000", "32.592593"]
    assert metrics[("monte_carlo", "zero_impact_iterations")] == "60"
    assert metrics[("monte_carlo", "zero_impact_share")] == "0.200000"


def test_result_csv_marks_missing_fields_of_older_results_as_empty() -> None:
    metrics = _metrics({
        "run_id": "run-old",
        "execution_semantics": {"mode": "monte_carlo", "kind": "sampled_iterations"},
        "monte_carlo": {"quantiles": {"p50": "1", "p90": "2", "p95": "3"}},
    })
    assert metrics[("quantile", "p05")] == "" and metrics[("quantile", "p10")] == ""
    assert metrics[("monte_carlo", "zero_impact_share")] == ""
    assert metrics[("monte_carlo", "zero_impact_iterations")] == ""


def test_result_csv_labels_a_deterministic_run() -> None:
    metrics = _metrics({
        "run_id": "run-det",
        "execution_semantics": {"mode": "deterministic", "kind": "conditional_on_initial_failures"},
        "monte_carlo": None,
    })
    assert metrics[("summary", "execution_semantics")] == "conditional_on_initial_failures"
    assert not any(record == "monte_carlo" for record, _ in metrics)
    assert ("quantile", "p05") not in metrics


def test_result_csv_marks_missing_data_loss_as_not_computed() -> None:
    document = {
        "run_id": "run-1",
        "service_results": [
            {
                "service_id": "service-1",
                "availability": "0.8",
                "simulated_recovery_minutes": 3,
                "simulated_data_loss_minutes": None,
            }
        ],
    }
    rows = list(csv.DictReader(io.StringIO(result_csv_export(document).decode())))
    loss = [r for r in rows if r["metric"] == "simulated_data_loss_minutes"]
    assert [r["value"] for r in loss] == ["not_computed"]
