"""Streaming columnar loader for a verified quarantined file (design section 4.2).

Reuses the profiler's readers and column-name normalisation so the worker sees
exactly the columns the approved profile describes. Only feature, target and
group columns are materialised; identifier and ignore columns are never kept.
Rows are not accumulated as dictionaries: each record is consumed and dropped.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Sequence

from aegis_nexus.external_dataset_profiling import normalize_column_names, typed_csv_records
from aegis_nexus.external_dataset_readers import records_for_asset
from aegis_nexus.external_dataset_validation import DatasetValidationError
from aegis_nexus.ml_prepare.errors import PrepareFailure
from aegis_nexus.ml_prepare.preprocess import ColumnData, FeatureSpec


@dataclass(frozen=True)
class LoadSpec:
    profile_columns: tuple[str, ...]   # normalized names in profile ordinal order
    features: tuple[FeatureSpec, ...]
    target: str
    group: str


def _records(path: Path, asset_format: str) -> Iterator[dict[str, Any]]:
    records = records_for_asset(path, asset_format)
    return typed_csv_records(records) if asset_format == "csv" else records


def _float(value: Any) -> float:
    if value is None or value == "":
        return float("nan")
    if isinstance(value, bool):
        raise PrepareFailure("schema.type_mismatch")
    if isinstance(value, (int, float)):
        return float(value)
    raise PrepareFailure("schema.type_mismatch")


def _category(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _boolean(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    raise PrepareFailure("schema.type_mismatch")


def load_columns(path: Path, asset_format: str, spec: LoadSpec, *, max_rows: int) -> tuple[ColumnData, int]:
    numeric = {f.column: array("d") for f in spec.features if f.feature_type == "numeric"}
    categorical: dict[str, list[str | None]] = {f.column: [] for f in spec.features if f.feature_type == "categorical"}
    boolean: dict[str, list[bool | None]] = {f.column: [] for f in spec.features if f.feature_type == "boolean"}
    target = array("d")
    group: list[str] = []
    source_of: dict[str, str] | None = None
    source_keys: list[str] | None = None
    rows = 0
    try:
        for record in _records(path, asset_format):
            if source_of is None:
                source_keys = list(record)
                if tuple(normalize_column_names(source_keys)) != spec.profile_columns:
                    raise PrepareFailure("schema.header_mismatch")
                source_of = dict(zip(normalize_column_names(source_keys), source_keys, strict=True))
            elif list(record) != source_keys:
                raise PrepareFailure("schema.header_mismatch")
            rows += 1
            if rows > max_rows:
                raise PrepareFailure("limits.rows_exceeded")
            for name, values in numeric.items():
                values.append(_float(record[source_of[name]]))
            for name, values in categorical.items():
                values.append(_category(record[source_of[name]]))
            for name, values in boolean.items():
                values.append(_boolean(record[source_of[name]]))
            value = _float(record[source_of[spec.target]])
            if value != value:  # nan: the profiled target has no missing values
                raise PrepareFailure("schema.type_mismatch")
            target.append(value)
            group_value = record[source_of[spec.group]]
            group.append("" if group_value is None else _category(group_value) or "")
    except DatasetValidationError as error:
        raise PrepareFailure("schema.header_mismatch") from error
    data = ColumnData(numeric=numeric, categorical=categorical, boolean=boolean, target=target, group=group)
    return data, rows
