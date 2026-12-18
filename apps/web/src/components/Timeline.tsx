import type { Step } from '../types'

const NAMES: Record<string, string> = {
  plan: 'Planned',
  docs: 'Searched the docs',
  generate: 'Wrote SQL',
  escalate: 'Asked Gemini',
  repair: 'Fixed the SQL',
  validate: 'Checked SQL',
  execute: 'Ran the query',
  gate: 'Checked the result',
  answer: 'Answered',
}

export function Timeline({ steps, running }: { steps: Step[]; running: boolean }) {
  return (
    <ol aria-label="Steps" className="flex flex-wrap gap-1 text-xs text-slate-600">
      {steps.map((step) => (
        <li key={step.seq} className="rounded-full bg-slate-100 px-2 py-0.5">
          {NAMES[step.node] ?? step.node}
          {step.node === 'generate' && step.generator ? ` (${step.generator} model)` : ''}
          {step.fallback ? `, escalating: ${step.fallback}` : ''}
        </li>
      ))}
      {running && (
        <li role="status" className="px-2 py-0.5">
          Working…
        </li>
      )}
    </ol>
  )
}
