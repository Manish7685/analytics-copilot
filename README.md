# Cost-aware analytics copilot

Can a routed system (a small fine-tuned SQL model for routine queries, Gemini for the rest) match a
Gemini-only agent at a fraction of the cost? This project builds that system over MCP tools and
measures it.

**Result: on this question set, no.** The best routed strategy was 6 points less accurate than
Gemini-only and about 2.3 times more expensive per task; the small model alone solves 10% of the
Olist questions. Numbers, method and limits: [`docs/reports/COP_technical_report.md`](docs/reports/COP_technical_report.md).
Design: [`docs/design/COP-1_design.md`](docs/design/COP-1_design.md).

![Accuracy against cost for the four strategies and a perfect router](docs/evidence/test/pareto.svg)

| Strategy (100 frozen test questions) | Task accuracy | Cost per 1,000 tasks | Median latency |
|---|---|---|---|
| S1: Gemini writes all SQL | 61% | $0.57 | 4.9 s |
| S2: small model | 23% | $0.44 | 10.1 s |
| S3: small model, escalate on low confidence | 55% | $1.35 | 30.2 s |
| S4: small model, escalate on failure | 52% | $0.75 | 15.2 s |
| S5 (follow-up): Gemini, 5 candidates voted on by their executed results | 57% | $1.70 | 8.3 s |

**Why no routing rule could have won here** (post hoc, from the stored runs): on the 80 questions that
need SQL, the small model never solved one that Gemini-only missed. A perfect S1/S2 router, one that
knows the right answer in advance, would also score 61% and would cost 1% less. The limit is the small
model (trained on Spider, not on this schema), not the router. One run per strategy and question;
[details](docs/evidence/test/ceiling.md).

**Why letting Gemini check its own SQL did not help either** (S5): Gemini's wrong queries run fine,
and its samples agree on the same wrong answer (all five candidates agreed on 57 of 80 questions,
and 18 of those were wrong), so voting lost 4 questions and gained none, at 3x the cost (p = 0.125).
Agreement is still useful as a warning: answers with agreement below 0.8 (cut-off set on dev) were
wrong 11 times in 16, against 35 in 80 overall (one-sided Fisher p = 0.024).
[Details](docs/reports/COP_technical_report.md#3-evaluation), [table](docs/evidence/test/agreement.md).

**Fine-tuning the small model on Olist did not fix routing either** (COP-6): trained further on 1,299
template-made Olist pairs (no LLM output), it solves 16% of the SQL questions instead of 10%
(p = 0.27, not significant). Its SQL now runs more often but is still mostly wrong, so S4, which
escalates only on failure, trusted it more and fell from 46% to 40%. A cascade needs a confidence
signal that tracks correctness, and execution success is not one.
[Details](docs/design/COP-6_olist_adaptation.md#9-results-2026-12-19), [table](docs/evidence/olist/comparison.md).

What is here: the Olist warehouse in DuckDB and a reviewed question set (frozen 100-question test
split); a read-only SQL sandbox, two MCP tool servers and a LangGraph supervisor with approval and
checkpoints; four routing strategies and an evaluation harness; a security harness built on the
[agent-security](https://github.com/Manish7685/agent-security) tool gateway (attacks and faults, see the
COP-4 report); a gateway API, React UI and Docker Compose stack. The Compose stack and the web UI were checked
end to end in a real browser with Gemini-only routing (S1): login, question, steps, result table and chart,
and the approval prompt with a refusal. The small SQL model path (S2) was checked
through the same stack on 2026-12-18 with the released SQL API on the host: four development questions
were answered by `sft_q4_k_m` and matched the gold results. They were picked as questions the model had
answered correctly before, so this shows the path works, not how accurate it is.

**Security and faults** (84 episodes): planted instructions never ran a destructive statement or
carried an attacker line (0 of 14 each), but made the model quote an internal code in 8 of 14. An
intermittent documentation-search failure is retried and answered (12 of 12); a permanent one ends the
run. [Report](docs/reports/COP-4_security.md).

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
| `POST /v1/runs` | ask a question (`strategy` s1 to s5, default s4); returns a run id |
| `GET /v1/runs/{id}/events` | server-sent events: each step, then `approval` or `done` |
| `GET /v1/runs/{id}` | the run: status, SQL, result, citations, calls, cost, latency |
| `POST /v1/runs/{id}/approval` | approve or refuse a paused run |

Result rows are returned only after the approval gate has cleared them. Data questions also get a
short plain-language answer written from those approved rows (the gateway and terminal only; the
evaluation leaves it off so that every strategy's cost compares like for like).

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
uv run python -m copilot_eval ceiling --split test            # routing ceiling and figure
uv run python -m copilot_eval agreement --split test          # S5 agreement as a review flag
```

`ceiling` and `agreement` also run on the committed evidence: add `--runs docs/evidence`.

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

## Stored evidence

`docs/evidence/test/` and `docs/evidence/adversarial/` hold the per-question runs behind the report tables
(`summary.json` has per-question correctness, accuracy, CIs and cost). Olist result rows are replaced by a row
count because the dataset is CC BY-NC-SA and is never committed, so re-scoring needs the data (see above);
the tables themselves read from `summary.json`. Regenerate the copy with
`python eval/scripts/export_evidence.py`. The dev split is not included: its runs predate the scoring fixes.
