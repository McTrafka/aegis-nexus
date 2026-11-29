"""Train-only preprocessing fit (design section 4.4).

Parameters (medians, means, scales, category levels) are computed from training
rows only and exist only inside this module; callers receive a checksum, the
design-matrix width and the number of kept levels per categorical feature.
Supported transforms match the mapping schema except ``outliers`` other than
``none`` (no thresholds are defined by the mapping), which is unsupported.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from decimal import Decimal
import math
import statistics
from typing import Any, Mapping, Sequence

from aegis_nexus import canonical
from aegis_nexus.ml_prepare.errors import PrepareFailure

OTHER = "__other__"
MISSING = "__missing__"


@dataclass(frozen=True)
class ColumnData:
    numeric: dict[str, array]          # array('d'); missing = nan
    categorical: dict[str, list[str | None]]
    boolean: dict[str, list[bool | None]]
    target: array                      # array('d')
    group: list[str]


@dataclass(frozen=True)
class FeatureSpec:
    column: str
    feature_type: str                  # numeric | categorical | boolean
    transform: Mapping[str, Any]


@dataclass(frozen=True)
class PreprocessingSummary:
    checksum: str
    design_width: int
    levels_per_categorical: dict[str, int]


def _number(value: float) -> Decimal:
    return Decimal(f"{value:.9g}")


def _numeric(values: array, train: list[int], transform: Mapping[str, Any]) -> dict[str, Any]:
    if transform.get("outliers", "none") != "none":
        raise PrepareFailure("mapping.unsupported")
    present = [values[i] for i in train if not math.isnan(values[i])]
    missing = transform["missing"]
    if missing == "median":
        fill = statistics.median(present) if present else 0.0
    elif missing == "mean":
        fill = math.fsum(present) / len(present) if present else 0.0
    elif missing == "zero":
        fill = 0.0
    else:
        raise PrepareFailure("mapping.unsupported")
    filled = [values[i] if not math.isnan(values[i]) else fill for i in train]
    scale = transform["scale"]
    if scale == "zscore":
        mean = math.fsum(filled) / len(filled) if filled else 0.0
        variance = math.fsum((v - mean) ** 2 for v in filled) / len(filled) if filled else 0.0
        a, b = mean, (math.sqrt(variance) if variance > 1e-12 else 1.0)
    elif scale == "minmax":
        low, high = (min(filled), max(filled)) if filled else (0.0, 1.0)
        a, b = low, (high - low if high - low > 1e-12 else 1.0)
    elif scale == "none":
        a, b = 0.0, 1.0
    else:
        raise PrepareFailure("mapping.unsupported")
    return {"fill": _number(fill), "shift": _number(a), "scale": _number(b), "width": 1}


def _categorical(values: list[str | None], train: list[int], transform: Mapping[str, Any]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for i in train:
        value = values[i]
        if value is not None:
            counts[value] = counts.get(value, 0) + 1
    missing = transform["missing"]
    if missing == "category":
        absent = sum(1 for i in train if values[i] is None)
        if absent:
            counts[MISSING] = absent
    elif missing == "mode":
        if counts:
            mode = min(counts, key=lambda level: (-counts[level], level))
            counts[mode] += sum(1 for i in train if values[i] is None)
    else:
        raise PrepareFailure("mapping.unsupported")
    eligible = [level for level, count in counts.items() if count >= int(transform["min_frequency"])]
    eligible.sort(key=lambda level: (-counts[level], level))
    kept = eligible[: int(transform["max_categories"]) - 1]
    return {"levels": kept, "missing": missing, "width": len(kept) + 1}


def _boolean(values: list[bool | None], train: list[int], transform: Mapping[str, Any]) -> dict[str, Any]:
    missing = transform["missing"]
    if missing not in ("false", "true", "category"):
        raise PrepareFailure("mapping.unsupported")
    true_share = (
        sum(1 for i in train if values[i] is True) / len(train) if train else 0.0
    )
    return {"missing": missing, "true_share": _number(true_share), "width": 2 if missing == "category" else 1}


def fit_preprocessing(data: ColumnData, part: array, features: Sequence[FeatureSpec]) -> PreprocessingSummary:
    return fit_parameters(data, part, features)[1]


def fit_parameters(
    data: ColumnData, part: array, features: Sequence[FeatureSpec]
) -> tuple[list[list[Any]], PreprocessingSummary]:
    """The train-only parameters and their summary (issue #93: the training worker transforms with them)."""
    train = [i for i, value in enumerate(part) if value == 0]
    parameters: list[list[Any]] = []
    levels_per_categorical: dict[str, int] = {}
    width = 0
    for spec in features:
        if spec.feature_type == "numeric":
            fitted = _numeric(data.numeric[spec.column], train, spec.transform)
        elif spec.feature_type == "categorical":
            fitted = _categorical(data.categorical[spec.column], train, spec.transform)
            levels_per_categorical[spec.column] = len(fitted["levels"])
        elif spec.feature_type == "boolean":
            fitted = _boolean(data.boolean[spec.column], train, spec.transform)
        else:
            raise PrepareFailure("mapping.unsupported")
        width += fitted["width"]
        parameters.append([spec.column, spec.feature_type, fitted])
    checksum = canonical.digest(canonical.PREP_PREPROCESSING_DOMAIN, parameters)
    summary = PreprocessingSummary(checksum=checksum, design_width=width, levels_per_categorical=levels_per_categorical)
    return parameters, summary


def _categorical_mode(values: list[str | None], train: list[int]) -> str | None:
    counts: dict[str, int] = {}
    for i in train:
        value = values[i]
        if value is not None:
            counts[value] = counts.get(value, 0) + 1
    return min(counts, key=lambda level: (-counts[level], level)) if counts else None


def design_matrix(
    data: ColumnData, part: array, features: Sequence[FeatureSpec], parameters: Sequence[Sequence[Any]]
) -> list[list[float]]:
    """Rows of the design matrix (no intercept), transformed with the train-only ``parameters``."""
    train = [i for i, value in enumerate(part) if value == 0]
    columns: list[list[float]] = []
    for spec, (_, _, fitted) in zip(features, parameters, strict=True):
        if spec.feature_type == "numeric":
            fill, shift, scale = float(fitted["fill"]), float(fitted["shift"]), float(fitted["scale"])
            values = data.numeric[spec.column]
            columns.append([((fill if math.isnan(v) else v) - shift) / scale for v in values])
        elif spec.feature_type == "categorical":
            levels = list(fitted["levels"])
            index = {level: position for position, level in enumerate(levels)}
            mode = _categorical_mode(data.categorical[spec.column], train) if fitted["missing"] == "mode" else None
            width = len(levels) + 1
            encoded = [[0.0] * len(data.categorical[spec.column]) for _ in range(width)]
            for row, value in enumerate(data.categorical[spec.column]):
                if value is None:
                    value = MISSING if fitted["missing"] == "category" else mode
                encoded[index.get(value, width - 1) if value is not None else width - 1][row] = 1.0
            columns.extend(encoded)
        else:
            values = data.boolean[spec.column]
            if fitted["missing"] == "category":
                columns.append([1.0 if v is True else 0.0 for v in values])
                columns.append([1.0 if v is None else 0.0 for v in values])
            else:
                fill = fitted["missing"] == "true"
                columns.append([1.0 if (fill if v is None else v) else 0.0 for v in values])
    rows = len(part)
    return [[column[row] for column in columns] for row in range(rows)]
