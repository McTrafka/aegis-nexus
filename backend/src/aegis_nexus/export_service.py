from __future__ import annotations

import csv
from hashlib import sha256
import io
import json
from typing import Any


# 1.1 (0.18.0-working, issue #81): execution_semantics, p05/p10 and the zero-impact share. A metric
# a stored result does not carry (results made before 0.18.0) is exported with an empty value.
EXPORT_SCHEMA_VERSION = "1.1"


def json_export(document: dict[str, Any]) -> bytes:
    envelope = {
        "export_schema_version": EXPORT_SCHEMA_VERSION,
        "document": document,
    }
    return (
        json.dumps(
            envelope,
            default=str,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def _csv_bytes(rows: list[tuple[str, str, str, Any]]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("record_type", "entity_id", "metric", "value"))
    for record_type, entity_id, metric, value in rows:
        writer.writerow((record_type, entity_id, metric, "" if value is None else value))
    return stream.getvalue().encode("utf-8")


def result_csv_export(document: dict[str, Any]) -> bytes:
    run_id = str(document.get("run_id", ""))
    rows: list[tuple[str, str, str, Any]] = [
        ("metadata", run_id, "export_schema_version", EXPORT_SCHEMA_VERSION),
        ("summary", run_id, "impact_score", document.get("impact_score")),
        ("summary", run_id, "validation_status", document.get("validation_status")),
        ("summary", run_id, "seed", document.get("seed")),
        ("summary", run_id, "result_checksum", document.get("result_checksum")),
    ]
    simulator = document.get("simulator") or {}
    rows.append(("summary", run_id, "simulator_version", simulator.get("version")))
    semantics = document.get("execution_semantics") or {}
    rows.append(("summary", run_id, "execution_mode", semantics.get("mode")))
    rows.append(("summary", run_id, "execution_semantics", semantics.get("kind")))

    monte_carlo = document.get("monte_carlo") or {}
    quantiles = monte_carlo.get("quantiles") or document.get("quantiles") or {}
    for name in ("p05", "p10", "p50", "p90", "p95"):
        if name in quantiles:
            rows.append(("quantile", run_id, name, quantiles[name]))
        elif monte_carlo and name in ("p05", "p10"):
            rows.append(("quantile", run_id, name, None))  # not in results made before 0.18.0
    if monte_carlo:
        for metric in ("zero_impact_iterations", "zero_impact_share"):
            rows.append(("monte_carlo", run_id, metric, monte_carlo.get(metric)))

    for item in document.get("component_results") or []:
        entity_id = str(item.get("component_id", ""))
        for metric in (
            "final_state",
            "failure_frequency",
            "first_impact_step",
            "first_recovery_step",
            "recovered_step",
            "contribution",
        ):
            if metric in item:
                rows.append(("component", entity_id, metric, item[metric]))

    for item in document.get("service_results") or []:
        entity_id = str(item.get("service_id", ""))
        for metric in (
            "availability",
            "service_impact",
            "simulated_recovery_minutes",
            "simulated_data_loss_minutes",
        ):
            if metric in item:
                value = item[metric]
                if metric == "simulated_data_loss_minutes" and value is None:
                    value = "not_computed"
                rows.append(("service", entity_id, metric, value))

    for item in document.get("parameter_provenance") or []:
        entity_id = str(item.get("target_id", ""))
        rows.extend(
            (
                ("control_effect", entity_id, "parameter_name", item.get("parameter_name")),
                ("control_effect", entity_id, "multiplier", item.get("multiplier")),
                ("control_effect", entity_id, "before", item.get("before")),
                ("control_effect", entity_id, "after", item.get("after")),
                ("control_effect", entity_id, "matched", item.get("matched")),
            )
        )
    return _csv_bytes(rows)


def comparison_csv_export(document: dict[str, Any]) -> bytes:
    treated_run_id = str(document.get("treated_run_id", ""))
    rows: list[tuple[str, str, str, Any]] = [
        ("metadata", treated_run_id, "export_schema_version", EXPORT_SCHEMA_VERSION),
        ("metadata", treated_run_id, "comparison_method", document.get("method_version")),
        ("metadata", treated_run_id, "baseline_run_id", document.get("baseline_run_id")),
        ("metadata", treated_run_id, "treated_run_id", treated_run_id),
    ]
    for metric, value in (document.get("impact_score") or {}).items():
        rows.append(("impact", treated_run_id, metric, value))
    for metric, value in (document.get("quantile_reduction") or {}).items():
        rows.append(("quantile_reduction", treated_run_id, metric, value))
    for item in document.get("service_deltas") or []:
        entity_id = str(item.get("service_id", ""))
        for metric in ("availability_change", "impact_reduction"):
            if metric in item:
                rows.append(("service_delta", entity_id, metric, item[metric]))
    for item in document.get("component_deltas") or []:
        entity_id = str(item.get("component_id", ""))
        if "failure_frequency_reduction" in item:
            rows.append(
                (
                    "component_delta",
                    entity_id,
                    "failure_frequency_reduction",
                    item["failure_frequency_reduction"],
                )
            )
    return _csv_bytes(rows)


def content_sha256(content: bytes) -> str:
    return sha256(content).hexdigest()
