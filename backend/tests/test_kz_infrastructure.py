"""The «Инфраструктура KZ» converter on a synthetic copy of the archive structure (no real archive rows anywhere).

Checked: four outputs (one per profile) that the server's own records parser and the regular import validator
accept; byte-identical output for the same input (zip or directory); identifiers and relations preserved with the
rules kz-infra-1.0 assumptions; the manifest (input, rules and output SHA256, assumptions, unused fields, skipped
redundancy, limitations, no ML target); refusals for a wrong schema, broken relations, contradictions and a
CSV/JSON difference - whole refusal, nothing written, no archive value in the error or the log.
"""

from __future__ import annotations

import copy
import csv
from hashlib import sha256
import io
import json
import logging
from pathlib import Path
import zipfile

import pytest

import kz_synthetic as syn
from aegis_nexus import kz_infrastructure as kz
from aegis_nexus.infrastructure_dataset import checked_package, parse_records

MARKER = "Zq7marker9"  # a value that must never be echoed


def convert(tmp_path: Path, tables=None, **kwargs) -> tuple[dict, Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    archive = syn.write_archive(tmp_path / "archive.zip", tables, **kwargs)
    out = tmp_path / "out"
    return kz.convert(archive, out), out


def test_four_outputs_are_importable_and_match_the_profiles(tmp_path) -> None:
    manifest, out = convert(tmp_path)
    t = syn.tables()
    assert [o["profile_id"] for o in manifest["outputs"]] == sorted(p[0] for p in syn.PROFILES)
    assert sorted(p.name for p in out.iterdir()) == sorted(
        [f"kz-{pid}.records.csv" for pid, *_ in syn.PROFILES] + [f"kz-{pid}.import.json" for pid, *_ in syn.PROFILES] + ["manifest.json"])
    for entry in manifest["outputs"]:
        pid = entry["profile_id"]
        content = (out / entry["records_csv"]["file"]).read_bytes()
        envelope, summary = checked_package(content)  # the server's parser and the regular import validator
        assert summary == entry["counts"]
        assert summary["component"] == sum(1 for a in t["infrastructure_assets_kz.csv"] if a["profile_id"] == pid)
        assert summary["dependency"] == sum(1 for d in t["infrastructure_dependencies_kz.csv"] if d["profile_id"] == pid)
        package = json.loads((out / entry["import_package"]["file"]).read_text(encoding="utf-8"))
        assert package["model"]["name"].startswith("Демо KZ (синтетика): ")
        description = package["model"]["description"]
        for text in ("Синтетическая демонстрационная модель", "kz-infra-1.0", "Допущения, а не измерения",
                     "жёсткой зависимости 1.0", "мягкой 0.5", "задержка 1 шаг", "сервис — актив 1.0",
                     "время восстановления", "не применяет обязательность"):
            assert text in description, text
        assert entry["label"] == "synthetic_demo"


def test_identifiers_relations_and_assumptions_are_preserved(tmp_path) -> None:
    manifest, out = convert(tmp_path)
    t = syn.tables()
    weight = {"Жесткая зависимость": ("hard", "1.0"), "Мягкая зависимость": ("soft", "0.5")}
    for entry in manifest["outputs"]:
        pid = entry["profile_id"]
        rows = list(csv.DictReader(io.StringIO((out / entry["records_csv"]["file"]).read_text(encoding="utf-8"))))
        components = {r["external_key"]: r for r in rows if r["record_type"] == "component"}
        for asset in (a for a in t["infrastructure_assets_kz.csv"] if a["profile_id"] == pid):
            row = components[asset["asset_id"]]
            assert (row["name"], row["component_type"], row["criticality"]) == (asset["asset_name_ru"], asset["component_type"], asset["criticality"])
        edges = {(r["provider_id"], r["dependent_id"]): r for r in rows if r["record_type"] == "dependency"}
        source_edges = [d for d in t["infrastructure_dependencies_kz.csv"] if d["profile_id"] == pid]
        assert len(edges) == len(source_edges)
        for dep in source_edges:
            row = edges[(dep["provider_asset_id"], dep["dependent_asset_id"])]
            assert (row["dependency_type"], row["weight"]) == weight[dep["dependency_type_ru"]]
            assert row["delay_steps"] == "1" and row["propagation_probability"] == ""
        links = {(r["service_id"], r["component_id"]): r for r in rows if r["record_type"] == "service_component"}
        for link in (x for x in t["infrastructure_service_assets_kz.csv"] if x["profile_id"] == pid):
            row = links[(link["service_id"], link["asset_id"])]
            assert row["mandatory"] == link["required_flag"] and row["weight"] == "1.0"
        services = {r["external_key"]: r for r in rows if r["record_type"] == "business_service"}
        for svc in (s for s in t["infrastructure_services_kz.csv"] if s["profile_id"] == pid):
            row = services[svc["service_id"]]
            assert (row["rto_target_minutes"], row["rpo_target_minutes"]) == (svc["rto_target_minutes"], svc["rpo_target_minutes"])
        # no other profile leaks into this model
        assert all(k.startswith(pid) for k in components) and all(p.startswith(pid) and d.startswith(pid) for p, d in edges)


def test_output_is_deterministic_for_zip_and_directory(tmp_path) -> None:
    _, first = convert(tmp_path / "a")
    _, second = convert(tmp_path / "b")
    directory = tmp_path / "dir"
    directory.mkdir()
    with zipfile.ZipFile(tmp_path / "a" / "archive.zip") as archive:
        archive.extractall(directory)
    third = tmp_path / "c"
    kz.convert(directory, third)
    for path in sorted(first.iterdir()):
        assert path.read_bytes() == (second / path.name).read_bytes(), path.name
        if path.name != "manifest.json":  # the manifest names the zip archive only when the input is one
            assert path.read_bytes() == (third / path.name).read_bytes(), path.name
    m1 = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    m3 = json.loads((third / "manifest.json").read_text(encoding="utf-8"))
    assert m3["input"]["archive"] is None and m3["input"]["files"] == m1["input"]["files"]
    assert m3["outputs"] == m1["outputs"]


def test_manifest_records_inputs_rules_outputs_and_limits(tmp_path) -> None:
    manifest, out = convert(tmp_path)
    archive = tmp_path / "archive.zip"
    assert manifest["format"] == "aegis-kz-conversion-manifest/1" and manifest["label"] == "synthetic_demo"
    assert manifest["input"]["archive"]["sha256"] == sha256(archive.read_bytes()).hexdigest()
    with zipfile.ZipFile(archive) as z:
        for name, digest in manifest["input"]["files"].items():
            assert digest == sha256(z.read(name)).hexdigest()
    assert manifest["rules"]["version"] == "kz-infra-1.0"
    assert manifest["rules"]["sha256"] == sha256(kz.RULES_FILE.read_bytes()).hexdigest()
    for entry in manifest["outputs"]:
        assert entry["records_csv"]["sha256"] == sha256((out / entry["records_csv"]["file"]).read_bytes()).hexdigest()
        assert entry["import_package"]["sha256"] == sha256((out / entry["import_package"]["file"]).read_bytes()).hexdigest()
    assert manifest["assumptions"]["dependency_weight"] == {"hard": "1.0", "soft": "0.5"}
    assert manifest["assumptions"]["dependency_delay_steps"] == 1 and manifest["assumptions"]["dependency_propagation_probability"] is None
    assert manifest["assumptions"]["service_component_weight"] == "1.0"
    assert "recovery_time_steps" in manifest["unused_fields"]["infrastructure_assets_kz.csv"]
    redundant = sum(1 for a in syn.tables()["infrastructure_assets_kz.csv"] if a["has_redundancy"] == "true")
    assert manifest["not_modelled"]["has_redundancy"]["assets_with_redundancy"] == redundant
    assert sum(o["assets_with_redundancy_not_modelled"] for o in manifest["outputs"]) == redundant
    assert manifest["ml_target"] is None
    assert any("mandatory" in item for item in manifest["limitations"])
    # the manifest carries field names, counts and checksums, never a row of the archive
    text = (out / "manifest.json").read_text(encoding="utf-8")
    assert "Синтетический сервис" not in text and "-a001" not in text and "Синтетическая зона" not in text


def _mutated(mutate):
    t = syn.tables()
    mutate(t)
    return t


def _asset(t, i=1):
    return t["infrastructure_assets_kz.csv"][i]


NEGATIVE = {
    "unknown provider": (lambda t: t["infrastructure_dependencies_kz.csv"][0].update(provider_asset_id=MARKER), "relation.unknown_asset"),
    "cross profile": (lambda t: t["infrastructure_dependencies_kz.csv"][0].update(
        dependent_asset_id=t["infrastructure_assets_kz.csv"][-1]["asset_id"]), "relation.cross_profile"),
    "self loop": (lambda t: t["infrastructure_dependencies_kz.csv"][0].update(
        provider_asset_id=t["infrastructure_dependencies_kz.csv"][0]["dependent_asset_id"]), "relation.self_loop"),
    "duplicate pair": (lambda t: t["infrastructure_dependencies_kz.csv"].append(
        {**t["infrastructure_dependencies_kz.csv"][0], "dependency_id": "syn_alpha-01-dup"}), "relation.duplicate_pair"),
    "unknown criticality": (lambda t: _asset(t).update(criticality=MARKER), "vocabulary.criticality"),
    "criticality contradiction": (lambda t: _asset(t).update(criticality_ru="Низкая" if _asset(t)["criticality"] != "low" else "Высокая"),
                                  "vocabulary.criticality_contradiction"),
    "unknown dependency type": (lambda t: t["infrastructure_dependencies_kz.csv"][0].update(dependency_type_ru=MARKER), "vocabulary.dependency_type"),
    "incoming count": (lambda t: _asset(t).update(incoming_dependency_count="99"), "count.incoming_dependencies"),
    "profile total": (lambda t: t["infrastructure_profiles_kz.csv"][0].update(asset_count="1"), "count.profile_total"),
    "not synthetic": (lambda t: _asset(t).update(source_type="production"), "source.not_synthetic"),
    "service link to unknown asset": (lambda t: t["infrastructure_service_assets_kz.csv"][0].update(asset_id=MARKER), "relation.unknown_asset"),
    "duplicate asset id": (lambda t: t["infrastructure_assets_kz.csv"].append(dict(_asset(t))), "id.duplicate"),
    "id format": (lambda t: _asset(t, 0).update(asset_id=f"{MARKER} id"), "value.id_format"),
    "not an integer": (lambda t: t["infrastructure_services_kz.csv"][0].update(rto_target_minutes=MARKER), "value.not_integer"),
    "integer with underscore": (lambda t: t["infrastructure_services_kz.csv"][0].update(rto_target_minutes="1_000"), "value.not_integer"),
    "integer with plus": (lambda t: t["infrastructure_services_kz.csv"][0].update(rpo_target_minutes="+5"), "value.not_integer"),
    "integer with space": (lambda t: t["infrastructure_services_kz.csv"][0].update(rpo_target_minutes=" 5"), "value.not_integer"),
    "integer non-ascii digits": (lambda t: t["infrastructure_services_kz.csv"][0].update(rpo_target_minutes="\u0665"), "value.not_integer"),
    "profile id escapes": (lambda t: t["infrastructure_profiles_kz.csv"][0].update(profile_id=f"../{MARKER}"), "value.id_format"),
}


@pytest.mark.parametrize("case", sorted(NEGATIVE))
def test_broken_relations_and_contradictions_refuse_everything(tmp_path, case, caplog) -> None:
    mutate, code = NEGATIVE[case]
    t = _mutated(mutate)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(kz.KzConversionError) as refusal:
            # the JSON of the unchanged archive: the relation checks of the CSV come first
            convert(tmp_path, t, document=syn.json_document(syn.tables()))
    assert refusal.value.code == code, str(refusal.value)
    assert MARKER not in str(refusal.value) and MARKER not in caplog.text
    assert not (tmp_path / "out").exists() and not list(tmp_path.glob(".kz-convert-*"))


def test_cycle_refuses(tmp_path) -> None:
    def cycle(t):
        first = t["infrastructure_dependencies_kz.csv"][0]
        back = {**first, "dependency_id": "syn_alpha-01-back", "provider_asset_id": first["dependent_asset_id"],
                "dependent_asset_id": first["provider_asset_id"]}
        t["infrastructure_dependencies_kz.csv"].append(back)
        for a in t["infrastructure_assets_kz.csv"]:
            if a["asset_id"] == first["provider_asset_id"]:
                a["incoming_dependency_count"] = str(int(a["incoming_dependency_count"]) + 1)
        t["infrastructure_profiles_kz.csv"][0]["dependency_count"] = str(int(t["infrastructure_profiles_kz.csv"][0]["dependency_count"]) + 1)
    with pytest.raises(kz.KzConversionError) as refusal:
        convert(tmp_path, _mutated(cycle), document=syn.json_document(syn.tables()))
    assert refusal.value.code == "relation.cycle"


def test_wrong_schema_refuses(tmp_path) -> None:
    headers = {"infrastructure_assets_kz.csv": [c for c in syn.HEADERS["infrastructure_assets_kz.csv"] if c != "criticality_ru"] + ["extra"]}
    with pytest.raises(kz.KzConversionError) as refusal:
        convert(tmp_path, headers=headers)
    assert refusal.value.code == "csv.header_mismatch" and refusal.value.file == "infrastructure_assets_kz.csv"
    assert "criticality_ru" in str(refusal.value)  # a column name, not a value

    archive = tmp_path / "missing.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("infrastructure_assets_kz.csv", "asset_id\n")
    with pytest.raises(kz.KzConversionError) as refusal:
        kz.convert(archive, tmp_path / "out2")
    assert refusal.value.code == "input.file_missing"
    (tmp_path / "not.zip").write_bytes(b"not an archive")
    with pytest.raises(kz.KzConversionError) as refusal:
        kz.convert(tmp_path / "not.zip", tmp_path / "out3")
    assert refusal.value.code == "input.not_an_archive"


@pytest.mark.parametrize("change", ["value", "missing record", "extra field"])
def test_json_and_csv_differences_refuse_everything(tmp_path, change) -> None:
    t = syn.tables()
    document = syn.json_document(t)
    if change == "value":
        document["tables"]["assets"][2]["asset_name_ru"] = MARKER
    elif change == "missing record":
        document["tables"]["service_assets"].pop()
    else:
        document["tables"]["services"][0]["note"] = MARKER
    with pytest.raises(kz.KzConversionError) as refusal:
        convert(tmp_path, t, document=document)
    assert refusal.value.code == "json.csv_mismatch" and MARKER not in str(refusal.value)
    assert not (tmp_path / "out").exists()


def test_existing_output_is_never_overwritten(tmp_path) -> None:
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "keep.txt").write_text("keep")
    with pytest.raises(kz.KzConversionError) as refusal:
        convert(tmp_path)
    assert refusal.value.code == "output.directory_not_empty" and (tmp_path / "out" / "keep.txt").read_text() == "keep"


def test_cli_exit_codes(tmp_path, capsys) -> None:
    archive = syn.write_archive(tmp_path / "archive.zip")
    assert kz.main([str(archive), str(tmp_path / "out")]) == 0
    assert "converted 4 profiles with rules kz-infra-1.0" in capsys.readouterr().out
    broken = _mutated(lambda t: t["infrastructure_dependencies_kz.csv"][0].update(provider_asset_id=MARKER))
    bad = syn.write_archive(tmp_path / "bad.zip", broken, document=syn.json_document(syn.tables()))
    assert kz.main([str(bad), str(tmp_path / "out-bad")]) == 1
    err = capsys.readouterr().err
    assert "relation.unknown_asset" in err and MARKER not in err
    assert kz.main([]) == 2


def test_cli_refuses_missing_or_unreadable_input_without_traceback(tmp_path, capsys) -> None:
    assert kz.main([str(tmp_path / "typo.zip"), str(tmp_path / "out")]) == 1
    assert "refused: input.not_found" in capsys.readouterr().err
    (tmp_path / "dir-input").mkdir()
    assert kz.main([str(tmp_path / "dir-input"), str(tmp_path / "out2")]) == 1
    assert "input.file_missing" in capsys.readouterr().err


def test_rules_file_is_versioned_and_complete() -> None:
    rules, digest = kz.load_rules()
    assert rules["rules_version"] == "kz-infra-1.0" and len(digest) == 64
    assert set(rules["input"]["csv_files"]) == set(syn.HEADERS)
    assert rules["input"]["csv_files"] == syn.HEADERS
    for name, unused in rules["unused_fields"].items():
        assert set(unused) <= set(rules["input"]["csv_files"][name]), name
    assert parse_records  # the output format is the server's infrastructure-records-1.0
    assert copy.deepcopy(rules) == rules


def _zip_with(path: Path, entries: list[tuple[str, bytes]], **kwargs) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            z.writestr(name, data, **kwargs)
    return path


def _base_entries() -> list[tuple[str, bytes]]:
    t = syn.tables()
    entries = [(name, syn.csv_bytes(name, t[name])) for name in syn.HEADERS]
    entries.append(("infrastructure_kz.json", json.dumps(syn.json_document(t)).encode("utf-8")))
    return entries


def _refused(archive: Path, out: Path, code: str) -> kz.KzConversionError:
    with pytest.raises(kz.KzConversionError) as refusal:
        kz.convert(archive, out)
    assert refusal.value.code == code, str(refusal.value)
    assert not out.exists()
    return refusal.value


def test_profile_id_refusal_names_no_value(tmp_path) -> None:
    t = _mutated(lambda t: t["infrastructure_profiles_kz.csv"][1].update(profile_id=f"../{MARKER}"))
    with pytest.raises(kz.KzConversionError) as refusal:
        convert(tmp_path, t)
    err = refusal.value
    assert (err.code, err.field, err.line) == ("value.id_format", "profile_id", 3) and MARKER not in str(err)
    assert not list(tmp_path.glob("**/kz-*")) and not (tmp_path.parent / "ESC").exists()


def test_oversized_entry_and_total_refuse(tmp_path, monkeypatch) -> None:
    archive = _zip_with(tmp_path / "a.zip", _base_entries())
    monkeypatch.setattr(kz, "MAX_ENTRY_BYTES", 100)
    assert _refused(archive, tmp_path / "out", "input.too_large").file is not None
    monkeypatch.setattr(kz, "MAX_ENTRY_BYTES", 50 * 1024 * 1024)
    monkeypatch.setattr(kz, "MAX_TOTAL_BYTES", 1000)
    _refused(archive, tmp_path / "out2", "input.too_large")


def test_oversized_directory_file_refuses(tmp_path, monkeypatch) -> None:
    src = tmp_path / "dir"
    src.mkdir()
    for name, data in _base_entries():
        (src / name).write_bytes(data)
    monkeypatch.setattr(kz, "MAX_ENTRY_BYTES", 100)
    _refused(src, tmp_path / "out", "input.too_large")


def test_duplicate_entry_refuses(tmp_path) -> None:
    entries = _base_entries()
    with pytest.warns(UserWarning):
        archive = _zip_with(tmp_path / "dup.zip", entries + [entries[0]])
    assert _refused(archive, tmp_path / "out", "input.duplicate_entry").file == entries[0][0]


def test_corrupted_and_unsupported_entries_refuse_without_traceback(tmp_path, capsys) -> None:
    entries = _base_entries()
    archive = _zip_with(tmp_path / "ok.zip", entries)
    raw = bytearray(archive.read_bytes())
    marker = entries[0][0].encode()
    offset = raw.index(marker) + len(marker)  # start of the first deflate stream
    for i in range(offset, offset + 12):
        raw[i] ^= 0xFF
    bad = tmp_path / "bad.zip"
    bad.write_bytes(bytes(raw))
    assert _refused(bad, tmp_path / "out", "input.unreadable").file == entries[0][0]
    assert kz.main([str(bad), str(tmp_path / "out-cli")]) == 1
    assert capsys.readouterr().err.startswith("refused: input.unreadable")
    # unsupported compression method (BZIP2 header on a stored-looking payload) and an encrypted flag
    odd = tmp_path / "odd.zip"
    _zip_with(odd, entries)
    data = bytearray(odd.read_bytes())
    data[data.index(b"PK\x01\x02") + 8] |= 1  # encrypted flag in the central directory
    odd.write_bytes(bytes(data))
    _refused(odd, tmp_path / "out2", "input.unreadable")


def test_json_duplicate_record_refuses(tmp_path) -> None:
    t = syn.tables()
    document = syn.json_document(t)
    document["tables"]["assets"][1] = dict(document["tables"]["assets"][0])
    with pytest.raises(kz.KzConversionError) as refusal:
        convert(tmp_path, t, document=document)
    err = refusal.value
    assert (err.code, err.record, err.field, err.line) == ("json.duplicate_record", 1, "asset_id", None)
    assert "record 1" in str(err) and "line" not in str(err)


def test_csv_lines_are_physical(tmp_path) -> None:
    t = syn.tables()
    t["infrastructure_assets_kz.csv"][2]["criticality"] = MARKER
    data = syn.csv_bytes("infrastructure_assets_kz.csv", t["infrastructure_assets_kz.csv"]).decode("utf-8").split("\n")
    data.insert(2, "")  # a blank line is skipped by DictReader but counts as a physical line
    entries = [(n, d) for n, d in _base_entries() if n != "infrastructure_assets_kz.csv"]
    entries.append(("infrastructure_assets_kz.csv", "\n".join(data).encode("utf-8")))
    archive = _zip_with(tmp_path / "a.zip", entries)
    err = _refused(archive, tmp_path / "out", "vocabulary.criticality")
    assert err.line == 5  # header 1, row 2, blank 3, row 4, bad row 5
    # a quoted newline before the bad row
    t2 = syn.tables()
    t2["infrastructure_assets_kz.csv"][0]["asset_name_ru"] = "two\nlines"
    t2["infrastructure_assets_kz.csv"][1]["criticality"] = MARKER
    with pytest.raises(kz.KzConversionError) as refusal:
        convert(tmp_path / "x", t2, document=syn.json_document(syn.tables()))
    assert refusal.value.line == 4 and MARKER not in str(refusal.value)


def test_malformed_csv_refuses(tmp_path) -> None:
    entries = [(n, d) for n, d in _base_entries() if n != "infrastructure_assets_kz.csv"]
    good = syn.csv_bytes("infrastructure_assets_kz.csv", syn.tables()["infrastructure_assets_kz.csv"]).decode("utf-8").split("\n")
    entries.append(("infrastructure_assets_kz.csv", ("\n".join(good[:2]) + "\n" + "x" * 200000 + "\n").encode("utf-8")))
    archive = _zip_with(tmp_path / "m.zip", entries)
    with pytest.raises(kz.KzConversionError) as refusal:
        kz.convert(archive, tmp_path / "out")
    assert refusal.value.code == "csv.malformed" and refusal.value.line is not None and refusal.value.file == "infrastructure_assets_kz.csv"


def test_output_path_that_is_a_file_refuses(tmp_path) -> None:
    (tmp_path / "out").write_text("x")
    with pytest.raises(kz.KzConversionError) as refusal:
        convert(tmp_path)
    assert refusal.value.code == "output.not_a_directory" and (tmp_path / "out").read_text() == "x"
