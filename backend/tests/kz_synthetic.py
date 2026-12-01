"""Synthetic copy of the «Инфраструктура KZ» archive structure (same files, headers, vocabularies and key rules).

Nothing here comes from the real archive: names, ids and numbers are generated deterministically. Used by the unit
tests (backend/tests/test_kz_infrastructure.py) and by the real-stack check (scripts/kz_conversion_e2e.py).
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import zipfile

PROFILES = (("syn_alpha", 9, 2), ("syn_beta", 7, 2), ("syn_gamma", 8, 3), ("syn_delta", 6, 2))
TYPES = (("database", "База данных"), ("cache", "Кэш"), ("public_api", "Публичный API"), ("worker", "Фоновый обработчик"),
         ("network_gateway", "Сетевой шлюз"), ("identity_service", "Сервис идентификации"))
CRIT = (("critical", "Критическая"), ("high", "Высокая"), ("medium", "Средняя"), ("low", "Низкая"))
DEP = ("Жесткая зависимость", "Мягкая зависимость")
HEADERS = {
    "infrastructure_profiles_kz.csv": ["profile_id", "profile_name_ru", "city_ru", "country_code", "graph_family_id", "graph_snapshot_id", "asset_count", "dependency_count", "service_count", "service_asset_count", "matching_run_count", "source_type"],
    "infrastructure_assets_kz.csv": ["asset_id", "profile_id", "asset_name_ru", "component_type", "component_type_ru", "zone_ru", "criticality", "criticality_ru", "incoming_dependency_count", "has_redundancy", "recovery_time_steps", "city_ru", "source_type"],
    "infrastructure_dependencies_kz.csv": ["dependency_id", "profile_id", "provider_asset_id", "dependent_asset_id", "dependency_type_ru", "source_type"],
    "infrastructure_services_kz.csv": ["service_id", "profile_id", "service_name_ru", "criticality_ru", "rto_target_minutes", "rpo_target_minutes", "source_type"],
    "infrastructure_service_assets_kz.csv": ["link_id", "profile_id", "service_id", "asset_id", "required_flag", "source_type"],
    "infrastructure_kz_context_kz.csv": ["metric_id", "metric_name_ru", "year", "value", "unit_ru", "geography_ru", "source_id", "source_url"],
}
JSON_TABLE = {"profiles": "infrastructure_profiles_kz.csv", "assets": "infrastructure_assets_kz.csv",
              "dependencies": "infrastructure_dependencies_kz.csv", "services": "infrastructure_services_kz.csv",
              "service_assets": "infrastructure_service_assets_kz.csv", "kz_context": "infrastructure_kz_context_kz.csv"}
INTEGERS = {"asset_count", "dependency_count", "service_count", "service_asset_count", "matching_run_count",
            "incoming_dependency_count", "recovery_time_steps", "rto_target_minutes", "rpo_target_minutes", "year"}
BOOLEANS = {"has_redundancy", "required_flag"}


def tables() -> dict[str, list[dict[str, str]]]:
    t: dict[str, list[dict[str, str]]] = {name: [] for name in HEADERS}
    for p_index, (pid, n_assets, n_services) in enumerate(PROFILES):
        assets = [f"{pid}-01-a{i:03d}" for i in range(n_assets)]
        deps = []
        for i in range(1, n_assets):  # a DAG: every asset depends on one or two earlier ones
            deps.append((assets[(i - 1) // 2], assets[i], DEP[i % 2]))
            if i > 2 and (i + p_index) % 3 == 0:
                deps.append((assets[i - 2], assets[i], DEP[(i + 1) % 2]))
        seen_pairs: set[tuple[str, str]] = set()
        deps = [d for d in deps if (d[0], d[1]) not in seen_pairs and not seen_pairs.add((d[0], d[1]))]
        incoming: dict[str, int] = {}
        for _, dependent, _ in deps:
            incoming[dependent] = incoming.get(dependent, 0) + 1
        for i, aid in enumerate(assets):
            code, ru = TYPES[(i + p_index) % len(TYPES)]
            crit, crit_ru = CRIT[(i + p_index) % 4]
            t["infrastructure_assets_kz.csv"].append({
                "asset_id": aid, "profile_id": pid, "asset_name_ru": f"Синтетический {ru.lower()} {p_index}{i:02d}",
                "component_type": code, "component_type_ru": ru, "zone_ru": f"Синтетическая зона {i % 3}",
                "criticality": crit, "criticality_ru": crit_ru, "incoming_dependency_count": str(incoming.get(aid, 0)),
                "has_redundancy": "true" if i % 4 == 1 else "false", "recovery_time_steps": str(8 + (i * 5) % 40),
                "city_ru": f"Синтетический город {p_index}", "source_type": "synthetic"})
        for j, (provider, dependent, kind) in enumerate(deps):
            t["infrastructure_dependencies_kz.csv"].append({
                "dependency_id": f"{pid}-01-d{j:03d}", "profile_id": pid, "provider_asset_id": provider,
                "dependent_asset_id": dependent, "dependency_type_ru": kind, "source_type": "synthetic"})
        links = 0
        for s in range(n_services):
            sid = f"{pid}-01-s{s:02d}"
            t["infrastructure_services_kz.csv"].append({
                "service_id": sid, "profile_id": pid, "service_name_ru": f"Синтетический сервис {p_index}{s}",
                "criticality_ru": CRIT[(s + p_index) % 4][1], "rto_target_minutes": str(30 + 10 * s + p_index),
                "rpo_target_minutes": str(15 + 5 * s + p_index), "source_type": "synthetic"})
            for k, aid in enumerate(assets[s::n_services][:3]):
                t["infrastructure_service_assets_kz.csv"].append({
                    "link_id": f"{pid}-01-l{s:02d}{k}", "profile_id": pid, "service_id": sid, "asset_id": aid,
                    "required_flag": "true" if k != 2 else "false", "source_type": "synthetic"})
                links += 1
        t["infrastructure_profiles_kz.csv"].append({
            "profile_id": pid, "profile_name_ru": f"Синтетический профиль {p_index}", "city_ru": f"Синтетический город {p_index}",
            "country_code": "KZ", "graph_family_id": f"synthetic_family_{p_index}", "graph_snapshot_id": f"synthetic_family_{p_index}-01-baseline",
            "asset_count": str(n_assets), "dependency_count": str(len(deps)), "service_count": str(n_services),
            "service_asset_count": str(links), "matching_run_count": "8", "source_type": "synthetic"})
    for m in range(3):
        t["infrastructure_kz_context_kz.csv"].append({
            "metric_id": f"synthetic_metric_{m}", "metric_name_ru": f"Синтетический показатель {m}", "year": "2024",
            "value": f"{1000 + m * 111}.5", "unit_ru": "тыс. единиц", "geography_ru": "Синтетическая география",
            "source_id": "SYN-01", "source_url": "https://example.invalid/synthetic"})
    return t


def _typed(field: str, value: str):
    if field in BOOLEANS:
        return value == "true"
    if field in INTEGERS:
        return int(value)
    if field == "value":
        return float(value)
    return value


def json_document(t: dict[str, list[dict[str, str]]]) -> dict:
    return {"dataset_version": "aegis-infrastructure-kz-1.0", "country_code": "KZ",
            "tables": {table: [{k: _typed(k, v) for k, v in row.items()} for row in t[csv_name]]
                       for table, csv_name in JSON_TABLE.items()},
            "sources": [{"source_id": "SYN-01", "publisher_ru": "Синтетический источник", "title_ru": "Синтетика",
                         "locator": "-", "url": "https://example.invalid/synthetic", "use_ru": "Демонстрация"}]}


def csv_bytes(name: str, rows: list[dict[str, str]], header: list[str] | None = None) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=header or HEADERS[name], lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def write_archive(path: Path, t: dict[str, list[dict[str, str]]] | None = None, *, document: dict | None = None,
                  headers: dict[str, list[str]] | None = None) -> Path:
    t = t if t is not None else tables()
    document = document if document is not None else json_document(t)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in HEADERS:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            archive.writestr(info, csv_bytes(name, t[name], (headers or {}).get(name)))
        info = zipfile.ZipInfo("infrastructure_kz.json", date_time=(2026, 1, 1, 0, 0, 0))
        archive.writestr(info, json.dumps(document, ensure_ascii=False, indent=1).encode("utf-8"))
        info = zipfile.ZipInfo("infrastructure_validation.json", date_time=(2026, 1, 1, 0, 0, 0))
        archive.writestr(info, json.dumps({"dataset_version": "aegis-infrastructure-kz-1.0", "data_validation": "passed"}))
    return path


if __name__ == "__main__":
    import sys

    print(write_archive(Path(sys.argv[1])))
