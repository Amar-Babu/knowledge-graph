"""Core RAG pipeline: retrieve facts/entities from Graphiti, build a cited context,
answer with the configured Claude model through the CLI.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from graphiti_core import Graphiti
from graphiti_core.nodes import EntityNode
from graphiti_core.search.search_config_recipes import NODE_HYBRID_SEARCH_RRF
from graphiti_core.search.search_filters import SearchFilters
import claude_cli

from . import config as config_module
from .prompts import DEFAULT_SYSTEM_PROMPT
from .vault_links import vault_file_url


@dataclass
class Citation:
    tag: str
    uuid: str
    fact: str
    category: str | None
    valid_at: str | None
    invalid_at: str | None
    usage_count: int
    file_ref: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "uuid": self.uuid,
            "fact": self.fact,
            "category": self.category,
            "valid_at": self.valid_at,
            "invalid_at": self.invalid_at,
            "usage_count": self.usage_count,
            "file_ref": self.file_ref,
            "vault_file_url": vault_file_url(self.file_ref),
        }


async def retrieve(
    graphiti: Graphiti,
    question: str,
    group_ids: list[str] | None,
    top_k_facts: int,
    top_k_nodes: int,
) -> tuple[list[Any], list[Any]]:
    facts = await graphiti.search(question, group_ids=group_ids, num_results=top_k_facts)

    node_results = await graphiti.search_(
        query=question,
        config=NODE_HYBRID_SEARCH_RRF,
        group_ids=group_ids,
        search_filter=SearchFilters(),
    )
    nodes = (node_results.nodes or [])[:top_k_nodes]
    return facts, nodes


async def build_context(
    graphiti: Graphiti, facts: list[Any], nodes: list[Any],
) -> tuple[str, list[Citation]]:
    blocks: list[str] = []
    citations: list[Citation] = []
    tag_index = 1

    # file_ref lives on entities, not facts — HARVEST_ENTITY_TYPES defines
    # it, edge types don't (see facts_router.get_fact's identical fallback).
    # Batch-fetch every source/target entity referenced by this result set
    # in one query rather than one lookup per citation.
    entity_uuids = {
        uuid
        for edge in facts
        for uuid in (edge.source_node_uuid, edge.target_node_uuid)
        if uuid
    }
    file_ref_by_uuid: dict[str, str | None] = {}
    if entity_uuids:
        entity_nodes = await EntityNode.get_by_uuids(graphiti.driver, list(entity_uuids))
        for n in entity_nodes:
            file_ref_by_uuid[n.uuid] = (n.attributes or {}).get("file_ref")

    for edge in facts:
        tag = f"F{tag_index}"
        tag_index += 1
        edge_attrs = edge.attributes or {}
        category = edge_attrs.get("category")
        blocks.append(f"[{tag}] ({category or 'fact'}) {edge.fact}")
        file_ref = (
            edge_attrs.get("file_ref")
            or file_ref_by_uuid.get(edge.source_node_uuid)
            or file_ref_by_uuid.get(edge.target_node_uuid)
        )
        citations.append(
            Citation(
                tag=tag,
                uuid=edge.uuid,
                fact=edge.fact,
                category=category,
                valid_at=edge.valid_at.isoformat() if edge.valid_at else None,
                invalid_at=edge.invalid_at.isoformat() if edge.invalid_at else None,
                usage_count=int(edge_attrs.get("usage_count") or 0),
                file_ref=file_ref,
            )
        )

    for node in nodes:
        tag = f"F{tag_index}"
        tag_index += 1
        labels = ", ".join(node.labels) if getattr(node, "labels", None) else "entity"
        blocks.append(f"[{tag}] ({labels}) {node.name}: {node.summary}")

    return "\n".join(blocks) if blocks else "(no context retrieved)", citations


def _request(question: str, context: str) -> tuple[str, str, str]:
    """Return (model, system prompt, user prompt)."""
    pre_prompt, _ = config_module.get_pre_prompt()
    model = config_module.load_config()["model"]
    return model, pre_prompt or DEFAULT_SYSTEM_PROMPT, f"Retrieved context:\n{context}\n\nQuestion: {question}"


async def answer_once(question: str, context: str) -> str:
    model, system, prompt = _request(question, context)
    return await asyncio.to_thread(claude_cli.run, prompt, model, system)


async def answer_stream(question: str, context: str) -> AsyncIterator[str]:
    model, system, prompt = _request(question, context)
    cmd = claude_cli.command(model, system)
    cmd[cmd.index("--output-format") + 1] = "stream-json"
    proc = await asyncio.create_subprocess_exec(
        *cmd, "--verbose", "--include-partial-messages",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env=claude_cli.subscription_env(), cwd=tempfile.gettempdir(), limit=2**24,
    )
    try:
        proc.stdin.write(prompt.encode())
        await proc.stdin.drain()
        proc.stdin.close()
        finished = False
        async for line in proc.stdout:
            message = json.loads(line)
            if message.get("type") == "result":
                if message.get("is_error"):
                    raise claude_cli.LLMError(f"{model}: {message.get('result') or message.get('subtype')}")
                finished = True
            delta = (message.get("event") or {}).get("delta") or {}
            if delta.get("type") == "text_delta":
                yield delta["text"]
        if not finished:
            raise claude_cli.LLMError(f"{model}: claude exited without a result")
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()
