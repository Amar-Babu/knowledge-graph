"""Add the search_transcripts tool to graphiti_mcp_server.py."""

import sys
from pathlib import Path

TARGET = Path.home() / ".claude/graphiti/graphiti/mcp_server/src/graphiti_mcp_server.py"
MARKER = "# transcript-search patch"
ANCHOR = "@mcp.tool()\nasync def delete_entity_edge("
TOOL = '''# transcript-search patch
@mcp.tool()
async def search_transcripts(query: str, max_results: int = 8, project: str | None = None) -> dict:
    """Keyword search over past session transcripts, word for word.

    Use it when search_memory_facts finds nothing useful, or when you need exact
    detail such as a command, error message, path or version. Query with the
    distinctive words you expect in the answer. Results are historical and may be
    out of date: check them against the current code.

    Args:
        query: Words to match
        max_results: Snippets to return (default 8, at most 30)
        project: Optional project directory name to restrict to
    """
    import sys

    bin_dir = str(Path.home() / '.claude/graphiti/bin')
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    try:
        import transcript_index

        hits = await asyncio.to_thread(transcript_index.sync_and_search, query, max_results, project)
    except Exception as e:
        logger.error(f'Error searching transcripts: {e}')
        return {'error': f'Error searching transcripts: {e}'}
    # "facts from prior sessions" is the marker the harvester uses to skip memory output.
    return {'message': f'{len(hits)} transcript snippets, raw facts from prior sessions', 'results': hits}


'''


def patch(code: str) -> str:
    if MARKER in code:
        return code
    if code.count(ANCHOR) != 1:
        raise ValueError("delete_entity_edge anchor not found exactly once")
    return code.replace(ANCHOR, TOOL + ANCHOR)


if __name__ == "__main__":
    try:
        TARGET.write_text(patch(TARGET.read_text()))
    except (OSError, ValueError) as e:
        sys.exit(f"transcript_search_patch: {e}")
    print("  ✓ search_transcripts tool present")
