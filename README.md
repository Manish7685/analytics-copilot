# Cost-aware analytics copilot

Can a routed system (a small fine-tuned SQL model for routine queries, Gemini for the rest) match a
Gemini-only agent at a fraction of the cost? This project builds that system over MCP tools and
measures it. It is under construction: **no results yet**. Design: [`docs/design/COP-1_design.md`](docs/design/COP-1_design.md).

Built so far: the Olist warehouse in DuckDB and a reviewed question set with a frozen 100-question test split
(COP-1); the SQL sandbox, two MCP tool servers and the LangGraph supervisor with approval and
checkpoints (COP-2); the routing strategies and evaluation harness (COP-3). The development runs were used only to
find faults in the harness and to tune; the test run is in progress and there are no reportable results yet.

## Setup

Needs Python 3.12 (through [`uv`](https://docs.astral.sh/uv/)) and Docker.

```sh
uv sync
uv run python -m copilot_warehouse build   # downloads Olist (45 MB, no account) into data/
uv run pytest
cp .env.example .env                       # then set COP_INTERNAL_TOKEN
docker compose up -d --build --wait        # UI on http://127.0.0.1:8081, gateway on 8080
```

## Ask a question (terminal)

Run the released SQL API on port 8010 and RAG API on port 8000, set `COP_GEMINI_API_KEY` and
`COP_INTERNAL_TOKEN`, then:

```sh
SQL_API_URL=http://127.0.0.1:8010 uv run python -m copilot_mcp_sql &
uv run python -m copilot_mcp_docs &
uv run python -m copilot_supervisor "How many orders were delivered in 2017?"
```

## API

The gateway serves the same agent over HTTP on port 8080. Besides the variables above it needs
`COP_JWT_SECRET` and `COP_DEMO_PASSWORD` (see `.env.example`).

```sh
uv run python -m copilot_gateway
```

| Route | Does |
|---|---|
| `POST /v1/auth/token` | log in as `demo`; returns a one-hour bearer token |
| `POST /v1/runs` | ask a question (`strategy` s1 to s4, default s4); returns a run id |
| `GET /v1/runs/{id}/events` | server-sent events: each step, then `approval` or `done` |
| `GET /v1/runs/{id}` | the run: status, SQL, result, citations, calls, cost, latency |
| `POST /v1/runs/{id}/approval` | approve or refuse a paused run |

Result rows are returned only after the approval gate has cleared them.

### Web UI

With the gateway running (Node 24):

```sh
cd apps/web && npm ci && npm run dev   # http://localhost:5173, proxies /v1 to the gateway
```

It shows each step as it happens, asks for approval when the gate pauses a run, and displays the
result with a chart, cited sources, the SQL, and each call's tokens, time and cost.

## Question set

Drafting needs `COP_GEMINI_API_KEY` and the Version-Aware RAG API (`vrag serve`) on port 8000.

```sh
uv run python -m copilot_eval draft     # top up the quotas; cached and resumable
uv run python -m copilot_eval export    # eval/questions/review.csv
uv run python -m copilot_eval apply     # after marking approve / reject
uv run python -m copilot_eval verify    # gold SQL still gives the stored answers
uv run python -m copilot_eval freeze    # hash the test split once all are reviewed
```

## Evaluation

With both MCP servers running (above) and a reviewed question set:

```sh
uv run python -m copilot_eval run --strategy s1 --split dev   # s1 to s4; resumable
uv run python -m copilot_eval tune                            # S3 threshold from the s1-s3 dev runs
uv run python -m copilot_eval score --split dev               # report.md from the stored runs
```

The test split is frozen (hash in `eval/questions/test_freeze.json`) and `run --split test` refuses to start
if it changes. Use `--split adversarial` for the adversarial questions.

Reports: [`docs/reports/COP_technical_report.md`](docs/reports/COP_technical_report.md) (routing
results) and [`docs/reports/COP-4_security.md`](docs/reports/COP-4_security.md) (attacks and faults).

## Data licence

The [Olist dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) is
**CC BY-NC-SA 4.0** (non-commercial, share-alike). It is downloaded by you, never committed here and
never baked into an image. Gold answers in `eval/questions/` are derived from it and carry the same
licence. Documentation quotes are from the DuckDB documentation (MIT).

Code: MIT, see [`LICENSE`](LICENSE).
