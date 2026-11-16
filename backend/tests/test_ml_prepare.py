"""V14.6b prepare core (TEST_PLAN U1-U10). Synthetic data only; no database, no network."""

from __future__ import annotations

from array import array
from dataclasses import replace
import json
import os
from pathlib import Path
import random
import subprocess
import sys
from uuid import UUID

import pytest

from aegis_nexus import canonical
from aegis_nexus.ml_prepare.errors import FAILURE_CODES, RETRYABLE_CODES, PrepareFailure
from aegis_nexus.ml_prepare.load import LoadSpec, load_columns
from aegis_nexus.ml_prepare.pipeline import (
    PinnedChecksums,
    PrepJobInput,
    build_config,
    run_prepare,
    unsupported_reason,
)
from aegis_nexus.ml_prepare.preprocess import ColumnData, FeatureSpec, fit_preprocessing
from aegis_nexus.ml_prepare.split import (
    SPLIT_KEY_ID_DOMAIN,
    assign_groups,
    check_split,
    is_split_key_id,
    part_for_share,
    split_key_id,
)

KEY = b"k" * 32
ORG = UUID("00000000-0000-4000-8000-000000000001")
MAPPING = UUID("00000000-0000-4000-8000-000000000002")
SPLIT = {"key": KEY, "organization_id": ORG, "mapping_id": MAPPING, "train": 0.70, "validation": 0.85}
NUMERIC = {"kind": "numeric", "missing": "median", "scale": "zscore", "outliers": "none"}
CATEGORICAL = {"kind": "categorical", "missing": "category", "max_categories": 20, "min_frequency": 5}


def groups(n: int, size: int = 24) -> list[str]:
    return [f"g{i // size:05d}" for i in range(n)]


# ------------------------------------------------------------------------ split (U1-U3)


@pytest.mark.parametrize("n", [384, 1_000, 10_000, 50_000])
def test_no_group_overlap_and_rows_add_up(n: int) -> None:
    outcome = assign_groups(groups(n), **SPLIT)
    assert outcome.overlap == 0
    assert sum(outcome.rows) == n
    assert len(outcome.part) == n


def test_384_rows_16_groups_matches_stage_1_2_expectation() -> None:
    outcome = assign_groups(groups(384), **SPLIT)
    assert sum(outcome.groups) == 16
    assert outcome.rows[1] == 48
    assert outcome.rows[0] in (264, 288)
    check_split(outcome, (200, 40, 40))


@pytest.mark.parametrize("share,part", [(0.0, 0), (0.6999, 0), (0.70, 1), (0.8499, 1), (0.85, 2), (0.99, 2)])
def test_boundary_uses_share_before_group(share: float, part: int) -> None:
    assert part_for_share(share, 0.70, 0.85) == part


def test_order_depends_only_on_hmac() -> None:
    values = groups(1_000)
    assert assign_groups(values, **SPLIT).checksum == assign_groups(list(reversed(values)), **SPLIT).checksum


def test_different_key_changes_assignment() -> None:
    values = groups(1_000)
    assert assign_groups(values, **SPLIT).checksum != assign_groups(values, **{**SPLIT, "key": b"y" * 32}).checksum


def test_short_key_rejected() -> None:
    with pytest.raises(ValueError):
        assign_groups(groups(48), **{**SPLIT, "key": b"x" * 31})


def test_eight_groups_of_24_fail_min_rows() -> None:
    with pytest.raises(PrepareFailure) as error:
        check_split(assign_groups(groups(192), **SPLIT), (200, 40, 40))
    assert error.value.code == "split.min_rows"


def test_failure_codes_are_closed() -> None:
    with pytest.raises(ValueError):
        PrepareFailure("whatever")
    assert RETRYABLE_CODES <= FAILURE_CODES
    assert {"checksum_drift.asset", "split.group_overlap", "limits.timeout"} <= FAILURE_CODES


# ------------------------------------------------------------------ preprocessing (U4, U5)


def column_data(n: int = 384, *, seed: int = 7) -> ColumnData:
    rng = random.Random(seed)
    numeric = {"x1": array("d", (rng.gauss(0, 1) for _ in range(n))),
               "x2": array("d", (float("nan") if i % 50 == 0 else rng.uniform(0, 10) for i in range(n))),
               "constant": array("d", (5.0 for _ in range(n)))}
    categorical = {"family": [f"f{i % 4}" for i in range(n)], "entry": [f"e{rng.randrange(8)}" for _ in range(n)]}
    return ColumnData(numeric=numeric, categorical=categorical, boolean={},
                      target=array("d", (rng.uniform(0, 100) for _ in range(n))), group=groups(n))


FEATURES = (
    FeatureSpec("x1", "numeric", NUMERIC),
    FeatureSpec("x2", "numeric", NUMERIC),
    FeatureSpec("constant", "numeric", NUMERIC),
    FeatureSpec("family", "categorical", CATEGORICAL),
    FeatureSpec("entry", "categorical", CATEGORICAL),
)


def test_fit_uses_train_rows_only() -> None:
    data = column_data()
    part = assign_groups(data.group, **SPLIT).part
    first = fit_preprocessing(data, part, FEATURES)
    changed = column_data()
    for i, p in enumerate(part):
        if p != 0:
            changed.numeric["x1"][i] = 1e6
            changed.categorical["entry"][i] = "only-outside-train"
    assert fit_preprocessing(changed, part, FEATURES).checksum == first.checksum


def test_nan_in_train_and_constant_column_do_not_fail() -> None:
    data = column_data()
    summary = fit_preprocessing(data, assign_groups(data.group, **SPLIT).part, FEATURES)
    assert len(summary.checksum) == 64
    assert summary.design_width == 3 + (4 + 1) + (8 + 1)


def test_min_frequency_and_max_categories() -> None:
    values = ["a"] * 10 + ["b"] * 5 + ["c"] * 4
    data = ColumnData(numeric={}, categorical={"k": values}, boolean={}, target=array("d", [0.0] * 19),
                      group=["g"] * 19)
    part = array("b", [0] * 19)
    assert fit_preprocessing(data, part, (FeatureSpec("k", "categorical", CATEGORICAL),)).levels_per_categorical == {"k": 2}
    capped = {**CATEGORICAL, "max_categories": 2, "min_frequency": 1}
    assert fit_preprocessing(data, part, (FeatureSpec("k", "categorical", capped),)).levels_per_categorical == {"k": 1}


def test_unseen_category_goes_to_other() -> None:
    data = column_data()
    part = assign_groups(data.group, **SPLIT).part
    first = fit_preprocessing(data, part, FEATURES)
    for i, p in enumerate(part):
        if p == 2:
            data.categorical["family"][i] = "brand-new"
    again = fit_preprocessing(data, part, FEATURES)
    assert again.checksum == first.checksum and again.design_width == first.design_width


def test_checksum_is_deterministic_and_order_sensitive() -> None:
    data = column_data()
    part = assign_groups(data.group, **SPLIT).part
    assert fit_preprocessing(data, part, FEATURES).checksum == fit_preprocessing(data, part, FEATURES).checksum
    assert fit_preprocessing(data, part, FEATURES).checksum != fit_preprocessing(data, part, FEATURES[::-1]).checksum


def test_outlier_handling_is_unsupported() -> None:
    data = column_data()
    with pytest.raises(PrepareFailure, match="mapping.unsupported"):
        fit_preprocessing(data, assign_groups(data.group, **SPLIT).part,
                          (FeatureSpec("x1", "numeric", {**NUMERIC, "outliers": "clip"}),))


# ------------------------------------------------------------- dataset №2-shaped CSV (U6, U7)

HEADER = (["run_id", "graph_family_id", "graph_instance_id", "split_group_id", "random_seed"]
          + [f"num_{j:02d}" for j in range(27)] + ["entry_component_type", "impact_score", "label_ru"])


def write_csv(path: Path, n: int = 384, *, seed: int = 11, header: list[str] | None = None,
              empty_group_rows: int = 0, bom: bool = False, crlf: bool = False) -> Path:
    rng = random.Random(seed)
    lines = [",".join(header or HEADER)]
    for i in range(n):
        instance = "" if i < empty_group_rows else f"gi-{i // 24:04d}"
        numbers = [f"{rng.uniform(0, 10):.4f}" for _ in range(27)]
        lines.append(",".join([f"run-{i:06d}", f"fam-{(i // 24) % 4}", instance, f"sg-{i % 32}",
                               str(rng.randrange(10**6)), *numbers, f"type-{rng.randrange(8)}",
                               f"{rng.uniform(0, 100):.3f}", "метка"]))
    text = ("\r\n" if crlf else "\n").join(lines) + "\n"
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    return path


def mapping_document() -> dict:
    columns = [{"column": "run_id", "role": "identifier", "feature_type": None, "transform": None},
               {"column": "graph_family_id", "role": "feature", "feature_type": "categorical", "transform": CATEGORICAL},
               {"column": "graph_instance_id", "role": "group", "feature_type": None, "transform": None},
               {"column": "split_group_id", "role": "ignore", "feature_type": None, "transform": None},
               {"column": "random_seed", "role": "ignore", "feature_type": None, "transform": None}]
    columns += [{"column": f"num_{j:02d}", "role": "feature", "feature_type": "numeric", "transform": NUMERIC}
                for j in range(27)]
    columns += [{"column": "entry_component_type", "role": "feature", "feature_type": "categorical",
                 "transform": CATEGORICAL},
                {"column": "impact_score", "role": "target", "feature_type": None, "transform": None},
                {"column": "label_ru", "role": "ignore", "feature_type": None, "transform": None}]
    return {
        "columns": columns,
        "dataset_version_id": "00000000-0000-4000-8000-000000000003",
        "feature_schema_version": "ext-fs-1",
        "profile_checksum": "a" * 64,
        "split": {"dedup": "none", "embargo_seconds": 0, "fractions_percent": {"test": 15, "train": 70, "validation": 15},
                  "justification": None, "min_positive": None, "min_rows": {"test": 40, "train": 200, "validation": 40},
                  "strategy": "group"},
        "target": {"column": "impact_score", "kind": "continuous", "positive_label": None},
    }


def load_spec() -> LoadSpec:
    document = mapping_document()
    features = tuple(FeatureSpec(c["column"], c["feature_type"], c["transform"])
                     for c in document["columns"] if c["role"] == "feature")
    return LoadSpec(profile_columns=tuple(HEADER), features=features, target="impact_score", group="graph_instance_id")


def test_reads_only_feature_target_group_columns(tmp_path: Path) -> None:
    data, rows = load_columns(write_csv(tmp_path / "d.csv"), "csv", load_spec(), max_rows=50_000)
    assert rows == 384
    assert set(data.numeric) | set(data.categorical) == {f"num_{j:02d}" for j in range(27)} | {
        "graph_family_id", "entry_component_type"}
    assert "run_id" not in data.categorical and "label_ru" not in data.categorical


@pytest.mark.parametrize("mutate", ["extra", "missing", "reordered"])
def test_header_mismatch(tmp_path: Path, mutate: str) -> None:
    header = list(HEADER)
    if mutate == "extra":
        header.append("surprise")
    elif mutate == "missing":
        header.remove("label_ru")
    else:
        header[1], header[2] = header[2], header[1]
    path = tmp_path / "d.csv"
    path.write_text(",".join(header) + "\n" + ",".join(["1"] * len(header)) + "\n", encoding="utf-8")
    with pytest.raises(PrepareFailure) as error:
        load_columns(path, "csv", load_spec(), max_rows=50_000)
    assert error.value.code == "schema.header_mismatch"


def test_bom_and_crlf_accepted(tmp_path: Path) -> None:
    assert load_columns(write_csv(tmp_path / "d.csv", bom=True, crlf=True), "csv", load_spec(), max_rows=50_000)[1] == 384


def test_rows_exceeded_is_all_or_nothing(tmp_path: Path) -> None:
    with pytest.raises(PrepareFailure) as error:
        load_columns(write_csv(tmp_path / "d.csv", n=401), "csv", load_spec(), max_rows=400)
    assert error.value.code == "limits.rows_exceeded"


def test_empty_group_value_is_a_group(tmp_path: Path) -> None:
    data, rows = load_columns(write_csv(tmp_path / "d.csv", empty_group_rows=24), "csv", load_spec(), max_rows=50_000)
    assert rows == 384 and "" in set(data.group)


def test_non_numeric_value_in_numeric_column(tmp_path: Path) -> None:
    path = write_csv(tmp_path / "d.csv", n=30)
    text = path.read_text(encoding="utf-8").splitlines()
    cells = text[5].split(",")
    cells[HEADER.index("num_00")] = "abc"
    text[5] = ",".join(cells)
    path.write_text("\n".join(text) + "\n", encoding="utf-8")
    with pytest.raises(PrepareFailure, match="schema.type_mismatch"):
        load_columns(path, "csv", load_spec(), max_rows=50_000)


# ------------------------------------------------------------------- pipeline (U8-U10, drift)


def job(tmp_path: Path, **overrides) -> PrepJobInput:
    import hashlib

    path = write_csv(tmp_path / "asset.csv")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    document = mapping_document()
    mapping_checksum = canonical.digest(canonical.FEATURE_MAPPING_DOMAIN, document)
    pinned = PinnedChecksums(mapping=mapping_checksum, profile="b" * 64, policy_snapshot="c" * 64, asset=sha)
    base = PrepJobInput(
        job_id=UUID("00000000-0000-4000-8000-0000000000aa"), organization_id=ORG, mapping_id=MAPPING,
        mapping_status="approved", blockers=(), row_count=384, asset_format="csv", path=path,
        profile_columns=tuple(HEADER), mapping_document=document, pinned=pinned, current=pinned,
        config_checksum=build_config(mapping_checksum=mapping_checksum, max_rows=50_000, timeout_seconds=600,
                                     split_key_id=split_key_id(KEY))[1],
    )
    return replace(base, **overrides)


def run(job_input: PrepJobInput) -> dict:
    return run_prepare(job_input, split_key=KEY, max_rows=50_000, timeout_seconds=600)


def test_happy_path_dataset2_shape(tmp_path: Path) -> None:
    result = run(job(tmp_path))
    assert result["rows_read"] == 384
    assert sum(result["rows"].values()) == 384 and result["excluded"] == {}
    assert result["group_overlap"] == 0 and result["groups"]["total"] == 16
    assert result["rows"]["validation"] == 48
    assert result["design_width"] == 27 + (4 + 1) + (8 + 1)
    body = {k: v for k, v in result.items() if k != "result_checksum"}
    assert result["result_checksum"] == canonical.digest(canonical.PREP_RESULT_DOMAIN, body)


@pytest.mark.parametrize("field", ["mapping", "profile", "policy_snapshot", "asset"])
def test_pinned_vs_current_drift(tmp_path: Path, field: str) -> None:
    base = job(tmp_path)
    with pytest.raises(PrepareFailure) as error:
        run(replace(base, current=replace(base.current, **{field: "0" * 64})))
    assert error.value.code == f"checksum_drift.{field}"


def test_revoked_mapping_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(PrepareFailure, match="mapping.not_approved"):
        run(job(tmp_path, mapping_status="revoked"))


def test_tampered_mapping_document(tmp_path: Path) -> None:
    base = job(tmp_path)
    document = json.loads(json.dumps(base.mapping_document))
    document["split"]["min_rows"]["test"] = 1
    with pytest.raises(PrepareFailure, match="checksum_drift.mapping"):
        run(replace(base, mapping_document=document))


def test_config_drift(tmp_path: Path) -> None:
    with pytest.raises(PrepareFailure, match="checksum_drift.config"):
        run(job(tmp_path, config_checksum="d" * 64))


def test_blockers_stop_before_reading(tmp_path: Path) -> None:
    with pytest.raises(PrepareFailure, match="policy.blocked"):
        run(job(tmp_path, blockers=("policy.version_not_approved",)))


def test_asset_bytes_changed_fail_before_parse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = job(tmp_path)
    data = bytearray(base.path.read_bytes())
    data[-3] = ord("9") if data[-3] != ord("9") else ord("8")
    base.path.write_bytes(bytes(data))
    calls: list[int] = []
    import aegis_nexus.ml_prepare.pipeline as pipeline

    monkeypatch.setattr(pipeline, "load_columns", lambda *a, **k: calls.append(1))
    with pytest.raises(PrepareFailure, match="checksum_drift.asset"):
        run(base)
    assert calls == []


def test_row_count_mismatch(tmp_path: Path) -> None:
    with pytest.raises(PrepareFailure, match="accounting.row_count_mismatch"):
        run(job(tmp_path, row_count=383))


def test_unsupported_strategy_and_time_role() -> None:
    document = mapping_document()
    assert unsupported_reason(document) is None
    assert unsupported_reason({**document, "split": {**document["split"], "strategy": "random_stratified"}})
    timed = {**document, "columns": [*document["columns"], {"column": "t", "role": "time"}]}
    assert unsupported_reason(timed)


def test_config_checksum_changes_with_limits() -> None:
    key_id = split_key_id(KEY)
    base = build_config(mapping_checksum="a" * 64, max_rows=50_000, timeout_seconds=600, split_key_id=key_id)[1]
    assert base != build_config(mapping_checksum="a" * 64, max_rows=10_000, timeout_seconds=600,
                                split_key_id=key_id)[1]
    assert base != build_config(mapping_checksum="a" * 64, max_rows=50_000, timeout_seconds=300,
                                split_key_id=key_id)[1]


# ------------------------------------------------------------- C0.7 split key ID


def test_split_key_id_formula_is_domain_separated_sha256() -> None:
    import hashlib

    expected = hashlib.sha256(b"aegis.ml.prep.split-key-id.v1" + b"\x1f" + KEY).hexdigest()
    assert SPLIT_KEY_ID_DOMAIN == b"aegis.ml.prep.split-key-id.v1"
    assert split_key_id(KEY) == expected and is_split_key_id(expected)
    assert split_key_id(b"j" * 32) != expected
    assert KEY.decode() not in expected
    with pytest.raises(ValueError):
        split_key_id(b"short")


@pytest.mark.parametrize("value", [None, "", "A" * 64, "a" * 63, "a" * 65, "g" * 64, " " + "a" * 63, 42])
def test_split_key_id_validation(value) -> None:
    assert is_split_key_id(value) is False
    with pytest.raises(ValueError):
        build_config(mapping_checksum="a" * 64, max_rows=1, timeout_seconds=10, split_key_id=value)


def test_config_pins_the_split_key_id_and_changes_with_the_key() -> None:
    config, checksum = build_config(mapping_checksum="a" * 64, max_rows=50_000, timeout_seconds=600,
                                    split_key_id=split_key_id(KEY))
    assert config["split_key_id"] == split_key_id(KEY)
    assert set(config) == {"implementation", "python", "mapping_checksum", "max_rows", "timeout_seconds",
                           "split_key_id"}
    other = build_config(mapping_checksum="a" * 64, max_rows=50_000, timeout_seconds=600,
                         split_key_id=split_key_id(b"j" * 32))[1]
    assert checksum != other


def test_worker_with_another_split_key_fails_with_config_drift(tmp_path: Path) -> None:
    """A job pinned with the ID of KEY, run by a worker that holds another key."""
    base = job(tmp_path)
    with pytest.raises(PrepareFailure, match="checksum_drift.config"):
        run_prepare(base, split_key=b"j" * 32, max_rows=50_000, timeout_seconds=600)
    assert run(base)["config_checksum"] == base.config_checksum


def test_split_key_id_cli_matches_the_application(tmp_path: Path) -> None:
    script = Path(__file__).resolve().parents[2] / "scripts" / "v14_6b_split_key_id.py"
    key_file = tmp_path / "ml_split_key"
    key_file.write_bytes(KEY + b"\n")
    out = subprocess.run([sys.executable, "-I", str(script), str(key_file)], capture_output=True, check=True)
    assert out.stdout.decode().strip() == split_key_id(KEY)
    assert KEY.decode() not in out.stdout.decode() + out.stderr.decode()
    short = tmp_path / "short"
    short.write_bytes(b"x" * 31)
    refused = subprocess.run([sys.executable, "-I", str(script), str(short)], capture_output=True, check=False)
    assert refused.returncode == 1 and b"x" * 31 not in refused.stderr


def _leaves(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item)
    else:
        yield value


def test_result_contains_no_dataset_values(tmp_path: Path) -> None:
    result = run(job(tmp_path))
    allowed_keys = {"rows_read", "rows", "train", "validation", "test", "excluded", "groups", "total",
                    "group_overlap", "design_width", "levels_per_categorical", "graph_family_id",
                    "entry_component_type", "split_checksum", "preprocessing_checksum", "config_checksum",
                    "result_checksum"}
    for leaf in _leaves(result):
        if isinstance(leaf, str):
            assert leaf in allowed_keys or (len(leaf) == 64 and all(c in "0123456789abcdef" for c in leaf)), leaf
        else:
            assert isinstance(leaf, int), leaf
    text = json.dumps(result)
    for value in ("gi-0000", "fam-0", "type-", "run-000", "sg-"):
        assert value not in text


def test_deterministic_across_hash_seeds(tmp_path: Path) -> None:
    base = job(tmp_path)
    script = (
        "import sys, json, pickle;"
        "from aegis_nexus.ml_prepare.pipeline import run_prepare;"
        "job = pickle.loads(sys.stdin.buffer.read());"
        "print(run_prepare(job, split_key=b'k'*32, max_rows=50000, timeout_seconds=600)['result_checksum'])"
    )
    import pickle

    payload = pickle.dumps(base)
    seen = set()
    for seed in ("0", "1", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        out = subprocess.run([sys.executable, "-c", script], input=payload, capture_output=True, env=env, check=True)
        seen.add(out.stdout.decode().strip())
    assert len(seen) == 1 and seen == {run(base)["result_checksum"]}
