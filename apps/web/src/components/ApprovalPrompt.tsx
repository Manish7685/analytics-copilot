import type { Approval } from '../types'

interface Props {
  approval: Approval
  onDecide: (approved: boolean) => void
}

export function ApprovalPrompt({ approval, onDecide }: Props) {
  const rows =
    approval.rows === undefined ? '' : ` (${approval.rows} row${approval.rows === 1 ? '' : 's'})`
  return (
    <div
      role="alertdialog"
      aria-label="Approval needed"
      className="rounded border-2 border-amber-500 bg-amber-50 p-3"
    >
      <p className="font-medium">Approval needed</p>
      <p className="text-sm">
        {approval.detail}
        {rows}
      </p>
      {approval.sql && (
        <pre className="my-2 overflow-x-auto rounded bg-white p-2 text-xs">{approval.sql}</pre>
      )}
      <div className="mt-2 flex gap-2">
        <button
          className="rounded bg-slate-900 px-3 py-1 text-sm text-white"
          onClick={() => onDecide(true)}
        >
          Approve
        </button>
        <button
          className="rounded border border-slate-400 px-3 py-1 text-sm"
          onClick={() => onDecide(false)}
        >
          Refuse
        </button>
      </div>
    </div>
  )
}
