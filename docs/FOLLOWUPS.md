# Deferred follow-ups

Tracked here so they don't get lost between sessions.

## Known issues

- `pr_watcher.py` compares comment and review ids as integers, but `gh --json`
  returns string ids, so no new comment is ever detected.
- `kb_team_merge.py` never appends `STAMP_SUFFIX` and only sets `group_id` where
  missing, so imports are neither attributed nor isolated.
- `make export-project` filters on `group_id = proj-<name>`, which nothing
  writes.

## Minor items

- The Pydantic `NodeResolutions` validation error in graphiti's LLM
  response path retries successfully but logs noise. Worth a tiny
  patch: catch the specific error and downgrade the log level.
- `briefing_generator.py` does substring matching on project name. A
  project called `kb` would match anything containing "kb". Move to a
  cleaner BELONGS_TO traversal once the harvester has reliably
  populated Project entities for every repo.
- After ~30+ days of usage telemetry, revisit the default
  `COLD_AGE_DAYS=60` threshold for `make kb-cold-facts` /
  `make kb-cleanup COLD_FACTS=yes`. We chose 60 by analogy to the
  consolidator's 90-day `--gc` keep window, but the right value
  depends on the actual age-bucket distribution once data accumulates.
