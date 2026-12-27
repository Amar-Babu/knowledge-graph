from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from graphiti_core.edges import EntityEdge
from graphiti_core.errors import EdgeNotFoundError, NodeNotFoundError
from graphiti_core.nodes import EntityNode, EpisodicNode

from ..vault_links import vault_file_url

router = APIRouter()


@router.get("/facts/{uuid}")
async def get_fact(uuid: str, request: Request) -> dict:
    graphiti = request.app.state.graphiti
    driver = graphiti.driver

    try:
        edge = await EntityEdge.get_by_uuid(driver, uuid)
    except EdgeNotFoundError:
        raise HTTPException(status_code=404, detail=f"fact {uuid} not found") from None

    async def entity_summary(node_uuid: str) -> tuple[dict | None, str | None]:
        try:
            node = await EntityNode.get_by_uuid(driver, node_uuid)
        except NodeNotFoundError:
            return None, None
        return {"name": node.name, "summary": node.summary}, (node.attributes or {}).get("file_ref")

    source_entity, source_file_ref = await entity_summary(edge.source_node_uuid)
    target_entity, target_file_ref = await entity_summary(edge.target_node_uuid)

    episodes: list[dict] = []
    if edge.episodes:
        episode_nodes = await EpisodicNode.get_by_uuids(driver, edge.episodes)
        for ep in episode_nodes:
            snippet = ep.content[:400] + ("..." if len(ep.content) > 400 else "")
            episodes.append({"uuid": ep.uuid, "name": ep.name, "content_snippet": snippet})

    attrs = edge.attributes or {}
    # file_ref lives on entities, not facts — HARVEST_ENTITY_TYPES defines it,
    # edge types don't. Prefer the source entity's, fall back to the target's.
    file_ref = attrs.get("file_ref") or source_file_ref or target_file_ref
    return {
        "uuid": edge.uuid,
        "fact": edge.fact,
        "name": edge.name,
        "category": attrs.get("category"),
        "pinned": bool(attrs.get("pinned", False)),
        "valid_at": edge.valid_at.isoformat() if edge.valid_at else None,
        "invalid_at": edge.invalid_at.isoformat() if edge.invalid_at else None,
        "usage_count": int(attrs.get("usage_count") or 0),
        "source_entity": source_entity,
        "target_entity": target_entity,
        "episodes": episodes,
        "file_ref": file_ref,
        "vault_file_url": vault_file_url(file_ref),
    }
