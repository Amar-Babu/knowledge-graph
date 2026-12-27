#!/usr/bin/env python3
"""Point the upstream Graphiti MCP server at the Claude CLI client and local embedder.

Run from the mcp_server directory. Idempotent.
"""

import sys
from pathlib import Path

SERVER = Path("src/graphiti_mcp_server.py")
MARKER = "from claude_graphiti import"
IMPORT_ANCHOR = "from services.factories import DatabaseDriverFactory, EmbedderFactory, LLMClientFactory\n"
IMPORT = (
    IMPORT_ANCHOR
    + "sys.path.insert(0, str(Path.home() / '.claude/graphiti/bin'))\n"
    + "from claude_graphiti import ClaudeCodeClient, LocalEmbedder, PassthroughReranker  # noqa: E402\n"
)
REPLACEMENTS = [
    (IMPORT_ANCHOR, IMPORT),
    ("LLMClientFactory.create(self.config.llm)", "ClaudeCodeClient(self.config.llm.model)"),
    ("EmbedderFactory.create(self.config.embedder)", "LocalEmbedder(self.config.embedder.model)"),
    ("embedder=embedder_client,", "embedder=embedder_client, cross_encoder=PassthroughReranker(),"),
]


def main() -> int:
    code = SERVER.read_text()
    if MARKER in code:
        return 0
    missing = [old for old, _ in REPLACEMENTS if old not in code]
    if missing:
        print(f"claude_subscription_patch: upstream changed, anchors not found: {missing}", file=sys.stderr)
        return 1
    for old, new in REPLACEMENTS:
        code = code.replace(old, new)
    SERVER.write_text(code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
