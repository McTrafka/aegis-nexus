"""V14.6a mapping policy (pure unit tests on profile metadata, no database)."""

from uuid import UUID

import pytest

from aegis_nexus.external_training import build_document, mapping_checksum


VERSION = UUID("11111111-1111-4111-8111-111111111111")


def column(ordinal: int, name: str, inferred: str, training_class: str = "none", *, distinct: int = 5,
           codes: set[str] | None = None) -> tuple[str, dict]:
    return name, {
        "ordinal_no": ordinal, "source_name": name, "normalized_name": name, "inferred_type": inferred,
        "training_class": training_class, "distinct": distinct, "distinct_capped": False,
        "codes": set(codes or ()),
    }


def context(**changes) -> dict:
    columns = dict([
        column(0, "component_ref", "string"),
        column(1, "zone", "string", codes={"quality.missing_partial"}),
        column(2, "load_level", "number", codes={"quality.out_of_range"}),
        column(3, "contact_email", "string", "personal"),
        column(4, "incident", "integer", distinct=2),
        column(5, "incident_copy", "integer", "leakage", distinct=2),
        column(6, "api_key", "string", "secret"),
        column(7, "batch", "string", codes={"quality.constant_column"}),
        column(8, "observed_on", "date"),
    ])
    base = {"columns": columns, "target": "incident", "profile_checksum": "ab" * 32,
            "dataset_codes": set(), "leakage_open": True}
    base.update(changes)
    return base


NUMERIC = {"kind": "numeric", "missing": "median", "scale": "zscore", "outliers": "clip"}
CATEGORICAL = {"kind": "categorical", "missing": "category", "max_categories": 10, "min_frequency": 1}


def payload(**changes) -> dict:
    base = {
        "feature_schema_version": "ext-fs-1",
        "target": {"column": "incident", "kind": "binary", "positive_label": "1"},
        "split": {"strategy": "group_time", "fractions_percent": {"train": 70, "validation": 15, "test": 15},
                  "embargo_seconds": 3600, "min_rows": {"train": 10, "validation": 3, "test": 3},
                  "min_positive": {"train": 3, "validation": 1, "test": 1}, "dedup": "none",
                  "justification": None},
        "columns": [
            {"column": "batch", "role": "ignore", "feature_type": None, "transform": None},
            {"column": "zone", "role": "feature", "feature_type": "categorical", "transform": CATEGORICAL},
            {"column": "load_level", "role": "feature", "feature_type": "numeric", "transform": NUMERIC},
            {"column": "contact_email", "role": "identifier", "feature_type": None, "transform": None},
            {"column": "incident", "role": "target", "feature_type": None, "transform": None},
            {"column": "incident_copy", "role": "ignore", "feature_type": None, "transform": None},
            {"column": "api_key", "role": "ignore", "feature_type": None, "transform": None},
            {"column": "component_ref", "role": "group", "feature_type": None, "transform": None},
            {"column": "observed_on", "role": "time", "feature_type": "datetime", "transform": None},
        ],
    }
    base.update(changes)
    return base


def replace(entries: list[dict], name: str, **entry) -> list[dict]:
    return [({"column": name, "feature_type": None, "transform": None, **entry} if item["column"] == name else item)
            for item in entries]


def codes_for(document_payload: dict, ctx: dict | None = None) -> set[str]:
    return {item["code"] for item in build_document(document_payload, ctx or context(), VERSION)[1]}


def test_valid_mapping_is_canonical_and_ordered_by_profile() -> None:
    document, violations = build_document(payload(), context(), VERSION)
    assert violations == []
    assert [entry["column"] for entry in document["columns"]] == [
        "component_ref", "zone", "load_level", "contact_email", "incident", "incident_copy",
        "api_key", "batch", "observed_on",
    ]
    assert document["dataset_version_id"] == str(VERSION)
    shuffled = payload(columns=list(reversed(payload()["columns"])))
    assert mapping_checksum(build_document(shuffled, context(), VERSION)[0]) == mapping_checksum(document)


@pytest.mark.parametrize(
    ("name", "role", "feature_type", "transform"),
    [
        ("api_key", "identifier", None, None),
        ("api_key", "group", None, None),
        ("api_key", "feature", "categorical", CATEGORICAL),
        ("contact_email", "feature", "categorical", CATEGORICAL),
        ("contact_email", "time", "datetime", None),
        ("incident_copy", "feature", "numeric", NUMERIC),
    ],
)
def test_sensitive_columns_are_restricted(name, role, feature_type, transform) -> None:
    entries = replace(payload()["columns"], name, role=role, feature_type=feature_type, transform=transform)
    assert "mapping.sensitive_column_role" in codes_for(payload(columns=entries))


def test_sensitive_target_is_refused() -> None:
    ctx = context()
    ctx["columns"]["incident"]["training_class"] = "personal"
    assert "mapping.sensitive_column_role" in codes_for(payload(), ctx)


def test_verified_false_positive_unlocks_the_column() -> None:
    ctx = context()
    ctx["columns"]["contact_email"]["training_class"] = "none"
    entries = replace(payload()["columns"], "contact_email", role="feature", feature_type="categorical",
                      transform=CATEGORICAL)
    assert codes_for(payload(columns=entries), ctx) == set()


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda p: {**p, "columns": [*p["columns"], {"column": "ghost", "role": "ignore"}]}, "mapping.column_unknown"),
        (lambda p: {**p, "columns": [*p["columns"], p["columns"][0]]}, "mapping.column_duplicate"),
        (lambda p: {**p, "columns": p["columns"][1:]}, "mapping.column_missing"),
        (lambda p: {**p, "target": {**p["target"], "column": "zone"}}, "mapping.target_mismatch"),
        (lambda p: {**p, "columns": replace(p["columns"], "batch", role="target")}, "mapping.target_count"),
        (lambda p: {**p, "columns": replace(p["columns"], "batch", role="group")}, "mapping.group_count"),
        (lambda p: {**p, "columns": replace(p["columns"], "zone", role="feature", feature_type="numeric",
                                            transform=NUMERIC)}, "mapping.type_incompatible"),
        (lambda p: {**p, "columns": replace(p["columns"], "zone", role="feature", feature_type="categorical",
                                            transform=NUMERIC)}, "mapping.transform_mismatch"),
        (lambda p: {**p, "columns": replace(p["columns"], "batch", role="feature", feature_type="categorical",
                                            transform=CATEGORICAL)}, "mapping.quality_column_unusable"),
        (lambda p: {**p, "columns": replace(p["columns"], "load_level", role="feature", feature_type="numeric",
                                            transform={**NUMERIC, "outliers": "none"})},
         "mapping.outlier_strategy_required"),
        (lambda p: {**p, "columns": replace(p["columns"], "observed_on", role="time", feature_type="numeric")},
         "mapping.feature_type_required"),
        (lambda p: {**p, "columns": replace(p["columns"], "contact_email", role="identifier",
                                            feature_type="categorical")}, "mapping.feature_type_not_allowed"),
        (lambda p: {**p, "split": {**p["split"], "fractions_percent": {"train": 96, "validation": 2, "test": 2}}},
         "mapping.split_fractions"),
        (lambda p: {**p, "split": {**p["split"], "strategy": "group", "embargo_seconds": 60}},
         "mapping.split_embargo_invalid"),
        (lambda p: {**p, "split": {**p["split"], "strategy": "random_stratified", "embargo_seconds": 0,
                                   "justification": "No group or time structure exists in this data"}},
         "mapping.split_strategy_not_allowed"),
        (lambda p: {**p, "split": {**p["split"], "justification": "Justification is only for random splits"}},
         "mapping.split_justification_not_allowed"),
    ],
)
def test_policy_violations(change, code) -> None:
    assert code in codes_for(change(payload()))


def test_feature_limit_is_32() -> None:
    names = [f"f{i:02d}" for i in range(33)]
    columns = dict(column(i, name, "number") for i, name in enumerate(names))
    columns.update(dict([column(40, "incident", "integer", distinct=2)]))
    ctx = context(columns=columns)
    entries = [{"column": name, "role": "feature", "feature_type": "numeric", "transform": NUMERIC} for name in names]
    entries.append({"column": "incident", "role": "target", "feature_type": None, "transform": None})
    split = {**payload()["split"], "strategy": "random_stratified", "embargo_seconds": 0,
             "justification": "Synthetic matrix without group or time columns"}
    assert "mapping.feature_count" in codes_for(payload(columns=entries, split=split), {**ctx, "leakage_open": False})
    assert codes_for(payload(columns=[*entries[1:]], split=split), {
        **ctx, "leakage_open": False, "columns": {k: v for k, v in columns.items() if k != "f00"}}) == set()


def test_target_must_be_profiled_and_binary() -> None:
    assert "policy.target_not_profiled" in codes_for(payload(), context(target=None))
    ctx = context()
    ctx["columns"]["incident"]["distinct"] = 3
    assert "mapping.target_not_binary" in codes_for(payload(), ctx)


def test_duplicates_need_identifier_or_dedup() -> None:
    entries = replace(payload()["columns"], "contact_email", role="ignore")
    ctx = context(dataset_codes={"quality.duplicate_rows"})
    assert "mapping.dedup_required" in codes_for(payload(columns=entries), ctx)
    split = {**payload()["split"], "dedup": "exact"}
    assert "mapping.dedup_required" not in codes_for(payload(columns=entries, split=split), ctx)


# --- continuous (regression) targets, migration 0010 ---


def continuous_payload(**changes) -> dict:
    base = {
        "target": {"column": "score", "kind": "continuous", "positive_label": None},
        "split": {**payload()["split"], "min_positive": None},
        "columns": [*replace(payload()["columns"], "incident", role="ignore"),
                    {"column": "score", "role": "target", "feature_type": None, "transform": None}],
    }
    base.update(changes)
    return payload(**base)


def continuous_context(**changes) -> dict:
    ctx = context(target="score")
    ctx["columns"].update(dict([column(9, "score", "number", distinct=500)]))
    ctx.update(changes)
    return ctx


def test_continuous_numeric_target_is_valid() -> None:
    document, violations = build_document(continuous_payload(), continuous_context(), VERSION)
    assert violations == []
    assert document["target"] == {"column": "score", "kind": "continuous", "positive_label": None}


def test_continuous_target_requires_numeric_and_more_than_two_values() -> None:
    ctx = continuous_context()
    ctx["columns"]["score"]["inferred_type"] = "string"
    assert "mapping.target_type_incompatible" in codes_for(continuous_payload(), ctx)
    ctx = continuous_context()
    ctx["columns"]["score"]["distinct"] = 2
    assert "mapping.target_not_continuous" in codes_for(continuous_payload(), ctx)


def test_binary_target_on_a_number_column_is_incompatible() -> None:
    ctx = continuous_context()
    binary = continuous_payload(target={"column": "score", "kind": "binary", "positive_label": "1"},
                                split=payload()["split"])
    assert "mapping.target_type_incompatible" in codes_for(binary, ctx)


def test_min_positive_matches_target_kind() -> None:
    with_positive = continuous_payload(split=payload()["split"])
    assert "mapping.split_min_positive_not_allowed" in codes_for(with_positive, continuous_context())
    without_positive = payload(split={**payload()["split"], "min_positive": None})
    assert "mapping.split_min_positive_required" in codes_for(without_positive)


def test_excessive_missing_ratio_is_refused_for_features_and_target() -> None:
    ctx = context()
    ctx["columns"]["load_level"]["missing_ratio"] = 0.6
    assert "mapping.missing_ratio_excessive" in codes_for(payload(), ctx)
    ctx = context()
    ctx["columns"]["contact_email"]["missing_ratio"] = 0.9  # identifier: allowed
    assert "mapping.missing_ratio_excessive" not in codes_for(payload(), ctx)
