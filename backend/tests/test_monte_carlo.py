from decimal import Decimal
from uuid import UUID

import pytest

from aegis_nexus.monte_carlo import MonteCarloCancelled, run_monte_carlo


SOURCE = UUID("00000000-0000-0000-0000-000000000011")
TARGET = UUID("00000000-0000-0000-0000-000000000012")
DEPENDENCY = UUID("00000000-0000-0000-0000-000000000013")


def inputs(probability: Decimal = Decimal("0.5")) -> dict[str, object]:
    return {
        "components": [
            {"id": SOURCE, "criticality": "critical"},
            {"id": TARGET, "criticality": "high"},
        ],
        "dependencies": [
            {
                "id": DEPENDENCY,
                "provider_id": SOURCE,
                "dependent_id": TARGET,
                "dependency_type": "hard",
                "weight": Decimal("1"),
                "propagation_probability": Decimal("0.7"),
                "delay_steps": 1,
            }
        ],
        "seeds": [
            {
                "component_id": SOURCE,
                "initial_state": "failed",
                "start_step": 0,
                "initial_failure_probability": probability,
            }
        ],
        "recoveries": [],
        "services": [],
        "service_components": [],
        "common_causes": [],
        "common_cause_targets": [],
        "redundancy_groups": [],
        "redundancy_members": [],
        "max_steps": 4,
        "step_duration_minutes": Decimal("1"),
    }


def test_monte_carlo_is_reproducible_and_reports_distribution() -> None:
    first = run_monte_carlo(master_seed=8080, iterations=100, **inputs())
    second = run_monte_carlo(master_seed=8080, iterations=100, **inputs())

    assert first == second
    assert first["monte_carlo"]["iterations"] == 100
    quantiles = first["quantiles"]
    assert Decimal("0") <= quantiles["p50"] <= quantiles["p90"] <= quantiles["p95"] <= 100
    interval = first["confidence_intervals"]["impact_score_95"]
    assert Decimal("0") <= interval["lower"] <= first["impact_score"] <= interval["upper"] <= 100


def test_seed_probability_is_monotonic() -> None:
    never = run_monte_carlo(
        master_seed=1,
        iterations=20,
        **inputs(Decimal("0")),
    )
    always = run_monte_carlo(
        master_seed=1,
        iterations=20,
        **inputs(Decimal("1")),
    )

    assert never["impact_score"] == Decimal("0.000000")
    assert always["impact_score"] > never["impact_score"]


def test_monte_carlo_honors_cancellation_callback() -> None:
    with pytest.raises(MonteCarloCancelled):
        run_monte_carlo(
            master_seed=1,
            iterations=20,
            progress_callback=lambda completed, total: completed < 3,
            **inputs(),
        )


def test_zero_impact_share_and_low_quantiles_use_the_quantile_value() -> None:
    """Issue #81: an iteration has zero impact when its impact_score (the value of the quantiles) is 0."""
    data = inputs(Decimal("0.3"))
    result = run_monte_carlo(master_seed=81, iterations=400, **data)
    mc = result["monte_carlo"]
    q = mc["quantiles"]
    assert set(q) == {"p05", "p10", "p50", "p90", "p95"}
    assert q["p05"] <= q["p10"] <= q["p50"] <= q["p90"] <= q["p95"]
    zero = mc["zero_impact_iterations"]
    assert 0 <= zero <= 400
    assert mc["zero_impact_share"] == (Decimal(zero) / Decimal(400)).quantize(Decimal("0.000001"))
    # the seed fails with probability 0.3; without a seed failure nothing is impacted
    assert Decimal("0.6") <= mc["zero_impact_share"] <= Decimal("0.8")
    # more than 10 % zero iterations: p05 and p10 are exactly zero
    assert q["p05"] == q["p10"] == Decimal("0.000000")
    assert result["quantiles"] == q


def test_zero_impact_share_bounds() -> None:
    always = run_monte_carlo(master_seed=1, iterations=50, **inputs(Decimal("1")))["monte_carlo"]
    never = run_monte_carlo(master_seed=1, iterations=50, **inputs(Decimal("0")))["monte_carlo"]
    assert always["zero_impact_iterations"] == 0 and always["zero_impact_share"] == Decimal("0.000000")
    assert never["zero_impact_iterations"] == 50 and never["zero_impact_share"] == Decimal("1.000000")
    assert never["quantiles"]["p95"] == Decimal("0.000000")
