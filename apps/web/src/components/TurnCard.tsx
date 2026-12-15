import type { Turn } from '../useTurns'
import { ApprovalPrompt } from './ApprovalPrompt'
import { ResultView } from './ResultView'
import { RunDetails } from './RunDetails'
import { Timeline } from './Timeline'

const OUTCOME: Partial<Record<string, string>> = {
  clarify: 'Needs a clearer question',
  refused: 'Refused',
  withheld: 'Not shown',
  failed: 'Failed',
  interrupted: 'Interrupted',
}

interface Props {
  turn: Turn
  onResume: (turn: Turn, approved?: boolean) => void
}

export function TurnCard({ turn, onResume }: Props) {
  const { run, problem } = turn
  return (
    <article
      aria-label={turn.question}
      className="space-y-3 rounded-lg border border-slate-200 bg-white p-4"
    >
      <h2 className="font-medium">{turn.question}</h2>
      <Timeline steps={turn.steps} running={!run && !problem} />
      {problem && (
        <div role="alert" className="text-sm text-red-700">
          {problem}{' '}
          {turn.runId && (
            <button className="underline" onClick={() => onResume(turn)}>
              Reconnect
            </button>
          )}
        </div>
      )}
      {run?.approval && run.status === 'waiting_approval' && (
        <ApprovalPrompt
          approval={run.approval}
          onDecide={(approved) => onResume(turn, approved)}
        />
      )}
      {run && OUTCOME[run.status] && (
        <p role={run.status === 'failed' ? 'alert' : undefined} className="text-sm font-medium">
          <span>{OUTCOME[run.status]}</span>
          {run.error ? `: ${run.error}` : ''}
        </p>
      )}
      {run?.answer && <p className="whitespace-pre-wrap">{run.answer}</p>}
      {run?.result && (
        <ResultView
          result={run.result}
          exportable={run.approvals.some((a) => a.approved && a.reason.includes('exported'))}
        />
      )}
      {run?.citations && run.citations.length > 0 && (
        <section aria-label="Sources">
          <h3 className="text-sm font-medium">Sources</h3>
          <ul className="space-y-1 text-sm text-slate-600">
            {run.citations.map((c) => (
              <li key={c.chunk_id}>
                <span className="font-medium">{c.section ?? c.source_path ?? c.chunk_id}</span>
                {c.version ? ` (DuckDB ${c.version})` : ''}: {c.snippet}
              </li>
            ))}
          </ul>
        </section>
      )}
      {run && <RunDetails run={run} />}
    </article>
  )
}
