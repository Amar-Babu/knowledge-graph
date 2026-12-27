"""Shells out to `make -C setup <target> [K=V ...]` for KG management operations.

We never reimplement backup/restore/export/import logic here — the Makefile
targets are the source of truth (see setup/Makefile) and are used by humans
via the CLI too, so keeping one code path avoids drift.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from .paths import SETUP_DIR


@dataclass
class MakeResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


async def run_make(target: str, **kwargs: str) -> MakeResult:
    args = ["make", "-C", str(SETUP_DIR), target]
    for key, value in kwargs.items():
        args.append(f"{key}={value}")

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    return MakeResult(
        returncode=proc.returncode or 0,
        stdout=stdout.decode("utf-8", errors="replace"),
        stderr=stderr.decode("utf-8", errors="replace"),
    )


EXPORTED_PATH_RE = re.compile(r"Exported:\s*(\S+)")


def parse_exported_path(stdout: str) -> str | None:
    match = EXPORTED_PATH_RE.search(stdout)
    return match.group(1) if match else None
