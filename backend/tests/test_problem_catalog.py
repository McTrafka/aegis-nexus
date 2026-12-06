"""frontend/src/i18n/problemCatalog.json must list every code/detail the backend can send.

The SPA translates server errors by ``code`` and by the exact English ``detail``
(frontend/src/i18n/messages/problems.ts). When a new ``ProblemException`` code or detail text is
added in the backend, this test fails until the catalog is regenerated
(``python scripts/export_problem_catalog.py``); the vitest suite then fails until the new texts are
translated.
"""

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "export_problem_catalog.py"
TARGET = REPO_ROOT / "frontend" / "src" / "i18n" / "problemCatalog.json"


def _module():
    spec = importlib.util.spec_from_file_location("export_problem_catalog", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.skipif(not SCRIPT.exists() or not TARGET.parent.exists(), reason="frontend tree is not available")
def test_problem_catalog_matches_backend_sources() -> None:
    module = _module()
    expected = module.build()
    actual = json.loads(TARGET.read_text(encoding="utf-8"))
    missing_codes = sorted(set(expected["codes"]) - set(actual["codes"]))
    assert not missing_codes, f"codes missing from problemCatalog.json: {missing_codes}"
    for code, entry in expected["codes"].items():
        committed = actual["codes"][code]
        new_details = sorted(
            (set(entry["details"]) | set(entry.get("detail_patterns", [])))
            - (set(committed["details"]) | set(committed.get("detail_patterns", [])))
        )
        assert not new_details, f"{code}: details missing from problemCatalog.json: {new_details}"
    assert actual == expected, "problemCatalog.json is stale: run python scripts/export_problem_catalog.py"
    # Byte-identical with the generator, as `export_problem_catalog.py --check` requires.
    assert TARGET.read_text(encoding="utf-8") == module.encoded(expected)


@pytest.mark.skipif(not SCRIPT.exists(), reason="scripts are not available")
def test_catalog_extractor_resolves_helpers_and_f_strings() -> None:
    catalog = _module().build()
    codes = catalog["codes"]
    # helper call sites: not_found(kind), _problem(status, code, title, detail), _state(code, ...)
    assert "ml.dataset.asset_not_found" in codes
    assert "ml.dataset.validation_job_not_found" in codes
    assert "ml.prep_job.not_found" in codes
    assert "ml.external_mapping.not_found" in codes
    # direct calls and middleware responses
    assert "run.not_found" in codes
    assert "import.too_large" in codes
    # f-string details are patterns, not literals; non-literal details are flagged dynamic
    assert codes["import.empty_file"]["detail_patterns"] == ["{} is empty"]
    assert codes["ml.training_rejected"]["dynamic_detail"] is True
    # every code has a title and either a literal detail, a pattern or the dynamic flag
    for code, entry in codes.items():
        assert entry["title"], code
        assert entry["details"] or entry.get("detail_patterns") or entry.get("dynamic_detail"), code
    assert catalog["dynamic_codes"] == []
