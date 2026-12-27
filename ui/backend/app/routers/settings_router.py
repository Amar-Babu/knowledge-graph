from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from .. import config as config_module

router = APIRouter()


class PrePromptBody(BaseModel):
    value: str


@router.get("/settings/pre-prompt")
async def get_pre_prompt() -> dict:
    value, is_default = config_module.get_pre_prompt()
    return {"value": value, "is_default": is_default}


@router.put("/settings/pre-prompt")
async def put_pre_prompt(body: PrePromptBody) -> dict:
    value, is_default = config_module.set_pre_prompt(body.value)
    return {"value": value, "is_default": is_default}


@router.post("/settings/pre-prompt/reset")
async def reset_pre_prompt() -> dict:
    value, is_default = config_module.reset_pre_prompt()
    return {"value": value, "is_default": is_default}
