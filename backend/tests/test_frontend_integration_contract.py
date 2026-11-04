from aegis_nexus.main import app


def test_frontend_catalog_routes_are_readable() -> None:
    paths = app.openapi()["paths"]
    for path in (
        "/api/v1/scenarios",
        "/api/v1/parameter-sets",
        "/api/v1/control-sets",
    ):
        assert "get" in paths[path]


def test_run_contract_exposes_execution_mode() -> None:
    schema = app.openapi()["components"]["schemas"]["RunRead"]
    assert "mode" in schema["properties"]
    assert "mode" in schema["required"]


def test_frontend_core_routes_exist() -> None:
    paths = app.openapi()["paths"]
    for path in (
        "/api/v1/health/ready",
        "/api/v1/models",
        "/api/v1/simulation-runs",
        "/api/v1/ml-capabilities",
        "/api/v1/ml/datasets",
        "/api/v1/ml/models",
    ):
        assert path in paths
