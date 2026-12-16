"""CSV data and a self-contained HTML report, using only the standard library."""

from __future__ import annotations

import csv
from collections import defaultdict
from html import escape
from pathlib import Path

from .metrics import mean, patient_summary


def _csv(path: Path, rows: list[dict], required: tuple[str, ...]) -> None:
    fields = list(dict.fromkeys([*required, *(key for row in rows for key in row)]))
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _format(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.4g}"
    return escape(str(value))


def _table(rows: list[dict], columns: dict[str, str]) -> str:
    head = "".join(f"<th>{escape(label)}</th>" for label in columns.values())
    body = "".join("<tr>" + "".join(f"<td>{_format(row.get(key))}</td>" for key in columns)
                   + "</tr>" for row in rows)
    return f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _svg(rows: list[dict], *, paired: bool = False) -> str:
    metric = "mean_harm_difference" if paired else "mean_harm"
    valid = [r for r in rows if r[metric] is not None]
    extent = [0.0] + [r[metric] for r in valid]
    if paired:
        extent += [r[k] for r in valid for k in ("difference_ci_low", "difference_ci_high")
                   if r[k] is not None]
    low, high = min(extent), max(extent)
    width = max(high - low, 1e-9)
    x = lambda value: 410 + 440 * (value - low) / width
    title = "Paired harm difference versus baseline" if paired else "Mean harm per patient by scenario"
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" role="img" '
             f'aria-label="{title}" viewBox="0 0 1000 {55 + 32 * len(valid)}">',
             f'<title>{title}</title>', '<style>text{font:12px sans-serif}</style>']
    for i, row in enumerate(valid):
        y, value = 30 + 32 * i, row[metric]
        label = escape(f'{row["scenario"]} / {row["algorithm"]} ({row["mode"]})')
        parts.append(f'<text x="5" y="{y + 4}">{label}</text>')
        if paired:
            parts.append(f'<line x1="{x(0)}" y1="{y - 12}" x2="{x(0)}" '
                         f'y2="{y + 12}" stroke="#aaa"/>')
            if row["difference_ci_low"] is not None:
                parts.append(f'<line x1="{x(row["difference_ci_low"])}" y1="{y}" '
                             f'x2="{x(row["difference_ci_high"])}" y2="{y}" '
                             'stroke="#276749" stroke-width="3"/>')
            parts.append(f'<circle cx="{x(value)}" cy="{y}" r="4" fill="#276749"/>')
        else:
            parts.append(f'<rect x="{x(0)}" y="{y - 9}" width="{max(0, x(value) - x(0))}" '
                         'height="18" fill="#28649b"/>')
        parts.append(f'<text x="870" y="{y + 4}">{value:.4g}</text>')
    parts.append(f'<text x="410" y="{40 + 32 * len(valid)}">'
                 + ("Negative favors candidate; whiskers show 95% paired bootstrap intervals."
                    if paired else "Lower is better. Compare ranks within the same information mode.")
                 + '</text></svg>')
    return "".join(parts)


def write_report(out: Path, patients: list[dict], runs: list[dict], summary: list[dict],
                 config: dict) -> None:
    identity = ("scenario", "seed", "algorithm", "mode")
    _csv(out / "patients.csv", patients, (*identity, "pid", "harm"))
    _csv(out / "runs.csv", runs, (*identity, "status", "error"))
    _csv(out / "summary.csv", summary, ("scenario", "algorithm", "mode", "eligible", "rank"))
    grouped = defaultdict(list)
    for patient in patients:
        for group_type, value in (("disease", patient["disease"]),
                                  ("true_acuity", str(patient["true_acuity"]))):
            key = tuple(patient[k] for k in identity) + (group_type, value)
            grouped[key].append(patient)
    subgroups = [{**dict(zip(identity + ("group_type", "group_value"), key)),
                  **patient_summary(rows)} for key, rows in sorted(grouped.items())]
    _csv(out / "subgroups.csv", subgroups, (*identity, "group_type", "group_value", "patient_count"))
    eligible = {(r["scenario"], r["algorithm"], r["mode"]) for r in summary if r["eligible"]}
    subgroup_days = defaultdict(list)
    for row in subgroups:
        if (row["scenario"], row["algorithm"], row["mode"]) in eligible:
            key = tuple(row[k] for k in ("scenario", "algorithm", "mode", "group_type", "group_value"))
            subgroup_days[key].append(row)
    subgroup_summary = [
        {**dict(zip(("scenario", "algorithm", "mode", "group_type", "group_value"), key)),
         "days_present": len(days), "patients": sum(d["patient_count"] for d in days),
         "mean_harm": mean(d["mean_harm"] for d in days),
         "mean_wait": mean(d["mean_wait"] for d in days)}
        for key, days in sorted(subgroup_days.items())
    ]
    harm_chart = _svg(summary)
    differences = [r for r in summary if r["algorithm"] != config["baseline"]]
    paired_chart = _svg(differences, paired=True)
    (out / "harm.svg").write_text(harm_chart, encoding="utf-8")
    (out / "paired-harm.svg").write_text(paired_chart, encoding="utf-8")
    ranking = _table(summary, {
        "scenario": "Scenario", "algorithm": "Algorithm", "mode": "Information",
        "rank": "Harm rank within mode", "failed_runs": "Failed runs", "scored_days": "Scored days",
        "mean_harm": "Mean harm/patient", "mean_wait": "Mean wait (min)",
        "p95_wait": "Mean daily P95 wait (min)", "critical_mean_harm": "Critical mean harm",
        "critical_p95_wait": "Critical mean daily P95 wait (min)",
        "deadline_miss_rate": "Deadline miss fraction",
        "deadline_unresolved_count": "Mean unresolved deadlines/day",
    })
    comparisons = _table(differences, {
        "scenario": "Scenario", "algorithm": "Algorithm", "baseline": "Baseline",
        "same_information": "Same information", "paired_days": "Paired days",
        "comparison_complete": "Complete comparison", "mean_harm_difference": "Harm difference",
        "difference_ci_low": "95% CI low", "difference_ci_high": "95% CI high",
        "harm_reduction_percent": "Harm reduction (%)", "day_win_rate": "Day win fraction",
    })
    operations = _table(summary, {
        "scenario": "Scenario", "algorithm": "Algorithm", "mode": "Information",
        "total_harm": "Mean total harm/day", "p95_harm": "Mean daily P95 harm",
        "mean_length_of_stay": "Mean LOS (min)",
        "mean_stabilization_time": "Mean time to stabilization (min)",
        "triage_target_violation_rate": "True target violation fraction",
        "assigned_target_violation_rate": "Assigned target violation fraction",
        "under_triage_rate": "Under-triage fraction",
        "completed_in_horizon": "Mean discharges in horizon",
        "doctor_utilization": "Doctor utilization", "nurse_utilization": "Nurse utilization",
        "doctor_overtime_minutes": "Doctor overtime (min)",
        "nurse_overtime_minutes": "Nurse overtime (min)", "runtime_seconds": "Mean runtime (s)",
    })
    groups_table = _table(subgroup_summary, {
        "scenario": "Scenario", "algorithm": "Algorithm", "mode": "Information",
        "group_type": "Group", "group_value": "Value", "days_present": "Days present",
        "patients": "Patients", "mean_harm": "Mean harm/patient", "mean_wait": "Mean wait (min)",
    })
    failures = _table([r for r in runs if r["status"] != "ok"], {
        "scenario": "Scenario", "seed": "Seed", "algorithm": "Algorithm", "error": "Error",
    })
    html = f'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>ER scheduling evaluation</title>
<style>body{{font:16px system-ui;max-width:1200px;margin:40px auto;padding:0 20px;color:#182b3a}}
table{{border-collapse:collapse;font-size:14px}}td,th{{padding:9px;border-bottom:1px solid #ddd;
text-align:left;white-space:nowrap}}th{{background:#eef3f7}}.table{{overflow:auto}}svg{{width:100%}}
p{{line-height:1.6}}h2{{margin-top:36px}}</style>
<h1>ER scheduling evaluation</h1>
<p>Primary score: mean of each day's harm per patient, with equal weight per nonempty day.
Ranks identify candidates with the lowest observed harm within each scenario and information mode.
Any failed run disqualifies a candidate. Empty days have no per-patient score.</p>
<p>Offline results have advance information and are heuristic references, not optimal bounds.
Review critical-patient and disease outcomes before selecting an algorithm. Mock-data results
describe this simulation, not measured clinical benefit.</p>
<h2>Harm and waiting</h2>{ranking}{harm_chart}
<h2>Paired comparisons</h2><p>Baseline: {escape(config['baseline'])}. Differences are candidate
minus baseline. Intervals resample whole paired days; fewer than two nonempty days has no interval.
Partial comparisons are unscored. Cross-mode comparisons describe an information advantage too.</p>
{comparisons}{paired_chart}
<h2>Operational outcomes</h2>{operations}
<p>Wait means arrival to initial exam. Harm, stabilization, and LOS cover the full completed cohort;
throughput and utilization use [0, scenario horizon). Rates are fractions; aggregate percentiles
are means of daily percentiles. Deadline misses use the configured task start, otherwise stabilization;
unresolved endpoints are excluded from that rate and reported as missing coverage.</p>
<h2>Disease and initial true acuity</h2>{groups_table}
<p>Subgroup means give equal weight to days containing that subgroup. Failed candidates are omitted.</p>
<h2>Failures</h2>{failures}
<h2>Reproducible data</h2><p><a href="patients.csv">Patients</a> · <a href="runs.csv">Runs</a> ·
<a href="summary.csv">Summary</a> · <a href="subgroups.csv">Daily subgroups</a> ·
<a href="experiment.json">Experiment settings</a> · <a href="spec.json">Scenario specification</a> ·
<a href="metadata.json">Code metadata</a></p></html>'''
    (out / "report.html").write_text(html, encoding="utf-8")
