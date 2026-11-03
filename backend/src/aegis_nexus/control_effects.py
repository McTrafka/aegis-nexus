from __future__ import annotations

from decimal import Decimal, ROUND_CEILING
from typing import Any

from aegis_nexus.simulation_foundation import ControlEffect, validate_control_effects


def _decimal(value: Any, default: str = "1") -> Decimal:
    if value is None:
        return Decimal(default)
    return Decimal(str(value))


def _bounded_probability(value: Decimal) -> Decimal:
    return max(Decimal("0"), min(Decimal("1"), value))


def _bounded_steps(value: Decimal) -> int:
    return max(0, min(100, int(value.to_integral_value(rounding=ROUND_CEILING))))


def apply_control_effects(
    *,
    seeds: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    recoveries: list[dict[str, Any]],
    redundancy_groups: list[dict[str, Any]],
    effects: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    typed = [
        ControlEffect(
            target_type=item["target_type"],
            target_id=str(item["target_id"]),
            parameter_name=item["parameter_name"],
            override_value=_decimal(item["override_value"]),
        )
        for item in effects
    ]
    validate_control_effects(typed)

    transformed_seeds = [dict(item) for item in seeds]
    transformed_dependencies = [dict(item) for item in dependencies]
    transformed_recoveries = [dict(item) for item in recoveries]
    transformed_groups = [dict(item) for item in redundancy_groups]
    provenance: list[dict[str, Any]] = []

    for effect, raw_effect in zip(typed, effects, strict=True):
        target_id = effect.target_id
        before: Decimal | int | None = None
        after: Decimal | int | None = None
        matched = False

        if effect.parameter_name == "failure_probability_multiplier":
            if effect.target_type != "component":
                raise ValueError("failure probability controls require a component target")
            for seed in transformed_seeds:
                if str(seed["component_id"]) == target_id:
                    before = _decimal(seed.get("initial_failure_probability"), "1")
                    after = _bounded_probability(before * effect.override_value)
                    seed["initial_failure_probability"] = after
                    matched = True

        elif effect.parameter_name == "propagation_probability_multiplier":
            if effect.target_type != "dependency":
                raise ValueError("propagation controls require a dependency target")
            for dependency in transformed_dependencies:
                if str(dependency["id"]) == target_id:
                    before = _decimal(dependency.get("propagation_probability"), "1")
                    after = _bounded_probability(before * effect.override_value)
                    dependency["propagation_probability"] = after
                    matched = True

        elif effect.parameter_name == "recovery_time_multiplier":
            if effect.target_type == "component":
                for recovery in transformed_recoveries:
                    if str(recovery["component_id"]) == target_id:
                        before = int(recovery["recovery_time_steps"])
                        after = _bounded_steps(Decimal(before) * effect.override_value)
                        recovery["recovery_time_steps"] = after
                        matched = True
            elif effect.target_type == "redundancy_group":
                for group in transformed_groups:
                    if str(group["id"]) == target_id:
                        before = int(group["failover_delay_steps"])
                        after = _bounded_steps(Decimal(before) * effect.override_value)
                        group["failover_delay_steps"] = after
                        matched = True
            else:
                raise ValueError("recovery controls require a component or redundancy-group target")

        provenance.append(
            {
                "target_type": effect.target_type,
                "target_id": target_id,
                "parameter_name": effect.parameter_name,
                "multiplier": str(effect.override_value),
                "before": str(before) if before is not None else None,
                "after": str(after) if after is not None else None,
                "matched": matched,
                "protective_control_id": (
                    str(raw_effect["protective_control_id"])
                    if raw_effect.get("protective_control_id") is not None
                    else None
                ),
                "protective_control_name": raw_effect.get("protective_control_name"),
                "protective_control_version": raw_effect.get("protective_control_version"),
            }
        )

    return {
        "seeds": transformed_seeds,
        "dependencies": transformed_dependencies,
        "recoveries": transformed_recoveries,
        "redundancy_groups": transformed_groups,
        "provenance": provenance,
    }
