from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .. import jobs

router = APIRouter()


@router.get("/jobs/{job_id}")
async def get_job(job_id: str) -> dict:
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"job {job_id} not found")
    return job
