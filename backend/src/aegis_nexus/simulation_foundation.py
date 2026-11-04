from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import json
from typing import Any, Literal


UINT64_MAX = 18_446_744_073_709_551_615
MAX_MONTE_CARLO_ITERATIONS = 5_000
MAX_MONTE_CARLO_WORK_UNITS = 5_000_000
ML_FEATURE_SCHEMA_VERSION = "CYBERRISK-FEATURES-0.1"
CONTROL_EFFECT_SCHEMA_VERSION = "CONTROL-EFFECTS-0.1"
MONTE_CARLO_SEED_SCHEME = "SHA256-TO-UINT64-0.1"

ControlParameter = Literal[
    "failure_probability_multiplier",
    "propagation_probability_multiplier",
    "recovery_time_multiplier",
]


@dataclass(frozen=True)
class MonteCarloPlan:
    master_seed: int
    iterations: int

    def __post_init__(self) -> None:
        if not 0 <= self.master_seed <= UINT64_MAX:
            raise ValueError("master_seed must be an unsigned 64-bit integer")
        if not 1 <= self.iterations <= MAX_MONTE_CARLO_ITERATIONS:
            raise ValueError("iterations must be between 1 and 5000")

    def iteration_seed(self, iteration: int) -> int:
        if not 0 <= iteration < self.iterations:
            raise ValueError("iteration index is out of range")
        payload = f"{MONTE_CARLO_SEED_SCHEME}:{self.master_seed}:{iteration}".encode()
        return int.from_bytes(sha256(payload).digest()[:8], "big")


@dataclass(frozen=True)
class ControlEffect:
    target_type: Literal["component", "dependency", "redundancy_group"]
    target_id: str
    parameter_name: ControlParameter
    override_value: Decimal

    def __post_init__(self) -> None:
        if not self.target_id:
            raise ValueError("control target_id is required")
        if self.override_value < 0:
            raise ValueError("control override_value must be non-negative")


def validate_control_effects(effects: list[ControlEffect]) -> None:
    seen: set[tuple[str, str, str]] = set()
    for effect in effects:
        key = (effect.target_type, effect.target_id, effect.parameter_name)
        if key in seen:
            raise ValueError("duplicate control effect for target and parameter")
        seen.add(key)


def validate_monte_carlo_workload(iterations: int, model_units: int) -> int:
    if iterations < 1 or model_units < 1:
        raise ValueError("iterations and model_units must be positive")
    work_units = iterations * model_units
    if work_units > MAX_MONTE_CARLO_WORK_UNITS:
        raise ValueError("Monte Carlo workload exceeds 5000000 work units")
    return work_units


def build_synthetic_ml_features(
    *,
    impact_score: Decimal,
    aggregates: dict[str, Any],
    component_results: list[dict[str, Any]],
    service_results: list[dict[str, Any]],
) -> dict[str, object]:
    component_count = max(int(aggregates.get("component_count", 0)), 1)
    impacted = int(aggregates.get("impacted_component_count", 0))
    failed = sum(1 for item in component_results if item["final_state"] == "failed")
    degraded = sum(1 for item in component_results if item["final_state"] == "degraded")
    average_service_impact = (
        sum((Decimal(str(item["service_impact"])) for item in service_results), Decimal("0"))
        / Decimal(len(service_results))
        if service_results
        else Decimal("0")
    )
    values = {
        "impact_score_normalized": impact_score / Decimal("100"),
        "impacted_component_ratio": Decimal(impacted) / Decimal(component_count),
        "failed_component_ratio": Decimal(failed) / Decimal(component_count),
        "degraded_component_ratio": Decimal(degraded) / Decimal(component_count),
        "average_service_impact": average_service_impact,
        "trace_event_count": Decimal(int(aggregates.get("trace_event_count", 0))),
        "max_steps": Decimal(int(aggregates.get("max_steps", 0))),
    }
    document = {
        "schema_version": ML_FEATURE_SCHEMA_VERSION,
        "synthetic_only": True,
        "features": {key: str(value) for key, value in sorted(values.items())},
    }
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    document["checksum"] = sha256(encoded).hexdigest()
    return document


def simulation_capabilities() -> dict[str, object]:
    return {
        "active_modes": ["deterministic", "monte_carlo"],
        "foundations": {
            "monte_carlo": {
                "executable": True,
                "max_iterations": MAX_MONTE_CARLO_ITERATIONS,
                "max_work_units": MAX_MONTE_CARLO_WORK_UNITS,
                "seed_scheme": MONTE_CARLO_SEED_SCHEME,
            },
            "controls": {
                "executable": True,
                "schema_version": CONTROL_EFFECT_SCHEMA_VERSION,
                "parameters": [
                    "failure_probability_multiplier",
                    "propagation_probability_multiplier",
                    "recovery_time_multiplier",
                ],
            },
            "comparison": {
                "executable": True,
                "method_version": "PAIRED-SEED-1.0",
                "persistent": False,
            },
            "ml": {
                "inference": True,
                "training": True,
                "local_execution": True,
                "cloud_services": False,
                "synthetic_only": True,
                "feature_schema_version": "ML-FEATURES-2.0",
            },
        },
    }
