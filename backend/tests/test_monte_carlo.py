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
