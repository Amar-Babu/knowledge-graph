# Patches applied on top of Graphiti

`make _install-patches` (part of `make install`) applies all of these. They are
idempotent.

| Patch | Target | Effect |
|---|---|---|
| `mcp_server_formatting.py` | `mcp_server/src/utils/formatting.py` | Serialises `neo4j.time.DateTime` attributes in node and fact results |
| `venv_sitecustomize.py` | venv `sitecustomize.py` | Global `json.dumps` fallback for `neo4j.time` types |
| `usage_tracking_patch.py` | MCP server | Increments `usage_count` / `last_used_at` on search results |
| `search_nodes_datetime_patch.py` | MCP server | Same DateTime coercion for `search_nodes` |
| `fact_response_framing_patch.py` | MCP server | Adds `recall_hint` and an actionable message to fact results |
| `query_miss_tracking_patch.py` | MCP server | Logs zero-result searches (`make kb-query-misses`) and suggests `add_memory` |
| `active_facts_patch.py` | MCP server | `search_memory_facts` returns only valid facts unless `invalid_at_after` / `invalid_at_before` is passed |
| `transcript_search_patch.py` | MCP server | Adds the `search_transcripts` tool |
| `community_label_propagation_patch.py` | installed `graphiti_core` in the venv | Caps label propagation at 50 rounds and drops tiny communities |

Patchers edit upstream files in place (rather than replacing them) so upstream
additions survive.

## Upgrading Graphiti

In `~/.claude/graphiti/graphiti`: `git checkout -- mcp_server/src` (discard
applied patches), `git pull --ff-only`, `cd mcp_server && uv sync`, then from
`setup/`: `make _install-scripts _install-patches verify`.
