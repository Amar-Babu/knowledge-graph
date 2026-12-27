#!/usr/bin/env bash
# launchd-spawned wrapper: tar the Neo4j volume into ~/Repositories/knowledge-graph/backups/
# Keeps every backup unless KB_BACKUP_KEEP is set.

set -e
# launchd's PATH lacks Rancher Desktop, where docker-credential-osxkeychain lives.
export PATH="$HOME/.rd/bin:$PATH"
source "$HOME/.claude/graphiti/env.sh"
BACKUP_DIR="$HOME/Repositories/knowledge-graph/backups"
mkdir -p "$BACKUP_DIR"
ts=$(date -u +%Y%m%d-%H%M)
out="$BACKUP_DIR/neo4j-${ts}.tar.gz"
docker run --rm \
  -v neo4j_data:/data:ro \
  -v "$BACKUP_DIR":/backup \
  alpine tar -czf "/backup/neo4j-${ts}.tar.gz" -C /data .
# Pruning is opt-in: set KB_BACKUP_KEEP=N to keep only the N newest.
if [ -n "${KB_BACKUP_KEEP:-}" ]; then
  ls -1t "$BACKUP_DIR"/neo4j-*.tar.gz 2>/dev/null | tail -n +$((KB_BACKUP_KEEP + 1)) | xargs -r rm -f
fi
echo "$(date -u +%FT%TZ)  backup=$out  size=$(du -h "$out" | cut -f1)" \
  >> "$HOME/.claude/graphiti/state/backup.log"
