import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { App } from './App'
import type { Run, RunEvent } from './types'

const base: Run = {
  run_id: 's4-1',
  status: 'answered',
  question: 'Which states?',
  approvals: [],
  calls: [
    { node: 'plan', provider: 'gemini', prompt_tokens: 100, output_tokens: 10, latency_s: 1 },
  ],
  cost_usd: 0.00004,
  latency_s: 1.2,
}
const planned: RunEvent = { seq: 0, type: 'step', node: 'plan' }
const waiting: RunEvent[] = [
  planned,
  {
    seq: 1,
    type: 'approval',
    run: {
      ...base,
      status: 'waiting_approval',
      approval: { reason: 'result', detail: 'the result will be exported to a file', rows: 2 },
    },
  },
]
const answered: RunEvent[] = [
  {
    seq: 2,
    type: 'done',
    run: {
      ...base,
      answer: '2 row(s).',
      approvals: [{ reason: 'the result will be exported to a file', approved: true }],
      result: {
        columns: ['state', 'orders'],
        rows: [['SP', 41746], ['RJ', 12852]],
        truncated: false,
      },
    },
  },
]

const sse = (events: RunEvent[]) =>
  new Response(events.map((e) => `id: ${e.seq}\ndata: ${JSON.stringify(e)}\n\n`).join(''))
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
const loggedIn = () => json({ access_token: 't' })
const accepted = () => json({ run_id: 's4-1' }, 202)

function serve(...replies: Response[]) {
  const spy = vi.spyOn(globalThis, 'fetch')
  for (const reply of replies) spy.mockResolvedValueOnce(reply)
  return spy
}

type User = ReturnType<typeof userEvent.setup>

async function logIn(user: User) {
  await user.type(screen.getByLabelText(/password/i), 'correct horse battery')
  await user.click(screen.getByRole('button', { name: 'Log in' }))
}

async function askQuestion(user: User) {
  await user.type(await screen.findByLabelText('Your question'), 'Which states?')
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  return screen.findByRole('article')
}

function start() {
  render(<App />)
  return userEvent.setup()
}

test('rows appear only after the user approves', async () => {
  const fetchSpy = serve(loggedIn(), accepted(), sse(waiting), accepted(), sse(answered))
  const user = start()
  await logIn(user)
  const card = await askQuestion(user)
  const prompt = await within(card).findByRole('alertdialog')
  expect(prompt).toHaveTextContent('exported to a file (2 rows)')
  expect(within(card).queryByText('SP')).not.toBeInTheDocument()

  await user.click(within(card).getByRole('button', { name: 'Approve' }))
  expect(await within(card).findByRole('cell', { name: 'SP' })).toBeInTheDocument()
  expect(within(card).getByRole('button', { name: 'Download CSV' })).toBeInTheDocument()
  expect(fetchSpy.mock.calls[3]?.[1]?.body).toBe('{"approved":true}')
  expect(fetchSpy.mock.calls[4]?.[0]).toBe('/v1/runs/s4-1/events?after=1')
})

test('a wrong password and a dropped connection are explained', async () => {
  serve(json({ detail: 'wrong username or password' }, 401))
  const user = start()
  await logIn(user)
  expect(await screen.findByRole('alert')).toHaveTextContent('wrong username or password')

  serve(loggedIn(), accepted(), sse([planned]))
  await user.click(screen.getByRole('button', { name: 'Log in' }))
  const card = await askQuestion(user)
  expect(await within(card).findByRole('alert')).toHaveTextContent('connection was lost')

  serve(sse(answered))
  await user.click(within(card).getByRole('button', { name: 'Reconnect' }))
  expect(await within(card).findByText('2 row(s).')).toBeInTheDocument()
})

test('an expired token returns to the login form', async () => {
  serve(loggedIn(), json({ detail: 'log in first' }, 401))
  const user = start()
  await logIn(user)
  await user.type(await screen.findByLabelText('Your question'), 'Which states?')
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(await screen.findByText(/session ended/i)).toBeInTheDocument()
})

test('a refused question shows the reason', async () => {
  const refused: Run = { ...base, status: 'refused', answer: 'I cannot delete data.' }
  serve(loggedIn(), accepted(), sse([{ seq: 0, type: 'done', run: refused }]))
  const user = start()
  await logIn(user)
  const card = await askQuestion(user)
  expect(await within(card).findByText('I cannot delete data.')).toBeInTheDocument()
  expect(within(card).getByText('Refused')).toBeInTheDocument()
})
