"""V14.6b external dataset preparation worker: ``python -m aegis_nexus.ml_worker``.

Runs only ``prepare`` jobs (design docs/v14_6b/V14_6B_DESIGN.md): claim a job
with a lease, keep it alive with a heartbeat, recompute the checksum chain,
split, preprocess and account for every row, then report aggregates and
checksums. It never trains a model, never writes ml_training_run and never
writes the quarantine.

* With ``AEGIS_ML_WORKER_ENABLED=false`` (the default) it exits with code 0
  before any database or file access.
* It refuses to start (exit code 3) when it can reach the internet.
* The database role is ``aegis_worker``: SELECT on governance metadata and the
  SECURITY DEFINER lease functions of migration 0012, no table DML.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import resource
import signal
import socket
import sys
import threading
import time
from types import FrameType
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from aegis_nexus.external_dataset_profiling import resolve_quarantined_path
from aegis_nexus.external_training import json_document, policy_snapshot, training_blockers
from aegis_nexus.ml_prepare.errors import PrepareFailure
from aegis_nexus.ml_prepare.pipeline import PinnedChecksums, PrepJobInput, run_prepare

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

    def __init__(self, engine: Engine, job_id: UUID, token: UUID, *, every: int, lease: int) -> None:
        super().__init__(daemon=True, name="aegis-worker-heartbeat")
        self.engine, self.job_id, self.token, self.every, self.lease = engine, job_id, token, every, lease
        self.stop = threading.Event()
        self.lost = threading.Event()

    def run(self) -> None:
        while not self.stop.wait(self.every):
            try:
                with self.engine.begin() as connection:
                    alive = connection.execute(
                        text("SELECT ml_prep_job_heartbeat(:id, :token, :lease)"),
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


def load_job_input(connection: Connection, job_id: UUID, quarantine_root: Path) -> PrepJobInput:
    """Pinned checksums from the job and the current state, read as aegis_worker."""
    job = connection.execute(
        text(
            """
            SELECT j.id, j.organization_id, j.dataset_version_id, j.mapping_id, j.mapping_checksum,
                   j.profile_checksum, j.policy_snapshot_checksum, j.asset_sha256, j.config_checksum,
                   m.status::text AS mapping_status, m.mapping_checksum AS current_mapping_checksum,
                   m.mapping_document, d.row_count, a.sha256 AS current_asset_sha256, a.storage_key,
                   a.asset_format::text AS asset_format, p.checksum AS current_profile_checksum
              FROM ml_training_prep_job j
              JOIN ml_feature_mapping m ON m.id = j.mapping_id
              JOIN ml_external_dataset_version d ON d.id = j.dataset_version_id
              JOIN ml_dataset_asset a ON a.id = d.asset_id
              JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
             WHERE j.id = :id AND j.status = 'running'
            """
        ),
        {"id": job_id},
    ).mappings().one()
    columns = connection.execute(
        text("SELECT normalized_name FROM ml_dataset_column WHERE dataset_version_id = :id ORDER BY ordinal_no"),
        {"id": job["dataset_version_id"]},
    ).scalars().all()
    blockers = training_blockers(connection, job["dataset_version_id"], job["organization_id"], worker=True)
    _, current_snapshot = policy_snapshot(
        connection, job["dataset_version_id"], job["organization_id"], worker=True,
    )
    return PrepJobInput(
        job_id=job["id"],
        organization_id=job["organization_id"],
        mapping_id=job["mapping_id"],
        mapping_status=job["mapping_status"],
        blockers=tuple(blockers),
        row_count=int(job["row_count"] or 0),
        asset_format=job["asset_format"],
        path=resolve_quarantined_path(quarantine_root, job["storage_key"]),
        profile_columns=tuple(columns),
        mapping_document=json_document(job["mapping_document"]),
        pinned=PinnedChecksums(
            mapping=_strip(job["mapping_checksum"]), profile=_strip(job["profile_checksum"]),
            policy_snapshot=_strip(job["policy_snapshot_checksum"]), asset=_strip(job["asset_sha256"]),
        ),
        current=PinnedChecksums(
            mapping=_strip(job["current_mapping_checksum"]), profile=_strip(job["current_profile_checksum"]),
            policy_snapshot=current_snapshot, asset=_strip(job["current_asset_sha256"]),
        ),
        config_checksum=_strip(job["config_checksum"]),
    )


def _fail(engine: Engine, job_id: UUID, token: UUID, code: str) -> str | None:
    with engine.begin() as connection:
        return connection.execute(
            text("SELECT ml_prep_job_fail(:id, :token, :code)"), {"id": job_id, "token": token, "code": code},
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
            job = load_job_input(connection, job_id, settings.ml_dataset_quarantine_root)
        result = run_prepare(
            job, split_key=split_key, max_rows=settings.ml_worker_max_rows,
            timeout_seconds=settings.ml_worker_timeout_seconds,
        )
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
    while True:
        _touch_health()
        with engine.begin() as connection:
            connection.execute(text("SELECT ml_prep_job_reap()"))
        status = run_once(engine, settings, worker_id=worker_id, split_key=split_key)
        if once:
            return 0
        if status is None:
            time.sleep(settings.ml_worker_poll_seconds)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
