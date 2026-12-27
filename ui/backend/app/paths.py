from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SETUP_DIR = REPO_ROOT / "setup"
BACKUPS_DIR = REPO_ROOT / "backups"
EXPORTS_DIR = REPO_ROOT / "exports"
FRONTEND_DIST_DIR = REPO_ROOT / "ui" / "frontend" / "dist"

GRAPHITI_HOME = Path.home() / ".claude" / "graphiti"
UI_CONFIG_PATH = Path.home() / ".claude" / "graphiti" / "ui-config.yaml"

NEO4J_CONTAINER = "neo4j-graphiti"
NEO4J_VOLUME = "neo4j_data"
