"""Issue #81: execution semantics and the documented result schema (OpenAPI 0.18.0-working)."""

from decimal import Decimal
import json

from aegis_nexus.monte_carlo import run_monte_carlo
from aegis_nexus.result_semantics import EXECUTION_SEMANTICS, execution_semantics
from aegis_nexus.routers.simulation import SimulationResultDocument
from uuid import UUID

SOURCE, TARGET = UUID("00000000-0000-0000-0000-000000000081"), UUID("00000000-0000-0000-0000-000000000082")


def inputs(probability: Decimal) -> dict:
    return {
        "components": [{"id": SOURCE, "criticality": "critical"}, {"id": TARGET, "criticality": "high"}],
        "dependencies": [{"id": UUID(int=83), "provider_id": SOURCE, "dependent_id": TARGET, "dependency_type": "hard",
                          "weight": Decimal("1"), "propagation_probability": Decimal("0.7"), "delay_steps": 1}],
        "seeds": [{"component_id": SOURCE, "initial_state": "failed", "start_step": 0, "initial_failure_probability": probability}],
        "recoveries": [], "services": [], "service_components": [], "common_causes": [], "common_cause_targets": [],
        "redundancy_groups": [], "redundancy_members": [], "max_steps": 4, "step_duration_minutes": Decimal("1"),
    }


def test_semantics_by_mode() -> None:
    assert execution_semantics("deterministic")["kind"] == "conditional_on_initial_failures"
    assert "initial_failure_probability is not applied" in EXECUTION_SEMANTICS["deterministic"]["description"]
    assert execution_semantics("monte_carlo")["kind"] == "sampled_iterations"
    assert execution_semantics(None) is None and execution_semantics("other") is None


def _stored(result: dict) -> dict:
    """The document as GET /result returns it: stored JSON (Decimals as text) plus read-time fields."""
    document = json.loads(json.dumps({
        "run_id": "r", "impact_score": result["impact_score"], "validation_status": "synthetic_only",
        "parameter_set": {"mode": "monte_carlo"}, "monte_carlo": result["monte_carlo"], "quantiles": result["quantiles"],
    }, default=str))
    document["execution_semantics"] = execution_semantics("monte_carlo")
    return document


def test_new_monte_carlo_document_matches_the_documented_schema() -> None:
    document = _stored(run_monte_carlo(master_seed=7, iterations=60, **inputs(Decimal("0.5"))))
    parsed = SimulationResultDocument.model_validate(document)
    assert parsed.monte_carlo.zero_impact_share is not None and parsed.monte_carlo.quantiles.p05 is not None
    assert parsed.model_dump(mode="json", exclude_unset=True) == document  # nothing lost or invented


def test_older_monte_carlo_document_without_new_fields_still_matches() -> None:
    document = _stored(run_monte_carlo(master_seed=7, iterations=20, **inputs(Decimal("0.5"))))
    for key in ("zero_impact_iterations", "zero_impact_share"):
        del document["monte_carlo"][key]
    for key in ("p05", "p10"):
        del document["monte_carlo"]["quantiles"][key]
    del document["execution_semantics"]
    parsed = SimulationResultDocument.model_validate(document)
    assert parsed.monte_carlo.zero_impact_share is None and parsed.monte_carlo.quantiles.p05 is None
    assert parsed.model_dump(mode="json", exclude_unset=True) == document
