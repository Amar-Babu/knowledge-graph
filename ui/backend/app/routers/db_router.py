from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..docker_status import get_container_status, get_counts, get_volume_status
from ..makefile_ops import parse_exported_path, run_make
from ..paths import BACKUPS_DIR, EXPORTS_DIR

router = APIRouter()


def _list_dir(directory: Path) -> list[dict]:
    if not directory.exists():
        return []
    entries = []
    for p in sorted(directory.iterdir(), key=lambda f: f.stat().st_mtime, reverse=True):
        if not p.is_file():
            continue
        stat = p.stat()
        entries.append({
            "filename": p.name,
            "size_bytes": stat.st_size,
            "created_at": __import__("datetime").datetime.fromtimestamp(stat.st_mtime).isoformat(),
        })
    return entries


@router.get("/db/status")
async def db_status() -> dict:
    container = await get_container_status()
    volume = await get_volume_status()
    counts = await get_counts()
    return {"container": container, "volume": volume, "counts": counts}


@router.get("/db/backups")
async def db_backups() -> list[dict]:
    return _list_dir(BACKUPS_DIR)


@router.get("/db/exports")
async def db_exports() -> list[dict]:
    return _list_dir(EXPORTS_DIR)


class ConfirmBody(BaseModel):
    confirm: bool


@router.post("/db/backup")
async def db_backup(body: ConfirmBody) -> dict:
    if body.confirm is not True:
        raise HTTPException(status_code=422, detail="confirm must be true")

    before = {p.name for p in BACKUPS_DIR.glob("*.tar.gz")} if BACKUPS_DIR.exists() else set()
    result = await run_make("backup")
    if not result.ok:
        raise HTTPException(status_code=500, detail=f"backup failed: {result.stderr or result.stdout}")

    after = {p.name for p in BACKUPS_DIR.glob("*.tar.gz")} if BACKUPS_DIR.exists() else set()
    new_files = after - before
    filename = sorted(new_files)[-1] if new_files else (sorted(after)[-1] if after else None)
    if filename is None:
        raise HTTPException(status_code=500, detail="backup ran but no archive was produced")
    return {"ok": True, "filename": filename}


class RestoreBody(BaseModel):
    filename: str
    confirm: Literal["RESTORE"]


@router.post("/db/restore")
async def db_restore(body: RestoreBody) -> dict:
    existing = {e["filename"] for e in _list_dir(BACKUPS_DIR)}
    if body.filename not in existing:
        raise HTTPException(status_code=400, detail=f"{body.filename} is not a known backup")

    target = BACKUPS_DIR / body.filename
    result = await run_make("restore", FILE=str(target))
    if not result.ok:
        raise HTTPException(status_code=500, detail=f"restore failed: {result.stderr or result.stdout}")
    return {"ok": True}


class ExportBody(BaseModel):
    format: Literal["cypher", "json"]
    project: str | None = None


@router.post("/db/export")
async def db_export(body: ExportBody) -> dict:
    if body.format == "json":
        if body.project:
            raise HTTPException(status_code=400, detail="project-scoped export is only supported for format=cypher")
        result = await run_make("export-json")
    elif body.project:
        result = await run_make("export-project", PROJECT=body.project)
    else:
        result = await run_make("export-cypher")

    if not result.ok:
        raise HTTPException(status_code=500, detail=f"export failed: {result.stderr or result.stdout}")

    filename = parse_exported_path(result.stdout)
    if filename:
        filename = Path(filename).name
    else:
        exports = _list_dir(EXPORTS_DIR)
        filename = exports[0]["filename"] if exports else None
    if filename is None:
        raise HTTPException(status_code=500, detail="export ran but no file was produced")
    return {"ok": True, "filename": filename}


class ImportBody(BaseModel):
    filename: str
    group: str | None = None
    confirm: bool


@router.post("/db/import")
async def db_import(body: ImportBody) -> dict:
    if body.confirm is not True:
        raise HTTPException(status_code=422, detail="confirm must be true")

    path = Path(body.filename)
    if not path.is_absolute():
        path = EXPORTS_DIR / body.filename
    if not path.exists() or path.suffix != ".cypher":
        raise HTTPException(status_code=400, detail="filename must be an existing .cypher file")

    if body.group:
        result = await run_make("kb-share-import", FILE=str(path), GROUP=body.group)
    else:
        result = await run_make("import-cypher", FILE=str(path))

    if not result.ok:
        raise HTTPException(status_code=500, detail=f"import failed: {result.stderr or result.stdout}")
    return {"ok": True}


@router.post("/db/start")
async def db_start(body: ConfirmBody) -> dict:
    if body.confirm is not True:
        raise HTTPException(status_code=422, detail="confirm must be true")
    result = await run_make("up")
    if not result.ok:
        raise HTTPException(status_code=500, detail=f"start failed: {result.stderr or result.stdout}")
    return {"ok": True}


@router.post("/db/stop")
async def db_stop(body: ConfirmBody) -> dict:
    if body.confirm is not True:
        raise HTTPException(status_code=422, detail="confirm must be true")
    result = await run_make("down")
    if not result.ok:
        raise HTTPException(status_code=500, detail=f"stop failed: {result.stderr or result.stdout}")
    return {"ok": True}
