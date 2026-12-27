"""
Patch graphiti_mcp_server.py so search_memory_facts returns only facts that are
still valid. Core search applies no validity filter, so superseded and archived
facts otherwise come back alongside current ones.

Passing invalid_at_after / invalid_at_before still reaches the history.
"""

import sys
from pathlib import Path

TARGET = Path.home() / ".claude/graphiti/graphiti/mcp_server/src/graphiti_mcp_server.py"
MARKER = "# active-facts-only patch"
ANCHOR = """        except ValueError as e:
            return ErrorResponse(error=f'Invalid date filter: {e}')
"""
SNIPPET = """
        # active-facts-only patch
        if invalid_at_after is None and invalid_at_before is None:
            from graphiti_core.search.search_filters import ComparisonOperator, DateFilter

            search_filter = search_filter or SearchFilters()
            search_filter.invalid_at = [
                [DateFilter(comparison_operator=ComparisonOperator.is_null)],
                [DateFilter(date=datetime.now(timezone.utc),
                            comparison_operator=ComparisonOperator.greater_than)],
            ]
"""


def patch(code: str) -> str:
    if MARKER in code:
        return code
    if code.count(ANCHOR) != 1:
        raise ValueError("search_memory_facts anchor not found exactly once")
    return code.replace(ANCHOR, ANCHOR + SNIPPET)


if __name__ == "__main__":
    try:
        TARGET.write_text(patch(TARGET.read_text()))
    except (OSError, ValueError) as e:
        sys.exit(f"active_facts_patch: {e}")
    print("  ✓ search_memory_facts returns active facts only")
