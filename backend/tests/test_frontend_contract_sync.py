"""Frontend must be built against exactly the OpenAPI document the backend serves.

The frontend contract path is taken from the ``gen:api`` script in frontend/package.json.
Skipped when the frontend tree is not available (for example, inside the backend image).
"""

import json
import re
from pathlib import Path

import pytest

from aegis_nexus.main import app

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND = REPO_ROOT / "frontend"


def _frontend_contract_path() -> Path:
    package = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))
    script = package["scripts"]["gen:api"]
    match = re.search(r"(contract/\S+\.json)", script)
    assert match, f"gen:api does not reference a contract file: {script}"
    return FRONTEND / match.group(1)


@pytest.mark.skipif(not (FRONTEND / "package.json").exists(), reason="frontend tree is not available")
def test_frontend_contract_matches_runtime_openapi() -> None:
    path = _frontend_contract_path()
    assert path.exists(), f"frontend contract file is missing: {path}"
    frontend_contract = json.loads(path.read_text(encoding="utf-8"))
    runtime = app.openapi()
    assert frontend_contract["info"]["version"] == runtime["info"]["version"], (
        "frontend targets a different API version; copy the backend snapshot into frontend/contract "
        "and run `npm run gen:api`"
    )
    assert frontend_contract == runtime, "frontend contract differs from the runtime OpenAPI document"
