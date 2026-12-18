import { useState, type FormEvent } from 'react'
import type { Strategy } from '../types'

const STRATEGIES: [Strategy, string][] = [
  ['s4', 'small model, Gemini on failure'],
  ['s3', 'small model, Gemini when unsure'],
  ['s2', 'small model first'],
  ['s1', 'Gemini only'],
  ['s5', 'Gemini, fixes its own errors'],
]

interface Props {
  busy: boolean
  onAsk: (question: string, strategy: Strategy) => void
}

export function AskForm({ busy, onAsk }: Props) {
  const [question, setQuestion] = useState('')
  const [strategy, setStrategy] = useState<Strategy>('s4')

  function send(event: FormEvent) {
    event.preventDefault()
    if (busy || !question.trim()) return
    onAsk(question.trim(), strategy)
    setQuestion('')
  }

  return (
    <form onSubmit={send} className="mt-4 space-y-2 rounded-lg border border-slate-200 bg-white p-3">
      <textarea
        aria-label="Your question"
        placeholder="How many orders were delivered in 2017?"
        value={question}
        maxLength={1000}
        rows={2}
        onChange={(e) => setQuestion(e.target.value)}
        className="w-full rounded border border-slate-300 px-2 py-1"
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="text-sm text-slate-600">
          SQL written by{' '}
          <select
            value={strategy}
            onChange={(e) => setStrategy(e.target.value as Strategy)}
            className="rounded border border-slate-300 bg-white px-1 py-0.5"
          >
            {STRATEGIES.map(([value, name]) => (
              <option key={value} value={value}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <button
          disabled={busy}
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
        >
          {busy ? 'Working…' : 'Ask'}
        </button>
      </div>
    </form>
  )
}
