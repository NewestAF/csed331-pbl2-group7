"""Equal-day summaries and paired bootstrap intervals, without pooling patients."""

from __future__ import annotations

import random
from collections import defaultdict
from statistics import fmean

from .metrics import mean, percentile


def paired_comparison(pairs: list[tuple[float, float]], *, samples: int = 2000,
                      seed: int = 0) -> dict:
    """Pairs are (candidate harm/patient, baseline harm/patient) for the same day."""
    if samples < 1:
        raise ValueError("bootstrap samples must be positive")
    differences = [a - b for a, b in pairs]
    delta = mean(differences)
    baseline = mean(b for _, b in pairs)
    low = high = None
    if len(pairs) >= 2:
        rng = random.Random(seed)
        draws = [fmean(rng.choices(differences, k=len(differences))) for _ in range(samples)]
        low, high = percentile(draws, 0.025), percentile(draws, 0.975)
    return {"paired_days": len(pairs), "mean_harm_difference": delta,
            "difference_ci_low": low, "difference_ci_high": high,
            "harm_reduction_percent": (-100.0 * delta / baseline
                                        if baseline is not None and baseline > 0 else None),
            "day_win_rate": mean(d < 0 for d in differences)}


def summarize(runs: list[dict], *, baseline: str, samples: int = 2000,
              seed: int = 0) -> list[dict]:
    groups = defaultdict(list)
    expected_days = defaultdict(set)
    for run in runs:
        groups[run["scenario"], run["algorithm"], run["mode"]].append(run)
        expected_days[run["scenario"]].add(run["seed"])
    baseline_days = {(r["scenario"], r["seed"]): r for r in runs
                     if r["algorithm"] == baseline}
    rows = []
    for (scenario, algorithm, mode), days in sorted(groups.items()):
        successful = [d for d in days if d["status"] == "ok"]
        scored = [d for d in successful if d["mean_harm"] is not None]
        row = {"scenario": scenario, "algorithm": algorithm, "mode": mode,
               "runs": len(days), "successful_runs": len(successful),
               "failed_runs": len(days) - len(successful), "scored_days": len(scored),
               "eligible": (len(successful) == len(days) and bool(scored)
                            and {d["seed"] for d in days} == expected_days[scenario]),
               "rank": None}
        # Never let a failure disappear into an average over successful days.
        for metric in ("mean_harm", "total_harm", "p95_harm", "mean_wait", "p95_wait",
                       "mean_stabilization_time", "mean_length_of_stay",
                       "triage_target_violation_rate", "assigned_target_violation_rate",
                       "under_triage_rate", "deadline_miss_rate", "deadline_unresolved_count",
                       "critical_mean_harm", "critical_p95_wait", "completed_in_horizon",
                       "doctor_utilization", "nurse_utilization",
                       "doctor_overtime_minutes", "nurse_overtime_minutes", "runtime_seconds"):
            row[metric] = mean(d.get(metric) for d in successful) if row["eligible"] else None
        pairs = []
        for day in scored:
            other = baseline_days.get((scenario, day["seed"]))
            if other and other["status"] == "ok" and other["mean_harm"] is not None:
                pairs.append((day["mean_harm"], other["mean_harm"]))
        row.update(paired_comparison(pairs, samples=samples, seed=seed))
        baseline_complete = all(
            (scenario, day_seed) in baseline_days
            and baseline_days[scenario, day_seed]["status"] == "ok"
            for day_seed in expected_days[scenario])
        row["comparison_complete"] = (row["eligible"] and baseline_complete
                                      and len(pairs) == len(scored))
        row["baseline"] = baseline
        row["baseline_mode"] = next((r["mode"] for r in baseline_days.values()
                                      if r["scenario"] == scenario), None)
        row["same_information"] = mode == row["baseline_mode"]
        if not row["comparison_complete"]:
            # Partial comparisons are not evidence of overall improvement.
            for key in ("mean_harm_difference", "difference_ci_low", "difference_ci_high",
                        "harm_reduction_percent", "day_win_rate"):
                row[key] = None
        rows.append(row)
    # Rank only complete candidates on the same scenario and information setting.
    ranking_groups = defaultdict(list)
    for row in rows:
        if row["eligible"]:
            ranking_groups[row["scenario"], row["mode"]].append(row)
    for candidates in ranking_groups.values():
        scores = sorted({r["mean_harm"] for r in candidates})
        for row in candidates:
            row["rank"] = scores.index(row["mean_harm"]) + 1
    return rows
