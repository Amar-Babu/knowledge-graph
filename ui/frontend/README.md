# KB Query UI — Frontend

Local-only React app for asking natural-language questions over the knowledge
graph and managing the underlying Neo4j database.

## Stack

Vite + React 19 + TypeScript, Tailwind CSS v4, shadcn/ui (CLI-vendored, built
on `@base-ui/react`), TanStack Query v5, Zustand v5 (persisted UI state),
react-router-dom v6, `@microsoft/fetch-event-source` for SSE streaming,
react-hook-form + zod for forms.

## Getting started

```bash
npm install
npm run dev      # http://localhost:5173, proxies /api -> http://127.0.0.1:8787
```

```bash
npm run build    # type-checks with tsc -b, then outputs static assets to ./dist
npm run lint      # eslint (flat config) + typescript-eslint
```

The dev server proxies all `/api/*` requests to the FastAPI backend
(`vite.config.ts`). If the backend isn't running, every screen falls back to
a "Backend unreachable" state with a Retry button instead of crashing.

## Structure

- `src/api/` — typed fetch wrappers per resource (`query`, `models`, `db`,
  `settings`, `config`, `facts`, `jobs`), all going through `client.ts`'s
  `fetchJson` / `ApiError`.
- `src/types/api.ts` — API request/response shapes.
- `src/pages/` — the four screens (Chat, Model, Database, Settings).
- `src/components/chat/` — hand-rolled chat thread (message list, composer,
  markdown rendering, citation chips, fact detail sheet).
- `src/hooks/useChatController.ts` — owns SSE streaming state for the chat
  thread (throttled token buffering, abort/stop, citations, error handling).
- `src/store/useUiStore.ts` — persisted theme / sidebar / chat scope state.
