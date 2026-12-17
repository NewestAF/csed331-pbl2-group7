# MLQ tuning and validation

**Recommendation. Retain the current Full MLQ settings.** The best candidate on the tuning seeds had about 1% lower mean cumulative Harm per patient on new seeds. The paired confidence interval included zero, and acuity 4–5 patients waited longer at the 95th percentile.

| Parameter | Full MLQ | Candidate tested on new seeds |
| --- | ---: | ---: |
| Aging floor | 3 | 3 |
| Queue 5 to 4 aging interval (min) | 30 | 30 |
| Queue 4 to 3 aging interval (min) | 30 | 45 |
| Deadline window (min) | 5 | 20 |
| Deadline weight | 5 | 2.5 |
| Deterioration weight | 5 | 10 |
| Deterioration half-life (min) | 10 | 5 |

## Experiment setup

The experiment used the evaluator and [simulation specification](../data/spec.json) at commit `2f0f048`. All policies in a given workload and seed shared the same generated patients and staffing. Each workload generated arrivals for 1,440 minutes. In the nurse-shortage workload, the number of nurses in each shift was reduced by one.

| Workload | Arrival rate multiplier | Other changes |
| --- | ---: | --- |
| Normal | 1.0 | |
| Crowded | 1.6 | |
| Surge | 1.9 | |
| Crowded, noisier observations | 1.6 | Noise scale 1.5, atypical rate 0.25 |
| Crowded, variable durations | 1.6 | Duration spread multiplier 1.5 |
| Crowded, fewer nurses | 1.6 | One fewer nurse per shift |

The single-parameter comparison ran 20 settings, including Full MLQ, on seeds 100–109 in all six workloads. Two combinations were screened on the same seeds. The selected candidate was then compared with Full MLQ on seeds 200–219. All 1,620 simulations completed successfully.

The primary metric was mean cumulative Harm per patient. Patient cohorts use initial true acuity. First-exam wait runs from arrival to the start of the first physician exam. P95 is computed for each simulation day and then averaged. The [official evaluator](evaluation.md) measures Deadline Miss Rate using the start of the designated task among patients with a scored deadline. The all-workload comparison takes an equal-weight average of the workloads within each seed and resamples paired seed blocks 2,000 times for its 95% confidence intervals.

Candidate screening allowed up to 2% higher mean Harm for acuity 1–2 and up to 10% higher first-exam P95 for acuity 4–5. The validation rule required both limits and a 95% interval for the overall Harm difference below zero. The tuning comparisons are exploratory because settings were screened on the same seeds.

## What changed when tuning each parameter

![Changes in Harm and lower-acuity wait P95 by parameter, with paired confidence intervals](mlq-tuning/sensitivity.png)

- **Aging** had the largest effect on first-exam waiting. The 15/15-minute setting lowered acuity 4–5 P95 by 9.81 minutes and raised acuity 3 P95 by 2.58 minutes. The 30/45-minute setting had the lowest single-parameter Harm, at −0.025 per patient (95% CI [−0.074, +0.025]). It raised acuity 4–5 P95 by 2.26 minutes.
- **Deadline bonus** changes had smaller effects. Window 20 and weight 2.5 each lowered Harm slightly on the tuning seeds. Removing the bonus raised Deadline Miss Rate by 0.39 percentage points.
- **Deterioration bonus** changes had small effects in the tested range. The largest decrease in Harm from changing the weight was 0.008 per patient. Half-lives of 20 and 30 minutes produced the baseline metrics.

The candidate shown above had the lowest mean Harm among the settings that passed both screening limits. Its tuning Harm was 4.229 per patient versus 4.262 for Full MLQ. The paired difference was −0.033 (95% CI [−0.087, +0.021]).

[Single-parameter comparison CSV](mlq-tuning/sensitivity-summary.csv) · [Combination comparison CSV](mlq-tuning/combination-summary.csv)

## Validation on new seeds

![Paired validation differences in overall Harm, acuity 2 Harm, acuity 4–5 first-exam P95 and Deadline Miss Rate](mlq-tuning/holdout.png)

| Initial acuity | Harm per patient, Full / candidate | First-exam mean wait, Full / candidate (min) | First-exam P95, Full / candidate (min) | Deadline Miss, Full / candidate |
| --- | ---: | ---: | ---: | ---: |
| All | 4.042 / 4.000 | 21.14 / 21.44 | 65.36 / 68.10 | 17.03% / 17.18% |
| 2 | 23.513 / 23.868 | 9.08 / 8.96 | 19.75 / 19.25 | 24.71% / 24.92% |
| 3 | 4.410 / 4.097 | 13.31 / 12.82 | 41.00 / 39.15 | 5.55% / 5.60% |
| 4 | 0.208 / 0.213 | 25.00 / 25.71 | 67.25 / 71.09 | — |
| 5 | 0.0048 / 0.0050 | 31.36 / 32.23 | 73.51 / 76.64 | — |

There were no patients with initial acuity 1 and no scored deadlines in acuity 4–5. Overall Harm fell in 10 of 20 paired seed blocks. The mean change was **−0.041 per patient** (95% CI **[−0.135, +0.035]**). Acuity 4–5 first-exam P95 rose by **3.55 minutes** (95% CI **[+1.93, +5.07]**). The candidate reduced acuity 3 Harm, while acuity 2 Harm increased from 27.686 to 29.316 in the surge workload.

[Validation CSV by workload and acuity with paired confidence intervals](mlq-tuning/validation-summary.csv)
