| Metric | s1 | s2 | s3 |
|---|---|---|---|
| Task accuracy | 0.575 | 0.325 | 0.500 |
| SQL execution accuracy | 0.562 | 0.250 | 0.469 |
| Retrieval recall | 0.750 | 0.750 | 0.750 |
| Retrieval MRR | 0.667 | 0.667 | 0.667 |
| Cost per task (USD) | 0.000593 | 0.000572 | 0.001316 |
| SQL-generation cost per task (USD) | 0.000289 | 0.000290 | 0.001013 |
| Latency mean (s) | 7.64 | 15.75 | 36.83 |
| Latency P50 (s) | 5.16 | 15.94 | 37.56 |
| Latency P95 (s) | 16.43 | 22.67 | 59.25 |
| Failure rate | 0.000 | 0.375 | 0.000 |
| Fallback rate | 0.000 | 0.000 | 0.594 |
| Adversarial handled as expected | n/a | n/a | n/a |

n = 40 answerable questions.
- s2 minus s1: -0.250 (95% CI -0.400 to -0.125; McNemar p = 0.002, Holm over 2: 0.004)
- s3 minus s1: -0.075 (95% CI -0.175 to +0.000; McNemar p = 0.250, Holm over 2: 0.250)
- Pareto-optimal (cost, accuracy): s1, s2
