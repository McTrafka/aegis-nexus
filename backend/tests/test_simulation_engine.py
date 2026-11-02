from decimal import Decimal
from uuid import UUID

from aegis_nexus.simulation_engine import run_deterministic


SOURCE = UUID("00000000-0000-0000-0000-000000000001")
TARGET = UUID("00000000-0000-0000-0000-000000000002")
DEPENDENCY = UUID("00000000-0000-0000-0000-000000000003")
SERVICE = UUID("00000000-0000-0000-0000-000000000004")


def test_deterministic_cascade_and_recovery_are_reproducible() -> None:
    inputs = {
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
                "propagation_probability": Decimal("1"),
                "delay_steps": 1,
            }
        ],
        "seeds": [
            {"component_id": SOURCE, "initial_state": "failed", "start_step": 0}
        ],
        "recoveries": [
            {
                "component_id": SOURCE,
                "recovery_start_delay_steps": 1,
                "recovery_time_steps": 1,
            }
        ],
        "services": [
            {
                "id": SERVICE,
                "external_key": "svc-1",
                "rto_target_minutes": 10,
                "rpo_target_minutes": 5,
            }
        ],
        "service_components": [
            {"service_id": SERVICE, "component_id": TARGET, "weight": Decimal("1")}
        ],
        "max_steps": 3,
        "step_duration_minutes": Decimal("5"),
        "propagation_threshold": "0.5",
    }

    first = run_deterministic(**inputs)
    second = run_deterministic(**inputs)

    assert first == second
    assert first["aggregates"] == {
        "component_count": 2,
        "impacted_component_count": 2,
        "trace_event_count": 4,
        "max_steps": 3,
    }
    target = next(
        item for item in first["component_results"] if item["component_id"] == TARGET
    )
    assert target["first_impact_step"] == 1
    assert target["final_state"] == "degraded"
    assert any(
        event["component_id"] == TARGET
        and event["cause"] == "dependency:hard"
        and event["step"] == 1
        for event in first["trace"]
    )
    assert first["impact_score"] > 0


def test_propagation_threshold_blocks_low_score_dependency() -> None:
    result = run_deterministic(
        components=[
            {"id": SOURCE, "criticality": "critical"},
            {"id": TARGET, "criticality": "high"},
        ],
        dependencies=[
            {
                "id": DEPENDENCY,
                "provider_id": SOURCE,
                "dependent_id": TARGET,
                "dependency_type": "hard",
                "weight": Decimal("0.4"),
                "propagation_probability": Decimal("1"),
                "delay_steps": 0,
            }
        ],
        seeds=[{"component_id": SOURCE, "initial_state": "failed", "start_step": 0}],
        recoveries=[],
        services=[],
        service_components=[],
        max_steps=2,
        step_duration_minutes=Decimal("1"),
        propagation_threshold=Decimal("0.5"),
    )

    target = next(
        item for item in result["component_results"] if item["component_id"] == TARGET
    )
    assert target["final_state"] == "operational"
    assert result["aggregates"]["impacted_component_count"] == 1
