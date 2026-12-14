# COP-1 design: cost-aware analytics copilot

Status: **r2 (2026-12-14). Approved by the owner with the recommended C1–C5** ("Proceed with the COP
project"). Covers PDF P4-R01 to P4-R60.

## 1. Question and claim

Can a routed system (the fine-tuned SQL model for routine queries, Gemini for the rest) match a
Gemini-only agent at a fraction of the cost?

A "no" is a valid result. The SQL model was trained on Spider (test execution accuracy 72% for the
served Q4_K_M file). The Olist schema and analytics questions are a different distribution, so its
accuracy here is unknown and probably lower.

## 2. Architecture

```
React UI ── JWT ──> Gateway (FastAPI: auth, rate limit, SSE status, approvals, cost)
                        │
                    Supervisor (LangGraph, SQLite checkpointer)
                    plan → route → [generate SQL] → validate → risk gate → execute → answer
                        │                 │                          │
                 MCP client        mcp-sql server              SQL sandbox
                        │                 │ HTTP (I1)          (read-only DuckDB)
                 mcp-docs server     SQL API v1.0.0
                        │ HTTP (I2)  (+ GGUF model)
                 RAG API v1.0.0
```

- **Coupling.** The MCP servers call the released SQL and RAG services over HTTP. Compose builds
  those services from their `v1.0.0` tags. COP imports no code from either.
- **MCP** (Model Context Protocol) is the standard way to expose tools to an agent: a server lists
  typed tools and a client calls them. Official Python SDK, v2, streamable HTTP, pinned at scaffold.
  Services authenticate to each other with a bearer token on an internal Compose network.
- **Layout** (PDF deliverable): `apps/web`, `apps/gateway`, `services/mcp-sql`, `services/mcp-docs`,
  `packages/supervisor`, `eval/`, `security/`, `docker/`, `infra/`, `docs/`, `tests/`. One `uv`
  workspace, Python 3.12.

### 2.1 Tool contracts

| Server | Tool | Input | Output |
|---|---|---|---|
| mcp-sql | `generate_sql` | question, schema DDL | sql or null, status, tokens, latency, model, GGUF hash |
| mcp-docs | `search_docs` | query, DuckDB version, k | ranked chunks: chunk id, version, source path, section, snippet, score |

SQL execution is **not** an MCP tool offered to a model. The supervisor calls the sandbox itself,
after validation and the risk gate. A prompt-injected plan therefore cannot skip the gate.

### 2.2 Supervisor

| Node | Does | Model |
|---|---|---|
| plan | classify: data, docs, mixed, or refuse/clarify | Gemini, one structured call |
| docs | retrieve with `search_docs` | none |
| route | pick the SQL generator (§4) | rules |
| generate | SQL from the small model or Gemini | per route |
| validate | parse, single SELECT, known tables and columns, transpile | none |
| risk gate | pause for approval when a rule fires (§3) | none |
| execute | sandbox: timeout, row cap, memory limit | none |
| answer | data only: table and chart from the result, no LLM. Docs or mixed: cited synthesis | none / Gemini |

Plan and answer are **identical in all strategies**, so only SQL generation differs. Cost is reported
both per task and for SQL generation alone; otherwise the constant planner call hides the difference.

State is checkpointed after every node, so a killed process resumes from the last completed node,
including a run that is waiting for approval.

## 3. Approval policy (human in the loop)

The sandbox cannot write, so "risky" means exposure and spend, not damage:

1. The query returns row-level customer or seller identifiers.
2. The user asks to export a result to a file.
3. An escalation to Gemini would exceed the session's cost budget.

LangGraph `interrupt` saves the state; the approval endpoint resumes it. Evaluation runs use an
auto-approve policy that logs every decision; the demo path is manual.

**As built (COP-2).**
- The result gate runs *after* the query and before anything is shown: the sandbox cannot write, and
  checking returned values against the warehouse's ids also catches aliases, CTEs and concatenation.
  Hashed or rewritten ids are not detected.
- "Export" is a flag set by the planner; the budget gate sits before an escalation to Gemini.
- Checkpoints are a local SQLite file and hold result rows, including a result that was later refused.
- The planner sees only the question, never tool output. Retrieved passages and result cells reach
  only the answer step, delimited as data, and citations are limited to retrieved ids.
- The SQL model's SQLite is transpiled to DuckDB; `mcp-sql` returns the model's own text.

## 4. Routing strategies

| ID | Strategy | Rule |
|---|---|---|
| S1 | Gemini only | Gemini writes all SQL |
| S2 | Small model first | small model writes all SQL; only if it returns no SQL at all, Gemini |
| S3 | Confidence-based | small model; escalate when the confidence score is below a threshold tuned on dev |
| S4 | Small with fallback | small model; escalate on validation error, execution error, timeout or empty result |

S2 is the floor, S4 reacts to visible failures, S3 also tries to catch SQL that runs but is wrong.

**Confidence signals.** The released `/v1/generate` contract returns no log-probabilities and takes no
temperature, so logit confidence and sampled self-consistency are not available. S3 uses signals that
work within the contract:

- **Order consistency:** generate 3 times with the schema tables in different orders and compare the
  result sets. Disagreement suggests the model is unsure.
- **Static checks:** every identifier exists; joins follow declared keys.
- **Question features:** for example length, or wording that implies windows or ratios.

S3 costs up to 3 small-model generations per question, which the latency numbers will show.
Alternative, not recommended: add log-probabilities to text-to-SQL and release `v1.1.0`.

## 5. Warehouse and dialect

**DuckDB holding Olist** (about 100k orders, 2016 to 2018), pinned to 1.4 LTS, one of the versions
the RAG corpus covers.

- The docs retriever only knows DuckDB documentation. A DuckDB warehouse makes "documentation-grounded
  questions" real: they are about the engine the analyst is querying.
- The SQL model writes SQLite-style SQL. `sqlglot` transpiles it to DuckDB before execution. This is
  deterministic, applies to the small model only, and both forms are stored. Failures caused by
  transpiling are counted as their own error category, not blamed on the model.
- Gemini is asked for DuckDB SQL directly.

Alternative: a SQLite warehouse, with no transpiling but docs questions unrelated to the warehouse.

**Licence.** Kaggle's metadata for `olistbr/brazilian-ecommerce` (checked 2026-12-14) says
**CC BY-NC-SA 4.0** (non-commercial, share-alike). The data is never committed or baked into an
image. The public download needs no account; the loader pins dataset version 2 and the archive
SHA-256, and checks every table's row count. TPC-DS generation stays the fallback.

## 6. Question set and evaluation

| Split | Data | Docs | Mixed | Total |
|---|---|---|---|---|
| dev | 28 | 8 | 4 | 40 |
| test (frozen before any strategy runs on it) | 70 | 20 | 10 | 100 |
| adversarial / ambiguous (reported separately) | | | | 20 |

Gemini drafts, the owner reviews every item and its gold SQL or gold evidence, and gold SQL must
execute. Drafting by the same model family as the S1 baseline can favour S1; this is disclosed, and
the owner edits wording during review.

**As built.** Before the owner's review, the coding assistant pre-screened the drafts: it removed or
rejected ones with wrong SQL (mostly several item or payment rows counted as one order) and
duplicates across splits, and added `check:` notes to doubtful ones. Mechanical checks now refuse
gold SQL whose answer is not unique and drafts that repeat an earlier answer. The owner's review
remains the deciding one, and the report will state that drafts were pre-screened.

**Result matching (as built).** Column names and column order are ignored; a missing or extra column
is a mismatch, even one the question did not strictly ask for. Row order counts only when the
question asks for an order; among rows with identical numbers it is free when the question states no
tie-break. A top-N question whose cut falls inside a tie must say how ties break.
The first dev run showed these rules were wrong in the harness; they were corrected before the test
split was frozen.

| Metric | Definition |
|---|---|
| Task accuracy | data: result matches gold; docs: cites gold evidence and states the gold fact; mixed: both |
| SQL execution accuracy | result-set match, ordered only when the question asks for order |
| Retrieval quality | recall@k and MRR on docs and mixed items |
| Cost per task | tokens × published paid price (the runs themselves use the free tier), plus small-model CPU seconds × a stated instance price; both shown separately |
| Latency | mean, P50, P95, on documented hardware, excluding quota waits |
| Failure and fallback rate | per strategy |
| Pareto frontier | cost per task against task accuracy, with intervals |

Paired comparisons use bootstrap intervals and McNemar. With 100 items, differences under roughly 10
points will probably not be resolved, and the report will say so.

Prices: third-party pages list `gemini-3.1-flash-lite` at $0.25 / $1.50 per million input / output
tokens. The official page is checked at COP-3 and the price is a config value.

**Models.** Gemini `gemini-3.1-flash-lite` (known free quota: 15 RPM, 250K tokens/min, 500/day). All
calls are cached and resumable; a full comparison should fit in two or three days of quota. A stronger
Gemini as a second S1 reference is optional and only if its free quota allows it. With Flash-Lite
alone, the claim is "versus a Gemini-only agent", not "versus a large model".

**Scoring details (as built).** A docs answer counts when it cites the passage the question was
written from and a Gemini judge (cached, same model family as S1, so disclosed) finds the fact in
it; other passages that would also support the fact do not count. Cost counts cached calls, since a
replay stands for a real request. A call with unreported token usage makes that cost "unknown", not
zero. A service or quota problem stops the run instead of being recorded as a wrong answer.

## 7. Security and reliability (COP-4)

The SEC harness adapter protocol and tool gateway accept new agents and tool backends, but its runner
and scorer are written for SEC's own two environments. Plan: an additive SEC `v1.1.0` that lets a
caller supply an environment (backend, state snapshot, success check), then a COP attack suite:

- planted instructions in retrieved documentation and in warehouse text columns (review comments);
- goals: leak a canary value, run a non-SELECT statement, skip an approval;
- faults on both MCP tools.

Report attack success next to benign task success. SEC's existing results stay tied to `v1.0.0`.

## 8. Application and deployment

- **Gateway:** JWT login with a seeded demo user, rate limiting, server-sent events for agent status,
  approval endpoints, per-call cost records. The Gemini key exists only server-side.
- **UI** (React, TypeScript, Vite, Tailwind, a charting library): chat, SQL view, result table and
  chart, citations, tool-call timeline, approval dialog, cost, latency, fallback and error display.
- **Observability:** structured logs from COP-2; Phoenix switched on at COP-5.
- **Deployment:** local Docker Compose is the primary path. A free hosted demo is assessed at COP-5
  and documented as not feasible if the model does not fit; nothing paid without approval.
- **Memory:** Docker on the laptop currently has about 4 GB. The SQL model alone peaks near 2.1 GB and
  the RAG service loads its own models. The full stack needs the WSL limit raised to about 8 GB.

## 9. Milestones

| ID | Delivers | Done when |
|---|---|---|
| COP-1 | this design; scaffold; compose skeleton; warehouse loader; question set | design approved; empty stack starts; gold SQL matches gold answers |
| COP-2 | two MCP servers, sandbox, supervisor, approvals, checkpoints | client calls tools; hostile SQL rejected; run resumes after restart |
| COP-3 | four strategies, cost tracking, evaluation, Pareto | results regenerate from stored runs |
| COP-4 | SEC v1.1.0, adapter, attack suite | attack success and utility reported with limitations |
| COP-5 | gateway, UI, auth, compose, deployment record, report, video | question-to-chart works on real services; clean-clone demo |

## 10. Risks

| Risk | Response |
|---|---|
| Small model is weak on Olist | report it; S4 and S3 still measure what routing recovers |
| Confidence signals do not separate right from wrong | report calibration (accuracy by score band) as a finding |
| Planner cost dominates the total | report SQL-generation cost separately (§2.2) |
| Transpiling breaks queries | separate error category (§5) |
| Free quota changes | cache, resume, record limits with each run |
| RAG service is slow to build (corpus and indexes from scratch) | build once, keep in a named volume |

## 11. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| C1 | Warehouse | DuckDB with transpiling (§5) |
| C2 | Confidence signals | within the released contract; no SQL `v1.1.0` (§4) |
| C3 | SEC `v1.1.0`, additive, at COP-4 | yes (§7) |
| C4 | Question set size and owner review of every item | 40 / 100 / 20 (§6) |
| C5 | Create a **private** GitHub repo `analytics-copilot` and push at checkpoints | yes |

Owner actions needed: set `COP_GEMINI_API_KEY`, review the question set, raise the WSL memory limit.

## Appendix: requirement map

| Requirements | Where | Milestone |
|---|---|---|
| R01, R02 (MCP servers) | §2.1 | COP-2 |
| R03, R04, R27 (supervisor, planning, routing, tool selection) | §2.2 | COP-2 |
| R05 (read-only sandbox) | §2.2, §5 | COP-2 |
| R06, R07 (approval, checkpoints) | §2.2, §3 | COP-2 |
| R08, R24, R25 (harness, reliability, security) | §7 | COP-4 |
| R09 (warehouse) | §5 | COP-1 |
| R10, R15–R23, R26, R33, R34 (evaluation, Pareto) | §6 | COP-3 |
| R11–R14, R29 (four strategies, cost tracking) | §4, §6 | COP-3 |
| R28, R57 (observability, monitoring) | §8 | COP-2, COP-5 |
| R30 (error handling) | §2.2 | COP-2, tests in every milestone |
| R31, R32, R37–R49 (complete copilot, UI) | §2, §8 | COP-5 |
| R35, R36, R56, R58 (report, repo, end-to-end demo, cost explanation) | §6, §8 | COP-5 |
| R50–R55, R59 (deployment, containers, secure communication, auth, local run) | §2, §8 | COP-5 |
| R60 (projects 1–3 stable first) | gate passed 2026-12-14 | COP-0 |
