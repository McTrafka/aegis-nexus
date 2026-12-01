"""Deterministic converter: the «Инфраструктура KZ» archive structure -> infrastructure-records-1.0 (one CSV per profile).

Rules: ``kz_infrastructure_rules_1_0.json`` (version ``kz-infra-1.0``, Project Lead decision 2026-11-30). The archive is
a synthetic demonstration archive; the numeric weights and the delay are model assumptions, not measured properties,
and are written into the manifest and the description of every model.

* Source: the six CSV files. ``infrastructure_kz.json`` is an independent cross-check of the same records; any
  difference refuses the whole conversion.
* Every relation is checked (existing endpoints in the same profile, no self loop, no duplicate pair, no cycle, every
  service linked to an asset, consistent vocabularies and counts). Any error refuses the whole conversion; nothing is
  written. Errors name the file, the line and the field, never a value of the archive.
* Output per profile: ``kz-<profile_id>.records.csv`` (infrastructure-records-1.0, sorted, LF, UTF-8) and
  ``kz-<profile_id>.import.json`` (the regular import package built from that CSV by the server's own parser, with the
  assumptions in the model description); plus ``manifest.json`` with the SHA256 of every input file, the rules
  version and SHA256 and the SHA256 of every output. The same input gives byte-identical output.

Usage: ``python -m aegis_nexus.kz_infrastructure <archive.zip | directory> <empty output directory>``
"""

from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import io
import json
import os
import re
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Any
import zipfile
import zlib

CONVERTER = "kz-infra-converter-1.0"
MANIFEST_FORMAT = "aegis-kz-conversion-manifest/1"
RULES_FILE = Path(__file__).with_name("kz_infrastructure_rules_1_0.json")
MAX_ENTRY_BYTES = 50 * 1024 * 1024  # per input file
MAX_TOTAL_BYTES = 200 * 1024 * 1024  # all input files together
CHUNK = 1024 * 1024
INTEGER = re.compile(r"[0-9]+")  # ASCII digits only; no sign, space or underscore
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")  # CanonicalKey of the import validator
PRIMARY_KEY = {
    "infrastructure_profiles_kz.csv": "profile_id",
    "infrastructure_assets_kz.csv": "asset_id",
    "infrastructure_dependencies_kz.csv": "dependency_id",
    "infrastructure_services_kz.csv": "service_id",
    "infrastructure_service_assets_kz.csv": "link_id",
    "infrastructure_kz_context_kz.csv": "metric_id",
}


class KzConversionError(Exception):
    """A refusal. The message names a code, a file, a line (CSV) or record (JSON) and a field - never a value of the archive."""

    def __init__(self, code: str, file: str | None = None, line: int | None = None, field: str | None = None,
                 detail: str | None = None, record: int | None = None) -> None:
        self.code, self.file, self.line, self.record, self.field = code, file, line, record, field
        parts = [code] + [f"{k} {v}" for k, v in (("file", file), ("line", line), ("record", record), ("field", field))
                          if v is not None]
        if detail:
            parts.append(detail)
        super().__init__("; ".join(parts))


def load_rules() -> tuple[dict[str, Any], str]:
    raw = RULES_FILE.read_bytes()
    return json.loads(raw.decode("utf-8")), sha256(raw).hexdigest()


# ------------------------------------------------------------------------------------------------- input
def _read_limited(stream: Any, name: str) -> bytes:
    data = stream.read(MAX_ENTRY_BYTES + 1)
    if len(data) > MAX_ENTRY_BYTES:
        raise KzConversionError("input.too_large", file=name)
    return data


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def read_input(source: Path, rules: dict[str, Any]) -> tuple[dict[str, bytes], dict[str, Any]]:
    """The six CSV files and the JSON file as bytes, plus the archive description for the manifest."""
    wanted = [*rules["input"]["csv_files"], rules["input"]["json_file"]]
    files: dict[str, bytes] = {}
    if not source.exists():
        raise KzConversionError("input.not_found")
    total = 0
    if source.is_dir():
        for name in wanted:
            path = source / name
            if not path.is_file():
                raise KzConversionError("input.file_missing", file=name)
            try:
                size = path.stat().st_size
                if size > MAX_ENTRY_BYTES:
                    raise KzConversionError("input.too_large", file=name)
                total += size
                if total > MAX_TOTAL_BYTES:
                    raise KzConversionError("input.too_large", file=name)
                with path.open("rb") as handle:
                    files[name] = _read_limited(handle, name)
            except OSError as exc:
                raise KzConversionError("input.unreadable", file=name) from exc
        archive = None
    else:
        try:
            with zipfile.ZipFile(source) as archive_file:
                names: dict[str, zipfile.ZipInfo] = {}
                for info in archive_file.infolist():
                    if info.filename in names and info.filename in wanted:
                        raise KzConversionError("input.duplicate_entry", file=info.filename)
                    names[info.filename] = info
                for name in wanted:
                    if name not in names:
                        raise KzConversionError("input.file_missing", file=name)
                    info = names[name]
                    total += info.file_size
                    if info.file_size > MAX_ENTRY_BYTES or total > MAX_TOTAL_BYTES:
                        raise KzConversionError("input.too_large", file=name)
                    try:
                        with archive_file.open(info) as stream:
                            files[name] = _read_limited(stream, name)
                    except (zlib.error, NotImplementedError, RuntimeError, EOFError, zipfile.BadZipFile) as exc:
                        raise KzConversionError("input.unreadable", file=name) from exc
            archive = {"name": source.name, "sha256": _file_sha256(source)}
        except zipfile.BadZipFile as exc:
            raise KzConversionError("input.not_an_archive") from exc
        except OSError as exc:
            raise KzConversionError("input.unreadable") from exc
    return files, {"archive": archive, "files": {name: sha256(files[name]).hexdigest() for name in sorted(files)}}


class Row(dict):
    """A CSV row that remembers the physical line (reader.line_num) it ended on."""

    line: int = 0


def _lines(rows: list[dict[str, str]]):
    for index, row in enumerate(rows, start=2):
        yield getattr(row, "line", index), row


def parse_csv(name: str, content: bytes, header: list[str]) -> list[dict[str, str]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise KzConversionError("csv.not_utf8", file=name) from exc
    reader = csv.DictReader(io.StringIO(text, newline=""))
    rows: list[dict[str, str]] = []
    try:
        if reader.fieldnames != header:
            actual = reader.fieldnames or []
            missing = sorted(set(header) - set(actual))
            raise KzConversionError("csv.header_mismatch", file=name,
                                    detail=f"missing columns {missing}; unexpected columns {len(set(actual) - set(header))}")
        for row in reader:
            line = reader.line_num
            if None in row or any(value is None for value in row.values()):
                raise KzConversionError("csv.column_count", file=name, line=line)
            tracked = Row(row)
            tracked.line = line
            rows.append(tracked)
    except csv.Error as exc:
        raise KzConversionError("csv.malformed", file=name, line=reader.line_num) from exc
    return rows


# ---------------------------------------------------------------------------------------------- checks
def _require(condition: bool, code: str, file: str, line: int | None = None, field: str | None = None,
             record: int | None = None) -> None:
    if not condition:
        raise KzConversionError(code, file=file, line=line, field=field, record=record)


def _integer(value: str, file: str, line: int, field: str, low: int = 0, high: int = 525600) -> int:
    try:
        if INTEGER.fullmatch(value) is None:
            raise ValueError
        number = int(value)
    except ValueError as exc:
        raise KzConversionError("value.not_integer", file=file, line=line, field=field) from exc
    _require(low <= number <= high, "value.out_of_range", file, line, field)
    return number


def check_tables(tables: dict[str, list[dict[str, str]]], rules: dict[str, Any]) -> None:
    vocab = rules["vocabularies"]
    for name, rows in tables.items():
        key = PRIMARY_KEY[name]
        seen: set[str] = set()
        for line, row in _lines(rows):
            _require(row[key].strip() != "", "id.empty", name, line, key)
            _require(row[key] not in seen, "id.duplicate", name, line, key)
            seen.add(row[key])
            if key == "profile_id":
                _require(KEY.fullmatch(row[key]) is not None, "value.id_format", name, line, "profile_id")
            if "source_type" in row:
                _require(row["source_type"] == rules["input"]["source_type"], "source.not_synthetic", name, line, "source_type")

    profiles = {r["profile_id"]: r for r in tables["infrastructure_profiles_kz.csv"]}
    assets_file, deps_file = "infrastructure_assets_kz.csv", "infrastructure_dependencies_kz.csv"
    svc_file, link_file = "infrastructure_services_kz.csv", "infrastructure_service_assets_kz.csv"
    asset_profile: dict[str, str] = {}
    for line, a in _lines(tables[assets_file]):
        _require(a["profile_id"] in profiles, "relation.unknown_profile", assets_file, line, "profile_id")
        _require(a["criticality"] in vocab["criticality"], "vocabulary.criticality", assets_file, line, "criticality")
        _require(vocab["criticality"][a["criticality"]] == a["criticality_ru"], "vocabulary.criticality_contradiction",
                 assets_file, line, "criticality_ru")
        _require(a["has_redundancy"] in vocab["boolean"], "vocabulary.boolean", assets_file, line, "has_redundancy")
        _require(a["asset_name_ru"].strip() != "" and len(a["asset_name_ru"]) <= 200, "value.name", assets_file, line, "asset_name_ru")
        _require(a["component_type"].strip() != "" and len(a["component_type"]) <= 64, "value.component_type",
                 assets_file, line, "component_type")
        _require(KEY.fullmatch(a["asset_id"]) is not None, "value.id_format", assets_file, line, "asset_id")
        _integer(a["incoming_dependency_count"], assets_file, line, "incoming_dependency_count", 0, 100000)
        _integer(a["recovery_time_steps"], assets_file, line, "recovery_time_steps", 0, 100000)
        asset_profile[a["asset_id"]] = a["profile_id"]

    incoming: dict[str, int] = {}
    edges: dict[str, list[str]] = {}
    pairs: set[tuple[str, str]] = set()
    dep_types = vocab["dependency_type_ru"]
    for line, d in _lines(tables[deps_file]):
        provider, dependent = d["provider_asset_id"], d["dependent_asset_id"]
        _require(provider in asset_profile, "relation.unknown_asset", deps_file, line, "provider_asset_id")
        _require(dependent in asset_profile, "relation.unknown_asset", deps_file, line, "dependent_asset_id")
        _require(asset_profile[provider] == d["profile_id"] == asset_profile[dependent], "relation.cross_profile",
                 deps_file, line, "profile_id")
        _require(provider != dependent, "relation.self_loop", deps_file, line, "dependent_asset_id")
        _require((provider, dependent) not in pairs, "relation.duplicate_pair", deps_file, line, "dependent_asset_id")
        _require(d["dependency_type_ru"] in dep_types, "vocabulary.dependency_type", deps_file, line, "dependency_type_ru")
        pairs.add((provider, dependent))
        edges.setdefault(provider, []).append(dependent)
        incoming[dependent] = incoming.get(dependent, 0) + 1
    _require(not _has_cycle(edges), "relation.cycle", deps_file)
    for line, a in _lines(tables[assets_file]):
        _require(int(a["incoming_dependency_count"]) == incoming.get(a["asset_id"], 0), "count.incoming_dependencies",
                 assets_file, line, "incoming_dependency_count")

    service_profile: dict[str, str] = {}
    for line, s in _lines(tables[svc_file]):
        _require(s["profile_id"] in profiles, "relation.unknown_profile", svc_file, line, "profile_id")
        _require(s["criticality_ru"] in vocab["criticality"].values(), "vocabulary.criticality", svc_file, line, "criticality_ru")
        _require(s["service_name_ru"].strip() != "" and len(s["service_name_ru"]) <= 200, "value.name", svc_file, line, "service_name_ru")
        _require(KEY.fullmatch(s["service_id"]) is not None, "value.id_format", svc_file, line, "service_id")
        _integer(s["rto_target_minutes"], svc_file, line, "rto_target_minutes")
        _integer(s["rpo_target_minutes"], svc_file, line, "rpo_target_minutes")
        service_profile[s["service_id"]] = s["profile_id"]
    linked: set[str] = set()
    link_pairs: set[tuple[str, str]] = set()
    for line, link in _lines(tables[link_file]):
        _require(link["service_id"] in service_profile, "relation.unknown_service", link_file, line, "service_id")
        _require(link["asset_id"] in asset_profile, "relation.unknown_asset", link_file, line, "asset_id")
        _require(service_profile[link["service_id"]] == link["profile_id"] == asset_profile[link["asset_id"]],
                 "relation.cross_profile", link_file, line, "profile_id")
        _require((link["service_id"], link["asset_id"]) not in link_pairs, "relation.duplicate_pair", link_file, line, "asset_id")
        _require(link["required_flag"] in vocab["boolean"], "vocabulary.boolean", link_file, line, "required_flag")
        link_pairs.add((link["service_id"], link["asset_id"]))
        linked.add(link["service_id"])
    for line, s in _lines(tables[svc_file]):
        _require(s["service_id"] in linked, "relation.service_without_asset", svc_file, line, "service_id")

    counts = {
        "asset_count": (assets_file, asset_profile.values()),
        "dependency_count": (deps_file, (d["profile_id"] for d in tables[deps_file])),
        "service_count": (svc_file, service_profile.values()),
        "service_asset_count": (link_file, (link["profile_id"] for link in tables[link_file])),
    }
    profiles_file = "infrastructure_profiles_kz.csv"
    for field, (_, values) in counts.items():
        actual: dict[str, int] = {}
        for profile in values:
            actual[profile] = actual.get(profile, 0) + 1
        for line, p in _lines(tables[profiles_file]):
            declared = _integer(p[field], profiles_file, line, field, 0, 1000000)
            _require(declared == actual.get(p["profile_id"], 0), "count.profile_total", profiles_file, line, field)


def _has_cycle(edges: dict[str, list[str]]) -> bool:
    state: dict[str, int] = {}
    for start in sorted(edges):
        if start in state:
            continue
        stack = [(start, iter(edges.get(start, ())))]
        state[start] = 1
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                state[node] = 2
                stack.pop()
            elif state.get(child) == 1:
                return True
            elif child not in state:
                state[child] = 1
                stack.append((child, iter(edges.get(child, ()))))
    return False


def _same(json_value: Any, csv_value: str) -> bool:
    if isinstance(json_value, bool):
        return csv_value == ("true" if json_value else "false")
    if isinstance(json_value, (int, float)):
        try:
            return Decimal(str(json_value)) == Decimal(csv_value)
        except InvalidOperation:
            return False
    return isinstance(json_value, str) and json_value == csv_value


def cross_check_json(content: bytes, tables: dict[str, list[dict[str, str]]], rules: dict[str, Any]) -> None:
    json_file = rules["input"]["json_file"]
    try:
        document = json.loads(content.decode("utf-8-sig"))
        json_tables = document["tables"]
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise KzConversionError("json.structure", file=json_file) from exc
    for table, csv_name in rules["input"]["json_tables"].items():
        records = json_tables.get(table)
        _require(isinstance(records, list), "json.structure", json_file, field=table)
        key = PRIMARY_KEY[csv_name]
        csv_rows = {row[key]: row for row in tables[csv_name]}
        _require(len(records) == len(csv_rows), "json.csv_mismatch", json_file, field=table)
        seen_keys: set[str] = set()
        for index, record in enumerate(records):
            _require(isinstance(record, dict) and set(record) == set(rules["input"]["csv_files"][csv_name]),
                     "json.csv_mismatch", json_file, record=index, field=table)
            record_key = str(record[key])
            _require(record_key not in seen_keys, "json.duplicate_record", json_file, record=index, field=key)
            seen_keys.add(record_key)
            row = csv_rows.get(record_key)
            _require(row is not None, "json.csv_mismatch", json_file, record=index, field=key)
            for field, value in record.items():
                _require(_same(value, row[field]), "json.csv_mismatch", json_file, record=index, field=f"{table}.{field}")


# ---------------------------------------------------------------------------------------------- output
def model_name(profile: dict[str, str]) -> str:
    return f"Демо KZ (синтетика): {profile['profile_name_ru']}"[:200]


def model_description(rules: dict[str, Any], redundancy_assets: int) -> str:
    a = rules["assumptions"]
    return (
        f"Синтетическая демонстрационная модель, правила {rules['rules_version']}. Допущения, а не измерения: "
        f"вес жёсткой зависимости {a['dependency_weight']['hard']}, мягкой {a['dependency_weight']['soft']}; "
        f"задержка {a['dependency_delay_steps']} шаг; вес связи сервис — актив {a['service_component_weight']}; "
        f"признак обязательности перенесён без изменений. Не перенесены: время восстановления активов, "
        f"резервирование ({redundancy_assets} активов с резервом), зоны и города. Расчёт доступности сервиса усредняет "
        f"веса связей и не применяет обязательность как полный отказ сервиса."
    )[:2000]


def records_csv(profile_id: str, tables: dict[str, list[dict[str, str]]], rules: dict[str, Any]) -> bytes:
    from aegis_nexus.infrastructure_dataset import HEADERS

    a = rules["assumptions"]
    crit_of = {ru: code for code, ru in rules["vocabularies"]["criticality"].items()}
    dep_type = rules["vocabularies"]["dependency_type_ru"]
    blank = dict.fromkeys(HEADERS, "")
    rows: list[dict[str, str]] = []
    for asset in sorted((r for r in tables["infrastructure_assets_kz.csv"] if r["profile_id"] == profile_id), key=lambda r: r["asset_id"]):
        rows.append({**blank, "record_type": "component", "external_key": asset["asset_id"], "name": asset["asset_name_ru"],
                     "component_type": asset["component_type"], "criticality": asset["criticality"]})
    for dep in sorted((r for r in tables["infrastructure_dependencies_kz.csv"] if r["profile_id"] == profile_id),
                      key=lambda r: (r["provider_asset_id"], r["dependent_asset_id"])):
        kind = dep_type[dep["dependency_type_ru"]]
        rows.append({**blank, "record_type": "dependency", "provider_id": dep["provider_asset_id"],
                     "dependent_id": dep["dependent_asset_id"], "dependency_type": kind,
                     "weight": a["dependency_weight"][kind], "delay_steps": str(a["dependency_delay_steps"])})
    for svc in sorted((r for r in tables["infrastructure_services_kz.csv"] if r["profile_id"] == profile_id), key=lambda r: r["service_id"]):
        rows.append({**blank, "record_type": "business_service", "external_key": svc["service_id"], "name": svc["service_name_ru"],
                     "criticality": crit_of[svc["criticality_ru"]], "rto_target_minutes": str(int(svc["rto_target_minutes"])),
                     "rpo_target_minutes": str(int(svc["rpo_target_minutes"]))})
    for link in sorted((r for r in tables["infrastructure_service_assets_kz.csv"] if r["profile_id"] == profile_id),
                       key=lambda r: (r["service_id"], r["asset_id"])):
        rows.append({**blank, "record_type": "service_component", "service_id": link["service_id"], "component_id": link["asset_id"],
                     "mandatory": link["required_flag"], "weight": a["service_component_weight"]})
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=HEADERS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def import_package(content: bytes, name: str, description: str) -> tuple[bytes, dict[str, int]]:
    """The regular import package built from the records CSV by the server's own parser and validator."""
    from aegis_nexus.infrastructure_dataset import build_envelope, parse_records
    from aegis_nexus.import_validation import validate_envelope
    from aegis_nexus.problem import ProblemException

    try:
        sections = parse_records(content)
        envelope = build_envelope(sections, model_name=name, model_description=description)
    except ProblemException as exc:
        raise KzConversionError("output.not_importable", detail=exc.code) from exc
    report = validate_envelope(envelope)
    if report["status"] != "valid":
        codes = sorted({issue.get("code", "?") for issue in report["issues"] if issue.get("severity") == "error"})
        raise KzConversionError("output.import_validation", detail=", ".join(codes[:20]))
    payload = envelope.model_dump(mode="json")
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    return text.encode("utf-8"), {kind: len(items) for kind, items in sections.items()}


def convert(source: Path, out_dir: Path) -> dict[str, Any]:
    rules, rules_sha = load_rules()
    files, inputs = read_input(source, rules)
    tables = {name: parse_csv(name, files[name], header) for name, header in rules["input"]["csv_files"].items()}
    check_tables(tables, rules)
    cross_check_json(files[rules["input"]["json_file"]], tables, rules)

    outputs: dict[str, bytes] = {}
    entries = []
    redundancy_total = 0
    for profile in sorted(tables["infrastructure_profiles_kz.csv"], key=lambda p: p["profile_id"]):
        pid = profile["profile_id"]
        redundancy = sum(1 for a in tables["infrastructure_assets_kz.csv"] if a["profile_id"] == pid and a["has_redundancy"] == "true")
        redundancy_total += redundancy
        name = model_name(profile)
        csv_bytes = records_csv(pid, tables, rules)
        package, counts = import_package(csv_bytes, name, model_description(rules, redundancy))
        csv_file, package_file = f"kz-{pid}.records.csv", f"kz-{pid}.import.json"
        outputs[csv_file], outputs[package_file] = csv_bytes, package
        entries.append({
            "profile_id": pid, "model_name": name, "label": rules["label"],
            "records_csv": {"file": csv_file, "sha256": sha256(csv_bytes).hexdigest(), "bytes": len(csv_bytes)},
            "import_package": {"file": package_file, "sha256": sha256(package).hexdigest()},
            "counts": counts, "assets_with_redundancy_not_modelled": redundancy,
        })
    manifest = {
        "format": MANIFEST_FORMAT,
        "converter": CONVERTER,
        "label": rules["label"],
        "output_format": rules["output_format"],
        "rules": {"version": rules["rules_version"], "sha256": rules_sha, "decision": rules["decision"]},
        "input": inputs,
        "assumptions": rules["assumptions"],
        "unused_fields": rules["unused_fields"],
        "not_modelled": {
            "recovery_time_steps": {"reason": rules["not_modelled"]["recovery_time_steps"],
                                    "assets": len(tables["infrastructure_assets_kz.csv"])},
            "has_redundancy": {"reason": rules["not_modelled"]["has_redundancy"], "assets_with_redundancy": redundancy_total},
        },
        "checks": rules["checks"],
        "limitations": rules["limitations"],
        "ml_target": rules["ml_target"],
        "outputs": entries,
    }
    outputs["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    _write_all(out_dir, outputs)
    return manifest


def _write_all(out_dir: Path, outputs: dict[str, bytes]) -> None:
    """All or nothing: the files appear only after every one was written."""
    if out_dir.exists() and not out_dir.is_dir():
        raise KzConversionError("output.not_a_directory")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise KzConversionError("output.directory_not_empty")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".kz-convert-", dir=out_dir.parent))
    try:
        for name, data in outputs.items():
            (staging / name).write_bytes(data)
        if out_dir.exists():
            out_dir.rmdir()
        os.replace(staging, out_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: python -m aegis_nexus.kz_infrastructure <archive.zip | directory> <empty output directory>", file=sys.stderr)
        return 2
    try:
        manifest = convert(Path(args[0]), Path(args[1]))
    except KzConversionError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(f"converted {len(manifest['outputs'])} profiles with rules {manifest['rules']['version']}; manifest: {Path(args[1]) / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
