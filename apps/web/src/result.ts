import type { Cell, Result } from './types'

export type ChartPlan =
  | { kind: 'figure'; label: string; value: number }
  | { kind: 'bar' | 'line'; x: number; measures: number[] }
  | { kind: 'none' }

export const MAX_BARS = 30
const DATE = /^\d{4}(-\d{2}(-\d{2}([ T][\d:.]+)?)?)?$/

/** What, if anything, to draw: one number is a figure, dates a line, categories bars. */
export function planChart({ columns, rows }: Result): ChartPlan {
  const numeric = columns.map(
    (_, i) =>
      rows.some((r) => r[i] !== null) &&
      rows.every((r) => r[i] === null || typeof r[i] === 'number'),
  )
  const only = rows[0]?.[0]
  if (rows.length === 1 && columns.length === 1 && typeof only === 'number') {
    return { kind: 'figure', label: columns[0] ?? '', value: only }
  }
  if (rows.length < 2) return { kind: 'none' }
  // The dimension is the first text column, else the first column (a year or month number).
  const text = numeric.findIndex((isNumber) => !isNumber)
  const x = text === -1 ? 0 : text
  const measures = columns.map((_, i) => i).filter((i) => i !== x && numeric[i])
  if (measures.length === 0) return { kind: 'none' }
  const time =
    rows.every((r) => DATE.test(String(r[x]))) ||
    /year|month|week|day|date|quarter/i.test(columns[x] ?? '')
  if (time) return { kind: 'line', x, measures }
  return rows.length <= MAX_BARS ? { kind: 'bar', x, measures } : { kind: 'none' }
}

export function formatCell(value: Cell): string {
  if (value === null) return '—'
  if (typeof value === 'number') return value.toLocaleString('en-US', { maximumFractionDigits: 4 })
  return String(value)
}

/** CSV with a guard against text that a spreadsheet would run as a formula. */
export function toCsv({ columns, rows }: Result): string {
  const field = (value: Cell) => {
    let text = value === null ? '' : String(value)
    if (typeof value === 'string' && /^[=+\-@\t\r]/.test(text)) text = `'${text}`
    return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text
  }
  return [columns, ...rows].map((row) => row.map(field).join(',')).join('\r\n')
}
