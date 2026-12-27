from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .env_loader import ensure_env_loaded

# Env vars (Neo4j creds, model names) must be loaded before anything
# builds a Graphiti client — do it at import time, before the graphiti_core import chain.
ensure_env_loaded()

from .graphiti_client import build_graphiti_client  # noqa: E402
from .paths import FRONTEND_DIST_DIR  # noqa: E402
from .routers import (  # noqa: E402
    config_router,
    db_router,
    facts_router,
    health,
    jobs_router,
    models_router,
    query_router,
    settings_router,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("kb-query-ui")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.graphiti = build_graphiti_client()
    log.info("graphiti client ready")
    yield
    await app.state.graphiti.close()


app = FastAPI(title="KB Query UI", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (
    health.router,
    config_router.router,
    settings_router.router,
    facts_router.router,
    query_router.router,
    models_router.router,
    jobs_router.router,
    db_router.router,
):
    app.include_router(router, prefix="/api")

if FRONTEND_DIST_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST_DIR), html=True), name="frontend")
else:
    log.info("frontend dist not found at %s — API-only mode, run `make ui-build` once the frontend exists", FRONTEND_DIST_DIR)
