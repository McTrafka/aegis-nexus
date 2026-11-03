from decimal import Decimal
from uuid import UUID

import pytest

from aegis_nexus.control_effects import apply_control_effects


COMPONENT = UUID("00000000-0000-0000-0000-000000000101")
DEPENDENCY = UUID("00000000-0000-0000-0000-000000000102")
GROUP = UUID("00000000-0000-0000-0000-000000000103")


def test_control_effects_are_applied_without_mutating_inputs() -> None:
    seeds = [
        {
            "component_id": COMPONENT,
            "initial_failure_probability": Decimal("0.8"),
        }
    ]
    dependencies = [
        {"id": DEPENDENCY, "propagation_probability": Decimal("0.6")}
    ]
    recoveries = [{"component_id": COMPONENT, "recovery_time_steps": 4}]
    groups = [{"id": GROUP, "failover_delay_steps": 3}]

    result = apply_control_effects(
        seeds=seeds,
        dependencies=dependencies,
        recoveries=recoveries,
        redundancy_groups=groups,
        effects=[
            {
                "target_type": "component",
                "target_id": COMPONENT,
                "parameter_name": "failure_probability_multiplier",
                "override_value": Decimal("0.5"),
            },
            {
                "target_type": "dependency",
                "target_id": DEPENDENCY,
                "parameter_name": "propagation_probability_multiplier",
                "override_value": Decimal("0.5"),
            },
            {
                "target_type": "component",
                "target_id": COMPONENT,
                "parameter_name": "recovery_time_multiplier",
                "override_value": Decimal("0.5"),
            },
            {
                "target_type": "redundancy_group",
                "target_id": GROUP,
                "parameter_name": "recovery_time_multiplier",
                "override_value": Decimal("0.5"),
            },
        ],
    )

    assert result["seeds"][0]["initial_failure_probability"] == Decimal("0.40")
    assert result["dependencies"][0]["propagation_probability"] == Decimal("0.30")
    assert result["recoveries"][0]["recovery_time_steps"] == 2
    assert result["redundancy_groups"][0]["failover_delay_steps"] == 2
    assert all(item["matched"] for item in result["provenance"])
    assert seeds[0]["initial_failure_probability"] == Decimal("0.8")


def test_control_effect_target_type_is_enforced() -> None:
    with pytest.raises(ValueError):
        apply_control_effects(
            seeds=[],
            dependencies=[],
            recoveries=[],
            redundancy_groups=[],
            effects=[
                {
                    "target_type": "component",
                    "target_id": COMPONENT,
                    "parameter_name": "propagation_probability_multiplier",
                    "override_value": Decimal("0.5"),
                }
            ],
        )
