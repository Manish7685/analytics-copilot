import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { formatCell } from '../result'
import type { Cell, Result } from '../types'

// One series, so one hue (the validated reference blue) and no legend: the caption names it.
const HUE = '#2a78d6'
const GRID = '#e2e8f0'
const INK = { fontSize: 12, fill: '#475569' }
const compact = new Intl.NumberFormat('en-US', { notation: 'compact' })
const short = (value: number) => compact.format(value)

interface Props {
  result: Result
  kind: 'bar' | 'line'
  x: number
  y: number
}

export function ResultChart({ result, kind, x, y }: Props) {
  const data = result.rows.map((row) => ({ name: formatCell(row[x] ?? null), value: row[y] }))
  const tooltip = (
    <Tooltip
      formatter={(value) => [formatCell(value as Cell), result.columns[y]]}
      cursor={{ fill: '#f1f5f9' }}
    />
  )
  if (kind === 'line') {
    return (
      <ResponsiveContainer width="100%" height={260}>
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 8 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey="name" tick={INK} tickLine={false} />
          <YAxis tick={INK} tickLine={false} axisLine={false} tickFormatter={short} />
          {tooltip}
          <Line
            dataKey="value"
            stroke={HUE}
            strokeWidth={2}
            dot={false}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    )
  }
  // Horizontal bars keep category names readable.
  return (
    <ResponsiveContainer width="100%" height={Math.max(120, data.length * 26 + 40)}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 16, bottom: 4, left: 8 }}>
        <CartesianGrid stroke={GRID} horizontal={false} />
        <XAxis type="number" tick={INK} tickLine={false} tickFormatter={short} />
        <YAxis
          type="category"
          dataKey="name"
          width={140}
          tick={INK}
          tickLine={false}
          interval={0}
        />
        {tooltip}
        <Bar
          dataKey="value"
          fill={HUE}
          barSize={18}
          radius={[0, 4, 4, 0]}
          isAnimationActive={false}
        />
      </BarChart>
    </ResponsiveContainer>
  )
}
