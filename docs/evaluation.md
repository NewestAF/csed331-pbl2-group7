# Evaluation and reporting

The evaluation package runs schedulers on shared workloads, scores completed
simulations, and exports comparisons. Hidden harm parameters are used only for
scoring, never for scheduling.

## Run

From the repository root with Python 3.10 or newer:

```sh
PYTHONPATH=src .venv/bin/python -m ersim.evaluation \
  --config data/evaluation.json --out runs/evaluation
```

Use a new or empty output directory. Open `runs/evaluation/report.html` directly
in a browser. Click column headers to sort; click again to reverse. Charts and
detailed outcomes are expandable. Exit codes: `0` success, `1` recorded run
failures, `2` configuration or output error.

## Configuration

[data/evaluation.json](../data/evaluation.json) defines two scenarios (normal and
crowded), three day seeds, a greedy baseline, and five algorithm configurations:

| Algorithm | Policy | Mode | Settings |
| --- | --- | --- | --- |
| Greedy | `greedy` | `online` | None |
| S2 | `mlq` | `online` | `MultiLevelPriorityPolicy` constructor keywords |
| S3 | `rolling_mh` | `online` | `interval` (positive minutes, default 30), `late` (`backfill` or `append`) |
| S1 | `offline` | `observed` or `omniscient` | `OfflinePolicy` constructor keywords |

Each scenario has a unique `name` and `generator` options. Every algorithm shares
the same generated instance for each scenario and seed. `spec` is relative to the
configuration file. See [generator.md](generator.md) for workload settings.

`baseline` selects the comparison algorithm. `bootstrap_samples` (default 2000)
and `bootstrap_seed` (default 0) control confidence intervals. `max_epochs`
(default 100000) limits decision steps per run, not wall-clock time.

`deadline_tasks` optionally maps a disease or `disease/variant` to a task whose
start is checked against its deadline; variant overrides take precedence.
Otherwise the stabilization task is used. Missing endpoints remain unresolved.
These endpoints are simulation conventions, separate from harm treatment windows.

## Metrics and comparisons

| Metric | Meaning |
| --- | --- |
| `mean_harm` | Mean daily harm per patient; lower is better. See [harm.md](harm.md). |
| `mean_wait`, `p95_wait` | Arrival to initial exam, in minutes, including triage |
| `mean_stabilization_time` | Arrival to stabilization task start, in minutes |
| `mean_length_of_stay` | Arrival to discharge, in minutes |
| `deadline_miss_rate` | Fraction of resolved deadlines missed; check unresolved counts |
| `critical_*` | Outcomes for patients with initial true acuity 1–2 |
| `completed_in_horizon` | Discharges in `[0, horizon)` |
| Staff utilization / overtime | On-duty busy fraction / busy minutes outside shifts, within the horizon |
| `runtime_seconds` | Actual computation time per run, in seconds |

Patient outcomes include complete care, even after the arrival horizon. Summary
metrics give days equal weight; summary P95 is the **mean of daily P95s**, not a
pooled percentile. Empty days have no per-patient score. Missing values stay blank;
rates are fractions. Subgroups average only days where the group is present.

Ranks use mean harm within each **scenario and information mode**; ties share a
rank. Any failed run disqualifies that candidate for the scenario. Incomplete
cohorts or invalid harm data fail scoring. Offline modes have advance information;
the omniscient heuristic is not an optimal lower bound.

Baseline comparisons pair the same scenario and seed. Harm difference is candidate
minus baseline, so negative favors the candidate. Harm reduction is
`-100 * mean_difference / baseline_mean`. The 95% bootstrap interval resamples
whole paired days and needs at least two nonempty pairs. Incomplete comparisons
have no aggregate difference or interval; a zero baseline has no reduction percent.

Three seeds demonstrate the pipeline. Use more held-out days for final comparisons
and review critical harm, deadlines, and long waits alongside the primary score.

## Outputs and replay

| Output | Contents |
| --- | --- |
| `report.html` | Sortable tables and charts; no server needed |
| `summary.csv` | One row per scenario/algorithm/mode, averaged across days |
| `runs.csv` | Each attempted run, seed, status, metrics, runtime, and artifact paths |
| `patients.csv`, `subgroups.csv` | Scored patients and daily disease/acuity breakdowns |
| `harm.svg`, `paired-harm.svg` | Standalone charts |
| `experiment.json`, `spec.json`, `metadata.json` | Replay configuration, dataset, and code/environment identifiers |
| `instances/`, `results/` | Shared generated inputs and raw simulation records |

Failed runs remain in `runs.csv` but have no scored patient rows. Partial raw
results are diagnostic only. Replay using the same code and Python environment:

```sh
PYTHONPATH=src .venv/bin/python -m ersim.evaluation \
  --config runs/evaluation/experiment.json --out runs/evaluation-replay
```

Outcomes, ranks, and intervals are reproducible; runtimes vary. For Python usage,
call `evaluate(instance, result)` or `run_experiment(spec, config, out)`.
The runner uses OTAS triage; add schedulers through `Algorithm.make_policy`.
