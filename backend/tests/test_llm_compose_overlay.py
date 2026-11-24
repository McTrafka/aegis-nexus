"""Static checks of compose.llm.yaml: the Ollama overlay must stay isolated (no database)."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
yaml = pytest.importorskip("yaml")


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load((ROOT / "compose.llm.yaml").read_text(encoding="utf-8"))


def test_ollama_is_opt_in_and_internal_only(compose) -> None:
    svc = compose["services"]["ollama"]
    assert svc["profiles"] == ["llm"]
    assert svc["networks"] == ["aegis-internal"]
    assert "ports" not in svc and "expose" not in svc
    assert "networks" not in compose  # network definitions stay in compose.yaml


def test_ollama_image_must_be_supplied_by_the_operator(compose) -> None:
    image = compose["services"]["ollama"]["image"]
    assert image.startswith("${AEGIS_OLLAMA_IMAGE:?")
    assert ":latest" not in image


def test_ollama_is_hardened(compose) -> None:
    svc = compose["services"]["ollama"]
    assert svc["read_only"] is True
    assert svc["user"] == "10001:10001"
    assert svc["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in svc["security_opt"]
    assert "privileged" not in svc
    assert svc["pids_limit"] > 0 and "mem_limit" in svc


def test_weights_are_mounted_read_only(compose) -> None:
    volumes = compose["services"]["ollama"]["volumes"]
    assert len(volumes) == 1
    assert volumes[0].split(":")[1:2] == ["/models"]
    assert ":ro" in volumes[0]
    env = compose["services"]["ollama"]["environment"]
    assert env["OLLAMA_MODELS"] == "/models"
    assert env["OLLAMA_NUM_PARALLEL"] == "1"


def test_api_overlay_keeps_feature_off_by_default_and_talks_to_ollama(compose) -> None:
    env = compose["services"]["api"]["environment"]
    assert env["AEGIS_LLM_DRAFT_ENABLED"] == "${AEGIS_LLM_DRAFT_ENABLED:-false}"
    assert env["AEGIS_LLM_BASE_URL"] == "http://ollama:11434"
    assert set(compose["services"]["api"]) == {"environment"}


def test_default_stack_files_do_not_mention_the_llm_overlay() -> None:
    for name in ("compose.yaml", "compose.backend.yaml"):
        assert "ollama" not in (ROOT / name).read_text(encoding="utf-8").lower()
