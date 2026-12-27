#!/usr/bin/env bash
# scheduled_task_show.sh — print or clipboard-copy a SKILL.md so the user
# can paste its fields into the Claude Code Desktop "New scheduled task"
# dialog.
#
# Desktop doesn't auto-discover on-disk SKILL.md files — tasks are created
# through the UI (or by asking Claude in a Desktop session). This helper
# makes pasting painless.
#
# Modes:
#   show <task-dir>          pretty-print Name / Description / Prompt
#   copy <task-dir> <field>  pbcopy (macOS) one of: name | description | prompt
#   all  <task-dir>          print all three with copy-paste separators

set -u

die() { echo "✗ $*" >&2; exit 2; }

MODE="${1:-show}"
DIR="${2:-}"

[ -n "$DIR" ] || die "usage: $(basename "$0") <show|copy|all> <task-dir> [field]"
SKILL="$DIR/SKILL.md"
[ -f "$SKILL" ] || die "no SKILL.md at $SKILL"

# ── parse the SKILL.md frontmatter ────────────────────────────────────
# Frontmatter is:
#   ---
#   name: x
#   description: y
#   ---
#   <prompt body>

# Use awk state machine to split at the second '---' line
NAME=$(awk '
  /^---$/ { fm = !fm; next }
  fm && /^name:/ { sub(/^name:[[:space:]]*/, ""); print; exit }
' "$SKILL")

DESC=$(awk '
  /^---$/ { fm = !fm; next }
  fm && /^description:/ {
    sub(/^description:[[:space:]]*/, "")
    print
    while ((getline line) > 0) {
      if (line ~ /^---$/) exit
      if (line ~ /^[a-zA-Z_-]+:/) exit
      print line
    }
    exit
  }
' "$SKILL")

PROMPT=$(awk '
  /^---$/ { count++; next }
  count >= 2 { print }
' "$SKILL")

# Trim leading whitespace-only lines from prompt
PROMPT=$(echo "$PROMPT" | awk 'NF {p=1} p')

case "$MODE" in
    show)
        echo "── $SKILL ───────────────────────────────────"
        echo ""
        echo "Name"
        echo "    $NAME"
        echo ""
        echo "Description"
        echo "    $DESC" | fmt -w 78 | sed 's/^/    /'
        echo ""
        echo "Prompt (first 40 lines)"
        echo "$PROMPT" | head -40 | sed 's/^/    /'
        if [ "$(echo "$PROMPT" | wc -l | tr -d ' ')" -gt 40 ]; then
            echo "    ..."
            echo "    (truncated — use 'all' mode or copy mode for full text)"
        fi
        echo ""
        echo "Paste into Desktop → Scheduled tasks → New task:"
        echo "  • Name: $NAME"
        echo "  • Description: (copy with 'make scheduled-task-copy-description TASK=...')"
        echo "  • Prompt:      (copy with 'make scheduled-task-copy-prompt      TASK=...')"
        ;;

    copy)
        FIELD="${3:-}"
        [ -n "$FIELD" ] || die "copy mode needs a FIELD: name | description | prompt"
        command -v pbcopy >/dev/null 2>&1 || die "pbcopy not found (macOS-only helper)"
        case "$FIELD" in
            name)        printf "%s" "$NAME"        | pbcopy; echo "✓ copied name to clipboard: $NAME" ;;
            description) printf "%s" "$DESC"        | pbcopy; echo "✓ copied description to clipboard" ;;
            prompt)      printf "%s" "$PROMPT"      | pbcopy
                         LC=$(printf "%s" "$PROMPT" | wc -l | tr -d ' ')
                         echo "✓ copied prompt to clipboard ($LC lines)" ;;
            *) die "unknown FIELD: $FIELD (use name | description | prompt)" ;;
        esac
        ;;

    all)
        printf '── NAME ────────────\n%s\n\n' "$NAME"
        printf '── DESCRIPTION ─────\n%s\n\n' "$DESC"
        printf '── PROMPT ──────────\n%s\n' "$PROMPT"
        ;;

    *)
        die "unknown mode: $MODE (use show | copy | all)"
        ;;
esac
