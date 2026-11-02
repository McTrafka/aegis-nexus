import pytest

from aegis_nexus.model_lifecycle import require_if_match
from aegis_nexus.problem import ProblemException
from aegis_nexus.routers.infrastructure import ModelValidationReport, ModelVersionCreate


def test_if_match_accepts_current_or_wildcard() -> None:
    require_if_match('"current"', '"current"')
    require_if_match('"old", "current"', '"current"')
    require_if_match("*", '"current"')


def test_if_match_is_required() -> None:
    with pytest.raises(ProblemException) as caught:
        require_if_match(None, '"current"')
    assert caught.value.status == 428
    assert caught.value.code == "resource.precondition_required"


def test_stale_if_match_is_a_version_conflict() -> None:
    with pytest.raises(ProblemException) as caught:
        require_if_match('"stale"', '"current"')
    assert caught.value.status == 409
    assert caught.value.code == "resource.version_conflict"
    assert caught.value.extra == {"current_etag": '"current"'}


def test_lifecycle_contract_models() -> None:
    version = ModelVersionCreate()
    report = ModelValidationReport(
        status="valid",
        model_id="00000000-0000-0000-0000-000000000001",
        counts={"components": 1},
        issues=[],
    )
    assert version.name is None
    assert report.status == "valid"
