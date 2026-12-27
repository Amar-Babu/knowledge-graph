---
type: repo
path: ~/Repositories/example-service
team: platform-infra
application: payments
tech_stack: [go, postgres, kubernetes]
status: active
---

<!--
  Recent Branches convention: each bullet carries an inline entry-date comment,
  e.g. "- feature/foo <!-- entry-date: 2026-06-01 -->". The harvester mechanically
  drops bullets older than `prune_after` (see that section) on every rewrite, so
  this list stays a rolling window instead of growing forever.
-->

## Overview

*One paragraph: what this repo/system does and why it exists.*

## What it does

*Bullet list of concrete capabilities or responsibilities.*

- Serves the payments-authorization API
- Emits reconciliation events to the ledger topic

## Architecture

*Key components, data flow, and how this repo fits into the wider system.*

## Known Features

*Notable features worth remembering — not a changelog, just durable facts.*

## Recent Branches

<!-- prune_after: 30d -->
*Rolling window of active/recent branches. Bullets older than 30 days are pruned automatically.*

- feature/retry-backoff <!-- entry-date: 2026-07-01 -->
- fix/webhook-signature <!-- entry-date: 2026-06-28 -->
