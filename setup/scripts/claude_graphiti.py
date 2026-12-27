#!/usr/bin/env python3
"""graphiti-core clients that need no API key: Claude via the CLI, embeddings computed locally."""

from __future__ import annotations

import asyncio
import functools
import os
from pathlib import Path

from graphiti_core.cross_encoder.client import CrossEncoderClient
from graphiti_core.embedder.client import EmbedderClient
from graphiti_core.llm_client.client import LLMClient
from graphiti_core.llm_client.config import LLMConfig
from graphiti_core.llm_client.errors import RateLimitError

import claude_cli

DEFAULT_EMBEDDING_MODEL = "mixedbread-ai/mxbai-embed-large-v1"


class ClaudeCodeClient(LLMClient):
    def __init__(self, model: str | None = None, small_model: str | None = None):
        model = model or os.environ.get("MODEL_NAME", claude_cli.DEFAULT_MODEL)
        small_model = small_model or os.environ.get("SMALL_MODEL_NAME", model)
        super().__init__(LLMConfig(model=model, small_model=small_model), cache=False)

    async def _generate_response(self, messages, response_model=None, max_tokens=0, model_size=None):
        # The CLI has no output-token flag, so max_tokens is not forwarded.
        model = self.small_model if getattr(model_size, "value", None) == "small" else self.model
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        prompt = "\n\n".join(m.content for m in messages if m.role != "system")
        schema = response_model.model_json_schema() if response_model is not None else None
        try:
            out = await asyncio.to_thread(
                claude_cli.run, prompt, model, system or "You extract structured data.", schema)
        except claude_cli.LLMError as e:
            if "rate limit" in str(e).lower() or "usage limit" in str(e).lower():
                raise RateLimitError(str(e)) from e
            raise
        return out if isinstance(out, dict) else {"content": out}


@functools.lru_cache(maxsize=1)
def _text_embedding(name: str):
    from fastembed import TextEmbedding  # type: ignore

    cache = os.environ.get("EMBEDDING_CACHE_DIR") or str(Path.home() / ".claude/graphiti/models")
    return TextEmbedding(model_name=name, cache_dir=cache)


class LocalEmbedder(EmbedderClient):
    def __init__(self, model: str | None = None):
        self.model = model or os.environ.get("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in _text_embedding(self.model).embed(texts)]

    async def create(self, input_data):
        texts = [input_data] if isinstance(input_data, str) else list(input_data)
        return (await asyncio.to_thread(self._embed, texts))[0]

    async def create_batch(self, input_data_list: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._embed, input_data_list)


class PassthroughReranker(CrossEncoderClient):
    """Keeps the retrieval order; graphiti otherwise builds a reranker that requires an API key."""

    async def rank(self, query: str, passages: list[str]) -> list[tuple[str, float]]:
        return [(p, 1.0 / (i + 1)) for i, p in enumerate(passages)]
