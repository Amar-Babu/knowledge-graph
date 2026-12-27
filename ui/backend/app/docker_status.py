from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any

from .paths import NEO4J_CONTAINER, NEO4J_VOLUME


async def _run(*args: str) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    stdout, stderr = await proc.communicate()
    return proc.returncode or 0, stdout.decode("utf-8", errors="replace"), stderr.decode("utf-8", errors="replace")


async def get_container_status() -> dict[str, Any]:
    rc, stdout, _ = await _run("docker", "inspect", NEO4J_CONTAINER)
    if rc != 0 or not stdout.strip():
        return {"name": NEO4J_CONTAINER, "running": False, "image": None, "ports": []}

    data = json.loads(stdout)[0]
    ports: list[int] = []
    for _container_port, bindings in (data.get("NetworkSettings", {}).get("Ports") or {}).items():
        if not bindings:
            continue
        for binding in bindings:
            try:
                ports.append(int(binding["HostPort"]))
            except (KeyError, ValueError, TypeError):
                continue

    return {
        "name": data.get("Name", "/" + NEO4J_CONTAINER).lstrip("/"),
        "running": bool(data.get("State", {}).get("Running")),
        "image": data.get("Config", {}).get("Image"),
        "ports": sorted(set(ports)),
    }


_VOLUME_SIZE_RE = re.compile(r"^(\S+)\s+\d+\s+([\d.]+\s*[KMGT]?B)\s*$", re.MULTILINE)
_SIZE_UNITS = {"B": 1, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4}


def _parse_size(size_str: str) -> int | None:
    match = re.match(r"([\d.]+)\s*([KMGT]?B)", size_str.strip())
    if not match:
        return None
    value, unit = match.groups()
    multiplier = _SIZE_UNITS.get(unit)
    if multiplier is None:
        return None
    return int(float(value) * multiplier)


async def get_volume_status() -> dict[str, Any]:
    rc, stdout, _ = await _run("docker", "system", "df", "-v")
    size_bytes = None
    if rc == 0:
        for line in stdout.splitlines():
            parts = line.split()
            if parts and parts[0] == NEO4J_VOLUME and len(parts) >= 3:
                size_bytes = _parse_size(parts[-1])
                break
    return {"name": NEO4J_VOLUME, "size_bytes": size_bytes}


_CYPHER_QUERIES = {
    "entities": "MATCH (n:Entity) RETURN count(n)",
    "facts": "MATCH ()-[r:RELATES_TO]->() RETURN count(r)",
    "episodes": "MATCH (n:Episodic) RETURN count(n)",
}


async def get_counts() -> dict[str, int]:
    password = os.environ.get("NEO4J_PASSWORD", "")
    counts: dict[str, int] = {}
    for key, query in _CYPHER_QUERIES.items():
        rc, stdout, _ = await _run(
            "docker", "exec", "-i", NEO4J_CONTAINER,
            "cypher-shell", "-u", "neo4j", "-p", password, "--format", "plain", query,
        )
        value = 0
        if rc == 0:
            lines = [line.strip() for line in stdout.splitlines() if line.strip()]
            if len(lines) >= 2:
                try:
                    value = int(lines[-1])
                except ValueError:
                    value = 0
        counts[key] = value
    return counts
