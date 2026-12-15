import { useState, type FormEvent } from 'react'
import { login } from '../api'

interface Props {
  notice: string | undefined
  onToken: (token: string) => void
}

export function Login({ notice, onToken }: Props) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)

  async function send(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(undefined)
    try {
      onToken(await login('demo', password))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Login failed.')
      setBusy(false)
    }
  }

  return (
    <form
      onSubmit={send}
      className="max-w-sm space-y-3 rounded-lg border border-slate-200 bg-white p-4"
    >
      {notice && <p className="text-sm text-slate-600">{notice}</p>}
      <label className="block text-sm font-medium">
        Password for the demo user
        <input
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="mt-1 w-full rounded border border-slate-300 px-2 py-1"
          required
        />
      </label>
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      <button
        disabled={busy}
        className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
      >
        Log in
      </button>
    </form>
  )
}
