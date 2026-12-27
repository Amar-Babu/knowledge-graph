from __future__ import annotations

import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import config as config_module
from ..query_engine import answer_once, build_context, retrieve

router = APIRouter()


class QueryBody(BaseModel):
    question: str
    stream: bool = False
    group_ids: list[str] | None = None


def _sse(event: str, data: str) -> bytes:
    payload = "\n".join(f"data: {line}" for line in data.split("\n"))
    return f"event: {event}\n{payload}\n\n".encode()


@router.post("/query")
async def query(body: QueryBody, request: Request):
    graphiti = request.app.state.graphiti
    cfg = config_module.load_config()
    group_ids = body.group_ids or cfg["retrieval"]["group_ids"]

    facts, nodes = await retrieve(
        graphiti,
        body.question,
        group_ids,
        top_k_facts=cfg["retrieval"]["top_k_facts"],
        top_k_nodes=cfg["retrieval"]["top_k_nodes"],
    )
    context, citations = await build_context(graphiti, facts, nodes)

    if not body.stream:
        answer = await answer_once(body.question, context)
        return {"answer": answer, "citations": [c.to_dict() for c in citations]}

    async def event_stream():
        try:
            from ..query_engine import answer_stream

            async for token in answer_stream(body.question, context):
                yield _sse("token", token)
            yield _sse("citations", json.dumps([c.to_dict() for c in citations]))
            yield _sse("done", "{}")
        except Exception as e:  # noqa: BLE001 — surface any generation failure to the client stream
            yield _sse("error", json.dumps({"message": str(e)}))

    return StreamingResponse(event_stream(), media_type="text/event-stream")
