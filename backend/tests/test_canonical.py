"""AEGIS-CANON-1 golden vectors (V14.6a). Expected digests are fixed constants.

All values are synthetic. Changing any expected digest is a breaking change of
every stored provenance, policy snapshot and mapping checksum.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from uuid import UUID

import pytest

from aegis_nexus import canonical as c


AB = "ab" * 32
VERSION = "11111111-1111-4111-8111-111111111111"


def test_v1_empty_object_with_test_domain() -> None:
    assert c.canonical_bytes({}) == b"{}"
    assert c.digest("aegis.test.v1", {}) == "c540a4f691bcbfc6c4b193e44e1e02503ba7b458fcccd7ef0dbbbb63b7ab270f"


def test_v2_asset_sha256_is_unchanged_plain_sha256() -> None:
    content = b"component_ref,zone\ncmp-01,core\n"
    assert hashlib.sha256(content).hexdigest() == "44cebc964de1b0856c6d648468196d8d4a5c5368d1375b3c2638bc14f2464457"


PROVENANCE = {
    "contains_personal_data": False,
    "dataset_version_id": UUID(VERSION),
    "lawful_basis": "no_personal_data",
    "license_or_terms": "Internal synthetic test data",
    "permitted_purposes": frozenset({"model_validation", "model_training"}),
    "recorded_at": datetime(2026, 11, 10, 14, 0, tzinfo=timezone(timedelta(hours=5))),
    "recorded_by": UUID("44444444-4444-4444-8444-444444444440"),
    "retention_until": date(2027, 12, 31),
    "source_owner": "Synthetic Risk Office",
    "source_uri": None,
}


def test_v3_provenance_checksum() -> None:
    assert c.canonical_bytes(PROVENANCE).decode() == (
        '{"contains_personal_data":false,"dataset_version_id":"11111111-1111-4111-8111-111111111111",'
        '"lawful_basis":"no_personal_data","license_or_terms":"Internal synthetic test data",'
        '"permitted_purposes":["model_training","model_validation"],"recorded_at":"2026-11-10T09:00:00.000000Z",'
        '"recorded_by":"44444444-4444-4444-8444-444444444440","retention_until":"2027-12-31",'
        '"source_owner":"Synthetic Risk Office","source_uri":null}'
    )
    assert c.digest(c.PROVENANCE_DOMAIN, PROVENANCE) == (
        "66855352f41922b8d151e6bc0c1ebabcfd097b1e1cbd4557ccaa891404f250b6"
    )


def test_v4_policy_snapshot_checksum() -> None:
    snapshot = {
        "approval_ids": frozenset({"33333333-3333-4333-8333-333333333332", "33333333-3333-4333-8333-333333333331"}),
        "approvers": frozenset({"44444444-4444-4444-8444-444444444442", "44444444-4444-4444-8444-444444444441"}),
        "blockers": frozenset(),
        "dataset_version_id": VERSION,
        "detector_ruleset": "aegis-detectors-2026.11",
        "false_positive_overrides": [],
        "profile_checksum": AB,
        "provenance_checksum": "66855352f41922b8d151e6bc0c1ebabcfd097b1e1cbd4557ccaa891404f250b6",
        "review_submission_id": "22222222-2222-4222-8222-222222222222",
        "rule_version": "v14.6a-1",
        "version_status": "approved",
    }
    assert c.digest(c.POLICY_SNAPSHOT_DOMAIN, snapshot) == (
        "f1118d26785fb782538de4796e5040ff19b2b4835a6b59ef071c59897be29961"
    )


DESIGN_MAPPING = """{"dataset_version_id":"11111111-1111-4111-8111-111111111111","feature_schema_version":"ext-fs-1",
"profile_checksum":"abababababababababababababababababababababababababababababababab",
"target":{"column":"incident","kind":"binary","positive_label":"1"},
"split":{"strategy":"group_time","group_column":"component_ref","time_column":"observed_at","embargo_seconds":86400,
"fractions":{"train":0.70,"validation":0.15,"test":0.15},"min_rows":{"train":200,"validation":50,"test":50},
"min_positive":{"train":20,"validation":5,"test":5}},
"columns":[{"ordinal_no":0,"source_name":"component_ref","role":"group","feature_type":null,"transform":null},
{"ordinal_no":1,"source_name":"zone","role":"feature","feature_type":"categorical","transform":{"max_categories":20,"min_frequency":5,"missing":"category"}},
{"ordinal_no":2,"source_name":"load_ratio","role":"feature","feature_type":"numeric","transform":{"missing":"median","outliers":"winsorize","scale":"zscore","winsor_lower":0.005,"winsor_upper":0.995}},
{"ordinal_no":3,"source_name":"observed_at","role":"time","feature_type":"datetime","transform":null},
{"ordinal_no":4,"source_name":"incident","role":"target","feature_type":null,"transform":null}]}"""


def test_v5_design_mapping_vector_is_key_order_independent() -> None:
    document = json.loads(DESIGN_MAPPING, parse_float=Decimal)
    expected = "6011eae602c40569731242c72ca62c03d8e8ec059d45861ced5304d444c4c977"
    assert c.digest(c.FEATURE_MAPPING_DOMAIN, document) == expected
    reordered = dict(reversed(list(document.items())))
    assert c.digest(c.FEATURE_MAPPING_DOMAIN, reordered) == expected


def test_v5b_v14_6a_mapping_document_shape() -> None:
    document = {
        "columns": [
            {"column": "component_ref", "feature_type": None, "role": "group", "transform": None},
            {"column": "zone", "feature_type": "categorical", "role": "feature",
             "transform": {"kind": "categorical", "max_categories": 10, "min_frequency": 1, "missing": "category"}},
            {"column": "load_level", "feature_type": "numeric", "role": "feature",
             "transform": {"kind": "numeric", "missing": "median", "outliers": "none", "scale": "zscore"}},
            {"column": "incident", "feature_type": None, "role": "target", "transform": None},
        ],
        "dataset_version_id": VERSION,
        "feature_schema_version": "ext-fs-1",
        "profile_checksum": AB,
        "split": {"dedup": "none", "embargo_seconds": 0,
                  "fractions_percent": {"test": 15, "train": 70, "validation": 15}, "justification": None,
                  "min_positive": {"test": 1, "train": 3, "validation": 1},
                  "min_rows": {"test": 3, "train": 10, "validation": 3}, "strategy": "group"},
        "target": {"column": "incident", "kind": "binary", "positive_label": "1"},
    }
    assert c.digest(c.FEATURE_MAPPING_DOMAIN, document) == (
        "a768bfa2c4ab45bcb77af96dbefb649977c7eab91ef4cb3d8679fed127e9798a"
    )


def test_v6_keyed_group_token() -> None:
    assert c.keyed("aegis.ml.group_token.v1", bytes(range(32)), "cmp-01") == (
        "417a4e53bb141699dd4628df039ba0d836dbd80a51dbcc732895a2a227970e20"
    )
    with pytest.raises(c.CanonError):
        c.keyed("aegis.ml.group_token.v1", b"short", "cmp-01")


def test_v7_numbers_are_plain_and_normalised() -> None:
    values = [Decimal("1.50"), Decimal("-0.0"), Decimal("1E+3"), Decimal("0.000120"), Decimal("-12.340"), 7, -0]
    assert c.canonical_bytes(values) == b"[1.5,0,1000,0.00012,-12.34,7,0]"


def test_v8_nfc_and_sorted_keys() -> None:
    assert c.canonical_bytes({"é": "Café", "a": True, "b": None}).decode() == (
        '{"a":true,"b":null,"é":"Café"}'
    )


def test_v9_string_escapes() -> None:
    assert c.canonical_bytes("tab\tquote\"back\\ctl\x01 кир").decode() == '"tab\\tquote\\"back\\\\ctl\\u0001 кир"'


def test_v10_v11_time_and_uuid() -> None:
    moment = datetime(2026, 11, 10, 16, 32, 5, tzinfo=timezone(timedelta(hours=5)))
    assert c.canonical_bytes(moment) == b'"2026-11-10T11:32:05.000000Z"'
    assert c.canonical_bytes(UUID("AAAAAAAA-BBBB-4CCC-8DDD-EEEEEEEEEEEE")) == b'"aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"'


@pytest.mark.parametrize(
    "value",
    [
        Decimal("NaN"),
        Decimal("Infinity"),
        1.5,
        datetime(2026, 1, 1),
        {"é": 1, "é": 2},
        {1: "non-string key"},
        "\ud800",
        object(),
    ],
)
def test_e_invalid_values_are_rejected(value) -> None:
    with pytest.raises(c.CanonError):
        c.canonical_bytes(value)


def test_domain_separation() -> None:
    assert c.digest(c.PROVENANCE_DOMAIN, {}) != c.digest(c.FEATURE_MAPPING_DOMAIN, {})
    with pytest.raises(c.CanonError):
        c.digest("bad\x00domain", {})
    assert len({c.PROVENANCE_DOMAIN, c.POLICY_SNAPSHOT_DOMAIN, c.FEATURE_MAPPING_DOMAIN, c.MAPPING_ETAG_DOMAIN}) == 4
