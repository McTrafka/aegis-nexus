"""V14.6b external dataset preparation worker: ``python -m aegis_nexus.ml_worker``.

Runs ``prepare`` jobs (design docs/v14_6b/V14_6B_DESIGN.md): claim a job
with a lease, keep it alive with a heartbeat, recompute the checksum chain,
split, preprocess and account for every row, then report aggregates and
checksums. Issue #93: with ``AEGIS_ML_EXTERNAL_TRAINING_ENABLED=true`` it also
runs experimental training runs of the holder of ``experimental_ml``
(docs/experimental_training/DESIGN.md) through the ``ml_train_job_*`` functions;
the result is ``experimental_external``. It never writes the quarantine.

* With ``AEGIS_ML_WORKER_ENABLED=false`` (the default) it exits with code 0
  before any database or file access.
* It refuses to start (exit code 3) when it can reach the internet.
* It fails closed (exit code 4, before a database engine is created) without a
  valid split key, or when ``AEGIS_ML_SPLIT_KEY_ID`` is missing, is not 64
  lowercase hex characters, or differs from the ID computed from the split key
  secret. Every job recomputes the ID again (config check, ``checksum_drift.config``).
* SIGTERM/SIGINT drain it: the running job finishes, no further job is
  claimed, and the process exits with code 0.
* The database role is ``aegis_worker`` (migration 0012): it has no privilege on
  any table or sequence. It can only EXECUTE six SECURITY DEFINER functions with a
  fixed search_path: ``ml_prep_job_claim``, ``ml_prep_job_heartbeat``,
  ``ml_prep_job_input``, ``ml_prep_job_complete``, ``ml_prep_job_fail`` and
  ``ml_prep_job_reap``. The governance metadata of one leased job reaches it only
  through ``ml_prep_job_input(job_id, lease_token)``.
"""

from __future__ import annotations

from decimal import Decimal
import json
import logging
import os
from pathlib import Path
import resource
import signal
import socket
import sys
import threading
from types import FrameType
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from aegis_nexus.external_dataset_profiling import resolve_quarantined_path
from aegis_nexus.external_training import json_document, policy_snapshot_from_input
from aegis_nexus.ml_prepare.errors import PrepareFailure
from aegis_nexus.ml_prepare.pipeline import PinnedChecksums, PrepJobInput, run_prepare
from aegis_nexus.ml_prepare.train import TrainJobInput, run_training
from aegis_nexus.ml_prepare.split import split_key_id

LOG = logging.getLogger("aegis_nexus.ml_worker")
HEALTH_FILE = Path("/tmp/aegis-worker.alive")
EXIT_DISABLED = 0
EXIT_NETWORK = 3
EXIT_CONFIG = 4
# Public addresses that must be unreachable from the worker container.
_PROBES = (("1.1.1.1", 443), ("8.8.8.8", 53))


def network_isolated(timeout: float = 2.0) -> bool:
    for host, port in _PROBES:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return False
        except OSError:
            continue
    return True


def _touch_health() -> None:
    try:
        HEALTH_FILE.touch()
    except OSError:
        pass


class _Timeout(Exception):
    pass


def _on_alarm(_signum: int, _frame: FrameType | None) -> None:
    raise _Timeout()


class _Heartbeat(threading.Thread):
    """Extends the lease; on a failed extension the job result is discarded."""

    def __init__(self, engine: Engine, job_id: UUID, token: UUID, *, every: int, lease: int,
                 function: str = "ml_prep_job_heartbeat") -> None:
        super().__init__(daemon=True, name="aegis-worker-heartbeat")
        self.engine, self.job_id, self.token, self.every, self.lease = engine, job_id, token, every, lease
        self.function = function
        self.stop = threading.Event()
        self.lost = threading.Event()

    def run(self) -> None:
        while not self.stop.wait(self.every):
            try:
                with self.engine.begin() as connection:
                    alive = connection.execute(
                        text(f"SELECT {self.function}(:id, :token, :lease)"),
                        {"id": self.job_id, "token": self.token, "lease": self.lease},
                    ).scalar_one()
            except Exception:  # noqa: BLE001 - a broken heartbeat means the lease is not guaranteed
                alive = False
            if not alive:
                self.lost.set()
                return
            _touch_health()


def _strip(value: Any) -> str:
    return str(value).strip()


class LeaseLost(Exception):
    """The job input is no longer available to this lease (expired, cancelled or taken over)."""


def load_job_input(connection: Connection, job_id: UUID, lease_token: UUID, quarantine_root: Path) -> PrepJobInput:
    """Job input through ml_prep_job_input only: aegis_worker has no privilege on any table."""
    document = connection.execute(
        text("SELECT ml_prep_job_input(:id, :token)"), {"id": job_id, "token": lease_token},
    ).scalar_one()
    if document is None:
        raise LeaseLost(str(job_id))
    return _prep_input(json_document(document), quarantine_root)


def _prep_input(doc: dict[str, Any], quarantine_root: Path) -> PrepJobInput:
    version_id = UUID(doc["dataset_version_id"])
    policy = doc["policy"]
    _, current_snapshot = policy_snapshot_from_input(version_id, policy)
    pinned, current = doc["pinned"], doc["current"]
    return PrepJobInput(
        job_id=UUID(doc["job_id"]),
        organization_id=UUID(doc["organization_id"]),
        mapping_id=UUID(doc["mapping_id"]),
        mapping_status=doc["mapping_status"],
        blockers=tuple(policy.get("blockers") or ()),
        row_count=int(doc.get("row_count") or 0),
        asset_format=doc["asset_format"],
        path=resolve_quarantined_path(quarantine_root, doc["storage_key"]),
        profile_columns=tuple(doc.get("profile_columns") or ()),
        mapping_document=json_document(doc["mapping_document"]),
        pinned=PinnedChecksums(
            mapping=_strip(pinned["mapping"]), profile=_strip(pinned["profile"]),
            policy_snapshot=_strip(pinned["policy_snapshot"]), asset=_strip(pinned["asset"]),
        ),
        current=PinnedChecksums(
            mapping=_strip(current["mapping"]), profile=_strip(current["profile"]),
            policy_snapshot=current_snapshot, asset=_strip(current["asset"]),
        ),
        config_checksum=_strip(pinned["config"]),
    )


def load_train_input(connection: Connection, run_id: UUID, lease_token: UUID, quarantine_root: Path) -> TrainJobInput:
    """Run input through ml_train_job_input only (issue #93); no table privilege is involved."""
    document = connection.execute(
        text("SELECT ml_train_job_input(:id, :token)"), {"id": run_id, "token": lease_token},
    ).scalar_one()
    if document is None:
        raise LeaseLost(str(run_id))
    doc = json_document(document)
    hyperparameters = json_document(doc["hyperparameters"])
    return TrainJobInput(
        run_id=UUID(doc["run_id"]), prep=_prep_input(doc, quarantine_root), target_kind=doc["target_kind"],
        prep_result=json_document(doc["prep_result"]), config=json_document(doc["config"]),
        config_checksum=_strip(doc["pinned"]["training_config"]), seed=int(doc["seed"]),
        alpha=Decimal(str(hyperparameters["alpha"])),
    )


def _fail(engine: Engine, job_id: UUID, token: UUID, code: str, function: str = "ml_prep_job_fail") -> str | None:
    with engine.begin() as connection:
        return connection.execute(
            text(f"SELECT {function}(:id, :token, :code)"), {"id": job_id, "token": token, "code": code},
        ).scalar_one()


def run_once(engine: Engine, settings: Any, *, worker_id: str, split_key: bytes) -> str | None:
    """Claim and run at most one prepare job. Returns the final status, 'lost' or None."""
    with engine.begin() as connection:
        claimed = connection.execute(
            text("SELECT job_id, lease_token FROM ml_prep_job_claim(:worker, :lease)"),
            {"worker": worker_id, "lease": settings.ml_worker_lease_seconds},
        ).one_or_none()
    if claimed is None:
        return None
    job_id, token = claimed
    heartbeat = _Heartbeat(engine, job_id, token, every=settings.ml_worker_heartbeat_seconds,
                           lease=settings.ml_worker_lease_seconds)
    heartbeat.start()
    previous = signal.signal(signal.SIGALRM, _on_alarm)
    signal.alarm(settings.ml_worker_timeout_seconds)
    code: str | None = None
    result: dict[str, Any] | None = None
    try:
        with engine.connect() as connection:
            job = load_job_input(connection, job_id, token, settings.ml_dataset_quarantine_root)
        result = run_prepare(
            job, split_key=split_key, max_rows=settings.ml_worker_max_rows,
            timeout_seconds=settings.ml_worker_timeout_seconds,
        )
    except LeaseLost:
        heartbeat.lost.set()
    except PrepareFailure as failure:
        code = failure.code
    except _Timeout:
        code = "limits.timeout"
    except MemoryError:
        code = "limits.memory"
    except Exception:  # noqa: BLE001 - unknown errors fail closed without details
        LOG.exception("prepare job %s failed unexpectedly", job_id)
        code = "internal_error"
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
        heartbeat.stop.set()
        heartbeat.join(timeout=5)
    if heartbeat.lost.is_set():
        LOG.warning("lease of prepare job %s was lost; result discarded", job_id)
        return "lost"
    if code is not None:
        status = _fail(engine, job_id, token, code)
        LOG.info("prepare job %s -> %s (%s)", job_id, status, code)
        return status or "lost"
    with engine.begin() as connection:
        accepted = connection.execute(
            text("SELECT ml_prep_job_complete(:id, :token, CAST(:result AS jsonb), :checksum)"),
            {"id": job_id, "token": token, "result": json.dumps(result), "checksum": result["result_checksum"]},
        ).scalar_one()
    LOG.info("prepare job %s -> %s", job_id, "succeeded" if accepted else "lost")
    return "succeeded" if accepted else "lost"


def run_training_once(engine: Engine, settings: Any, *, worker_id: str, split_key: bytes) -> str | None:
    """Claim and run at most one experimental training run (issue #93). Returns the final status, 'lost' or None."""
    with engine.begin() as connection:
        claimed = connection.execute(
            text("SELECT run_id, lease_token FROM ml_train_job_claim(:worker, :lease)"),
            {"worker": worker_id, "lease": settings.ml_worker_lease_seconds},
        ).one_or_none()
    if claimed is None:
        return None
    run_id, token = claimed
    heartbeat = _Heartbeat(engine, run_id, token, every=settings.ml_worker_heartbeat_seconds,
                           lease=settings.ml_worker_lease_seconds, function="ml_train_job_heartbeat")
    heartbeat.start()
    previous = signal.signal(signal.SIGALRM, _on_alarm)
    signal.alarm(settings.ml_worker_timeout_seconds)
    code: str | None = None
    result: dict[str, Any] | None = None
    try:
        with engine.connect() as connection:
            job = load_train_input(connection, run_id, token, settings.ml_dataset_quarantine_root)
        result = run_training(job, split_key=split_key, max_rows=settings.ml_worker_max_rows,
                              timeout_seconds=settings.ml_worker_timeout_seconds)
    except LeaseLost:
        heartbeat.lost.set()
    except PrepareFailure as failure:
        code = failure.code
    except _Timeout:
        code = "limits.timeout"
    except MemoryError:
        code = "limits.memory"
    except Exception:  # noqa: BLE001 - unknown errors fail closed without details
        LOG.exception("training run %s failed unexpectedly", run_id)
        code = "internal_error"
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
        heartbeat.stop.set()
        heartbeat.join(timeout=5)
    if heartbeat.lost.is_set():
        LOG.warning("lease of training run %s was lost; result discarded", run_id)
        return "lost"
    if code is not None:
        status = _fail(engine, run_id, token, code, function="ml_train_job_fail")
        LOG.info("training run %s -> %s (%s)", run_id, status, code)
        return status or "lost"
    from aegis_nexus import canonical

    with engine.begin() as connection:
        status = connection.execute(
            text("SELECT ml_train_job_complete(:id, :token, CAST(:result AS jsonb), :checksum)"),
            {"id": run_id, "token": token, "result": canonical.canonical_bytes(result).decode("utf-8"),
             "checksum": result["result_checksum"]},
        ).scalar_one()
    LOG.info("training run %s -> %s", run_id, status or "lost")
    return status or "lost"


def install_drain_handlers() -> threading.Event:
    """SIGTERM/SIGINT ask for a graceful drain (Stage 2C, v14_6b_worker_activate.sh --disable).

    The job being prepared runs to its end (bounded by the job timeout and the
    lease); afterwards the loop exits with code 0 without claiming another job,
    so queued jobs stay queued (or were cancelled by the operator beforehand).
    """
    stopping = threading.Event()

    def request_drain(signum: int, _frame: FrameType | None) -> None:
        if not stopping.is_set():
            LOG.info("signal %s: finishing the current job, claiming no new one", signum)
        stopping.set()

    signal.signal(signal.SIGTERM, request_drain)
    signal.signal(signal.SIGINT, request_drain)
    return stopping


def _limit_memory(mebibytes: int) -> None:
    """Turn container OOM kills into a reportable MemoryError (limits.memory)."""
    limit = mebibytes * 1024 * 1024
    try:
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (ValueError, OSError):
        LOG.warning("address-space limit could not be set")


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from aegis_nexus.settings import get_settings

    settings = get_settings()
    if not settings.ml_worker_enabled:
        LOG.info("AEGIS_ML_WORKER_ENABLED is false: the prepare worker is disabled")
        return EXIT_DISABLED
    if not network_isolated():
        LOG.error("the worker can reach the internet; refusing to start")
        return EXIT_NETWORK
    try:
        split_key = settings.ml_split_key()
    except RuntimeError as error:
        LOG.error("%s", error)
        return EXIT_CONFIG
    key_id = split_key_id(split_key)
    # Fail closed: the configured ID must be present, valid and equal to the ID of the
    # key this worker holds (the API pins the same configured ID in every job config).
    configured_id = settings.ml_split_key_id_value()
    if configured_id is None:
        LOG.error("AEGIS_ML_SPLIT_KEY_ID is missing or invalid (64 lowercase hex); refusing to start")
        return EXIT_CONFIG
    if configured_id != key_id:
        LOG.error("AEGIS_ML_SPLIT_KEY_ID does not match the split key; refusing to start")
        return EXIT_CONFIG
    # The ID is not secret: it is logged so that operators can compare it with the API's.
    LOG.info("split key id %s", key_id)
    # Optional: an address-space cap below the container limit turns OOM kills into
    # a reported limits.memory. Off by default (virtual size exceeds RSS); the
    # container memory limit stays authoritative and an OOM kill ends as lease_expired.
    address_space = int(os.environ.get("AEGIS_ML_WORKER_ADDRESS_SPACE_MIB", "0"))
    if address_space > 0:
        _limit_memory(address_space)

    from aegis_nexus.database import get_engine

    engine = get_engine()
    worker_id = f"{socket.gethostname()}:{os.getpid()}"[:128]
    once = bool(argv and "--once" in argv)
    stopping = install_drain_handlers()
    while not stopping.is_set():
        _touch_health()
        with engine.begin() as connection:
            connection.execute(text("SELECT ml_prep_job_reap()"))
            if settings.ml_external_training_enabled:
                connection.execute(text("SELECT ml_train_job_reap()"))
        if stopping.is_set():  # a drain request arrived during the reap: claim nothing
            break
        status = run_once(engine, settings, worker_id=worker_id, split_key=split_key)
        if status is None and settings.ml_external_training_enabled and not stopping.is_set():
            status = run_training_once(engine, settings, worker_id=worker_id, split_key=split_key)
        if once:
            return 0
        if status is None:
            stopping.wait(settings.ml_worker_poll_seconds)
    LOG.info("prepare worker drained: no new job is claimed; exiting")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
