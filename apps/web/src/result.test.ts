import { planChart, toCsv } from './result'
import type { Cell } from './types'

const result = (columns: string[], rows: Cell[][]) => ({ columns, rows, truncated: false })

test('one number is a figure, not a chart', () => {
  expect(planChart(result(['orders'], [[99441]]))).toEqual({
    kind: 'figure',
    label: 'orders',
    value: 99441,
  })
})

test('categories get bars and time gets a line', () => {
  const states = result(['state', 'n'], [['SP', 2], ['RJ', 1]])
  expect(planChart(states)).toEqual({ kind: 'bar', x: 0, measures: [1] })
  expect(planChart(result(['month', 'n'], [['2017-01', 2], ['2017-02', 1]])).kind).toBe('line')
  const years = result(['order_year', 'n'], [[2017, 2], [2018, 1]])
  expect(planChart(years)).toEqual({ kind: 'line', x: 0, measures: [1] })
})

test('nothing is drawn when a chart would not help', () => {
  expect(planChart(result(['a', 'b'], [['x', 'y'], ['z', 'w']])).kind).toBe('none')
  expect(planChart(result(['state', 'n'], [['SP', 2]])).kind).toBe('none')
  const many: Cell[][] = Array.from({ length: 31 }, (_, i) => [`c${i}`, i])
  expect(planChart(result(['city', 'n'], many)).kind).toBe('none')
})

test('CSV quotes text and disarms formulas but keeps negative numbers', () => {
  const rows: Cell[][] = [['=1+1', -2], ['say "hi", ok', null]]
  expect(toCsv(result(['a', 'b'], rows))).toBe('a,b\r\n\'=1+1,-2\r\n"say ""hi"", ok",')
})
