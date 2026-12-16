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
    headers = []
    for key, label in columns.items():
        values = [row[key] for row in rows if row.get(key) is not None]
        numeric = bool(values) and all(isinstance(v, (int, float))
                                       and not isinstance(v, bool) for v in values)
        kind = "number" if numeric else "text"
        headers.append(f'<th scope="col" aria-sort="none" data-type="{kind}">'
                       f'<button type="button">{escape(label)}</button></th>')
    head = "".join(headers)
    body = "".join("<tr>" + "".join(
        f'<td data-sort-value="{escape(str(row[key]), quote=True) if row.get(key) is not None else ""}">'
        f'{_format(row.get(key))}</td>' for key in columns)
                   + "</tr>" for row in rows)
    return f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


_SORT_SCRIPT = '''<script type="module">
for (const table of document.querySelectorAll("table")) {
    const headers = [...table.querySelectorAll("th")];
    headers.forEach((header, column) => {
        header.querySelector("button").addEventListener("click", () => {
            const ascending = header.getAttribute("aria-sort") !== "ascending";
            headers.forEach(other => other.setAttribute("aria-sort", "none"));
            header.setAttribute("aria-sort", ascending ? "ascending" : "descending");
            const rows = [...table.tBodies[0].rows];
            rows.sort((a, b) => {
                const left = a.cells[column].dataset.sortValue;
                const right = b.cells[column].dataset.sortValue;
                // Keep missing values last in both directions.
                if (left === "" || right === "") {
                    return (left === "") - (right === "");
                }
                const comparison = header.dataset.type === "number"
                    ? Number(left) - Number(right)
                    : left.localeCompare(right, undefined, {numeric: true});
                return ascending ? comparison : -comparison;
            });
            table.tBodies[0].append(...rows);
        });
    });
}
</script>'''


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
        "rank": "Rank within mode", "mean_harm": "Harm/patient",
        "mean_wait": "Wait (min)", "p95_wait": "P95 wait (min)",
        "runtime_seconds": "Runtime (s)",
    })
    comparisons = _table(differences, {
        "scenario": "Scenario", "algorithm": "Algorithm", "mode": "Information",
        "harm_reduction_percent": "Harm reduction (%)", "mean_harm_difference": "Harm difference",
        "difference_ci_low": "95% CI low", "difference_ci_high": "95% CI high",
        "paired_days": "Paired days",
    })
    operations = _table(summary, {
        "scenario": "Scenario", "algorithm": "Algorithm", "mode": "Information",
        "critical_mean_harm": "Critical harm", "critical_p95_wait": "Critical P95 wait (min)",
        "deadline_miss_rate": "Deadline miss fraction",
        "deadline_unresolved_count": "Unresolved deadlines/day",
        "mean_length_of_stay": "Mean LOS (min)",
        "mean_stabilization_time": "Mean time to stabilization (min)",
        "completed_in_horizon": "Mean discharges in horizon",
        "doctor_utilization": "Doctor utilization", "nurse_utilization": "Nurse utilization",
        "doctor_overtime_minutes": "Doctor overtime (min)",
        "nurse_overtime_minutes": "Nurse overtime (min)",
    })
    groups_table = _table(subgroup_summary, {
        "scenario": "Scenario", "algorithm": "Algorithm", "mode": "Information",
        "group_type": "Group", "group_value": "Value", "days_present": "Days present",
        "patients": "Patients", "mean_harm": "Mean harm/patient", "mean_wait": "Mean wait (min)",
    })
    failed_runs = [r for r in runs if r["status"] != "ok"]
    failures = _table(failed_runs, {
        "scenario": "Scenario", "seed": "Seed", "algorithm": "Algorithm", "error": "Error",
    }) if failed_runs else ""
    failures_section = f'<section><h2>Failed runs</h2>{failures}</section>' if failures else ""
    html = f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>ER scheduling evaluation</title>
<style>body{{font:16px system-ui;max-width:1200px;margin:40px auto;padding:0 20px;color:#182b3a}}
table{{border-collapse:collapse;font-size:14px;width:100%}}td,th{{padding:10px;border-bottom:1px solid #ddd;
text-align:left;white-space:nowrap}}th{{background:#eef3f7}}.table{{overflow:auto}}svg{{width:100%}}
th button{{font:inherit;font-weight:600;color:inherit;background:none;border:0;padding:0;cursor:pointer;
text-align:left}}th button::after{{content:" ↕";color:#738390}}
th[aria-sort="ascending"] button::after{{content:" ↑";color:#28649b}}
th[aria-sort="descending"] button::after{{content:" ↓";color:#28649b}}
th button:focus-visible{{outline:2px solid #28649b;outline-offset:4px}}
tbody tr:hover{{background:#f7fafc}}p{{line-height:1.6;color:#506474}}h2{{margin-top:30px}}
details{{margin:18px 0;border:1px solid #dde5eb;border-radius:8px;padding:16px}}
summary{{cursor:pointer;font-weight:600}}details[open] summary{{margin-bottom:16px}}
a{{color:#28649b}}footer{{margin-top:28px}}</style></head><body><main>
<h1>ER scheduling evaluation</h1>
<h2>Results</h2>
{ranking}
<h2>Compared with {escape(config['baseline'])}</h2>
{comparisons}
{failures_section}
<details><summary>Charts</summary>{harm_chart}{paired_chart}</details>
<details><summary>Patient and staff outcomes</summary>{operations}</details>
<details><summary>Disease and acuity breakdown</summary>{groups_table}</details>
<details><summary>How to read the results</summary>
<p>Scores and P95s are averages of daily values, with equal weight per nonempty day.
Wait is arrival to initial exam; runtime is computation time. Rates are fractions.</p>
<p>Confidence intervals resample paired days. Missing or failed runs cannot receive a rank;
incomplete baseline comparisons have no aggregate difference. Unresolved deadlines are excluded from the miss rate.
Subgroups average days where the group is present.</p>
<p>These are simulation results. Use held-out seeds to assess ranking reliability;
offline heuristics are not optimal bounds.</p>
</details>
<footer><a href="summary.csv">Download summary CSV</a> · <a href="runs.csv">Individual runs</a></footer>
<details><summary>All data and replay files</summary><p><a href="patients.csv">Patients</a> ·
<a href="subgroups.csv">Daily subgroups</a> ·
<a href="experiment.json">Experiment settings</a> · <a href="spec.json">Scenario specification</a> ·
<a href="metadata.json">Code metadata</a></p></details>
</main>{_SORT_SCRIPT}</body></html>'''
    (out / "report.html").write_text(html, encoding="utf-8")
