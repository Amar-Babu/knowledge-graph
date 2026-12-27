#!/usr/bin/env bash
# Stop hook — at the end of every assistant turn, decide whether to
# prompt the model to write to the KB.
#
# Heuristic: did THIS SESSION (so far) include real engineering work
# that produced new knowledge, and has the model captured it adequately?
# If not, inject a reminder.
#
# Signals of "real work + new knowledge":
#   1. >= 8 tool uses total this session  (raw activity)
#   2. >= 2 file edits  (something changed)
#   3. Genuine error→fix: at least one tool_result with is_error=true
#      followed later by a successful non-error tool_result in the same
#      session (real failure-then-recovery, not the crude Bash+Edit proxy).
#
# Threshold: any of (1)+(2), or (3) alone, triggers the nudge.
#
# Disarm after one quality write: nudge is suppressed once the model
#   has called add_memory at least once.  A single well-written episode
#   is sufficient — the harvester captures structural context for the rest.
#
# Skip if `stop_hook_active` flag is true (Claude Code sets this when
# Stop hooks are blocking each other; we don't want to loop).
#
# Stdin JSON: { session_id, transcript_path, stop_hook_active, ... }

set -u

input="$(cat 2>/dev/null || true)"
[ -z "$input" ] && exit 0

if ! command -v jq >/dev/null 2>&1; then
    exit 0
fi

stop_hook_active=$(printf '%s' "$input" | jq -r '.stop_hook_active // false' 2>/dev/null)
[ "$stop_hook_active" = "true" ] && exit 0

transcript=$(printf '%s' "$input" | jq -r '.transcript_path // empty' 2>/dev/null || true)
[ -z "$transcript" ] && exit 0
[ -f "$transcript" ] || exit 0

# Pull tool-use stats from the transcript in a single pass.
# We walk both assistant tool_use blocks and the matching tool_result blocks.
# tool_result blocks are user messages that immediately follow a tool_use;
# they carry is_error=true when the tool failed.
read -r tools edits add_mem err_then_fix <<<"$(
    jq -s '
        # All content items from all messages in one flat stream.
        [ .[] | (.message.content // []) | .[] ] as $all
        |
        # Tool-use items only (from assistant turns).
        [ .[]
          | select(.type == "assistant")
          | (.message.content // [])
          | .[]
          | select(.type == "tool_use")
        ] as $tu
        |
        # Total tool uses
        ($tu | length) as $n_tools
        |
        # Edit-class tool uses
        ([$tu[] | select(.name == "Edit" or .name == "Write" or .name == "MultiEdit" or .name == "NotebookEdit")] | length) as $n_edits
        |
        # add_memory MCP calls
        ([$tu[] | select(.name == "mcp__graphiti-kb__add_memory")] | length) as $n_mem
        |
        # Real error→fix: scan all content items for tool_result blocks with
        # is_error=true, then check if a non-error tool_result follows later.
        # This avoids the false-positive Bash+Edit proxy.
        (
            [ $all | to_entries[]
              | select(.value.type == "tool_result" and .value.is_error == true)
              | .key
            ] as $err_indices
            |
            [ $all | to_entries[]
              | select(.value.type == "tool_result" and (.value.is_error == false or .value.is_error == null))
              | .key
            ] as $ok_indices
            |
            # err_then_fix = 1 if any error index has a later ok index
            if ($err_indices | length) > 0 and ($ok_indices | length) > 0
            then
                [ $err_indices[] as $ei | $ok_indices[] | select(. > $ei) ] | length
            else 0 end
        ) as $n_etf
        |
        "\($n_tools) \($n_edits) \($n_mem) \(if $n_etf > 0 then 1 else 0 end)"
    ' "$transcript" 2>/dev/null
)"

# Defensive defaults
tools=${tools:-0}
edits=${edits:-0}
add_mem=${add_mem:-0}
err_then_fix=${err_then_fix:-0}

# Disarm: one quality add_memory call is sufficient per session.
required_writes=1
if [ "$add_mem" -ge "$required_writes" ]; then
    exit 0
fi

# Decide whether to nudge.
nudge=0
if [ "$tools" -ge 8 ] && [ "$edits" -ge 2 ]; then
    nudge=1
fi
if [ "$err_then_fix" -ge 1 ] && [ "$tools" -ge 6 ]; then
    nudge=1
fi

[ "$nudge" -eq 0 ] && exit 0

cat <<EOF

[KB nudge] This session has real engineering work (tools=$tools, edits=$edits, writes=$add_mem/1 needed).
Before stopping: did you fix a non-obvious bug, learn a gotcha (>10 min to find),
or make a decision whose rationale isn't visible in the diff?

If yes → call \`mcp__graphiti-kb__add_memory\` once with a tight, self-contained
episode_body (fact + why + how to apply next time). One good write is enough —
the harvester captures the rest. Skip if everything was routine.
EOF
