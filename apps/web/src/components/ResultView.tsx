import { useState } from 'react'
import { formatCell, planChart, toCsv } from '../result'
import type { Result } from '../types'
import { ResultChart } from './ResultChart'

const SHOWN_ROWS = 100

export function ResultView({ result, exportable }: { result: Result; exportable: boolean }) {
  const plan = planChart(result)
  const [measure, setMeasure] = useState(0)

  function download() {
    const url = URL.createObjectURL(new Blob([toCsv(result)], { type: 'text/csv' }))
    const link = Object.assign(document.createElement('a'), { href: url, download: 'result.csv' })
    link.click()
    URL.revokeObjectURL(url)
  }

  const exportButton = exportable && (
    <button onClick={download} className="rounded border border-slate-400 px-3 py-1 text-sm">
      Download CSV
    </button>
  )
  if (plan.kind === 'figure') {
    return (
      <div className="space-y-2">
        <p>
          <span className="block text-sm text-slate-600">{plan.label}</span>
          <span className="text-4xl font-semibold">{formatCell(plan.value)}</span>
        </p>
        {exportButton}
      </div>
    )
  }
  const y = plan.kind === 'none' ? undefined : (plan.measures[measure] ?? plan.measures[0])
  return (
    <div className="space-y-2">
      {plan.kind !== 'none' && y !== undefined && (
        <figure>
          <figcaption className="flex justify-between text-sm font-medium">
            <span>
              {result.columns[y]} by {result.columns[plan.x]}
            </span>
            {plan.measures.length > 1 && (
              <select
                aria-label="Measure to chart"
                value={measure}
                onChange={(e) => setMeasure(Number(e.target.value))}
                className="rounded border border-slate-300 bg-white font-normal"
              >
                {plan.measures.map((column, i) => (
                  <option key={column} value={i}>
                    {result.columns[column]}
                  </option>
                ))}
              </select>
            )}
          </figcaption>
          <ResultChart result={result} kind={plan.kind} x={plan.x} y={y} />
        </figure>
      )}
      <div className="max-h-80 overflow-auto">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-white">
            <tr>
              {result.columns.map((name, i) => (
                <th key={i} className="border-b border-slate-300 px-2 py-1">
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="tabular-nums">
            {result.rows.slice(0, SHOWN_ROWS).map((row, r) => (
              <tr key={r} className="border-b border-slate-100">
                {row.map((cell, c) => (
                  <td
                    key={c}
                    className={`px-2 py-1 ${typeof cell === 'number' ? 'text-right' : ''}`}
                  >
                    {formatCell(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-slate-500">
        {result.rows.length > SHOWN_ROWS
          ? `First ${SHOWN_ROWS} of ${result.rows.length} rows.`
          : `${result.rows.length} row${result.rows.length === 1 ? '' : 's'}.`}
        {result.truncated ? ' The query was cut off at the row limit.' : ''}
      </p>
      {exportButton}
    </div>
  )
}
