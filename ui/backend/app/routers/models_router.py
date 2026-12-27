from __future__ import annotations

import asyncio
import time

import claude_cli
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class ModelTestBody(BaseModel):
    model: str


@router.post("/models/test")
async def test_model(body: ModelTestBody) -> dict:
    start = time.monotonic()
    try:
        await asyncio.to_thread(claude_cli.run, "Reply with OK.", body.model, timeout=60)
        ok, message = True, "model reachable"
    except claude_cli.LLMError as e:
        ok, message = False, str(e)
    return {"ok": ok, "latency_ms": round((time.monotonic() - start) * 1000, 1), "message": message}
