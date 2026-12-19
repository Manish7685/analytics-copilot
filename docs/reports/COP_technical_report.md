# Analytics Copilot: technical report

Status: 2026-12-15, S5 follow-up added 2026-12-18, Olist-adapted small model (COP-6) 2026-12-19. Every number below comes from a stored run
(`docs/evidence/test/`, a row-stripped copy of the local `results/runs/test/`; security: `results/security/`, local; regenerate with the commands
in the README) or from `docs/design/COP-1_design.md`. Nothing here is estimated.

## 1. Question and answer

Can a routed system (a fine-tuned small SQL model for routine queries, Gemini for the rest) match a
Gemini-only agent at a fraction of the cost?

**On this question set, no.** The best routed strategy was 6 points less accurate than Gemini-only
and about 2.3 times more expensive per task. The cheapest strategy was far less accurate. The reason
is clear in the data: the small model, trained on Spider, solves 10% of the Olist questions alone,
so routing sends most questions to Gemini anyway and pays for the small model's attempt on top.
Fine-tuning the small model on Olist itself (COP-6, template data, no LLM output) raised it to 16%,
not a significant gain, and made failure-based routing slightly worse: the adapted model's SQL runs
more often but is still mostly wrong, so the router trusted it more.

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
| S5 (follow-up) | Gemini only, with execution feedback: the greedy query plus 4 sampled at temperature 0.7 are run, and the result most agree on wins (ties to the greedy query); if none returns rows, Gemini rewrites its query once from the error |

The S3 threshold (0.9) was tuned on 17 dev questions only, before the test split was frozen.
S5's settings (5 candidates, temperature 0.7, one repair) were fixed before it ran on any split.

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

| Metric | S1 | S2 | S3 | S4 | S5 (follow-up) |
|---|---|---|---|---|---|
| Task accuracy | 0.610 | 0.230 | 0.550 | 0.520 | 0.570 |
| SQL execution accuracy | 0.575 | 0.100 | 0.500 | 0.463 | 0.525 |
| Cost per task (USD) | 0.000574 | 0.000441 | 0.001346 | 0.000746 | 0.001702 |
| SQL-generation cost per task (USD) | 0.000281 | 0.000184 | 0.001053 | 0.000454 | 0.001410 |
| Latency P50 / P95 (s) | 4.9 / 56.8 | 10.1 / 43.4 | 30.2 / 111.8 | 15.2 / 55.4 | 8.3 / 56.7 |
| Failure rate | 0.010 | 0.450 | 0.010 | 0.000 | 0.000 |
| Fallback to Gemini | 0.000 | 0.013 | 0.850 | 0.675 | n/a |

Paired differences from S1 (McNemar, bootstrap 95% CI): S2 -0.38 (-0.47 to -0.29, p < 0.001),
S3 -0.06 (-0.11 to -0.02, p = 0.031), S4 -0.09 (-0.15 to -0.04, p = 0.004). Holm over these three
planned comparisons leaves all three significant (S3 0.031). S5 was added later; with it as a fourth
comparison, Holm gives S3 0.062 and S5 0.125 (S4 0.012, S2 < 0.001), so S3's difference from S1 is
not significant in that wider family. Pareto-optimal on cost and accuracy: S1 and S2. Retrieval was
shared by all strategies (recall 0.833, MRR 0.561).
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

**Execution feedback did not help either (S5, follow-up).** S5 asks whether letting Gemini see
its queries run fixes S1's errors. Its first candidate is S1's exact request (shared through the
response cache: identical SQL on all 80 SQL questions, identical retrieval on all 100), so S5 minus
S1 measures only the added sampling, voting and repair.

| | Dev (n = 40) | Test (n = 100) |
|---|---|---|
| S1 task accuracy | 0.575 | 0.610 |
| S5 task accuracy | 0.600 | 0.570 |
| Gained / lost vs S1 | 1 / 0 | 0 / 4 |
| McNemar p | 1.0 | 0.125 |
| Cost per task | 3.0x S1 | 3.0x S1 |

The repair step never fired on test: Gemini's SQL almost always runs (1 parse error in 80; there
the four sampled queries ran and agreed, but on a wrong answer). Voting lost 4 questions where S1's greedy answer was right and the
sampled queries agreed on a wrong one. The errors are systematic, not random: 57 of 80 questions got
the same result from all five candidates, and 18 of those 57 were wrong. Sampling cannot outvote a
misreading of the question that the model makes every time.

**But agreement does flag doubtful answers.** Keeping S1's answer and using the four samples only
as a check: with agreement below 0.8 (cut-off fixed on dev before the test run), 16 answers are
flagged, 11 of them wrong; that catches 11 of S1's 35 wrong SQL answers, and unflagged answers are
right 62.5% of the time against 56% overall (one-sided Fisher p = 0.024). This is post hoc, one run
per question, and costs four extra calls per question, so it suits a "check this answer" marker in
the UI more than an automatic decision. Regenerate with
`python -m copilot_eval agreement --runs docs/evidence --split test`
([table](../evidence/test/agreement.md)).

**Fine-tuning the small model on Olist did not make routing pay (COP-6, follow-up).** The
ceiling above says the small model is the limit, so the Spider model was trained further on 1,299
Olist question/SQL pairs made from 65 hand-written templates filled with real values (labels exact by
construction; no LLM output, since the API terms and the SQL project's rules forbid training on it).
Pairs resembling a dev or test question, or sharing a gold answer, were dropped; the owner checked 50
(49 correct). Design and full results:
[`COP-6_olist_adaptation.md`](../design/COP-6_olist_adaptation.md). Same harness, frozen test split,
greedy decoding; the S3 threshold was re-tuned on dev only.

| Test, 80 SQL questions | Spider model | Olist model | McNemar p (Holm, 4) |
|---|---|---|---|
| S2 correct | 8 (10.0%) | 13 (16.3%) | 0.27 (0.80) |
| S2 returned an answer / a wrong one | 35 / 27 | 52 / 39 | |
| S4 correct | 37 (46.3%) | 32 (40.0%) | 0.30 (0.80) |
| S4 kept the small model's SQL | 26 | 49 | |

The gain stated in advance (S2 significantly above 10%) was not reached. Only 6 of the 98 test SQL
questions have a template of the same shape (judged before the build); the model gained 1 of those 6
and 4 of the other 74. It learned the schema, so its SQL runs more often, but most of the new answers
are wrong, and S4, which escalates only on failure, now keeps 49 small-model answers instead of 26.
Tuned on dev, S3's best threshold escalated every question (the confidence did not separate right
from wrong), so on test S3 equals S1 (0.610) at 2.1 times the cost. The routing ceiling did not move:
the Olist model solved no question S1 missed. **Lesson:** a cascade needs a confidence signal that
tracks correctness; execution success stops being one as soon as the cheap model rarely fails outright.
Regenerate with `python eval/scripts/cop6_compare.py` (local runs; per-question verdicts committed in
[`sql_correct.json`](../evidence/olist/sql_correct.json)).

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

- Run-to-run variation was checked after the fact (2026-12-19): S1 and S3 were each run twice
  more, with fresh Gemini calls. Every SQL query
  and every small-model or Gemini choice repeated exactly, and task accuracy was identical (S1 61,
  S3 55 in every run); the only differences were two answers listing the same rows in another order.
  So the S3-S1 gap is not a sampling accident of one run; the intervals, which cover question
  sampling, are the uncertainty that matters. S2, S4 and S5 were not repeated.
  [Table](../evidence/test/repeats.md).
- The test split was used for S1-S4 and then again for the S5 and prompt-v2 follow-ups. Nothing was
  tuned on it, but it is no longer a fresh holdout for later variants.
- 100 test questions, drafted by Gemini (the S1 model family, which may favour S1) and reviewed by one
  person. The drafts were pre-screened by a coding assistant, which rejected 8, replaced others and
  edited some (wrong fan-out SQL, duplicates, single payment rows used as order totals); 5 documentation
  topics were added because usable passages ran out. The owner used ChatGPT to help draft review
  round 1; every approve, reject and edit decision was the owner's.
- The documentation-fact judge is Gemini, the same family as the generator. Not human-checked.
- The Olist adaptation (COP-6) used template data: 65 query shapes, which cover 6 of 98 test SQL
  questions. Durations (days between dates) are not covered: the sandbox blocks the date functions
  they need. Gemini drafted the test questions; the training data is template-made, so the comparison
  does not favour the small model.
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
  accuracy result, and the browser UI was not clicked for it. A second scripted headless-Chrome check
  (2026-12-19, dev server, S2 and S4 selected in the UI) showed login, the step list, the escalation
  reason, the result table and the chart; the SQL model could not load for lack of memory, so both
  questions escalated to Gemini and the UI showed why. The one console error, a missing page icon,
  was fixed. Rerun the same day with the model loaded: the small model wrote the SQL for both. Under
  S2 its query failed to bind and the UI showed the error; under S4 it answered with a table and
  chart, but counted customer records (SP 41,746) where Gemini counted unique customers (40,302), the
  kind of runnable-but-wrong answer that failure-based escalation cannot catch. No console errors.
- No hosted deployment: nothing free fits the small model plus RAG.

## 6. Reproduce

README, section "Evaluation": `copilot_eval run --strategy sN --split test` for each strategy, then
`score --split test`. The test split refuses to run if its hash changed.
