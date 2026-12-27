import { fetchEventSource } from '@microsoft/fetch-event-source'
import { fetchJson } from './client'
import type { Citation, QueryRequest, QueryResponse } from '@/types/api'

export function queryOnce(body: Omit<QueryRequest, 'stream'>) {
  return fetchJson<QueryResponse>('/query', {
    method: 'POST',
    body: JSON.stringify({ ...body, stream: false }),
  })
}

export interface StreamQueryHandlers {
  onToken: (delta: string) => void
  onCitations: (citations: Citation[]) => void
  onDone: () => void
  onError: (message: string) => void
}

export function streamQuery(
  body: Omit<QueryRequest, 'stream'>,
  handlers: StreamQueryHandlers,
  signal: AbortSignal,
) {
  return fetchEventSource('/api/query', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...body, stream: true }),
    signal,
    async onopen(res) {
      if (!res.ok) {
        throw new Error(`Query stream failed to open (${res.status})`)
      }
    },
    onmessage(ev) {
      switch (ev.event) {
        case 'token':
          handlers.onToken(ev.data)
          break
        case 'citations':
          try {
            handlers.onCitations(JSON.parse(ev.data) as Citation[])
          } catch {
            handlers.onCitations([])
          }
          break
        case 'done':
          handlers.onDone()
          break
        case 'error': {
          let message = 'Something went wrong while streaming the answer.'
          try {
            message = (JSON.parse(ev.data) as { message: string }).message ?? message
          } catch {
            // ignore parse errors, use default message
          }
          handlers.onError(message)
          break
        }
      }
    },
    onerror(err) {
      handlers.onError(err instanceof Error ? err.message : 'Connection to backend lost.')
      // rethrow to stop the built-in retry loop — we surface the error instead of silently retrying
      throw err
    },
  })
}
