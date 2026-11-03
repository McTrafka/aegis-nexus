from decimal import Decimal

from aegis_nexus.comparison import compare_results


def test_paired_comparison_reports_positive_control_benefit() -> None:
    baseline = {
        "impact_score": "20",
        "control_set": None,
        "monte_carlo": {"quantiles": {"p50": "18", "p90": "30", "p95": "35"}},
        "component_results": [
            {"component_id": "c1", "failure_frequency": "0.6"}
        ],
        "service_results": [
            {"service_id": "s1", "availability": "0.7", "service_impact": "0.3"}
        ],
    }
    treated = {
        "impact_score": "10",
        "control_set": {"id": "control-set-1"},
        "monte_carlo": {"quantiles": {"p50": "8", "p90": "15", "p95": "20"}},
        "component_results": [
            {"component_id": "c1", "failure_frequency": "0.2"}
        ],
        "service_results": [
            {"service_id": "s1", "availability": "0.9", "service_impact": "0.1"}
        ],
    }

    result = compare_results(
        baseline_run_id="baseline",
        treated_run_id="treated",
        baseline=baseline,
        treated=treated,
    )

    assert result["paired"] is True
    assert result["impact_score"]["absolute_reduction"] == Decimal("10")
    assert result["impact_score"]["relative_reduction_percent"] == Decimal("50.000000")
    assert result["quantile_reduction"]["p95"] == Decimal("15")
    assert result["component_deltas"][0]["failure_frequency_reduction"] == Decimal("0.4")
    assert result["service_deltas"][0]["availability_change"] == Decimal("0.2")


def test_zero_baseline_has_zero_relative_reduction() -> None:
    result = compare_results(
        baseline_run_id="baseline",
        treated_run_id="treated",
        baseline={"impact_score": "0"},
        treated={"impact_score": "0", "control_set": {"id": "cs"}},
    )
    assert result["impact_score"]["relative_reduction_percent"] == Decimal("0.000000")
