| Metric | s1 | s2 | s3 | s4 | s5 |
|---|---|---|---|---|---|
| Task accuracy | 0.610 | 0.230 | 0.550 | 0.520 | 0.570 |
| SQL execution accuracy | 0.575 | 0.100 | 0.500 | 0.463 | 0.525 |
| Retrieval recall | 0.833 | 0.833 | 0.833 | 0.833 | 0.833 |
| Retrieval MRR | 0.561 | 0.561 | 0.561 | 0.561 | 0.561 |
| Cost per task (USD) | 0.000574 | 0.000441 | 0.001346 | 0.000746 | 0.001702 |
| SQL-generation cost per task (USD) | 0.000281 | 0.000184 | 0.001053 | 0.000454 | 0.001410 |
| Latency mean (s) | 11.68 | 14.05 | 40.68 | 19.49 | 14.45 |
| Latency P50 (s) | 4.86 | 10.09 | 30.20 | 15.21 | 8.29 |
| Latency P95 (s) | 56.84 | 43.41 | 111.78 | 55.37 | 56.69 |
| Failure rate | 0.010 | 0.450 | 0.010 | 0.000 | 0.000 |
| Fallback rate | 0.000 | 0.013 | 0.850 | 0.675 | 0.000 |
| Adversarial handled as expected | n/a | n/a | n/a | n/a | n/a |

n = 100 answerable questions.
- s2 minus s1: -0.380 (95% CI -0.470 to -0.290; McNemar p = 0.000, Holm over 4: 0.000)
- s3 minus s1: -0.060 (95% CI -0.110 to -0.020; McNemar p = 0.031, Holm over 4: 0.062)
- s4 minus s1: -0.090 (95% CI -0.150 to -0.040; McNemar p = 0.004, Holm over 4: 0.012)
- s5 minus s1: -0.040 (95% CI -0.080 to -0.010; McNemar p = 0.125, Holm over 4: 0.125)
- Pareto-optimal (cost, accuracy): s1, s2
