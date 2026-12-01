from decimal import Decimal
from uuid import UUID

from aegis_nexus.simulation_engine import run_deterministic


SOURCE = UUID("00000000-0000-0000-0000-000000000001")
TARGET = UUID("00000000-0000-0000-0000-000000000002")
DEPENDENCY = UUID("00000000-0000-0000-0000-000000000003")
SERVICE = UUID("00000000-0000-0000-0000-000000000004")
COMMON_CAUSE = UUID("00000000-0000-0000-0000-000000000005")
REDUNDANCY_GROUP = UUID("00000000-0000-0000-0000-000000000006")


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


def test_common_cause_impacts_declared_targets() -> None:
    result = run_deterministic(
        components=[
            {"id": SOURCE, "criticality": "critical"},
            {"id": TARGET, "criticality": "high"},
        ],
        dependencies=[],
        seeds=[],
        recoveries=[],
        services=[],
        service_components=[],
        common_causes=[
            {
                "id": COMMON_CAUSE,
                "external_key": "power-loss",
                "start_step": 1,
                "conditional_probability": Decimal("1"),
                "shock_strength": Decimal("1"),
            }
        ],
        common_cause_targets=[
            {"common_cause_event_id": COMMON_CAUSE, "component_id": TARGET}
        ],
        max_steps=2,
        step_duration_minutes=Decimal("1"),
    )

    target = next(
        item for item in result["component_results"] if item["component_id"] == TARGET
    )
    assert target["first_impact_step"] == 1
    assert target["final_state"] == "failed"
    assert any(event["cause"] == "common_cause:power-loss" for event in result["trace"])


def test_active_passive_redundancy_applies_failover_delay() -> None:
    result = run_deterministic(
        components=[
            {"id": SOURCE, "criticality": "critical"},
            {"id": TARGET, "criticality": "high"},
        ],
        dependencies=[],
        seeds=[{"component_id": SOURCE, "initial_state": "failed", "start_step": 0}],
        recoveries=[],
        services=[
            {
                "id": SERVICE,
                "external_key": "redundant-service",
                "rto_target_minutes": 10,
                "rpo_target_minutes": 5,
            }
        ],
        service_components=[
            {
                "service_id": SERVICE,
                "component_id": SOURCE,
                "weight": Decimal("0.5"),
                "redundancy_group_id": REDUNDANCY_GROUP,
            },
            {
                "service_id": SERVICE,
                "component_id": TARGET,
                "weight": Decimal("0.5"),
                "redundancy_group_id": REDUNDANCY_GROUP,
            },
        ],
        redundancy_groups=[
            {
                "id": REDUNDANCY_GROUP,
                "mode": "active_passive",
                "min_required": None,
                "failover_delay_steps": 1,
            }
        ],
        redundancy_members=[
            {
                "redundancy_group_id": REDUNDANCY_GROUP,
                "component_id": SOURCE,
                "member_role": "primary",
                "priority": 0,
            },
            {
                "redundancy_group_id": REDUNDANCY_GROUP,
                "component_id": TARGET,
                "member_role": "reserve",
                "priority": 1,
            },
        ],
        max_steps=2,
        step_duration_minutes=Decimal("1"),
    )

    assert result["service_results"][0]["availability"] == Decimal("2") / Decimal("3")


# --- business-service result semantics (simulator 0.11.0) ---

COMP_A = UUID("00000000-0000-0000-0000-0000000000a1")
COMP_B = UUID("00000000-0000-0000-0000-0000000000a2")


def _service_run(
    *,
    links,
    seeds,
    recoveries=(),
    groups=(),
    members=(),
    max_steps=8,
    step_minutes=Decimal("1"),
):
    components = sorted(
        {link["component_id"] for link in links} | {m["component_id"] for m in members},
        key=str,
    )
    return run_deterministic(
        components=[{"id": cid, "criticality": "high"} for cid in components],
        dependencies=[],
        seeds=list(seeds),
        recoveries=list(recoveries),
        services=[
            {"id": SERVICE, "external_key": "svc", "rto_target_minutes": 10, "rpo_target_minutes": 5}
        ],
        service_components=[{"service_id": SERVICE, **link} for link in links],
        redundancy_groups=list(groups),
        redundancy_members=list(members),
        max_steps=max_steps,
        step_duration_minutes=step_minutes,
    )


def _fail(component_id, start_step=0):
    return {"component_id": component_id, "initial_state": "failed", "start_step": start_step}


def _recover(component_id, delay=0, steps=1):
    return {
        "component_id": component_id,
        "recovery_start_delay_steps": delay,
        "recovery_time_steps": steps,
    }


def test_zero_weight_link_does_not_change_availability() -> None:
    with_zero = _service_run(
        links=[
            {"component_id": COMP_A, "weight": Decimal("1")},
            {"component_id": COMP_B, "weight": Decimal("0")},
        ],
        seeds=[_fail(COMP_A)],
    )
    assert with_zero["service_results"][0]["availability"] == Decimal("0")
    assert not with_zero["warnings"]

    with_healthy = _service_run(
        links=[
            {"component_id": COMP_A, "weight": Decimal("1")},
            {"component_id": COMP_B, "weight": Decimal("1")},
        ],
        seeds=[_fail(COMP_A)],
    )
    assert with_healthy["service_results"][0]["availability"] == Decimal("0.5")


def test_all_zero_weights_use_equal_weights_with_warning() -> None:
    result = _service_run(
        links=[
            {"component_id": COMP_A, "weight": Decimal("0")},
            {"component_id": COMP_B, "weight": Decimal("0")},
        ],
        seeds=[_fail(COMP_A)],
    )
    assert result["service_results"][0]["availability"] == Decimal("0.5")
    assert (
        "business service svc has only zero-weight component links; equal weights used"
        in result["warnings"]
    )


def test_service_not_recovered_while_a_mandatory_component_is_still_failed() -> None:
    result = _service_run(
        links=[
            {"component_id": COMP_A, "weight": Decimal("1"), "mandatory": True},
            {"component_id": COMP_B, "weight": Decimal("1"), "mandatory": True},
        ],
        seeds=[_fail(COMP_A), _fail(COMP_B)],
        recoveries=[_recover(COMP_A)],
    )
    service = result["service_results"][0]
    assert service["first_recovery_step"] is None
    assert service["simulated_recovery_minutes"] is None
    assert service["first_impact_step"] == 0
    assert "business service svc is not restored by the end of the scenario" in result["warnings"]


def test_optional_component_left_failed_does_not_block_recovery() -> None:
    result = _service_run(
        links=[
            {"component_id": COMP_A, "weight": Decimal("1"), "mandatory": True},
            {"component_id": COMP_B, "weight": Decimal("1"), "mandatory": False},
        ],
        seeds=[_fail(COMP_A), _fail(COMP_B)],
        recoveries=[_recover(COMP_A, steps=2)],
    )
    service = result["service_results"][0]
    assert service["first_recovery_step"] == 2
    assert service["simulated_recovery_minutes"] == 2
    assert not any("not restored" in warning for warning in result["warnings"])


def test_mandatory_redundancy_group_with_successful_failover_does_not_block() -> None:
    result = _service_run(
        links=[
            {
                "component_id": COMP_A,
                "weight": Decimal("1"),
                "mandatory": True,
                "redundancy_group_id": REDUNDANCY_GROUP,
            },
            {
                "component_id": COMP_B,
                "weight": Decimal("1"),
                "mandatory": False,
                "redundancy_group_id": REDUNDANCY_GROUP,
            },
        ],
        seeds=[_fail(COMP_A)],
        groups=[
            {
                "id": REDUNDANCY_GROUP,
                "mode": "active_passive",
                "min_required": None,
                "failover_delay_steps": 1,
            }
        ],
        members=[
            {"redundancy_group_id": REDUNDANCY_GROUP, "component_id": COMP_A, "member_role": "primary"},
            {"redundancy_group_id": REDUNDANCY_GROUP, "component_id": COMP_B, "member_role": "reserve"},
        ],
    )
    service = result["service_results"][0]
    # Primary stays failed; the group is down only during the failover delay (step 0).
    assert service["first_impact_step"] == 0
    assert service["first_recovery_step"] == 1
    assert service["simulated_recovery_minutes"] == 1
    assert not any("not restored" in warning for warning in result["warnings"])


def test_recovery_minutes_do_not_depend_on_scenario_start_step() -> None:
    def run(start: int):
        return _service_run(
            links=[{"component_id": COMP_A, "weight": Decimal("1"), "mandatory": True}],
            seeds=[_fail(COMP_A, start)],
            recoveries=[_recover(COMP_A, steps=2)],
            step_minutes=Decimal("5"),
        )["service_results"][0]

    early, late = run(0), run(3)
    assert early["simulated_recovery_minutes"] == late["simulated_recovery_minutes"] == 10
    assert early["first_recovery_step"] == 2
    assert late["first_recovery_step"] == 5
    assert early["first_impact_step"] == 0
    assert late["first_impact_step"] == 3


def test_data_loss_is_not_modelled() -> None:
    result = _service_run(
        links=[{"component_id": COMP_A, "weight": Decimal("1")}],
        seeds=[_fail(COMP_A)],
    )
    assert result["service_results"][0]["simulated_data_loss_minutes"] is None
    assert any("data loss (RPO) is not modelled" in item for item in result["assumptions"])
