from decimal import Decimal

import pytest

from aegis_nexus.simulation_foundation import (
    ControlEffect,
    MonteCarloPlan,
    build_synthetic_ml_features,
    simulation_capabilities,
    validate_control_effects,
    validate_monte_carlo_workload,
)


def test_monte_carlo_iteration_seeds_are_reproducible_and_distinct() -> None:
    first = MonteCarloPlan(master_seed=42, iterations=3)
    second = MonteCarloPlan(master_seed=42, iterations=3)
    seeds = [first.iteration_seed(index) for index in range(3)]
    assert seeds == [second.iteration_seed(index) for index in range(3)]
    assert len(set(seeds)) == 3


def test_monte_carlo_limits_are_enforced() -> None:
    with pytest.raises(ValueError):
        MonteCarloPlan(master_seed=-1, iterations=1)
    with pytest.raises(ValueError):
        MonteCarloPlan(master_seed=1, iterations=5001)


def test_monte_carlo_workload_budget_is_enforced() -> None:
    assert validate_monte_carlo_workload(100, 1000) == 100_000
    with pytest.raises(ValueError):
        validate_monte_carlo_workload(5000, 2000)


def test_control_effect_contract_rejects_duplicates() -> None:
    effect = ControlEffect(
        target_type="component",
        target_id="component-1",
        parameter_name="recovery_time_multiplier",
        override_value=Decimal("0.8"),
    )
    with pytest.raises(ValueError):
        validate_control_effects([effect, effect])


def test_synthetic_ml_feature_document_is_stable() -> None:
    payload = dict(
        impact_score=Decimal("25"),
        aggregates={
            "component_count": 4,
            "impacted_component_count": 2,
            "trace_event_count": 3,
            "max_steps": 10,
        },
        component_results=[
            {"final_state": "failed"},
            {"final_state": "operational"},
        ],
        service_results=[{"service_impact": Decimal("0.2")}],
    )
    first = build_synthetic_ml_features(**payload)
    second = build_synthetic_ml_features(**payload)
    assert first == second
    assert len(first["checksum"]) == 64
    assert first["synthetic_only"] is True


def test_capabilities_separate_executable_and_foundation_features() -> None:
    capabilities = simulation_capabilities()
    assert capabilities["active_modes"] == ["deterministic", "monte_carlo"]
    assert capabilities["foundations"]["monte_carlo"]["executable"] is True
    assert capabilities["foundations"]["controls"]["executable"] is True
    assert capabilities["foundations"]["comparison"]["executable"] is True
    assert capabilities["foundations"]["ml"]["inference"] is True
    assert capabilities["foundations"]["ml"]["training"] is True
