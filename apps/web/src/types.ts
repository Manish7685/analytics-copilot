// The gateway's JSON (apps/gateway/src/copilot_gateway/runs.py).
export type Strategy = 's1' | 's2' | 's3' | 's4' | 's5'

export type Status =
  | 'running'
  | 'waiting_approval'
  | 'answered'
  | 'clarify'
  | 'refused'
  | 'withheld'
  | 'failed'
  | 'interrupted'

export type Cell = string | number | boolean | null

export interface Call {
  node: string
  provider: string
  latency_s?: number
  latency_ms?: number
  prompt_tokens?: number | null
  output_tokens?: number | null
  cached?: boolean
  error?: string
}

export interface Citation {
  chunk_id: string
  snippet: string
  version?: string
  source_path?: string
  section?: string
}

export interface Result {
  columns: string[]
  rows: Cell[][]
  truncated: boolean
}

export interface Approval {
  reason: string
  detail: string
  sql?: string
  rows?: number
}

export interface Run {
  run_id: string
  status: Status
  question: string
  generator?: string
  fallback?: string
  confidence?: number
  final_sql?: string
  approvals: { reason: string; approved: boolean }[]
  calls: Call[]
  cost_usd: number | null
  latency_s: number
  error?: string
  approval?: Approval
  answer?: string
  result?: Result | null
  citations?: Citation[]
}

export interface Step {
  seq: number
  type: 'step'
  node: string
  generator?: string
  fallback?: string
}

export type RunEvent = Step | { seq: number; type: 'approval' | 'done'; run: Run }
