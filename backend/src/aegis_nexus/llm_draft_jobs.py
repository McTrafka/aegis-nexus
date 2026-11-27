"""In-process job queue for the experimental LLM draft.

A draft takes about 77 s on a 7B model, so the HTTP request only enqueues a job and the client
polls its status. Jobs live in memory only (no database schema change): they are lost on a
restart and are not shared between worker processes. Run a single API worker when the feature
is enabled. The input text is never stored here: it is handed to the worker and dropped.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
import threading
import time
from typing import Any
from uuid import UUID, uuid4


class QueueFull(Exception):
    """Raised when too many drafts are waiting or running."""


@dataclass
class DraftJob:
    id: UUID
    organization_id: UUID
    user_id: UUID
    input_chars: int
    status: str = "queued"  # queued | running | succeeded | failed
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    accepted_import_ids: set[UUID] = field(default_factory=set)
    _finished_monotonic: float | None = None


Runner = Callable[[DraftJob], None]


class DraftJobQueue:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._jobs: dict[UUID, DraftJob] = {}
        self._pending: deque[tuple[DraftJob, Runner]] = deque()
        self._worker: threading.Thread | None = None

    # -- submission and lookup
    def submit(
        self,
        *,
        organization_id: UUID,
        user_id: UUID,
        input_chars: int,
        runner: Runner,
        max_active: int,
        ttl_seconds: int,
    ) -> DraftJob:
        with self._lock:
            self._purge(ttl_seconds)
            active = sum(1 for job in self._jobs.values() if job.status in {"queued", "running"})
            if active >= max_active:
                raise QueueFull
            job = DraftJob(
                id=uuid4(), organization_id=organization_id, user_id=user_id, input_chars=input_chars
            )
            self._jobs[job.id] = job
            self._pending.append((job, runner))
            self._ensure_worker()
            self._wake.notify()
            return job

    def get(self, job_id: UUID, *, organization_id: UUID, user_id: UUID) -> DraftJob | None:
        """A job is visible only to the user who created it."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None or job.organization_id != organization_id or job.user_id != user_id:
            return None
        return job

    def known_ids(self) -> set[UUID]:
        with self._lock:
            return set(self._jobs)

    def reset(self) -> None:
        with self._lock:
            self._jobs.clear()
            self._pending.clear()

    # -- worker
    def _ensure_worker(self) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._loop, name="llm-draft-worker", daemon=True)
            self._worker.start()

    def _loop(self) -> None:
        while True:
            with self._lock:
                while not self._pending:
                    self._wake.wait()
                job, runner = self._pending.popleft()
                job.status = "running"
                job.started_at = datetime.now(UTC)
            try:
                runner(job)
            except Exception:  # noqa: BLE001 - the worker must survive any job failure
                with self._lock:
                    if job.status == "running":
                        job.status = "failed"
                        job.error = {"code": "llm_draft.internal_error", "detail": "The draft job failed"}
            finally:
                with self._lock:
                    job.finished_at = datetime.now(UTC)
                    job._finished_monotonic = time.monotonic()

    def _purge(self, ttl_seconds: int) -> None:
        now = time.monotonic()
        expired = [
            key
            for key, job in self._jobs.items()
            if job._finished_monotonic is not None and now - job._finished_monotonic > ttl_seconds
        ]
        for key in expired:
            del self._jobs[key]

    # -- state transitions used by runners
    def finish(self, job: DraftJob, *, result: dict[str, Any] | None, error: dict[str, Any] | None) -> None:
        with self._lock:
            job.result = result
            job.error = error
            job.status = "succeeded" if error is None else "failed"


QUEUE = DraftJobQueue()


class SingleWorkerError(RuntimeError):
    """Raised when another API process already owns the draft queue."""


_lock_handle: Any = None


def acquire_single_worker_lock(path: Any) -> None:
    """Hold an exclusive advisory lock for the life of this process.

    Jobs live in the memory of one process, so a second API worker would answer status
    requests for jobs it has never seen. With the feature enabled, a second process
    therefore refuses to start instead of failing at random later. The lock is released by
    the operating system when the process exits. Idempotent within one process.
    """
    global _lock_handle
    if _lock_handle is not None:
        return
    import fcntl
    from pathlib import Path

    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handle = target.open("a+")
    except OSError as exc:
        raise SingleWorkerError(f"LLM draft lock file {target} is not writable: {exc}") from exc
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        raise SingleWorkerError(
            "The LLM draft feature is enabled and another API process already runs it. "
            "Run a single API worker while AEGIS_LLM_DRAFT_ENABLED=true."
        ) from exc
    _lock_handle = handle


def release_single_worker_lock() -> None:
    """Release the lock (tests only; the OS does it on process exit)."""
    global _lock_handle
    if _lock_handle is not None:
        _lock_handle.close()
        _lock_handle = None
