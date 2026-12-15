import { useCallback, useState } from 'react'
import { AskForm } from './components/AskForm'
import { Login } from './components/Login'
import { TurnCard } from './components/TurnCard'
import { useTurns } from './useTurns'

export function App() {
  const [token, setToken] = useState<string>()
  const [notice, setNotice] = useState<string>()
  const expired = useCallback(() => {
    setToken(undefined)
    setNotice('Your session ended. Log in again.')
  }, [])
  return (
    <main className="mx-auto max-w-4xl px-4 py-6">
      <h1 className="text-xl font-semibold">Analytics copilot</h1>
      <p className="mb-4 text-sm text-slate-600">
        Questions about the Olist marketplace data (2016 to 2018) and about DuckDB.
      </p>
      {token ? (
        <Chat token={token} onExpired={expired} />
      ) : (
        <Login notice={notice} onToken={setToken} />
      )}
    </main>
  )
}

function Chat({ token, onExpired }: { token: string; onExpired: () => void }) {
  const { turns, submit, resume } = useTurns(token, onExpired)
  const busy = turns.some((turn) => !turn.run && !turn.problem)
  return (
    <>
      <div className="space-y-4">
        {turns.map((turn) => (
          <TurnCard key={turn.key} turn={turn} onResume={resume} />
        ))}
      </div>
      <AskForm busy={busy} onAsk={submit} />
    </>
  )
}
