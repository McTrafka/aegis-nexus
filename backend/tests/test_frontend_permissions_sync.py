"""frontend/contract/permissions.json must mirror backend RBAC (roles and per-route permissions)."""

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "export_frontend_permissions.py"
TARGET = REPO_ROOT / "frontend" / "contract" / "permissions.json"


@pytest.mark.skipif(not SCRIPT.exists() or not TARGET.parent.exists(), reason="frontend tree is not available")
def test_frontend_permissions_match_backend_rbac() -> None:
    spec = importlib.util.spec_from_file_location("export_frontend_permissions", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = module.build()
    actual = json.loads(TARGET.read_text(encoding="utf-8"))
    assert actual["roles"] == expected["roles"]
    assert actual["operations"] == expected["operations"]
    # Byte-identical with the generator, as `export_frontend_permissions.py --check`
    # (used by install_v14.sh) requires.
    assert TARGET.read_text(encoding="utf-8") == module.encoded(expected)
