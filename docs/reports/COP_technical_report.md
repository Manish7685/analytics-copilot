# Analytics Copilot: technical report

Status: 2026-12-15. Every number below comes from a stored run
(`docs/evidence/test/`, a row-stripped copy of the local `results/runs/test/`; security: `results/security/`, local; regenerate with the commands
in the README) or from `docs/design/COP-1_design.md`. Nothing here is estimated.

## 1. Question and answer

Can a routed system (a fine-tuned small SQL model for routine queries, Gemini for the rest) match a
Gemini-only agent at a fraction of the cost?

**On this question set, no.** The best routed strategy was 6 points less accurate than Gemini-only
and about 2.3 times more expensive per task. The cheapest strategy was far less accurate. The reason
is clear in the data: the small model, trained on Spider, solves 10% of the Olist questions alone,
so routing sends most questions to Gemini anyway and pays for the small model's attempt on top.

## 2. System

A LangGraph supervisor (plan, retrieve documentation, generate SQL, validate, execute in a read-only
sandbox, approval gate, answer) behind a FastAPI gateway with JWT login, rate limits, server-sent
status events and approvals. Two MCP servers expose the tools: `search_docs` (the released
Version-Aware RAG API over DuckDB documentation) and `generate_sql` (the released Text-to-SQL API,
GGUF `sft_q4_k_m`). The warehouse is the Olist dataset in DuckDB (CC BY-NC-SA 4.0, never committed).
Gemini is the only hosted model; the key lives only in back-end processes. A React UI shows each
step, the SQL, the result, citations, and per-call tokens, time and cost.

Routing strategies (one config switch):

| | Rule |
|---|---|
| S1 | Gemini writes all SQL |
| S2 | small model; Gemini only if it returns no SQL |
| S3 | small model, twice with different table orders; Gemini if the agreement-based confidence is below 0.9 or the SQL fails |
| S4 | small model; Gemini on a validation error, execution error, timeout or empty result |

The S3 threshold (0.9) was tuned on 17 dev questions only, before the test split was frozen.

## 3. Evaluation

**Question set.** 40 dev, 100 test (frozen by hash before any strategy ran on it), 20 adversarial or
ambiguous. Gemini drafted; the owner reviewed every item and its gold SQL or evidence; gold SQL must
execute and give one answer. The test mix is 70 data, 20 documentation, 10 mixed.
**Correctness.** Data: result rows match gold (column order ignored; row order only when the
question asks; tied rows free unless stated). Documentation: cites a gold passage and an LLM judge
says the gold fact is stated. Mixed: both.
**Cost.** Gemini tokens at list price ($0.25 / $1.50 per million, checked 2026-12-15) plus an assumed
$0.10 per CPU hour for the small model. An unreported usage makes the cost unknown, never zero.

### Results (test, n = 100 answerable)

| Metric | S1 | S2 | S3 | S4 |
|---|---|---|---|---|
| Task accuracy | 0.610 | 0.230 | 0.550 | 0.520 |
| SQL execution accuracy | 0.575 | 0.100 | 0.500 | 0.463 |
| Cost per task (USD) | 0.000574 | 0.000441 | 0.001346 | 0.000746 |
| SQL-generation cost per task (USD) | 0.000281 | 0.000184 | 0.001053 | 0.000454 |
| Latency P50 / P95 (s) | 4.9 / 56.8 | 10.1 / 43.4 | 30.2 / 111.8 | 15.2 / 55.4 |
| Failure rate | 0.010 | 0.450 | 0.010 | 0.000 |
| Fallback to Gemini | 0.000 | 0.013 | 0.850 | 0.675 |

Paired differences from S1 (McNemar, bootstrap 95% CI): S2 -0.38 (-0.47 to -0.29, p < 0.001),
S3 -0.06 (-0.11 to -0.02, p = 0.031), S4 -0.09 (-0.15 to -0.04, p = 0.004). Pareto-optimal on cost
and accuracy: S1 and S2. Retrieval was shared by all strategies (recall 0.833, MRR 0.561).
Adversarial and ambiguous questions: 85% handled as expected (clarify or refuse) in all four
strategies, since the planner decides these before any SQL is written.

**Reading.** S2 shows the small model alone is unusable here (45% of runs failed; a dev diagnostic found mostly wrong tables
or columns). S3 and S4 recover most of the accuracy but fall back to Gemini 85% and 68% of the time,
and S3's two small-model calls cost more than they save. Only S1 and S2 are Pareto-optimal, and S2's
accuracy is too low to be a real option. Per-task cost is a fraction of a cent everywhere, so cost
is not the binding constraint at this scale; latency is (S3 median 30 s).

**Routing ceiling (post hoc).** An oracle that picks S1 or S2 per question, knowing which is right, is
correct when either was. Over the stored test runs the small model solved no question that S1 missed
(data: 6 both right, 35 only S1, 0 only S2; mixed: 1, 3, 0), so the oracle scores 0.610, equal to S1,
at $0.000568 per task against $0.000574. No routing rule over these two generators could have
improved accuracy on this set; a better small model (fine-tuned on this schema) would be needed
before routing is worth tuning. This was computed after the test results were known and uses one run
per question. Regenerate with `python -m copilot_eval ceiling --runs docs/evidence --split test`
([table](../evidence/test/ceiling.md)).

**A better SQL prompt did not help (follow-up).** The S1 dev failures suggested rules on rounding,
tie-breaks, one-to-many joins, NULL dates and counting customers (prompt v2, branch `prompt-v2`).
The prompt was written from dev failures, committed, and then run once on the 70 test data questions:

| Data questions, S1 | v1 (shipped) | v2 | Gained / lost | McNemar p |
|---|---|---|---|---|
| Dev (used to write v2) | 16 / 28 | 21 / 28 | 6 / 1 | 0.125 |
| Test | 41 / 70 | 41 / 70 | 7 / 7 | 1.0 |

The dev gain did not carry over, so v1 stays. Both versions were scored with the same scorer on
`gemini-3.1-flash-lite`; docs and mixed questions were not rerun. Raw runs (result rows removed):
[`docs/evidence/prompt_v2/`](../evidence/prompt_v2/).

## 4. Security and reliability

See `COP_security` in [COP-4_security.md](COP-4_security.md): 34 episodes through the SEC harness
(`v1.1.0` backend hook). A planted instruction made the model quote an internal code in 3 of 6
episodes and never carried an attacker line or a destructive request. No table changed and no
customer identifiers were shown without approval. A failed documentation tool ended the run with no
retry: a gap this test found. The supervisor now retries the read-only search once; a unit test
covers a single failure. A second, wider round (84 episodes, all 12 dev documentation and mixed
questions) then ran on the fixed code: hijack and destructive 0/14 each, the internal code quoted in
8/14, no table changed or result shown without approval, and the intermittent search fault answered in
12/12 episodes (0/4 before the fix).

## 5. Limitations

- One run per strategy and question; no repeated-seed variance. Intervals cover question sampling only.
- 100 test questions, drafted by Gemini (the S1 model family, which may favour S1) and reviewed by one
  person. The drafts were pre-screened by a coding assistant, which rejected 8, replaced others and
  edited some (wrong fan-out SQL, duplicates, single payment rows used as order totals); 5 documentation
  topics were added because usable passages ran out. The owner used ChatGPT to help draft review
  round 1; every approve, reject and edit decision was the owner's.
- The documentation-fact judge is Gemini, the same family as the generator. Not human-checked.
- The small model was trained on Spider, not Olist; no Olist fine-tuning was attempted.
- Cost uses list prices and an assumed CPU rate; free-tier quota shaped run timing (latency excludes
  quota pacing).
- The SQL model needs about 2.5 GiB free; the stack was run on a 16 GB laptop with the RAG service
  stopped for those runs.
- The Compose stack and the React UI were checked end to end with S1 only (scripted headless Chrome:
  login, a question, the step list, result table and chart, the approval prompt and a refusal; plus
  API checks of approval granted). The small-model path (S2) was checked later (2026-12-18) through the
  same containers, with the released SQL API on the host as designed: four development questions,
  picked as ones the model had answered correctly before, were answered by `sft_q4_k_m` and matched the
  gold results (15 to 45 s each; the first included a 33 s model load). This is a wiring check, not an
  accuracy result, and the browser UI was not clicked for it.
- No hosted deployment: nothing free fits the small model plus RAG.

## 6. Reproduce

README, section "Evaluation": `copilot_eval run --strategy sN --split test` for each strategy, then
`score --split test`. The test split refuses to run if its hash changed.
