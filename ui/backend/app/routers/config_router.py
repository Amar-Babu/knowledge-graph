from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from .. import config as config_module

router = APIRouter()


@router.get("/config")
async def get_config() -> dict[str, Any]:
    return config_module.get_public_config()


@router.put("/config")
async def put_config(partial: dict[str, Any]) -> dict[str, Any]:
    config_module.update_config(partial)
    return config_module.get_public_config()
