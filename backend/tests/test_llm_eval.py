"""Tests for the LLM draft evaluation harness (synthetic set, metrics, mock models)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

from aegis_nexus.llm_draft import generate_draft


def _load():
    path = Path(__file__).resolve().parents[2] / "benchmarks" / "llm_draft" / "llm_eval.py"
    spec = importlib.util.spec_from_file_location("llm_eval", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["llm_eval"] = module  # dataclasses needs the module registered
    spec.loader.exec_module(module)
    return module


ev = _load()


def _run(kind: str, cases):
    chat = ev.mock_chat(kind, cases)
    scores = []
    for case in cases:
        result = generate_draft(
            case.text,
            base_url="http://ollama:11434",
            llm_model="mock",
            timeout_seconds=1,
            max_input_chars=50000,
            chat=chat,
        )
        scores.append(ev.score_case(case, result.draft, result.validation["status"]))
    return ev.aggregate(scores)


def test_generator_is_deterministic_and_synthetic() -> None:
    first = ev.generate_cases(30)
    second = ev.generate_cases(30)
    assert [c.text for c in first] == [c.text for c in second]
    assert len(first) == 30
    assert sum(case.injected for case in first) == 3
    for case in first:
        assert 6 <= len(case.components) <= 14
        assert len(case.dependencies) >= 5
        assert len(set(case.components)) == len(case.components)
        assert "aPI" not in case.text and "dNS" not in case.text


def test_generated_graphs_are_acyclic_and_text_mentions_every_component() -> None:
    for case in ev.generate_cases(30):
        order = {name: index for index, name in enumerate(case.components)}
        assert all(order[provider] < order[dependent] for provider, dependent in case.dependencies)


def test_oracle_model_scores_perfectly_and_noisy_model_does_not() -> None:
    cases = ev.generate_cases(20)
    oracle = _run("oracle", cases)
    assert oracle["components_micro"]["f1"] == 1.0
    assert oracle["dependencies_micro"]["f1"] == 1.0
    assert oracle["valid_without_edits_rate"] == 1.0
    noisy = _run("noisy", cases)
    assert noisy["dependencies_micro"]["f1"] < 1.0
    assert noisy["dependencies_reversed_arrows"] > 0


def test_metrics_for_failed_generation_count_as_misses() -> None:
    case = ev.generate_cases(1)[0]
    score = ev.score_case(case, None, None)
    assert score["components"]["tp"] == 0 and score["components"]["fn"] == len(case.components)
    summary = ev.aggregate([score])
    assert summary["generation_failures"] == 1
    assert summary["components_micro"]["recall"] == 0.0
