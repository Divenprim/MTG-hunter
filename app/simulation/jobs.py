"""Small in-process queue for simulation runs.

Deep rules simulations must not occupy an HTTP request.  This queue keeps the
runtime dependency-free and gives the API stable run ids.  Completed results
are deliberately bounded; durable history can be layered on the same public
snapshots later without changing the engine contract.
"""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .manager import EngineManager, default_manager
from .models import SimulationRequest
from .history import SimulationHistory, default_history


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SimulationJob:
    id: str
    engine: str
    request: dict[str, Any]
    deck_id: str | None
    deck_name: str | None
    status: str = "queued"
    created_at: str = field(default_factory=_now)
    started_at: str | None = None
    finished_at: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    future: Future | None = field(default=None, repr=False)

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "engine": self.engine,
            "request": self.request,
            "deck_id": self.deck_id,
            "deck_name": self.deck_name,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "result": self.result,
            "error": self.error,
            # A running external process needs cooperative cancellation from
            # its adapter.  Until that protocol lands, only queued work can be
            # cancelled and the API says so instead of pretending otherwise.
            "cancellable": self.status == "queued",
        }


class SimulationJobManager:
    def __init__(
        self,
        engines: EngineManager | None = None,
        max_workers: int = 1,
        retain: int = 100,
        history: SimulationHistory | Callable[[], SimulationHistory] | None = None,
    ):
        self.engines = engines or default_manager()
        self.retain = max(1, int(retain))
        self.history = history
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, int(max_workers)), thread_name_prefix="mtgh-sim"
        )
        self._jobs: dict[str, SimulationJob] = {}
        self._lock = threading.RLock()

    def submit(
        self,
        engine: str,
        deck: dict[str, Any],
        request: SimulationRequest,
    ) -> dict[str, Any]:
        # Fail before accepting work when the id is wrong.  An unknown engine
        # is a request error, not a background failure discovered later.
        self.engines.get(engine)
        job = SimulationJob(
            id=uuid.uuid4().hex,
            engine=engine,
            request=request.dump(),
            deck_id=str(deck.get("id")) if deck.get("id") is not None else None,
            deck_name=deck.get("name"),
        )
        with self._lock:
            self._jobs[job.id] = job
            self._trim()
            job.future = self._pool.submit(self._run, job.id, deck, request)
            return job.snapshot()

    def _run(
        self, job_id: str, deck: dict[str, Any], request: SimulationRequest
    ) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if job.status == "cancelled":
                return
            job.status = "running"
            job.started_at = _now()
        try:
            result = self.engines.run(job.engine, deck, request)
            if result.get("error"):
                raise RuntimeError(str(result["error"]))
        except Exception as exc:  # noqa: BLE001 - job failure belongs in its snapshot
            with self._lock:
                job.status = "failed"
                job.error = str(exc)
                job.finished_at = _now()
                snapshot = job.snapshot()
            self._record(snapshot, deck)
            return
        with self._lock:
            job.status = "completed"
            job.result = result
            job.finished_at = _now()
            snapshot = job.snapshot()
        self._record(snapshot, deck)

    def _record(self, run: dict[str, Any], deck: dict[str, Any]) -> None:
        if self.history is None:
            return
        try:
            history = self.history() if callable(self.history) else self.history
            history.record(run, deck)
        except Exception:  # History must never turn a completed simulation into a failure.
            return

    def get(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            try:
                return self._jobs[job_id].snapshot()
            except KeyError as exc:
                raise KeyError("unknown simulation run: " + job_id) from exc

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            try:
                job = self._jobs[job_id]
            except KeyError as exc:
                raise KeyError("unknown simulation run: " + job_id) from exc
            if job.status != "queued" or not job.future or not job.future.cancel():
                return job.snapshot()
            job.status = "cancelled"
            job.finished_at = _now()
            return job.snapshot()

    def wait(self, job_id: str, timeout: float | None = None) -> dict[str, Any]:
        with self._lock:
            job = self._jobs[job_id]
            future = job.future
        if future:
            future.result(timeout=timeout)
        return self.get(job_id)

    def _trim(self) -> None:
        finished = [
            job for job in self._jobs.values()
            if job.status in {"completed", "failed", "cancelled"}
        ]
        finished.sort(key=lambda job: job.finished_at or job.created_at)
        while len(self._jobs) > self.retain and finished:
            self._jobs.pop(finished.pop(0).id, None)

    def close(self) -> None:
        self._pool.shutdown(wait=True, cancel_futures=True)


_DEFAULT_JOBS = SimulationJobManager(history=default_history)


def default_jobs() -> SimulationJobManager:
    return _DEFAULT_JOBS
