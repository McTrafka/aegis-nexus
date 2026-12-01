from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any


SIMULATOR_NAME = "AEGIS Simulation Engine"
SIMULATOR_VERSION = "0.11.0"
IMPACT_METHOD_VERSION = "IMPACT-1.0"

_CRITICALITY_WEIGHT = {
    "low": Decimal("1"),
    "medium": Decimal("2"),
    "high": Decimal("3"),
    "critical": Decimal("4"),
}
_STATE_SEVERITY = {
    "operational": Decimal("0"),
    "recovered": Decimal("0"),
    "degraded": Decimal("0.5"),
    "recovering": Decimal("0.5"),
    "failed": Decimal("1"),
}


def _decimal(value: Any, default: str = "0") -> Decimal:
    if value is None:
        return Decimal(default)
    return Decimal(str(value))


def run_deterministic(
    *,
    components: list[dict[str, Any]],
    dependencies: list[dict[str, Any]],
    seeds: list[dict[str, Any]],
    recoveries: list[dict[str, Any]],
    services: list[dict[str, Any]],
    service_components: list[dict[str, Any]],
    max_steps: int,
    step_duration_minutes: Decimal,
    propagation_threshold: Decimal = Decimal("0.5"),
    common_causes: list[dict[str, Any]] | None = None,
    common_cause_targets: list[dict[str, Any]] | None = None,
    redundancy_groups: list[dict[str, Any]] | None = None,
    redundancy_members: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    propagation_threshold = _decimal(propagation_threshold, "0.5")
    common_causes = common_causes or []
    common_cause_targets = common_cause_targets or []
    redundancy_groups = redundancy_groups or []
    redundancy_members = redundancy_members or []
    component_ids = [item["id"] for item in components]
    state = {component_id: "operational" for component_id in component_ids}
    first_impact: dict[Any, int | None] = {component_id: None for component_id in component_ids}
    first_recovery: dict[Any, int | None] = {component_id: None for component_id in component_ids}
    history: dict[Any, list[str]] = {component_id: [] for component_id in component_ids}
    trace: list[dict[str, Any]] = []

    seeds_by_step: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for seed in seeds:
        seeds_by_step[int(seed["start_step"])].append(seed)
    recovery_by_component = {item["component_id"]: item for item in recoveries}
    common_causes_by_step: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for event in common_causes:
        common_causes_by_step[int(event["start_step"])].append(event)
    targets_by_event: dict[Any, list[Any]] = defaultdict(list)
    for target in common_cause_targets:
        targets_by_event[target["common_cause_event_id"]].append(target["component_id"])

    ordered_dependencies = sorted(
        dependencies,
        key=lambda item: (
            int(item["delay_steps"]),
            str(item["provider_id"]),
            str(item["dependent_id"]),
            str(item["id"]),
        ),
    )

    def transition(
        component_id: Any,
        new_state: str,
        *,
        step: int,
        phase: str,
        cause: str,
        provider_id: Any | None = None,
        details: dict[str, Any] | None = None,
    ) -> bool:
        old_state = state[component_id]
        if old_state == new_state:
            return False
        state[component_id] = new_state
        if new_state in {"degraded", "failed"} and first_impact[component_id] is None:
            first_impact[component_id] = step
        if new_state == "recovered" and first_recovery[component_id] is None:
            first_recovery[component_id] = step
        trace.append(
            {
                "sequence_no": len(trace),
                "phase": phase,
                "step": step,
                "component_id": component_id,
                "from_state": old_state,
                "to_state": new_state,
                "cause": cause,
                "provider_id": provider_id,
                "details": details or {},
            }
        )
        return True

    for step in range(max_steps + 1):
        for seed in sorted(seeds_by_step.get(step, []), key=lambda item: str(item["component_id"])):
            transition(
                seed["component_id"],
                seed["initial_state"],
                step=step,
                phase="cascade",
                cause="scenario_seed",
                details={"scenario_start_step": step},
            )

        for event in sorted(
            common_causes_by_step.get(step, []), key=lambda item: str(item["id"])
        ):
            probability = _decimal(event.get("conditional_probability"), "1")
            if probability < propagation_threshold:
                continue
            shock = _decimal(event["shock_strength"])
            if shock <= 0:
                continue
            desired = "failed" if shock >= Decimal("0.75") else "degraded"
            for component_id in sorted(targets_by_event[event["id"]], key=str):
                if _STATE_SEVERITY[desired] <= _STATE_SEVERITY[state[component_id]]:
                    continue
                transition(
                    component_id,
                    desired,
                    step=step,
                    phase="cascade",
                    cause=f"common_cause:{event['external_key']}",
                    details={
                        "common_cause_event_id": str(event["id"]),
                        "shock_strength": str(shock),
                    },
                )

        for component_id in component_ids:
            impacted_at = first_impact[component_id]
            recovery = recovery_by_component.get(component_id)
            if impacted_at is None or recovery is None:
                continue
            start = impacted_at + int(recovery["recovery_start_delay_steps"])
            complete = start + int(recovery["recovery_time_steps"])
            if step == start and complete > start and state[component_id] in {"failed", "degraded"}:
                transition(
                    component_id,
                    "recovering",
                    step=step,
                    phase="recovery",
                    cause="recovery_started",
                )
            if step >= complete and state[component_id] in {"failed", "degraded", "recovering"}:
                transition(
                    component_id,
                    "recovered",
                    step=step,
                    phase="recovery",
                    cause="recovery_completed",
                )

        for _ in range(len(component_ids) + 1):
            changed = False
            for dependency in ordered_dependencies:
                provider_id = dependency["provider_id"]
                dependent_id = dependency["dependent_id"]
                provider_state = state[provider_id]
                if provider_state not in {"failed", "degraded", "recovering"}:
                    continue
                provider_impact = first_impact[provider_id]
                if provider_impact is None:
                    continue
                if step < provider_impact + int(dependency["delay_steps"]):
                    continue
                score = _decimal(dependency["weight"]) * _decimal(
                    dependency.get("propagation_probability"),
                    "1",
                )
                if score < propagation_threshold:
                    continue
                desired = (
                    "failed"
                    if provider_state == "failed" and dependency["dependency_type"] == "hard"
                    else "degraded"
                )
                if _STATE_SEVERITY[desired] <= _STATE_SEVERITY[state[dependent_id]]:
                    continue
                changed |= transition(
                    dependent_id,
                    desired,
                    step=step,
                    phase="cascade",
                    cause=f"dependency:{dependency['dependency_type']}",
                    provider_id=provider_id,
                    details={
                        "dependency_id": str(dependency["id"]),
                        "propagation_score": str(score),
                    },
                )
            if not changed:
                break

        for component_id in component_ids:
            history[component_id].append(state[component_id])

    samples = Decimal(max_steps + 1)
    component_numerators: dict[Any, Decimal] = {}
    component_results: list[dict[str, Any]] = []
    for component in components:
        component_id = component["id"]
        average_severity = sum(
            (_STATE_SEVERITY[item] for item in history[component_id]),
            Decimal("0"),
        ) / samples
        numerator = _CRITICALITY_WEIGHT[component["criticality"]] * average_severity
        component_numerators[component_id] = numerator
        component_results.append(
            {
                "component_id": component_id,
                "final_state": state[component_id],
                "failure_frequency": average_severity,
                "first_impact_step": first_impact[component_id],
                "first_recovery_step": first_recovery[component_id],
                "recovered_step": first_recovery[component_id],
                "contribution": Decimal("0"),
            }
        )

    total_weight = sum(
        (_CRITICALITY_WEIGHT[item["criticality"]] for item in components),
        Decimal("0"),
    )
    numerator_total = sum(component_numerators.values(), Decimal("0"))
    impact_score = (
        (numerator_total / total_weight * Decimal("100"))
        if total_weight
        else Decimal("0")
    )
    for item in component_results:
        item["contribution"] = (
            component_numerators[item["component_id"]] / numerator_total
            if numerator_total
            else Decimal("0")
        )

    links_by_service: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for item in service_components:
        links_by_service[item["service_id"]].append(item)

    service_results: list[dict[str, Any]] = []
    warnings: list[str] = []
    groups_by_id = {item["id"]: item for item in redundancy_groups}
    members_by_group: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for item in redundancy_members:
        members_by_group[item["redundancy_group_id"]].append(item)

    def component_availability_at(component_id: Any, step: int) -> Decimal:
        return Decimal("1") - _STATE_SEVERITY[history[component_id][step]]

    def group_availability(group_id: Any, step: int) -> Decimal:
        group = groups_by_id[group_id]
        members = members_by_group.get(group_id, [])
        if not members:
            return Decimal("0")
        available = [
            item
            for item in members
            if component_availability_at(item["component_id"], step) == Decimal("1")
        ]
        if group["mode"] == "active_active":
            return Decimal(len(available)) / Decimal(len(members))
        if group["mode"] == "k_of_n":
            required = int(group["min_required"])
            return min(Decimal("1"), Decimal(len(available)) / Decimal(required))
        primary = next(
            (item for item in members if item.get("member_role") == "primary"),
            members[0],
        )
        if component_availability_at(primary["component_id"], step) == Decimal("1"):
            return Decimal("1")
        primary_impacted = first_impact[primary["component_id"]]
        reserves_available = any(
            item["component_id"] != primary["component_id"]
            and component_availability_at(item["component_id"], step) == Decimal("1")
            for item in members
        )
        if (
            reserves_available
            and primary_impacted is not None
            and step >= primary_impacted + int(group["failover_delay_steps"])
        ):
            return Decimal("1")
        return Decimal("0")

    for service in services:
        links = links_by_service.get(service["id"], [])
        external_key = service["external_key"]
        service_impact_step: int | None = None
        recovery_step: int | None = None
        recovery_minutes: int | None = None
        if not links:
            availability = Decimal("1")
            warnings.append(f"business service {external_key} has no component mapping")
        else:
            total_link_weight = sum((_decimal(item["weight"]) for item in links), Decimal("0"))
            equal_weights = not total_link_weight
            if equal_weights:
                warnings.append(
                    f"business service {external_key} has only zero-weight component links; "
                    "equal weights used"
                )
            available_sum = Decimal("0")
            grouped: dict[Any, list[dict[str, Any]]] = defaultdict(list)
            direct: list[dict[str, Any]] = []
            for link in links:
                if link.get("redundancy_group_id") is None:
                    direct.append(link)
                else:
                    grouped[link["redundancy_group_id"]].append(link)
            for link in direct:
                weight = Decimal("1") if equal_weights else _decimal(link["weight"])
                component_value = sum(
                    (Decimal("1") - _STATE_SEVERITY[item] for item in history[link["component_id"]]),
                    Decimal("0"),
                ) / samples
                available_sum += weight * component_value
            for group_id, group_links in grouped.items():
                if equal_weights:
                    weight = Decimal(len(group_links))
                else:
                    weight = sum((_decimal(item["weight"]) for item in group_links), Decimal("0"))
                if group_id not in groups_by_id:
                    warnings.append(f"redundancy group {group_id} is missing")
                    group_value = Decimal("0")
                else:
                    group_value = sum(
                        (group_availability(group_id, step) for step in range(max_steps + 1)),
                        Decimal("0"),
                    ) / samples
                available_sum += weight * group_value
            if equal_weights:
                total_link_weight = Decimal(len(links))
            availability = max(Decimal("0"), min(Decimal("1"), available_sum / total_link_weight))

            def group_up(group_id: Any, step: int) -> bool:
                return group_id in groups_by_id and group_availability(group_id, step) == Decimal("1")

            def link_up(link: dict[str, Any], step: int) -> bool:
                return component_availability_at(link["component_id"], step) == Decimal("1")

            has_mandatory = any(link.get("mandatory") for link in links)
            mandatory_direct = [
                link for link in direct if link.get("mandatory")
            ]
            mandatory_groups = [
                group_id
                for group_id, group_links in grouped.items()
                if any(link.get("mandatory") for link in group_links)
            ]

            def impaired_at(step: int) -> bool:
                if has_mandatory:
                    return any(not link_up(link, step) for link in mandatory_direct) or any(
                        not group_up(group_id, step) for group_id in mandatory_groups
                    )
                return not (
                    any(link_up(link, step) for link in direct)
                    or any(group_up(group_id, step) for group_id in grouped)
                )

            impaired_steps = [step for step in range(max_steps + 1) if impaired_at(step)]
            if impaired_steps:
                service_impact_step = impaired_steps[0]
                if impaired_steps[-1] == max_steps:
                    warnings.append(
                        f"business service {external_key} is not restored by the end of the scenario"
                    )
                else:
                    recovery_step = impaired_steps[-1] + 1
                    recovery_minutes = int(
                        Decimal(recovery_step - service_impact_step) * step_duration_minutes
                    )
        service_results.append(
            {
                "service_id": service["id"],
                "availability": availability,
                "simulated_recovery_minutes": recovery_minutes,
                "simulated_data_loss_minutes": None,
                "first_impact_step": service_impact_step,
                "first_recovery_step": recovery_step,
                "rto_target_minutes": service.get("rto_target_minutes"),
                "rpo_target_minutes": service.get("rpo_target_minutes"),
                "service_impact": Decimal("1") - availability,
            }
        )

    return {
        "impact_score": impact_score.quantize(Decimal("0.000001")),
        "component_results": component_results,
        "service_results": service_results,
        "trace": trace,
        "warnings": warnings,
        "assumptions": [
            "synthetic deterministic execution",
            f"propagation threshold={propagation_threshold}",
            "IMPACT-1.0 is a criticality-weighted time-severity score",
            "redundancy affects mapped business-service availability",
            "data loss (RPO) is not modelled: simulated_data_loss_minutes is null",
            "service recovery time is outage duration from first service impairment; "
            "a service is restored only when all mandatory links are up",
        ],
        "aggregates": {
            "component_count": len(components),
            "impacted_component_count": sum(1 for value in first_impact.values() if value is not None),
            "trace_event_count": len(trace),
            "max_steps": max_steps,
        },
    }
