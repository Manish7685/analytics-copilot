| Metric | s1 | s2 | s3 | s4 |
|---|---|---|---|---|
| Task accuracy | 0.610 | 0.280 | 0.610 | 0.470 |
| SQL execution accuracy | 0.575 | 0.163 | 0.575 | 0.400 |
| Retrieval recall | 0.833 | 0.833 | 0.833 | 0.833 |
| Retrieval MRR | 0.561 | 0.561 | 0.561 | 0.561 |
| Cost per task (USD) | 0.000574 | 0.000475 | 0.001182 | 0.000705 |
| SQL-generation cost per task (USD) | 0.000281 | 0.000199 | 0.000889 | 0.000416 |
| Latency mean (s) | 11.68 | 14.71 | 33.55 | 20.07 |
| Latency P50 (s) | 4.86 | 10.84 | 30.50 | 14.73 |
| Latency P95 (s) | 56.84 | 43.46 | 80.66 | 57.17 |
| Failure rate | 0.010 | 0.280 | 0.010 | 0.000 |
| Fallback rate | 0.000 | 0.000 | 1.000 | 0.388 |
| Adversarial handled as expected | n/a | n/a | n/a | n/a |

n = 100 answerable questions.
- s2 minus s1: -0.330 (95% CI -0.430 to -0.240; McNemar p = 0.000, Holm over 3: 0.000)
- s3 minus s1: +0.000 (95% CI +0.000 to +0.000; McNemar p = 1.000, Holm over 3: 1.000)
- s4 minus s1: -0.140 (95% CI -0.210 to -0.080; McNemar p = 0.000, Holm over 3: 0.000)
- Pareto-optimal (cost, accuracy): s1, s2
