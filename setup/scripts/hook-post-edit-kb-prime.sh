#!/usr/bin/env bash
# PostToolUse hook (matcher: Edit|Write|MultiEdit|NotebookEdit) — DISABLED.
#
# This hook previously printed a write-priming reminder on the first
# file modification of a session.  It has been disabled because the
# stop-hook (hook-stop-kb-nudge.sh) now handles the single quality-write
# nudge per session, and four overlapping nudge hooks were driving
# add_memory volume higher than needed (write-heaviness diagnosis in
# kb-weekly/2026-06-29.md).  The harvester auto-categorizes new facts
# post-ingest, so priming at edit-time is no longer required.
#
# The file is kept to avoid breaking the settings.json hook registration.
# It exits silently on every call.

exit 0
