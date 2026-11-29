"""Issue #93: experimental training of one run (worker side).

Pure function of its inputs, like ``run_prepare``: the checksum chain of the preparation is verified again,
the deterministic group split and the train-only preprocessing are recomputed and must match the result of
the succeeded preparation, then a ridge regression is fitted in closed form on the training rows. The
result holds only counts, aggregate metrics on validation and test and checksums; coefficients are hashed
into ``artifact_checksum`` and never leave the worker. No database, no network, nothing persisted.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import math
import random
from typing import Any, Mapping, Sequence

from aegis_nexus import canonical
from aegis_nexus.ml_prepare.errors import PrepareFailure
from aegis_nexus.ml_prepare.load import load_columns
from aegis_nexus.ml_prepare.pipeline import PrepJobInput, _spec, verify_chain
from aegis_nexus.ml_prepare.preprocess import design_matrix, fit_parameters
from aegis_nexus.ml_prepare.split import assign_groups, check_split, is_split_key_id
from aegis_nexus.ml_prepare.split import split_key_id as compute_split_key_id

IMPLEMENTATION = "train-python-1"
ALGORITHM = "ridge-closed-form-1"
VALIDATION_STATUS = "experimental_external"
ALPHA_RANGE = (Decimal("0.0001"), Decimal("1000"))


@dataclass(frozen=True)
class TrainJobInput:
    run_id: Any
    prep: PrepJobInput                 # the preparation chain of the run (pinned checksums of the run)
    target_kind: str                   # binary | continuous
    prep_result: Mapping[str, Any]     # result of the succeeded preparation
    config: Mapping[str, Any]          # pinned at enqueue
    config_checksum: str
    seed: int
    alpha: Decimal


def _number(value: float) -> Decimal:
    if math.isnan(value) or math.isinf(value):
        raise PrepareFailure("train.degenerate")
    return Decimal(f"{value:.9g}")


def build_train_config(*, mapping_checksum: str, prep_config_checksum: str, prep_result_checksum: str,
                       seed: int, alpha: Decimal, split_key_id: str) -> tuple[dict[str, Any], str]:
    """Training parameters pinned at enqueue; ``split_key_id`` identifies the split key (never the key)."""
    if not is_split_key_id(split_key_id):
        raise ValueError("split_key_id must be 64 lowercase hex characters")
    if not ALPHA_RANGE[0] <= alpha <= ALPHA_RANGE[1]:
        raise ValueError("alpha out of range")
    config = {
        "implementation": IMPLEMENTATION,
        "algorithm": ALGORITHM,
        "validation_status": VALIDATION_STATUS,
        "mapping_checksum": mapping_checksum,
        "prep_config_checksum": prep_config_checksum,
        "prep_result_checksum": prep_result_checksum,
        "seed": int(seed),
        "alpha": str(alpha),
        "split_key_id": split_key_id,
    }
    return config, canonical.digest(canonical.TRAIN_CONFIG_DOMAIN, config)


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    size = len(vector)
    augmented = [matrix[index][:] + [vector[index]] for index in range(size)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        if abs(augmented[column][column]) < 1e-12:
            raise PrepareFailure("train.degenerate")
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(size):
            if row != column:
                factor = augmented[row][column]
                if factor:
                    augmented[row] = [a - factor * b for a, b in zip(augmented[row], augmented[column], strict=True)]
    return [augmented[index][-1] for index in range(size)]


def fit_ridge(rows: Sequence[Sequence[float]], target: Sequence[float], *, alpha: float,
              order: Sequence[int]) -> list[float]:
    """Closed-form ridge with an unpenalized intercept (weights[0]); ``order`` fixes the summation order."""
    width = len(rows[0]) + 1 if rows else 1
    gram = [[0.0] * width for _ in range(width)]
    moment = [0.0] * width
    for i in order:
        x = [1.0, *rows[i]]
        y = target[i]
        for a in range(width):
            xa = x[a]
            if xa:
                moment[a] += xa * y
                row = gram[a]
                for b in range(width):
                    row[b] += xa * x[b]
    for d in range(1, width):
        gram[d][d] += alpha
    return _solve(gram, moment)


def _predict(weights: Sequence[float], row: Sequence[float]) -> float:
    return weights[0] + math.fsum(w * x for w, x in zip(weights[1:], row, strict=True))


def _auc(scores: Sequence[float], labels: Sequence[float]) -> float | None:
    positives = sum(1 for y in labels if y == 1.0)
    negatives = len(labels) - positives
    if positives == 0 or negatives == 0:
        return None
    ranked = sorted(range(len(scores)), key=lambda i: scores[i])
    rank_sum = 0.0
    position = 0
    while position < len(ranked):
        end = position
        while end + 1 < len(ranked) and scores[ranked[end + 1]] == scores[ranked[position]]:
            end += 1
        average = (position + end) / 2 + 1
        rank_sum += sum(average for k in range(position, end + 1) if labels[ranked[k]] == 1.0)
        position = end + 1
    return (rank_sum - positives * (positives + 1) / 2) / (positives * negatives)


def _metrics(kind: str, predictions: Sequence[float], labels: Sequence[float]) -> dict[str, Any]:
    count = len(labels)
    if count == 0:
        raise PrepareFailure("train.degenerate")
    if kind == "binary":
        clipped = [min(1.0, max(0.0, p)) for p in predictions]
        accuracy = sum(1 for p, y in zip(clipped, labels, strict=True) if (p >= 0.5) == (y == 1.0)) / count
        brier = math.fsum((p - y) ** 2 for p, y in zip(clipped, labels, strict=True)) / count
        auc = _auc(predictions, labels)
        return {"rows": count, "positives": int(sum(1 for y in labels if y == 1.0)),
                "auc": None if auc is None else _number(auc), "accuracy": _number(accuracy), "brier": _number(brier)}
    errors = [p - y for p, y in zip(predictions, labels, strict=True)]
    mean = math.fsum(labels) / count
    total = math.fsum((y - mean) ** 2 for y in labels)
    residual = math.fsum(e * e for e in errors)
    return {"rows": count, "rmse": _number(math.sqrt(residual / count)),
            "mae": _number(math.fsum(abs(e) for e in errors) / count),
            "r2": None if total <= 1e-12 else _number(1 - residual / total)}


def run_training(job: TrainJobInput, *, split_key: bytes, max_rows: int, timeout_seconds: int) -> dict[str, Any]:
    prep = job.prep
    verify_chain(prep, split_key=split_key, max_rows=max_rows, timeout_seconds=timeout_seconds)
    _, config_checksum = build_train_config(
        mapping_checksum=prep.pinned.mapping, prep_config_checksum=prep.config_checksum,
        prep_result_checksum=str(job.prep_result.get("result_checksum")), seed=job.seed, alpha=job.alpha,
        split_key_id=compute_split_key_id(split_key),
    )
    if config_checksum != job.config_checksum:
        raise PrepareFailure("checksum_drift.config")
    spec, minimums, train, validation = _spec(prep)
    data, rows_read = load_columns(prep.path, prep.asset_format, spec, max_rows=max_rows)
    if rows_read != prep.row_count:
        raise PrepareFailure("accounting.row_count_mismatch")
    outcome = assign_groups(data.group, key=split_key, organization_id=prep.organization_id,
                            mapping_id=prep.mapping_id, train=train, validation=validation)
    check_split(outcome, minimums)
    parameters, summary = fit_parameters(data, outcome.part, spec.features)
    if (outcome.checksum != job.prep_result.get("split_checksum")
            or summary.checksum != job.prep_result.get("preprocessing_checksum")):
        raise PrepareFailure("train.prep_mismatch")
    rows = design_matrix(data, outcome.part, spec.features, parameters)
    target = list(data.target)
    if job.target_kind == "binary":
        target = [1.0 if value == 1.0 else 0.0 for value in target]
    order = [i for i, part in enumerate(outcome.part) if part == 0]
    random.Random(job.seed).shuffle(order)
    weights = fit_ridge(rows, target, alpha=float(job.alpha), order=order)
    metrics: dict[str, Any] = {}
    for name, index in (("validation", 1), ("test", 2)):
        members = [i for i, part in enumerate(outcome.part) if part == index]
        metrics[name] = _metrics(job.target_kind, [_predict(weights, rows[i]) for i in members],
                                 [target[i] for i in members])
    metrics["train_rows"] = len(order)
    artifact = {
        "algorithm": ALGORITHM,
        "config_checksum": config_checksum,
        "preprocessing_checksum": summary.checksum,
        "split_checksum": outcome.checksum,
        "weights": [_number(w) for w in weights],
    }
    result: dict[str, Any] = {
        "algorithm": ALGORITHM,
        "artifact_checksum": canonical.digest(canonical.TRAIN_ARTIFACT_DOMAIN, artifact),
        "config_checksum": config_checksum,
        "design_width": summary.design_width,
        "metrics": metrics,
        "preprocessing_checksum": summary.checksum,
        "rows": {"train": outcome.rows[0], "validation": outcome.rows[1], "test": outcome.rows[2]},
        "split_checksum": outcome.checksum,
    }
    result["result_checksum"] = canonical.digest(canonical.TRAIN_RESULT_DOMAIN, result)
    return result
