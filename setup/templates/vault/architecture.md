---
type: architecture
systems: [example-repo-a, example-repo-b]
---

<!--
  Architecture pages describe a cross-cutting system or pipeline that spans
  MULTIPLE repos — not a single repo's own internals (that belongs in the
  repo's own Architecture section, see repo.md). `systems:` lists the
  registry repo slugs this doc concerns; vault_seed_from_graph.py's
  promote_to_architecture() auto-creates one when a generic entity's facts
  strongly reference 2+ registry repos together. The live harvester can
  also create these going forward for cross-repo flows a session touches.
-->

## Overview

*One paragraph: what this cross-cutting system/pipeline does end to end.*

## Data Flow

*How data/requests move between the systems listed above — human-authored,
not auto-generated.*

## Key Components

*Notable pieces worth remembering — not a changelog, just durable facts.*
