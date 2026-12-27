export class ApiError extends Error {
  status: number
  body?: unknown

  constructor(message: string, status: number, body?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.body = body
  }
}

async function parseErrorBody(res: Response): Promise<{ message: string; body?: unknown }> {
  const text = await res.text()
  if (!text) return { message: res.statusText || `Request failed (${res.status})` }
  try {
    const json = JSON.parse(text)
    const message =
      (json && (json.message || json.detail || json.error)) || res.statusText || 'Request failed'
    return { message: typeof message === 'string' ? message : JSON.stringify(message), body: json }
  } catch {
    return { message: text }
  }
}

export async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    })
  } catch {
    throw new ApiError('Backend unreachable. Is the KB Query API running?', 0)
  }

  if (!res.ok) {
    const { message, body } = await parseErrorBody(res)
    throw new ApiError(message, res.status, body)
  }

  if (res.status === 204) {
    return undefined as T
  }

  return (await res.json()) as T
}

export function getJson<T>(path: string): Promise<T> {
  return fetchJson<T>(path, { method: 'GET' })
}

export function postJson<T>(path: string, body?: unknown): Promise<T> {
  return fetchJson<T>(path, { method: 'POST', body: body !== undefined ? JSON.stringify(body) : undefined })
}

export function putJson<T>(path: string, body?: unknown): Promise<T> {
  return fetchJson<T>(path, { method: 'PUT', body: body !== undefined ? JSON.stringify(body) : undefined })
}
