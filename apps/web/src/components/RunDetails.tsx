import type { Call, Run } from '../types'

const seconds = (call: Call) => (call.latency_s ?? 0) + (call.latency_ms ?? 0) / 1000

export function RunDetails({ run }: { run: Run }) {
  const summary = [
    run.generator && `SQL by ${run.generator} model`,
    run.fallback && `escalated: ${run.fallback}`,
    run.confidence !== undefined && `confidence ${run.confidence.toFixed(2)}`,
    `${run.latency_s.toFixed(1)} s`,
    run.cost_usd === null ? 'cost unknown' : `$${run.cost_usd.toFixed(6)} at list price`,
  ].filter(Boolean)
  return (
    <details className="text-sm text-slate-600">
      <summary className="cursor-pointer">{summary.join(' · ')}</summary>
      {run.final_sql && (
        <pre className="my-2 overflow-x-auto rounded bg-slate-100 p-2 text-xs">{run.final_sql}</pre>
      )}
      <table className="mt-2 w-full text-left text-xs">
        <thead>
          <tr>
            <th>Call</th>
            <th>Provider</th>
            <th className="text-right">Tokens in / out</th>
            <th className="text-right">Seconds</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {run.calls.map((call, i) => (
            <tr key={i} className="border-t border-slate-200">
              <td>{call.node}</td>
              <td>
                {call.provider}
                {call.cached ? ' (cached)' : ''}
                {call.error ? `: ${call.error}` : ''}
              </td>
              <td className="text-right">
                {call.prompt_tokens ?? '—'} / {call.output_tokens ?? '—'}
              </td>
              <td className="text-right">{seconds(call).toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  )
}
