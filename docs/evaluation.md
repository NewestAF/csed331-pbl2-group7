# Evaluation and reporting

The evaluation package scores completed simulations after scheduling decisions
have finished. Hidden patient records and harm parameters are used only by this
layer. It does not change the simulator, triage rules or scheduling objectives.

## Run an experiment

From the repository root, using Python 3.10 or newer:

```sh
PYTHONPATH=src .venv/bin/python -m ersim.evaluation \
  --config data/evaluation.json --out runs/evaluation
```

The output directory must be new or empty. Exit status is 0 when every run was
scored, 1 when simulation or scoring failures were recorded, and 2 for invalid
configuration or an output error. A failed candidate cannot receive a rank.

The bundled experiment is a small demonstration: three day seeds, normal and
crowded demand, OTAS triage, and four algorithm configurations. The greedy
baseline assigns ready tasks in simulator order whenever resources permit; it
is not the proposed S3 queue algorithm.

## Configuration

`data/evaluation.json` is a complete example. Its `spec` path is relative to the
configuration file, not the working directory. Each scenario has a unique name
and a `generator` object containing any `GeneratorConfig` options except `seed`.
The top-level `seeds` list supplies distinct day seeds shared by every algorithm.
Use `rate_scale`, `noise_scale`, `atypical_rate` and `sigma_scale` to explore
different conditions. To change roster counts or harm curves, prepare a separate
specification and run an experiment referencing that file.

Algorithm entries have unique `name`, `policy`, `mode` and optional `settings`:

| Policy | Mode | Settings |
| --- | --- | --- |
| `greedy` | `online` | None |
| `mlq` | `online` | `MultiLevelPriorityPolicy` constructor keywords |
| `offline` | `observed` or `omniscient` | `OfflinePolicy` constructor keywords |

The top-level `baseline` names one algorithm. `bootstrap_samples` (default 2000)
and `bootstrap_seed` (default 0) control paired intervals. `max_epochs` (default
100000) bounds decision steps per run so a policy that endlessly requests
wakeups fails instead of hanging the experiment. It is not a wall-clock timeout.
Use fresh rule and policy objects for each run; the runner does this automatically.

`deadline_tasks` optionally maps `disease/variant` or `disease` to a path task
ID. Variant-specific overrides take precedence. The start of this task is the
deadline endpoint. Otherwise use the patient's stabilization task. If neither
exists, leave that patient's deadline outcome unresolved and report the missing
coverage instead of inventing an endpoint. Invalid task IDs fail scoring.

The example chooses `transfer_prep` for stable STEMI and `thrombolysis` for
ischemic stroke as explicit simulation conventions. Other deadline patients use
their stabilization task. These are reporting choices for the mock dataset,
not validated clinical endpoint definitions. Review them when authoring data.
Disease deadlines and harm treatment windows remain separate quantities.

## Metric definitions

All patient durations are in minutes. Patient outcomes include all patients in
the instance and their complete care, including care after the arrival horizon.
The horizon controls only throughput and staff reporting, on `[0, horizon)`.

| Field | Definition |
| --- | --- |
| `harm` | Existing `compute_harm(instance, result)` outcome |
| `wait` | Initial exam start minus arrival, including time spent in triage |
| `stabilization_time` | Stabilization task start minus arrival; blank when inapplicable |
| `length_of_stay` | Discharge minus arrival |
| `triage_target_violated` | Wait strictly exceeds the target for initial true acuity |
| `assigned_target_violated` | Wait strictly exceeds the target for the first assigned acuity |
| `under_triaged` | First assigned level is numerically greater than true acuity at that first assignment |
| `deadline_missed` | Configured endpoint starts strictly after the deadline; blank if unresolved/inapplicable |
| `completed_in_horizon` | Discharges before the horizon; discharge exactly at the horizon is excluded |
| `doctor_utilization`, `nurse_utilization` | Busy on-duty minutes divided by available on-duty minutes within the horizon |
| `doctor_overtime_minutes`, `nurse_overtime_minutes` | Busy minutes outside staff shifts, within the horizon |

Targets are the project's `{1: 0, 2: 10, 3: 30, 4: 60, 5: 120}` minutes from
arrival. They are not presented as clinical guidance. Recognition-anchored
deadlines use the first recorded acuity assignment, including direct emergency
escalation. Under-triage also includes that first assignment rather than only
patients who completed the triage task. It measures assigned levels after the
simulator's no-downgrade rule, not raw classifier accuracy.

Overlapping shifts for one staff member are merged when calculating capacity.
Overtime does not inflate on-duty utilization. Zero available staff minutes has
undefined utilization, recorded as blank, rather than zero. Ratios are fractions
in `[0, 1]`, not percentages. P95 uses linear interpolation between ordered
observations. Missing subgroup/assessment/endpoint values stay blank, not zero.

`deadline_miss_rate` uses only resolved deadlines. Check `deadline_count`,
`deadline_evaluated_count` and `deadline_unresolved_count` in the daily runs to
understand its coverage. Critical-patient metrics use initial true acuity 1–2.

Incomplete cohorts, mismatched patient IDs, missing harm parameters, and
nonfinite or negative computed harm fail scoring. This is stricter than the
standalone harm API, which permits missing parameters and partial runs.

## Comparing schedulers

For each nonempty day calculate total harm divided by patient count. The primary
score is the arithmetic mean of these daily values: every nonempty day has
equal weight. A zero-patient day has no per-patient score and is excluded from
this average, but still counts as a successful run and contributes to operational
means. An entirely empty experiment has no eligible candidate.

Ranks compare complete candidates within a scenario and information mode. Ties
share a rank. They identify candidates by modeled harm, not a proven best
algorithm. Offline configurations have advance information; cross-mode
comparisons are explicitly labeled, and the omniscient heuristic is not an
optimal lower bound. Review critical harm, deadline misses, long waits and
disease/acuity subgroups before selecting a candidate. There is no automatic
clinical acceptability threshold or hidden composite score.

For each candidate and baseline, match the same scenario and seed. Calculate
candidate daily mean harm minus baseline daily mean harm. Negative differences
favor the candidate. Bootstrap whole paired days with replacement to produce a
95% percentile interval. At least two nonempty paired days are needed for an
interval. `harm_reduction_percent` is `-100 * mean_difference / baseline_mean`;
it is undefined for a zero baseline. Tied days do not count as wins.

Any failed run disqualifies that candidate across the scenario. An incomplete
baseline comparison has no aggregate difference, percentage or confidence
interval: the successful subset cannot create an apparent winner.

Summary metrics are equal-day means, not patient-pooled values. In particular,
summary P95 is the **mean of daily P95s**, not a pooled P95. Disease and acuity
subgroups average only days where the group is present. Their patient counts
and days present are shown to make those denominators explicit.

Use separate configurations/seeds for tuning and final testing. Three seeds
are enough to exercise the pipeline, not to establish a robust ranking. A
starting experiment might use 30 held-out days per scenario and add more if
paired intervals remain wide. Test demand, staffing, observation noise and
harm-parameter sensitivity. Freeze settings before evaluating held-out seeds.
The mock harm units describe this model and do not imply measured clinical harm.

## Output and replay

| File | Contents |
| --- | --- |
| `report.html` | Self-contained tables and charts; opens without a server or network |
| `patients.csv` | One row per successfully scored patient, with scenario/seed/algorithm/mode |
| `runs.csv` | Every attempted run, status, error, metrics, runtime and artifact paths |
| `summary.csv` | Algorithm scores, ranks, paired differences and intervals |
| `subgroups.csv` | Daily metrics by disease and initial true acuity |
| `harm.svg`, `paired-harm.svg` | Standalone charts for sharing |
| `experiment.json`, `spec.json` | Replayable experiment and specification snapshots |
| `metadata.json` | Git commit, Python version, source and specification SHA-256 hashes |
| `instances/` | Exact generated instance shared by each day's algorithms |
| `results/` | Raw run records, including partial diagnostic records for failures |

Failed runs have no scored patient rows and no harm score. Use `runs.csv` to
retain their denominator; never rank directly from a filtered `patients.csv`.
Raw partial results are diagnostic and are not valid evaluation outcomes.

Replay with the same code and Python environment:

```sh
PYTHONPATH=src .venv/bin/python -m ersim.evaluation \
  --config runs/evaluation/experiment.json --out runs/evaluation-replay
```

Outcomes, ranks and bootstrap intervals are reproducible. Wall-clock runtimes
will vary. The specification snapshot preserves mapping order because the
generator's random draws depend on disease, variant and observation-field order.
The source digest distinguishes local changes even when the Git commit is the
same. Metadata identifies code; it does not bundle a copy of that code.

## Python API

```python
from ersim.evaluation import evaluate
from ersim.evaluation.experiment import run_experiment

metrics = evaluate(instance, result, horizon=1440,
                   deadline_tasks={"stroke/ischemic": "thrombolysis"})
print(metrics.summary["mean_harm"])
print(metrics.patients)

summary = run_experiment(spec, config, "runs/my-experiment")
```

The metric function accepts any completed policy's result. To add a policy to
the JSON runner, extend `Algorithm.make_policy` with its constructor and mode
validation. The experiment runner currently fixes the triage rule to OTAS.
