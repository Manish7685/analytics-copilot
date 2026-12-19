# COP-6 design: adapting the small SQL model to Olist

Status: **approved by the owner 2026-12-19**, revised the same day (option 1, template data;
owner: "yes proceed"). The first draft generated training pairs with Gemini; that was stopped
before any training because it conflicts with the SQL project's rule that API outputs are never
training data, and with the Gemini API terms ("You may not use the Services to develop models
that compete with the Services", effective 2026-03-23). No Gemini output is used below.
Completed 2026-12-19; results in section 9.

## 1. Why

The routing-ceiling analysis (`docs/evidence/test/ceiling.md`) shows the router is not the
limit: on the 80 test questions that need SQL, the Spider-trained small model solved none that
Gemini-only missed, so even a perfect S1/S2 router scores 61%. The small model solves 10% of
Olist questions alone, failing mostly on wrong tables or columns (C4 diagnostic). The obvious
next step is to adapt it to this schema and measure whether routing then pays off.

**Question:** does fine-tuning the small model on template-generated, execution-checked Olist data raise
its own accuracy and move the routing ceiling above Gemini-only?

**Done when:** a new GGUF model is served through the unchanged I1 API, and S2, S3 and S4 have
been rerun on the frozen test split with it and reported beside the existing results (which stay
as they are), with the ceiling recomputed. A null result is reported as one.

## 2. Where the work lives

| Part | Repository | Why |
|---|---|---|
| Template data generation, execution checks, decontamination | `analytics-copilot` (`copilot_eval synth`, `templates.py`) | needs the Olist warehouse, schema text and the eval questions to check against |
| Training config, notebook, GGUF export | `text-to-sql` (new config `sql7_olist.yaml`, reuses the SQL-3 trainer) | the model and its release belong to the SQL project |
| Serving | `text-to-sql` API, new model id `olist_q4_k_m` | COP reaches the model only through I1, as now |

## 3. Data

**Generation.** Hand-written templates (`eval/src/copilot_eval/templates.py`): 65 question
shapes, each with two or three phrasings and one SQL query, with slots (year, month, order status,
customer or seller state, city, category, payment type, review score, N, thresholds) filled from
real warehouse values. No language model writes a question or a query. The templates cover counts
and sums with filters, month and year grouping, joins along the documented keys, top-k with
tie-breaks, averages and ratios, HAVING, subqueries, a window function, category translation and
reviews. They were written from the schema without consulting the evaluation questions. Each query
is asked in every phrasing of its template, so the model learns that different wordings map to the
same query.

**Known gap.** Durations (delivery days, approval hours) are left out: no SQLite date difference
survives the COP transpiler and sandbox (`julianday` and `unixepoch` are outside the allowlist, and
DuckDB has no `strftime('%s')`). The small-model path cannot answer those questions today with or
without training, which is reported as a limitation rather than fixed here, because widening the
sandbox is a security change outside this milestone.

**Target dialect.** The small model writes SQLite (it was trained on Spider), and COP transpiles
to DuckDB. Training SQL is therefore SQLite; each pair is kept only if `transpile_sqlite` and the
read-only sandbox run it.

**Label checks.** Labels are exact by construction. An instance is still kept only if:
1. its query transpiles and runs in the read-only sandbox within the limits and returns 1 to 100
   rows, not truncated and not all NULL (this guards against template bugs and empty slot values);
2. its question is new (normalised text).

**Decontamination** against all 160 dev, test and adversarial questions (any hit drops the pair):
1. text: Jaccard similarity of word 3-grams above 0.5 with any eval question;
2. answer: the pair's result equals the gold result of any eval data question (catches paraphrases
   with the same answer, the most likely form of leakage);
3. the counts dropped by each rule are reported.

**Split.** 10% of the distinct queries (all their phrasings together) form the validation set, so
a paraphrase of a training query never scores as validation. Fixed seed 7.

**Audit.** The owner checks a random 50 kept training pairs (does the SQL answer the question as
worded?) and the share judged correct is reported as label precision. Below 80%, stop and fix the
templates before training.

**Result of generation (2026-12-19, measured).** 1,445 instances, 1,443 kept, 2 dropped by the
answer check (both paraphrases of the 5-star review share, which is test question test-dat-011),
0 by the text check, 0 failed to run. Train 1,299 pairs, validation 144. No API calls.

## 4. Training

- Start from the SQL-3 SFT LoRA adapter (Spider) and continue QLoRA on the Olist pairs with the
  same hyperparameters (r 16, alpha 32, lr 2e-4 cosine, effective batch 16), 2 epochs: about 160
  steps, under an hour on a Colab T4, with Drive checkpoints and the existing resume logic. As in
  SQL-4, the SFT adapter is merged into the fp16 base first and a fresh LoRA is trained on top.
- Validation loss is logged at every checkpoint; the checkpoint with the lowest one is exported
  (rule fixed before training; no evaluation question is involved).
- Forgetting check, optional and cheap: Spider dev EX on 200 questions before and after.
- Export: merge, GGUF F16, quantise Q4_K_M with the SQL-5 tooling; record hashes in the manifest.

## 5. Evaluation

Same harness, frozen test split, prompts, decoding (greedy) and scoring as the existing results.

1. **S2 with the new model**: the small model's own accuracy (primary measure).
2. **S3** with its threshold re-tuned on the **dev split only**, then run once on test.
3. **S4** unchanged.
4. Routing ceiling recomputed for S1 versus the new S2.

Comparisons with S1 use McNemar with Holm correction over all comparisons reported in the same
table, plus the old-model versus new-model S2 comparison. One run per question, as before.

**Stated before running:** the new model counts as an improvement only if S2's SQL execution
accuracy rises significantly above the Spider model's 10.0% on test. Routing pays off only if S3
or S4 is not significantly worse than S1 at lower cost per task.

## 6. Risks and disclosures

- **Template data is narrower than real questions.** A gain on test means the templates covered
  the shapes of the test questions; questions outside them may not improve. The report breaks
  results down by whether a test question's shape is covered by some template (judged on the
  question only, before scoring).
- **Authorship overlap.** The test questions were drafted by Gemini and reviewed by the owner; the
  training data was written by hand for the schema. This is the safer direction (training style
  differs from test style), so any gain is, if anything, understated.
- Labels are exact by construction and execution-checked, plus the 50-pair audit.
- The test split has been run before (S1-S5). It stays frozen and is not used for any choice in
  this milestone, but it is not a fresh holdout.
- Olist is CC BY-NC-SA 4.0: the pairs contain no rows, but they name real slot values (states,
  categories), so the data files stay local (Drive for training) and the model card says the model
  was adapted on data derived from Olist. The templates themselves are code in this repository.

## 7. Cost

Free tier only: no API calls for data; Colab T4 for training; local CPU for GGUF and inference. Gemini
quota is used only for the S3 and S4 reruns (escalated questions) and the docs judge, as before.

## 8. Owner actions

1. Audit 50 sampled pairs in `var/templates/audit.csv` (about 20 minutes).
2. Run the Colab notebook `text-to-sql/notebooks/sql7_olist.ipynb` (under an hour of T4 time).

## 9. Results (2026-12-19)

**Done.** Owner audit: 49 of 50 sampled pairs correct (98%). The one "no" is an ambiguous wording
("item prices of 2018 orders fulfilled by MG sellers": all items of those orders, or only the MG
sellers' items); it is reported, not fixed. Colab training: one session, 164 steps, 16 minutes,
peak 1.5 GiB; validation loss 0.0171, 0.0057, 0.0039, 0.0032 at steps 41 to 164, so step 164 was
used (rule fixed before training). The near-zero loss shows the templates were learned, not that
real questions were. GGUF: `olist_q4_k_m`, Q4_K_M, sha256 `b9cb6715…`, built with the SQL-5
tooling unchanged. The merge ran with a 6.0 GiB free-RAM gate instead of 8.0 (owner exception for
this build). Colab trained on its own GPU merge of the Spider model; the GGUF uses the laptop's CPU
merge (rounding-level differences, as in E38).

**Test, 80 questions with gold SQL** ([table](../evidence/olist/comparison.md)):

| | Spider model | Olist model |
|---|---|---|
| S2 correct | 8 (10.0%) | 13 (16.3%) |
| S2 returned an answer | 35 | 52 |
| S2 returned a wrong answer | 27 | 39 |
| S4 correct | 37 (46.3%) | 32 (40.0%) |
| S4 kept the small model's SQL | 26 | 49 |

- **Primary measure not met.** S2 +6.3 points (95% CI -2.5 to +15.0; 9 gained, 4 lost; McNemar
  p = 0.27, Holm over the four COP-6 comparisons 0.80). Covered questions: 1 to 2 of 6; not
  covered: 7 to 11 of 74.
- **S4 got worse** (-6.3 points, p = 0.30, not significant). The adapted model writes SQL that runs
  far more often (52 against 35), but most of the extra answers are wrong, and S4 escalates only on
  failure, so it now keeps 49 small-model answers instead of 26.
- **S3 collapsed to S1.** Tuned on dev, the best threshold was 1.01: escalate every question. On dev
  the small model's agreement-based confidence did not separate right from wrong answers. On test, S3
  equals S1 in accuracy (0.610) at 2.1 times the cost.
- **Routing ceiling unchanged:** the Olist model solved no question that S1 missed (data: 10 both
  right, 31 only S1, 0 only S2), so a perfect router still scores 0.610.
- Dev (40): S2 SQL 8 of 32 against 6 of 32 before; S1 18 of 32.

**Reading.** Template training taught the schema (more SQL runs) but not the question shapes on the
test set (only 6 of 98 covered). That made the cascade worse: execution success is not a usable
confidence signal once the small model rarely fails outright. A router needs a signal that tracks
correctness, and neither signal tried here (agreement, execution) does.
