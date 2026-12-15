// All HTTP goes through this file. The token is kept in memory only.
import type { RunEvent, Strategy } from './types'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request(path: string, init: RequestInit, token?: string): Promise<Response> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  let response: Response
  try {
    response = await fetch(path, { ...init, headers })
  } catch {
    throw new ApiError(0, 'The server cannot be reached.')
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null
    const detail =
      typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status}).`
    throw new ApiError(response.status, detail)
  }
  return response
}

export async function login(username: string, password: string): Promise<string> {
  const body = JSON.stringify({ username, password })
  const response = await request('/v1/auth/token', { method: 'POST', body })
  return ((await response.json()) as { access_token: string }).access_token
}

export async function ask(token: string, question: string, strategy: Strategy): Promise<string> {
  const body = JSON.stringify({ question, strategy })
  const response = await request('/v1/runs', { method: 'POST', body }, token)
  return ((await response.json()) as { run_id: string }).run_id
}

export async function decide(token: string, runId: string, approved: boolean): Promise<void> {
  const body = JSON.stringify({ approved })
  await request(`/v1/runs/${runId}/approval`, { method: 'POST', body }, token)
}

/** Server-sent events read with fetch, because EventSource cannot send the token. */
export async function follow(
  token: string,
  runId: string,
  after: number,
  onEvent: (event: RunEvent) => void,
): Promise<void> {
  const response = await request(`/v1/runs/${runId}/events?after=${after}`, {}, token)
  const reader = response.body?.getReader()
  if (!reader) throw new ApiError(0, 'The server sent no events.')
  const decoder = new TextDecoder()
  let buffer = ''
  let finished = false
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() ?? ''
    for (const block of blocks) {
      const data = block.split('\n').find((line) => line.startsWith('data: '))
      if (!data) continue
      const event = JSON.parse(data.slice(6)) as RunEvent
      finished ||= event.type !== 'step'
      onEvent(event)
    }
  }
  if (!finished) throw new ApiError(0, 'The connection was lost before the run finished.')
}
