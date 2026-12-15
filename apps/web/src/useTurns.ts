import { useCallback, useState } from 'react'
import { ApiError, ask, decide, follow } from './api'
import type { Run, RunEvent, Step, Strategy } from './types'

export interface Turn {
  key: number
  question: string
  runId?: string
  steps: Step[]
  lastSeq: number
  run?: Run
  problem?: string
}

export function useTurns(token: string, onExpired: () => void) {
  const [turns, setTurns] = useState<Turn[]>([])

  const update = useCallback((key: number, change: (turn: Turn) => Turn) => {
    setTurns((all) => all.map((turn) => (turn.key === key ? change(turn) : turn)))
  }, [])

  const fail = useCallback(
    (key: number, error: unknown) => {
      if (error instanceof ApiError && error.status === 401) return onExpired()
      const problem = error instanceof Error ? error.message : 'Something went wrong.'
      update(key, (turn) => ({ ...turn, problem }))
    },
    [onExpired, update],
  )

  const receive = useCallback(
    (key: number) => (event: RunEvent) =>
      update(key, (turn) =>
        event.type === 'step'
          ? { ...turn, lastSeq: event.seq, steps: [...turn.steps, event] }
          : { ...turn, lastSeq: event.seq, run: event.run },
      ),
    [update],
  )

  const submit = useCallback(
    async (question: string, strategy: Strategy) => {
      const key = Date.now() + Math.random()
      setTurns((all) => [...all, { key, question, steps: [], lastSeq: -1 }])
      try {
        const runId = await ask(token, question, strategy)
        update(key, (turn) => ({ ...turn, runId }))
        await follow(token, runId, -1, receive(key))
      } catch (error) {
        fail(key, error)
      }
    },
    [token, update, receive, fail],
  )

  /** Carry on following a run, after a decision or a dropped connection. */
  const resume = useCallback(
    async (turn: Turn, approved?: boolean) => {
      const { key, runId, lastSeq } = turn
      if (!runId) return
      update(key, (t) => {
        const next = { ...t }
        delete next.problem
        if (approved !== undefined) delete next.run
        return next
      })
      try {
        if (approved !== undefined) await decide(token, runId, approved)
        await follow(token, runId, lastSeq, receive(key))
      } catch (error) {
        fail(key, error)
      }
    },
    [token, update, receive, fail],
  )

  return { turns, submit, resume }
}
