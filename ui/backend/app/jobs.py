"""In-memory background job tracker.

MVP scope: single process, no persistence across restarts. Good enough for
a local dev tool where jobs (backups) are
kicked off and polled within one running session of the backend.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Literal

JobStatus = Literal["pending", "running", "done", "error"]

_jobs: dict[str, dict[str, Any]] = {}
_lock = asyncio.Lock()

MAX_LOG_LINES = 500


def create_job() -> str:
    job_id = str(uuid.uuid4())
    _jobs[job_id] = {
        "id": job_id,
        "status": "pending",
        "progress": None,
        "log": [],
        "result": None,
    }
    return job_id


def get_job(job_id: str) -> dict[str, Any] | None:
    job = _jobs.get(job_id)
    return dict(job) if job is not None else None


def set_status(job_id: str, status: JobStatus) -> None:
    if job_id in _jobs:
        _jobs[job_id]["status"] = status


def set_progress(job_id: str, progress: str) -> None:
    if job_id in _jobs:
        _jobs[job_id]["progress"] = progress


def append_log(job_id: str, line: str) -> None:
    job = _jobs.get(job_id)
    if job is None:
        return
    job["log"].append(line)
    if len(job["log"]) > MAX_LOG_LINES:
        job["log"] = job["log"][-MAX_LOG_LINES:]


def set_result(job_id: str, result: Any) -> None:
    if job_id in _jobs:
        _jobs[job_id]["result"] = result


def run_in_background(job_id: str, coro) -> None:
    async def runner():
        set_status(job_id, "running")
        try:
            result = await coro
            set_result(job_id, result)
            set_status(job_id, "done")
        except Exception as e:  # noqa: BLE001 — surface any failure to the job record
            append_log(job_id, f"ERROR: {e}")
            set_status(job_id, "error")

    asyncio.create_task(runner())
