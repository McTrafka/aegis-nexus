from aegis_nexus.ml_engine import (
    FEATURE_NAMES,
    build_dataset_document,
    feature_vector,
    predict,
    risk_band,
    train_ridge,
)


def _row(index: int) -> dict:
    return {
        "run_id": f"00000000-0000-0000-0000-{index:012d}",
        "component_count": 5 + index,
        "dependency_count": 4 + index,
        "service_count": 1,
        "redundancy_group_count": index % 2,
        "scenario_seed_count": 1 + index % 3,
        "recovery_rule_count": 2,
        "common_cause_count": index % 2,
        "average_criticality": 0.5 + index / 20,
        "average_dependency_weight": 0.4 + index / 30,
        "max_steps": 12,
        "mode": "monte_carlo" if index % 2 else "deterministic",
        "iteration_count": 200 if index % 2 else None,
        "control_set_id": "control" if index % 3 == 0 else None,
        "impact_score": 10 + index * 8,
        "result_checksum": f"checksum-{index}",
    }


def test_feature_vector_has_fixed_non_leaking_schema() -> None:
    vector = feature_vector(_row(1))
    assert tuple(vector) == FEATURE_NAMES
    assert "impact_score" not in vector
    assert vector["is_monte_carlo"] == 1.0


def test_training_is_reproducible_and_bounded() -> None:
    dataset = build_dataset_document([_row(index) for index in range(1, 9)])
    first = train_ridge(dataset, alpha=1.0)
    second = train_ridge(dataset, alpha=1.0)
    assert first == second
    assert first["metrics"]["validation"] == "leave_one_out"
    score = predict(first["model"], dataset["rows"][2]["features"])
    assert 0 <= score <= 100
    assert first["checksum"]


def test_risk_bands() -> None:
    assert risk_band(10) == "low"
    assert risk_band(30) == "medium"
    assert risk_band(60) == "high"
    assert risk_band(90) == "critical"
