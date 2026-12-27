from __future__ import annotations

from fastapi import APIRouter, Request

from .. import config as config_module
from ..docker_status import get_container_status

router = APIRouter()


@router.get("/health")
async def health(request: Request) -> dict:
    container = await get_container_status()
    cfg = config_module.load_config()

    graphiti = getattr(request.app.state, "graphiti", None)
    neo4j_ok = container["running"] and graphiti is not None

    return {
        "status": "ok" if neo4j_ok else "degraded",
        "neo4j": neo4j_ok,
        "model": cfg["model"],
    }
