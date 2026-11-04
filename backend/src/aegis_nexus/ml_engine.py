from __future__ import annotations

from hashlib import sha256
import json
from math import log1p, sqrt
from typing import Any


ML_FEATURE_SCHEMA_VERSION = "ML-FEATURES-2.0"
ML_ALGORITHM = "ridge-regression-local-1.0"

FEATURE_NAMES = (
    "component_count",
    "dependency_count",
    "service_count",
    "redundancy_group_count",
    "scenario_seed_count",
    "recovery_rule_count",
    "common_cause_count",
    "average_criticality",
    "average_dependency_weight",
    "max_steps",
    "is_monte_carlo",
    "log_iterations",
    "has_control",
)


def canonical_hash(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(payload.encode("utf-8")).hexdigest()


def feature_vector(row: dict[str, Any]) -> dict[str, float]:
    mode = str(row.get("mode", "deterministic"))
    iterations = int(row.get("iteration_count") or 0)
    values = {
        "component_count": float(row.get("component_count") or 0),
        "dependency_count": float(row.get("dependency_count") or 0),
        "service_count": float(row.get("service_count") or 0),
        "redundancy_group_count": float(row.get("redundancy_group_count") or 0),
        "scenario_seed_count": float(row.get("scenario_seed_count") or 0),
        "recovery_rule_count": float(row.get("recovery_rule_count") or 0),
        "common_cause_count": float(row.get("common_cause_count") or 0),
        "average_criticality": float(row.get("average_criticality") or 0),
        "average_dependency_weight": float(row.get("average_dependency_weight") or 0),
        "max_steps": float(row.get("max_steps") or 0),
        "is_monte_carlo": 1.0 if mode == "monte_carlo" else 0.0,
        "log_iterations": log1p(max(iterations, 0)),
        "has_control": 1.0 if row.get("control_set_id") else 0.0,
    }
    return {name: values[name] for name in FEATURE_NAMES}


def build_dataset_document(rows: list[dict[str, Any]]) -> dict[str, Any]:
    items = []
    for row in sorted(rows, key=lambda item: str(item["run_id"])):
        items.append(
            {
                "run_id": str(row["run_id"]),
                "features": feature_vector(row),
                "target_impact_score": float(row["impact_score"]),
                "source_result_checksum": row["result_checksum"],
            }
        )
    document = {
        "schema_version": ML_FEATURE_SCHEMA_VERSION,
        "synthetic_only": True,
        "feature_names": list(FEATURE_NAMES),
        "target": "impact_score",
        "rows": items,
    }
    document["checksum"] = canonical_hash(document)
    return document


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    size = len(vector)
    augmented = [matrix[index][:] + [vector[index]] for index in range(size)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        if abs(augmented[column][column]) < 1e-12:
            augmented[column][column] = 1e-12
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [
                current - factor * source
                for current, source in zip(augmented[row], augmented[column], strict=True)
            ]
    return [augmented[index][-1] for index in range(size)]


def _fit(rows: list[dict[str, Any]], alpha: float) -> dict[str, Any]:
    feature_names = list(FEATURE_NAMES)
    x = [[float(row["features"][name]) for name in feature_names] for row in rows]
    y = [float(row["target_impact_score"]) for row in rows]
    count = len(rows)
    means = [sum(column) / count for column in zip(*x, strict=True)]
    scales = []
    for index, mean in enumerate(means):
        variance = sum((row[index] - mean) ** 2 for row in x) / count
        scales.append(sqrt(variance) if variance > 1e-12 else 1.0)
    standardized = [
        [(value - means[index]) / scales[index] for index, value in enumerate(row)]
        for row in x
    ]
    target_mean = sum(y) / count
    centered_y = [value - target_mean for value in y]
    size = len(feature_names)
    gram = [[0.0 for _ in range(size)] for _ in range(size)]
    rhs = [0.0 for _ in range(size)]
    for row, target in zip(standardized, centered_y, strict=True):
        for left in range(size):
            rhs[left] += row[left] * target
            for right in range(size):
                gram[left][right] += row[left] * row[right]
    for index in range(size):
        gram[index][index] += alpha
    coefficients = _solve(gram, rhs)
    return {
        "feature_names": feature_names,
        "means": means,
        "scales": scales,
        "coefficients": coefficients,
        "intercept": target_mean,
        "alpha": alpha,
    }


def predict(model: dict[str, Any], features: dict[str, float]) -> float:
    total = float(model["intercept"])
    for name, mean, scale, coefficient in zip(
        model["feature_names"],
        model["means"],
        model["scales"],
        model["coefficients"],
        strict=True,
    ):
        total += ((float(features[name]) - mean) / scale) * coefficient
    return min(100.0, max(0.0, total))


def train_ridge(dataset: dict[str, Any], alpha: float = 1.0) -> dict[str, Any]:
    rows = dataset["rows"]
    if len(rows) < 4:
        raise ValueError("at least four synthetic simulation results are required")
    if not 0.0001 <= alpha <= 10000:
        raise ValueError("alpha must be between 0.0001 and 10000")
    predictions = []
    for index, row in enumerate(rows):
        training = rows[:index] + rows[index + 1 :]
        predictions.append(predict(_fit(training, alpha), row["features"]))
    targets = [float(row["target_impact_score"]) for row in rows]
    errors = [predicted - actual for predicted, actual in zip(predictions, targets, strict=True)]
    mae = sum(abs(value) for value in errors) / len(errors)
    rmse = sqrt(sum(value * value for value in errors) / len(errors))
    mean_target = sum(targets) / len(targets)
    total_variance = sum((value - mean_target) ** 2 for value in targets)
    r2 = 1.0 - (sum(value * value for value in errors) / total_variance) if total_variance else 0.0
    model = _fit(rows, alpha)
    document = {
        "schema_version": "ML-MODEL-1.0",
        "algorithm": ML_ALGORITHM,
        "synthetic_only": True,
        "feature_schema_version": dataset["schema_version"],
        "dataset_checksum": dataset["checksum"],
        "training_row_count": len(rows),
        "model": model,
        "metrics": {
            "validation": "leave_one_out",
            "mae": round(mae, 6),
            "rmse": round(rmse, 6),
            "r2": round(r2, 6),
        },
    }
    document["checksum"] = canonical_hash(document)
    return document


def risk_band(score: float) -> str:
    if score >= 75:
        return "critical"
    if score >= 50:
        return "high"
    if score >= 25:
        return "medium"
    return "low"
