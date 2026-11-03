import json
from pathlib import Path

import aegis_nexus
from aegis_nexus.main import app


def test_frozen_openapi_contract_matches_runtime() -> None:
    snapshot = Path(aegis_nexus.__file__).with_name("openapi-v1.0.json")
    expected = json.loads(snapshot.read_text(encoding="utf-8"))
    assert app.openapi() == expected
