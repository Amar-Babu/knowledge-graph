#!/usr/bin/env python3
"""
One-time migration: materialize the existing Graphiti graph into vault
markdown files (see "Migration (big-bang, one-time)" in the vault-KB plan).

Best-effort + human-curated: this produces a reasonable starting point for
the vault, not a perfect classification. Review `_needs-review/` and clean
up frontmatter (paths, tags, versions) by hand afterwards.

Connection (kb_common.plain_neo4j_driver/run_query) and noise-filtering
(kb_common.filter_facts) helpers are shared with briefing_generator.py via
kb_common.py, rather than each script keeping its own copy.

Usage:
    vault_seed_from_graph.py [--group GROUP] [--include-invalidated] [--dry-run]
"""

from __future__ import annotations

# Must import BEFORE graphiti_core / neo4j to patch json.dumps for neo4j.time
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).parent))
import _neo4j_json_patch  # noqa: F401

import argparse
import logging
import os
import re
import sys
import time
from pathlib import Path

import kb_common

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("vault_seed")

DEFAULT_GROUP = "claude_sessions_main"

driver = kb_common.plain_neo4j_driver
q = kb_common.run_query


class ProgressBar:
    """Self-contained terminal progress bar + ETA — no extra dependency,
    same style as setup/scripts/progress.sh's backfill reporting. Renders
    to stderr so `main()`'s own stdout summary (created=/flagged=/...)
    stays clean/parseable; no-ops when stderr isn't a TTY (e.g. redirected
    to a log file) so it doesn't spam a file with carriage returns."""

    def __init__(self, total: int, width: int = 40):
        self.total = max(total, 1)
        self.width = width
        self.start = time.monotonic()
        self.is_tty = sys.stderr.isatty()

    def update(self, done: int, label: str = "") -> None:
        if not self.is_tty:
            return
        pct = min(done / self.total, 1.0)
        filled = int(pct * self.width)
        bar = "█" * filled + "░" * (self.width - filled)
        elapsed = time.monotonic() - self.start
        rate = done / elapsed if elapsed > 0 and done > 0 else 0
        eta_s = (self.total - done) / rate if rate > 0 else 0
        eta = time.strftime("%Hh%Mm%Ss", time.gmtime(eta_s)) if rate > 0 else "--:--:--"
        sys.stderr.write(
            f"\r[{bar}] {done}/{self.total} ({pct*100:5.1f}%)  "
            f"elapsed={time.strftime('%Hh%Mm%Ss', time.gmtime(elapsed))}  "
            f"eta={eta}  {label}".ljust(120)
        )
        sys.stderr.flush()

    def finish(self) -> None:
        if not self.is_tty:
            return
        sys.stderr.write("\n")
        sys.stderr.flush()


# ----- classification heuristic -----
#
# Graphiti stamps typed extraction results (Preference/Requirement/Procedure/
# Project/Technology/Problem/Solution/Decision/Lesson — see
# harvest_session.py HARVEST_ENTITY_TYPES) as BOTH n.labels and real
# secondary Neo4j labels, e.g. `:Decision:Entity`. That's a strong signal
# since it's the actual extraction-time judgment, not a guess — but for
# `Project`, the curated repo-registry.yaml is checked FIRST and takes
# priority even over the label, since "Project" is Graphiti's generic
# catch-all for anything project-shaped, not a promise that it's a real
# git repository.
#
# In practice ~92% of entities land as plain `:Entity` (docs/DATA-MODEL.md)
# because the extraction LLM often skips typed ids. For those, we fall back
# to a keyword scan over `name` + `summary` as a SECONDARY signal. This is
# inherently fuzzy — a generic entity mentioning "repository" could just as
# easily be a wiki note *about* a repo rather than the repo itself. We accept
# that imprecision; anything not confidently tool/decision/wiki lands in
# `fallback` for human triage rather than being force-classified.
#
# Repo classification is NOT keyword-based — a free-text regex matching
# "repo"/"repository" anywhere in a summary previously misclassified PRs,
# config files (Makefile, go.mod), and one-off scripts as repos, because
# their summaries happened to say things like "X is part of the my-service
# repo." The curated registry (setup/templates/vault/repo-registry.yaml) is
# the only signal for `repo` now — a real, human-maintained list, not a
# regex trying to infer "repo-ness" from prose.
#
# There is no "Person" typed label in the current extraction schema, so
# person classification is keyword-only and deliberately conservative (must
# hit a person-shaped phrase, not just any name-like string) to avoid
# misfiling ordinary entities as people.

LABEL_TO_TYPE = {
    "Technology": "tool",
    "Decision": "decision",
    "Problem": "wiki",
    "Solution": "wiki",
    "Lesson": "wiki",
    "Preference": "wiki",
    "Requirement": "wiki",
    "Procedure": "wiki",
}

TOOL_KEYWORDS = re.compile(
    r"\b(tool|cli|sdk|library|framework|vendor|third-party|package)\b", re.I
)
DECISION_KEYWORDS = re.compile(
    r"\b(decided|decision|chose|chosen over|adr|rejected in favor)\b", re.I
)
PERSON_KEYWORDS = re.compile(
    r"\b(engineer|reviews|on-call|oncall|owns the|prefers to work|teammate|colleague|manager)\b",
    re.I,
)


# Below this length a summary is basically a bare name restated — not
# enough substance to justify a wiki page, so it's a genuine fallback
# candidate rather than "just didn't hit a keyword."
MIN_SUBSTANTIVE_SUMMARY_CHARS = 40

# Strong-signal architecture promotion: a generic wiki entity whose facts
# mention this many DISTINCT registry repos AND uses cross-cutting language
# gets promoted to `architecture` instead — deterministic and explainable
# (which repos fired is recorded in the `systems:` frontmatter), not an LLM
# guess. Both signals are required: mere co-mention alone is common (many
# facts explain a dependency chain in passing, e.g. a go.work file listing
# every module in the monorepo) and produced heavy false positives in
# testing (filenames, tickets, branches all "mention" several repos without
# actually being an architecture doc).
MIN_SYSTEMS_FOR_ARCHITECTURE = 2
ARCHITECTURE_LANGUAGE_RE = re.compile(
    r"\b(pipeline|end.to.end|integrates? with|flows? (into|through)|"
    r"orchestrat|consumes?|cross.repo|multi.repo|across (multiple|several)|"
    r"data flow|end.to.end flow)\b",
    re.I,
)
# Entity names that look like a filename, ticket ID, or branch — never a
# genuine cross-cutting architecture concept, regardless of what their
# summary says.
_LOOKS_LIKE_STRUCTURAL_NAME = re.compile(
    r"(\.[a-zA-Z0-9]{1,5}$)|(/)|(^[A-Z][A-Z0-9]{1,10}-\d{1,6}$)"
)


def classify(name: str, summary: str, labels: list[str], registry: dict) -> tuple[str, str]:
    """Return (vault_type, reason) — reason documents which signal fired,
    stored as `original_type_guess` for fallback entries.

    `wiki` is the catch-all for any generic entity with a real summary —
    reserving `fallback` for entities with NEITHER a keyword/label signal
    NOR enough summary content to be worth a page at all. Without this,
    a generic `:Entity` with a perfectly good summary (e.g. "SBOM", "AI-
    driven agentic automation") was landing in `_needs-review/` purely
    because its wording didn't happen to hit DECISION/TOOL/PERSON keywords
    — even though `wiki` ("a concept, term, or cross-cutting system") is
    exactly what it is.
    """
    slug = kb_common.slugify(name)
    repos = registry.get("repos") or {}
    if slug in repos:
        return "repo", f"registry:{slug}"

    for lbl in labels:
        if lbl in LABEL_TO_TYPE:
            return LABEL_TO_TYPE[lbl], f"label:{lbl}"

    text = f"{name} {summary or ''}"
    if DECISION_KEYWORDS.search(text):
        return "decision", "keyword:decision"
    if TOOL_KEYWORDS.search(text):
        return "tool", "keyword:tool"
    if PERSON_KEYWORDS.search(text):
        return "person", "keyword:person"

    if len((summary or "").strip()) >= MIN_SUBSTANTIVE_SUMMARY_CHARS:
        return "wiki", "generic-entity-with-summary"

    return "fallback", "no-strong-signal"


def systems_mentioned(text: str, registry: dict) -> list[str]:
    """Which registry repo slugs are mentioned (whole-word, case-insensitive)
    in this text. Used both to decide architecture-promotion and to record
    the `systems:` frontmatter once promoted."""
    repos = registry.get("repos") or {}
    text_l = text.lower()
    found = []
    for slug in repos:
        if re.search(rf"\b{re.escape(slug)}\b", text_l):
            found.append(slug)
    return found


def promote_to_architecture(
    vtype: str, name: str, summary: str, facts: list[str], registry: dict,
) -> tuple[str, list[str]]:
    """If a `wiki`-classified entity both (a) mentions 2+ distinct registry
    repos AND (b) its text uses cross-cutting/pipeline language — not just
    a passing co-mention — promote it to `architecture`. Requiring BOTH
    signals (and excluding filename/ticket/branch-shaped names) is what
    keeps this from over-firing on things like a go.work file that lists
    every module in the monorepo without describing how they interact.
    Returns (possibly-updated vtype, systems) — systems is [] when not
    promoted."""
    if vtype != "wiki":
        return vtype, []
    if _LOOKS_LIKE_STRUCTURAL_NAME.search(name):
        return vtype, []
    text = " ".join([name, summary or "", *facts])
    systems = systems_mentioned(text, registry)
    if len(systems) >= MIN_SYSTEMS_FOR_ARCHITECTURE and ARCHITECTURE_LANGUAGE_RE.search(text):
        return "architecture", systems
    return vtype, []


# ----- frontmatter / body assembly -----

def _yaml_scalar(v) -> str:
    if v is None:
        return "null"
    s = str(v)
    if s == "" or any(c in s for c in ":#[]{}") or s.strip() != s:
        return f'"{s}"'
    return s


def _yaml_list(items: list[str]) -> str:
    return "[" + ", ".join(_yaml_scalar(i) for i in items) + "]"


def render_frontmatter(fields: dict) -> str:
    lines = ["---"]
    for k, v in fields.items():
        if isinstance(v, list):
            lines.append(f"{k}: {_yaml_list(v)}")
        else:
            lines.append(f"{k}: {_yaml_scalar(v)}")
    lines.append("---")
    return "\n".join(lines)


TECH_STACK_RE = re.compile(
    r"\b(?:uses|written in|built with|depends on)\s+([A-Za-z0-9_.+#-]+)", re.I
)


def extract_tech_stack(facts: list[str]) -> list[str]:
    found: list[str] = []
    for f in facts:
        for m in TECH_STACK_RE.finditer(f):
            tok = m.group(1).strip(".,;").lower()
            if tok and tok not in found:
                found.append(tok)
    return found[:10]


def _bucket_facts(facts: list[str], buckets: list[tuple[re.Pattern, str]]) -> dict[str, list[str]]:
    """Assign each fact to the first matching bucket keyword pattern;
    unmatched facts go to '## Facts' (the flat fallback bucket)."""
    out: dict[str, list[str]] = {header: [] for _, header in buckets}
    out["## Facts"] = []
    for f in facts:
        placed = False
        for pat, header in buckets:
            if pat.search(f):
                out[header].append(f)
                placed = True
                break
        if not placed:
            out["## Facts"].append(f)
    return out


def assemble_body(vtype: str, summary: str, facts: list[str]) -> str:
    summary = (summary or "").strip()
    parts: list[str] = []

    if vtype == "repo":
        parts.append("## Overview\n\n" + (summary or "*(no summary extracted)*"))
        buckets = _bucket_facts(facts, [
            (re.compile(r"\b(does|serves|provides|responsible for|handles)\b", re.I), "## What it does"),
            (re.compile(r"\b(architecture|component|calls|communicates with|integrates with)\b", re.I), "## Architecture"),
        ])
        parts.append(_section("## What it does", buckets["## What it does"]))
        parts.append(_section("## Architecture", buckets["## Architecture"]))
        parts.append(_section("## Known Features", buckets["## Facts"]))
    elif vtype == "wiki":
        parts.append("## Definition\n\n" + (summary or "*(no summary extracted)*"))
        buckets = _bucket_facts(facts, [
            (re.compile(r"\b(related to|part of|integrates with|used by|used with)\b", re.I), "## Related Systems"),
            (re.compile(r"\b(gotcha|caveat|beware|careful|workaround|bug|issue)\b", re.I), "## Gotchas"),
        ])
        parts.append(_section("## Related Systems", buckets["## Related Systems"]))
        parts.append(_section("## Gotchas", buckets["## Gotchas"] + buckets["## Facts"]))
    elif vtype == "tool":
        parts.append("## Purpose\n\n" + (summary or "*(no summary extracted)*"))
        buckets = _bucket_facts(facts, [
            (re.compile(r"\b(config|env var|credential|located at|path)\b", re.I), "## Config Location"),
            (re.compile(r"\b(bug|issue|broken|workaround|limitation|quirk)\b", re.I), "## Known Issues"),
        ])
        parts.append(_section("## Config Location", buckets["## Config Location"]))
        parts.append(_section("## Known Issues", buckets["## Known Issues"] + buckets["## Facts"]))
    elif vtype == "decision":
        buckets = _bucket_facts(facts, [
            (re.compile(r"\b(because|constraint|problem|tension|deadline|compliance)\b", re.I), "## Context"),
            (re.compile(r"\b(decided|chose|chosen|picked)\b", re.I), "## Decision"),
            (re.compile(r"\b(rejected|instead of|chosen over|in favor of)\b", re.I), "## Why not alternatives"),
        ])
        ctx = ([summary] if summary else []) + buckets["## Context"]
        parts.append(_section("## Context", ctx))
        parts.append(_section("## Decision", buckets["## Decision"]))
        parts.append(_section("## Why not alternatives", buckets["## Why not alternatives"]))
        parts.append(_section("## Facts", buckets["## Facts"]))
    elif vtype == "person":
        notes = ([summary] if summary else []) + facts
        parts.append(_section("## Notes", notes))
    elif vtype == "architecture":
        parts.append("## Overview\n\n" + (summary or "*(no summary extracted)*"))
        parts.append("## Data Flow\n\n*TODO: describe how data/requests move between the systems above.*")
        parts.append(_section("## Key Components", facts))
    else:  # fallback
        notes = ([summary] if summary else []) + facts
        parts.append(_section("## Notes", notes))

    return "\n\n".join(p for p in parts if p.strip()) + "\n"


def _section(header: str, items: list[str]) -> str:
    if not items:
        return ""
    body = "\n".join(f"- {i}" for i in items)
    return f"{header}\n\n{body}"


def build_frontmatter(
    vtype: str, name: str, facts: list[str], reason: str, registry: dict,
    systems: list[str] | None = None,
) -> dict:
    if vtype == "repo":
        repo_entry = (registry.get("repos") or {}).get(kb_common.slugify(name)) or {}
        return {
            "type": "repo",
            "path": "TODO",
            "team": "TODO",
            "application": "TODO",
            "product": repo_entry.get("product"),
            "tech_stack": extract_tech_stack(facts),
            "status": "active",
        }
    if vtype == "wiki":
        return {"type": "wiki", "tags": []}
    if vtype == "tool":
        return {"type": "tool", "vendor": "TODO", "version": "TODO"}
    if vtype == "person":
        return {"type": "person", "role": "TODO", "owns": []}
    if vtype == "decision":
        return {"type": "decision", "date": "TODO", "supersedes": None}
    if vtype == "architecture":
        return {"type": "architecture", "systems": systems or []}
    return {"type": "fallback", "original_type_guess": reason}


def build_product_frontmatter(slug: str, product: dict) -> dict:
    return {
        "type": "product",
        "name": product.get("name", slug),
        "full_name": product.get("full_name", ""),
    }


def build_product_body(slug: str, product: dict, repo_links: list[tuple[str, str]]) -> str:
    """repo_links: list of (repo_name, relative_link_path) for repos in this
    product that actually got a vault file created — skip-listing registry
    entries with zero graph presence avoids dead links."""
    parts = [
        "## Overview\n\n*TODO: expand — what is "
        + product.get("full_name", product.get("name", slug))
        + ", who is it for, and why does it exist?*",
    ]
    if repo_links:
        body = "\n".join(f"- [{name}]({link})" for name, link in sorted(repo_links))
        parts.append(f"## Repositories\n\n{body}")
    else:
        parts.append("## Repositories\n\n*(none created yet — re-run `make kb-vault-seed` "
                      "once these repos have graph presence)*")
    return "\n\n".join(parts) + "\n"


# Speaker-role / structural meta-entities Graphiti sometimes extracts as
# if they were content entities — their "summary" is really an amalgamation
# of unrelated facts that happened to get attached to a generic node like
# "USER" or "ASSISTANT", not a real knowledge entity. Excluded at the
# source so this pollution doesn't leak into ANY vault type (not just
# architecture promotion, where it was first noticed).
NON_CONTENT_ENTITY_NAMES = {"USER", "ASSISTANT", "SYSTEM"}


def fetch_entities(session, group: str) -> list[dict]:
    return q(session, """
        MATCH (n:Entity {group_id: $gid})
        WHERE NOT n.name STARTS WITH 'session-'
          AND NOT n.name IN $excluded
        RETURN n.uuid AS uuid, n.name AS name, n.summary AS summary, labels(n) AS labels
    """, gid=group, excluded=list(NON_CONTENT_ENTITY_NAMES))


def fetch_facts(session, group: str, uuids: list[str], include_invalidated: bool) -> dict[str, list[str]]:
    invalid_clause = "" if include_invalidated else "AND r.invalid_at IS NULL"
    rows = q(session, f"""
        MATCH (n:Entity {{group_id: $gid}})-[r:RELATES_TO]-(m:Entity)
        WHERE n.uuid IN $uuids {invalid_clause}
        RETURN n.uuid AS uuid, r.fact AS fact
    """, gid=group, uuids=uuids)
    out: dict[str, list[str]] = {u: [] for u in uuids}
    for r in rows:
        out.setdefault(r["uuid"], []).append(r["fact"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default=DEFAULT_GROUP)
    ap.add_argument("--include-invalidated", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    base = kb_common.vault_path()
    if not args.dry_run and not base.exists():
        log.error("vault path does not exist: %s (run `make kb-vault-init` first)", base)
        return 1

    d = driver()
    try:
        with d.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
            entities = fetch_entities(s, args.group)
            uuids = [e["uuid"] for e in entities]
            facts_by_uuid = fetch_facts(s, args.group, uuids, args.include_invalidated) if uuids else {}
    finally:
        d.close()

    log.info("fetched %d entities for group=%s", len(entities), args.group)

    registry = kb_common.load_repo_registry()
    if not (registry.get("repos") or registry.get("products")):
        log.warning(
            "repo registry is empty (%s) — repo/product/architecture "
            "classification will be minimal; see setup/templates/vault/"
            "repo-registry.yaml", kb_common.repo_registry_path(),
        )

    created = 0
    flagged: list[str] = []
    skipped_existing = 0
    promoted_architecture = 0
    # repo slug -> (display name, relative link from products/<slug>.md) for
    # every repo that got a file created THIS run — feeds build_product_pages
    # so product pages only link repos that actually exist, no dead links.
    repo_links_by_product: dict[str, list[tuple[str, str]]] = {
        p: [] for p in (registry.get("products") or {})
    }
    # Multiple distinct entity names can slugify to the SAME target filename
    # (e.g. "my-lib-v2", "my-lib/v2", "my-lib/v2/" all -> my-lib-v2.md) — track
    # which filenames already contributed a product-page link so the same
    # repo doesn't show up multiple times under different display names.
    linked_repo_filenames: set[str] = set()

    bar = ProgressBar(total=len(entities))
    for i, e in enumerate(entities, start=1):
        name = e["name"] or ""
        summary = e.get("summary") or ""
        labels = [l for l in (e.get("labels") or []) if l != "Entity"]
        facts = kb_common.filter_facts(facts_by_uuid.get(e["uuid"], []))

        vtype, reason = classify(name, summary, labels, registry)
        vtype, systems = promote_to_architecture(vtype, name, summary, facts, registry)
        if systems:
            promoted_architecture += 1
            reason = f"promoted-architecture:{'+'.join(systems)}"
        fm = build_frontmatter(vtype, name, facts, reason, registry, systems)
        body = assemble_body(vtype, summary, facts)
        content = render_frontmatter(fm) + "\n\n" + body

        filename = kb_common.slugify(name) + ".md"
        if vtype == "fallback":
            target_dir = kb_common.needs_review_dir(base)
        else:
            target_dir = kb_common.vault_type_dir(base, vtype)
        target_path = target_dir / filename

        if target_path.exists():
            skipped_existing += 1
            bar.update(i, f"skip {name[:30]}")
            if vtype == "repo" and filename not in linked_repo_filenames:
                product = fm.get("product")
                if product in repo_links_by_product:
                    repo_links_by_product[product].append((name, f"../repo/{filename}"))
                    linked_repo_filenames.add(filename)
            continue

        if args.dry_run:
            log.info("[dry-run] would create %s (%s, reason=%s)", target_path, vtype, reason)
        else:
            target_dir.mkdir(parents=True, exist_ok=True)
            target_path.write_text(content)

        created += 1
        if vtype == "fallback":
            flagged.append(str(target_path))
        if vtype == "repo" and filename not in linked_repo_filenames:
            product = fm.get("product")
            if product in repo_links_by_product:
                repo_links_by_product[product].append((name, f"../repo/{filename}"))
                linked_repo_filenames.add(filename)
        bar.update(i, f"{vtype:<12} {name[:30]}")

    products_created = 0
    products_skipped = 0
    for slug, product in (registry.get("products") or {}).items():
        target_path = kb_common.vault_type_dir(base, "product") / f"{slug}.md"
        if target_path.exists():
            products_skipped += 1
            continue
        fm = build_product_frontmatter(slug, product)
        body = build_product_body(slug, product, repo_links_by_product.get(slug, []))
        content = render_frontmatter(fm) + "\n\n" + body
        if args.dry_run:
            log.info("[dry-run] would create product page %s", target_path)
        else:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(content)
        products_created += 1

    bar.finish()
    print(f"\ncreated={created} flagged={len(flagged)} skipped_existing={skipped_existing} "
          f"architecture_promoted={promoted_architecture} "
          f"products_created={products_created} products_skipped={products_skipped}")
    if flagged:
        print("\nFirst flagged files to review (_needs-review/):")
        for p in flagged[:20]:
            print(f"  - {p}")

    return 0


if __name__ == "__main__":
    _sys.exit(main())
