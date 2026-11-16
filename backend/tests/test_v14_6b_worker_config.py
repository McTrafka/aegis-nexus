"""V14.6b — static and process-level checks of the prepare worker configuration (no database)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from aegis_nexus import ml_worker
from aegis_nexus.settings import Settings, get_settings

ROOT = Path(__file__).resolve().parents[2]
yaml = pytest.importorskip("yaml")


def worker_compose() -> dict:
    return yaml.safe_load((ROOT / "compose.worker.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def fresh_settings(monkeypatch):
    for name in ("AEGIS_ML_WORKER_ENABLED", "AEGIS_ML_SPLIT_KEY_FILE", "AEGIS_ML_SPLIT_KEY_ID",
                 "AEGIS_ML_WORKER_MAX_ROWS"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


def test_worker_defaults_are_off_and_bounded(fresh_settings) -> None:
    settings = Settings()
    assert settings.ml_worker_enabled is False
    assert settings.ml_worker_max_rows == 50_000
    assert settings.ml_worker_timeout_seconds == 600
    assert settings.ml_worker_lease_seconds == 120
    assert settings.ml_worker_heartbeat_seconds == 30
    assert settings.ml_split_key_file is None


@pytest.mark.parametrize("name,value", [
    ("ml_worker_max_rows", 50_001), ("ml_worker_max_rows", 0),
    ("ml_worker_timeout_seconds", 601), ("ml_worker_timeout_seconds", 5),
])
def test_worker_limits_cannot_be_raised_past_the_benchmark(name, value) -> None:
    with pytest.raises(ValidationError):
        Settings(**{name: value})


def test_split_key_must_exist_and_be_long_enough(tmp_path) -> None:
    with pytest.raises(RuntimeError):
        Settings().ml_split_key()
    with pytest.raises(RuntimeError):
        Settings(ml_split_key_file=tmp_path / "missing").ml_split_key()
    short = tmp_path / "short"
    short.write_bytes(b"x" * 31)
    with pytest.raises(RuntimeError):
        Settings(ml_split_key_file=short).ml_split_key()
    good = tmp_path / "good"
    good.write_bytes(b"k" * 32 + b"\n")
    assert Settings(ml_split_key_file=good).ml_split_key() == b"k" * 32


def test_disabled_worker_exits_zero_without_touching_the_database(fresh_settings) -> None:
    def forbidden(*_args, **_kwargs):
        raise AssertionError("database or network touched while disabled")

    fresh_settings.setattr(ml_worker, "network_isolated", forbidden)
    fresh_settings.setattr("aegis_nexus.database.get_engine", forbidden)
    assert ml_worker.main(["--once"]) == ml_worker.EXIT_DISABLED == 0


def test_worker_refuses_to_start_with_network_egress(fresh_settings) -> None:
    fresh_settings.setenv("AEGIS_ML_WORKER_ENABLED", "true")
    fresh_settings.setattr(ml_worker, "network_isolated", lambda: False)
    fresh_settings.setattr("aegis_nexus.database.get_engine",
                           lambda: (_ for _ in ()).throw(AssertionError("engine created")))
    assert ml_worker.main(["--once"]) == ml_worker.EXIT_NETWORK == 3


def test_worker_refuses_to_start_without_split_key(fresh_settings) -> None:
    fresh_settings.setenv("AEGIS_ML_WORKER_ENABLED", "true")
    fresh_settings.setattr(ml_worker, "network_isolated", lambda: True)
    assert ml_worker.main(["--once"]) == ml_worker.EXIT_CONFIG == 4


def _enabled_worker_with_key(fresh_settings, tmp_path, key_id: str | None, engines: list[str]) -> None:
    """Flag on, a valid 32-byte split key, no egress; get_engine records that it was reached."""
    key = tmp_path / "ml_split_key"
    key.write_bytes(b"k" * 32)
    fresh_settings.setenv("AEGIS_ML_WORKER_ENABLED", "true")
    fresh_settings.setenv("AEGIS_ML_SPLIT_KEY_FILE", str(key))
    if key_id is not None:
        fresh_settings.setenv("AEGIS_ML_SPLIT_KEY_ID", key_id)
    fresh_settings.setattr(ml_worker, "network_isolated", lambda: True)

    class EngineReached(Exception):
        pass

    def get_engine():
        engines.append("created")
        raise EngineReached()

    fresh_settings.setattr("aegis_nexus.database.get_engine", get_engine)
    fresh_settings.setattr(ml_worker, "EngineReached", EngineReached, raising=False)


@pytest.mark.parametrize("case,key_id", [
    ("missing", None),
    ("empty", ""),
    ("invalid: uppercase", "A" * 64),
    ("invalid: too short", "a" * 63),
    ("invalid: not hex", "g" * 64),
    ("invalid: surrounding space", " " + "a" * 63),
    ("mismatching", "0" * 64),
])
def test_worker_fails_closed_on_a_missing_invalid_or_mismatching_key_id(fresh_settings, tmp_path, caplog,
                                                                        case, key_id) -> None:
    """Review PR #45: flag on + bad AEGIS_ML_SPLIT_KEY_ID -> EXIT_CONFIG=4 before any database engine."""
    engines: list[str] = []
    _enabled_worker_with_key(fresh_settings, tmp_path, key_id, engines)
    with caplog.at_level("ERROR", logger="aegis_nexus.ml_worker"):
        assert ml_worker.main(["--once"]) == ml_worker.EXIT_CONFIG == 4, case
    assert engines == [], f"{case}: database engine was created"
    expected = "does not match the split key" if case == "mismatching" else "missing or invalid"
    assert expected in caplog.text, case
    assert "k" * 32 not in caplog.text


def test_worker_starts_with_the_matching_key_id(fresh_settings, tmp_path) -> None:
    from aegis_nexus.ml_prepare.split import split_key_id

    engines: list[str] = []
    _enabled_worker_with_key(fresh_settings, tmp_path, split_key_id(b"k" * 32), engines)
    with pytest.raises(ml_worker.EngineReached):
        ml_worker.main(["--once"])
    assert engines == ["created"]


def test_worker_logs_the_key_id_never_the_key(fresh_settings, tmp_path, caplog) -> None:
    from aegis_nexus.ml_prepare.split import split_key_id

    key = tmp_path / "ml_split_key"
    key.write_bytes(b"k" * 32)
    fresh_settings.setenv("AEGIS_ML_WORKER_ENABLED", "true")
    fresh_settings.setenv("AEGIS_ML_SPLIT_KEY_FILE", str(key))
    fresh_settings.setenv("AEGIS_ML_SPLIT_KEY_ID", split_key_id(b"k" * 32))
    fresh_settings.setattr(ml_worker, "network_isolated", lambda: True)

    class Stop(Exception):
        pass

    def no_engine():
        raise Stop()

    fresh_settings.setattr("aegis_nexus.database.get_engine", no_engine)
    with caplog.at_level("INFO", logger="aegis_nexus.ml_worker"), pytest.raises(Stop):
        ml_worker.main(["--once"])
    assert split_key_id(b"k" * 32) in caplog.text
    assert "k" * 32 not in caplog.text


def test_worker_ready_needs_flag_and_valid_key_id(fresh_settings) -> None:
    assert Settings().ml_worker_ready is False
    assert Settings(ml_worker_enabled=True).ml_worker_ready is False
    assert Settings(ml_worker_enabled=True, ml_split_key_id="A" * 64).ml_worker_ready is False
    assert Settings(ml_worker_enabled=False, ml_split_key_id="a" * 64).ml_worker_ready is False
    assert Settings(ml_worker_enabled=True, ml_split_key_id="a" * 64).ml_worker_ready is True
    assert Settings(ml_split_key_id=" " + "a" * 64).ml_split_key_id_value() is None


def test_network_probe_reports_isolation_when_connections_fail(monkeypatch) -> None:
    def refuse(*_args, **_kwargs):
        raise OSError("unreachable")

    monkeypatch.setattr(ml_worker.socket, "create_connection", refuse)
    assert ml_worker.network_isolated(timeout=0.01) is True


def test_worker_compose_is_isolated_and_limited() -> None:
    document = worker_compose()
    service = document["services"]["ml-worker"]
    assert service["profiles"] == ["worker"]
    assert service["command"] == ["python", "-m", "aegis_nexus.ml_worker"]
    assert service["environment"]["AEGIS_ML_WORKER_ENABLED"] == "${AEGIS_ML_WORKER_ENABLED:-false}"
    assert service["environment"]["AEGIS_DB_USER"] == "aegis_worker"
    assert "ports" not in service and "expose" not in service
    assert service["networks"] == ["aegis-internal"]
    assert document["networks"]["aegis-internal"]["internal"] is True
    assert service["read_only"] is True
    assert service["tmpfs"] == ["/tmp:size=64m,mode=1777"]
    assert service["cap_drop"] == ["ALL"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert service["user"] == "10001:10001"
    assert service["cpus"] == 1.0
    assert service["mem_limit"] == service["memswap_limit"] == "512m"
    assert service["pids_limit"] == 64
    volumes = service["volumes"]
    assert volumes == ["/var/lib/aegis-nexus/ml-quarantine:/var/lib/aegis-nexus/ml-quarantine:ro,z"]
    assert set(service["secrets"]) == {"worker_db_password", "ml_split_key"}


def test_worker_is_not_part_of_the_default_stack() -> None:
    for name in ("compose.yaml", "compose.backend.yaml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "ml_worker" not in text and "ml-worker" not in text
    for installer in ROOT.glob("scripts/install*.sh"):
        assert "compose.worker.yaml" not in installer.read_text(encoding="utf-8")


# ------------------------------------------------------------- C0.8 one flag


FLAG = "${AEGIS_ML_WORKER_ENABLED:-false}"
KEY_ID = "${AEGIS_ML_SPLIT_KEY_ID:-}"


def test_api_and_worker_read_the_same_env_parameter_defaulting_to_off() -> None:
    backend = yaml.safe_load((ROOT / "compose.backend.yaml").read_text(encoding="utf-8"))
    api = backend["services"]["api"]["environment"]
    worker = worker_compose()["services"]["ml-worker"]["environment"]
    assert api["AEGIS_ML_WORKER_ENABLED"] == worker["AEGIS_ML_WORKER_ENABLED"] == FLAG
    assert api["AEGIS_ML_SPLIT_KEY_ID"] == worker["AEGIS_ML_SPLIT_KEY_ID"] == KEY_ID
    # The API gets the ID, never the key (C0.7).
    assert "AEGIS_ML_SPLIT_KEY_FILE" not in api
    assert "ml_split_key" not in backend["services"]["api"].get("secrets", [])
    assert "ml_split_key" not in backend.get("secrets", {})


def test_env_example_keeps_the_worker_off() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "AEGIS_ML_WORKER_ENABLED=false" in lines
    assert "AEGIS_ML_SPLIT_KEY_ID=" in lines


# ------------------------------------------------------- C0.6 shared SELinux label


def test_quarantine_uses_the_shared_selinux_label_rw_for_api_ro_for_worker() -> None:
    backend = yaml.safe_load((ROOT / "compose.backend.yaml").read_text(encoding="utf-8"))
    quarantine = "/var/lib/aegis-nexus/ml-quarantine:/var/lib/aegis-nexus/ml-quarantine"
    api_volumes = backend["services"]["api"]["volumes"]
    assert f"{quarantine}:z" in api_volumes
    assert not any(v.startswith(quarantine) and v != f"{quarantine}:z" for v in api_volumes)
    assert worker_compose()["services"]["ml-worker"]["volumes"] == [f"{quarantine}:ro,z"]
    # Only the quarantine changes label: the import directory and PostgreSQL data stay private (:Z).
    assert "/opt/aegis-nexus/import:/var/lib/aegis-nexus/import:Z" in api_volumes
    base = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    assert base["services"]["postgres"]["volumes"] == ["/var/lib/aegis-nexus/postgres/data:/var/lib/postgresql/data:Z"]


# ------------------------------------------------------- C0.4 graceful drain


def test_sigterm_drains_the_running_job_and_claims_no_new_one(fresh_settings, tmp_path) -> None:
    """--disable sends SIGTERM: the current job ends normally, the loop exits 0 without another claim."""
    import os
    import signal

    from aegis_nexus.ml_prepare.split import split_key_id

    key = tmp_path / "ml_split_key"
    key.write_bytes(b"k" * 32)
    fresh_settings.setenv("AEGIS_ML_WORKER_ENABLED", "true")
    fresh_settings.setenv("AEGIS_ML_SPLIT_KEY_FILE", str(key))
    fresh_settings.setenv("AEGIS_ML_SPLIT_KEY_ID", split_key_id(b"k" * 32))
    fresh_settings.setattr(ml_worker, "network_isolated", lambda: True)

    class Connection:
        def execute(self, *_args, **_kwargs):
            return None

    class Begin:
        def __enter__(self):
            return Connection()

        def __exit__(self, *_exc):
            return False

    class Engine:
        def begin(self):
            return Begin()

    fresh_settings.setattr("aegis_nexus.database.get_engine", lambda: Engine())
    claims: list[str] = []

    def one_job(*_args, **_kwargs):
        claims.append("claim")
        if len(claims) == 1:
            os.kill(os.getpid(), signal.SIGTERM)  # arrives while the job is being prepared
            return "succeeded"
        return None

    fresh_settings.setattr(ml_worker, "run_once", one_job)
    previous = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))
    try:
        assert ml_worker.main([]) == 0
    finally:
        signal.signal(signal.SIGTERM, previous[0])
        signal.signal(signal.SIGINT, previous[1])
    assert claims == ["claim"]


def test_worker_security_description_matches_migration_0012() -> None:
    """Review PR #45: no table/sequence privileges; one leased job only via ml_prep_job_input."""
    doc = ml_worker.__doc__
    assert "SELECT on governance metadata" not in doc
    assert "no privilege on" in doc and "any table or sequence" in doc
    assert "ml_prep_job_input(job_id, lease_token)" in doc
    for function in ("ml_prep_job_claim", "ml_prep_job_heartbeat", "ml_prep_job_complete", "ml_prep_job_fail",
                     "ml_prep_job_reap"):
        assert function in doc
    migration = (ROOT / "migrations" / "0012_external_training_prep_worker.sql").read_text(encoding="utf-8")
    assert "ml_prep_job_input(p_job_id uuid, p_lease_token uuid)" in migration
