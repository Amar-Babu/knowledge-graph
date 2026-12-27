#!/usr/bin/env python3
"""
Repo introspector — builds the skeleton graph for a repo.

For each repo, emits a single structured Graphiti episode that forces the
extractor to create stable Project / Technology / RelatedRepo / ADR /
Person / Component nodes. Session facts then layer on top of this skeleton
with automatic name-based linking.

Run once per repo. Re-run after major changes (new dependency, new ADR, etc.).

Usage:
    repo_introspector.py <path-to-repo> [--force]

The skeleton content extracted:
    - Project name + remote URL (from `git config remote.origin.url`)
    - Primary language(s) (from file extensions + build files)
    - Tech stack from go.mod / package.json / requirements.txt / pyproject.toml /
      Chart.yaml / Dockerfile
    - Related repos (dependencies that point to internal org)
    - ADRs from docs/adr/*.md or docs/decisions/*.md
    - CODEOWNERS → Person entities
    - README first-paragraph summary
    - Top commit authors (last 90 days)
"""

from __future__ import annotations

# Must import BEFORE graphiti_core: patches json.dumps to handle neo4j.time types
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).parent))
import _neo4j_json_patch  # noqa: F401
import kb_common


import argparse
import asyncio
import json
import logging
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from graphiti_core import Graphiti  # type: ignore
from graphiti_core.nodes import EpisodeType  # type: ignore

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("introspect")


STATE_FILE = Path.home() / ".claude" / "graphiti" / "state" / "seeded_repos.txt"


def _git(repo: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, timeout=5,
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def project_info(repo: Path) -> dict[str, Any]:
    """Extract canonical project identity."""
    info: dict[str, Any] = {
        "name": None,
        "remote_url": None,
        "default_branch": None,
    }
    remote = _git(repo, "config", "--get", "remote.origin.url")
    if remote:
        info["remote_url"] = remote
        tail = remote.rstrip("/").split("/")[-1]
        if tail.endswith(".git"):
            tail = tail[:-4]
        info["name"] = tail or None
    if not info["name"]:
        name = repo.name
        if "--" in name:
            name = name.split("--", 1)[0]
        info["name"] = name
    info["default_branch"] = (
        _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or
        _git(repo, "rev-parse", "--abbrev-ref", "HEAD") or
        "main"
    )
    if "/" in (info["default_branch"] or ""):
        info["default_branch"] = info["default_branch"].split("/")[-1]
    return info


def tech_stack(repo: Path) -> dict[str, list[str]]:
    """Parse common build files into a tech-stack summary."""
    out: dict[str, list[str]] = {
        "languages": [],
        "frameworks": [],
        "packages": [],
        "container": [],
        "ci": [],
    }

    # Language detection from common files
    ext_counts: dict[str, int] = {}
    for p in repo.rglob("*"):
        if any(seg.startswith(".") for seg in p.parts):
            continue
        if p.is_file():
            ext = p.suffix
            if ext:
                ext_counts[ext] = ext_counts.get(ext, 0) + 1
        # Quick bail — we don't need to walk whole repo
        if sum(ext_counts.values()) > 5000:
            break
    lang_map = {
        ".go": "Go", ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript",
        ".js": "JavaScript", ".jsx": "JavaScript", ".rs": "Rust", ".java": "Java",
        ".kt": "Kotlin", ".rb": "Ruby", ".php": "PHP", ".cs": "C#",
        ".cpp": "C++", ".c": "C", ".swift": "Swift", ".scala": "Scala",
    }
    ranked = sorted(
        ((lang_map.get(e), c) for e, c in ext_counts.items() if e in lang_map),
        key=lambda x: -x[1],
    )
    out["languages"] = [name for name, _ in ranked[:3] if name]

    # Go
    go_mod = repo / "go.mod"
    if go_mod.exists():
        try:
            text = go_mod.read_text(errors="ignore")
            out["packages"].extend(
                sorted(set(re.findall(r"\s+([a-zA-Z0-9._/\-]+)\s+v\d", text)))[:40]
            )
            if any("gin-gonic/gin" in p for p in out["packages"]):
                out["frameworks"].append("Gin")
            if any("gorilla/mux" in p for p in out["packages"]):
                out["frameworks"].append("Gorilla Mux")
            if any("labstack/echo" in p for p in out["packages"]):
                out["frameworks"].append("Echo")
        except Exception:
            pass

    # Node
    pkg = repo / "package.json"
    if pkg.exists():
        try:
            j = json.loads(pkg.read_text())
            deps = list((j.get("dependencies") or {}).keys()) + list(
                (j.get("devDependencies") or {}).keys()
            )
            out["packages"].extend(deps[:40])
            for fw, marker in [
                ("React", "react"), ("Next.js", "next"), ("Vue", "vue"),
                ("Svelte", "svelte"), ("Express", "express"), ("NestJS", "@nestjs/core"),
                ("Vite", "vite"),
            ]:
                if marker in deps:
                    out["frameworks"].append(fw)
        except Exception:
            pass

    # Python
    for f in ("requirements.txt", "pyproject.toml", "Pipfile"):
        fp = repo / f
        if fp.exists():
            try:
                txt = fp.read_text(errors="ignore")
                out["packages"].extend(
                    sorted(set(re.findall(r"^\s*([a-zA-Z0-9_\-]{2,})", txt, re.MULTILINE)))[:40]
                )
                for fw, marker in [
                    ("FastAPI", "fastapi"), ("Flask", "flask"), ("Django", "django"),
                    ("Pydantic", "pydantic"),
                ]:
                    if marker in txt.lower():
                        out["frameworks"].append(fw)
            except Exception:
                pass

    # Container / IaC
    if (repo / "Dockerfile").exists() or list(repo.glob("**/Dockerfile")):
        out["container"].append("Docker")
    if list(repo.glob("charts/**/Chart.yaml")) or (repo / "Chart.yaml").exists():
        out["container"].append("Helm")
    if list(repo.glob("**/*.tf")):
        out["container"].append("Terraform")
    if list(repo.glob("k8s/**/*.yaml")) or list(repo.glob("kustomize/**/*.yaml")):
        out["container"].append("Kubernetes")

    # CI
    if (repo / ".github" / "workflows").is_dir():
        out["ci"].append("GitHub Actions")
    if (repo / ".circleci").is_dir():
        out["ci"].append("CircleCI")
    if (repo / ".drone.yml").exists():
        out["ci"].append("Drone")

    # Dedupe everything
    for k in out:
        out[k] = sorted(set(out[k]))
    return out


def related_repos(repo: Path) -> list[str]:
    """Detect references to sibling internal repos via go.mod replace / package.json."""
    out: set[str] = set()
    go_mod = repo / "go.mod"
    if go_mod.exists():
        try:
            text = go_mod.read_text(errors="ignore")
            # Matches github.com and enterprise hosts such as github.example.com.
            for line in text.splitlines():
                m = re.search(r"(github\.[\w.\-]+/[\w\-_/]+)", line)
                if m:
                    out.add(m.group(1))
        except Exception:
            pass
    pkg = repo / "package.json"
    if pkg.exists():
        try:
            j = json.loads(pkg.read_text())
            for dep in list((j.get("dependencies") or {}).keys()):
                scope = os.environ.get("KB_NPM_SCOPE")
                if scope and dep.startswith(scope):
                    out.add(dep)
        except Exception:
            pass
    return sorted(out)[:25]


def adrs(repo: Path) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for pattern in ("docs/adr/*.md", "docs/decisions/*.md", "docs/adrs/*.md", "adr/*.md"):
        for p in repo.glob(pattern):
            try:
                text = p.read_text(errors="ignore")
                first_line = next((ln for ln in text.splitlines() if ln.strip()), "")
                title = first_line.lstrip("# ").strip() or p.stem
                out.append({
                    "title": title,
                    "path": str(p.relative_to(repo)),
                    "excerpt": text[:500],
                })
            except Exception:
                continue
    return out[:30]


def code_owners(repo: Path) -> list[str]:
    """Return github handles referenced in CODEOWNERS."""
    for p in (repo / "CODEOWNERS", repo / ".github/CODEOWNERS", repo / "docs/CODEOWNERS"):
        if p.exists():
            try:
                text = p.read_text(errors="ignore")
                handles = re.findall(r"@[\w\-/]+", text)
                return sorted(set(handles))[:30]
            except Exception:
                continue
    return []


def readme_summary(repo: Path) -> str:
    for name in ("README.md", "readme.md", "README.rst", "README"):
        p = repo / name
        if p.exists():
            try:
                text = p.read_text(errors="ignore")
                # First two paragraphs (skip title line)
                paragraphs = [para.strip() for para in text.split("\n\n") if para.strip()]
                skip_title = paragraphs[1:4] if paragraphs and paragraphs[0].startswith("#") else paragraphs[:3]
                return "\n\n".join(skip_title)[:1500]
            except Exception:
                continue
    return ""


def top_committers(repo: Path) -> list[str]:
    out = _git(repo, "log", "--since=90.days", "--format=%an") or ""
    counts: dict[str, int] = {}
    for name in out.splitlines():
        name = name.strip()
        if name:
            counts[name] = counts.get(name, 0) + 1
    return [n for n, _ in sorted(counts.items(), key=lambda x: -x[1])[:10]]


def build_episode(info: dict[str, Any], stack: dict[str, list[str]], deps: list[str],
                  adr_list: list[dict[str, str]], owners: list[str],
                  summary: str, committers: list[str]) -> str:
    lines: list[str] = []
    lines.append(f"# Project skeleton: {info['name']}")
    lines.append("")
    lines.append("## Identity")
    lines.append(f"- **Project name (canonical)**: {info['name']}")
    if info.get("remote_url"):
        lines.append(f"- **Repository URL**: {info['remote_url']}")
    if info.get("default_branch"):
        lines.append(f"- **Default branch**: {info['default_branch']}")

    if summary:
        lines.append("")
        lines.append("## Summary")
        lines.append(summary)

    if stack["languages"] or stack["frameworks"] or stack["container"] or stack["ci"]:
        lines.append("")
        lines.append("## Technology stack")
        if stack["languages"]:
            lines.append(f"- **Languages**: {', '.join(stack['languages'])}")
        if stack["frameworks"]:
            lines.append(f"- **Frameworks**: {', '.join(stack['frameworks'])}")
        if stack["container"]:
            lines.append(f"- **Container/IaC**: {', '.join(stack['container'])}")
        if stack["ci"]:
            lines.append(f"- **CI/CD**: {', '.join(stack['ci'])}")
        if stack["packages"]:
            preview = ", ".join(stack["packages"][:25])
            more = f" (+{len(stack['packages'])-25} more)" if len(stack['packages']) > 25 else ""
            lines.append(f"- **Notable packages**: {preview}{more}")

    if deps:
        lines.append("")
        lines.append("## Related repositories / dependencies")
        for d in deps:
            lines.append(f"- {d}")

    if adr_list:
        lines.append("")
        lines.append("## Architecture Decision Records (ADRs)")
        for a in adr_list:
            lines.append(f"### ADR: {a['title']}")
            lines.append(f"- Path: `{a['path']}`")
            # Keep excerpts tight
            lines.append(a["excerpt"][:400].replace("\n", " "))
            lines.append("")

    if owners:
        lines.append("")
        lines.append("## Ownership (from CODEOWNERS)")
        for o in owners:
            lines.append(f"- {o}")

    if committers:
        lines.append("")
        lines.append("## Recent contributors (last 90 days)")
        for c in committers[:10]:
            lines.append(f"- {c}")

    lines.append("")
    lines.append("## Extraction directives")
    lines.append(
        "1. Create a Project entity named exactly **" + info['name'] + "** using the URL above."
    )
    lines.append(
        "2. Create Technology entities for every item in the Technology stack section."
    )
    lines.append(
        "3. Create RelatedRepo / DEPENDS_ON edges for the Related repositories section."
    )
    lines.append(
        "4. Create ADR entities for each 'ADR: title' subsection and APPLIES_TO edges "
        "linking each ADR back to the Project."
    )
    lines.append(
        "5. Create Person entities for every handle/name in CODEOWNERS and Recent contributors."
    )
    lines.append(
        "6. This is the SKELETON — subsequent session facts will layer on top of these "
        "entities. Reuse the exact spellings above."
    )
    return "\n".join(lines)


async def introspect(repo_path: Path, force: bool = False) -> bool:
    repo = repo_path.resolve()
    if not (repo / ".git").exists() and not (repo / ".git").is_dir():
        # Check if it's inside a worktree
        common = _git(repo, "rev-parse", "--git-common-dir")
        if not common:
            log.info("skip %s: not a git repo", repo)
            return False

    # Seeded-state bookmark
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.touch(exist_ok=True)
    seeded = {line.strip() for line in STATE_FILE.read_text().splitlines() if line.strip()}
    info = project_info(repo)
    key = info["remote_url"] or info["name"] or str(repo)
    if key in seeded and not force:
        log.info("skip %s: already seeded (key=%s)", repo.name, key[:50])
        return False

    stack = tech_stack(repo)
    deps = related_repos(repo)
    adr_list = adrs(repo)
    owners = code_owners(repo)
    summary = readme_summary(repo)
    committers = top_committers(repo)

    body = build_episode(info, stack, deps, adr_list, owners, summary, committers)

    # Configure Graphiti
    g = kb_common.build_graphiti_client()
    group_id = os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")

    try:
        await g.build_indices_and_constraints()
        await g.add_episode(
            name=f"repo-skeleton-{info['name']}",
            episode_body=body,
            source=EpisodeType.text,
            source_description=f"repo introspection: {key}",
            reference_time=datetime.now(timezone.utc),
            group_id=group_id,
        )
        log.info("seeded %s — stack=%s deps=%d adrs=%d owners=%d",
                 info["name"], stack.get("languages"), len(deps), len(adr_list), len(owners))
        with STATE_FILE.open("a") as f:
            f.write(key + "\n")
        return True
    finally:
        await g.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", help="Path to a git repo")
    ap.add_argument("--force", action="store_true", help="Re-seed even if already done")
    args = ap.parse_args()
    p = Path(args.path).expanduser()
    if not p.is_dir():
        log.error("not a directory: %s", p)
        return 2
    asyncio.run(introspect(p, force=args.force))
    return 0


if __name__ == "__main__":
    sys.exit(main())
