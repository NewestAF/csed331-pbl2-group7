"""Outcomes computed from hidden instance truth and a completed run only."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, floor, isfinite
from statistics import fmean
from typing import Mapping

from ..harm import compute_harm
from ..model import Instance
from ..result import RunResult

# Project targets, measured from arrival to exam start; not a clinical guideline.
TARGET_MINUTES = {1: 0.0, 2: 10.0, 3: 30.0, 4: 60.0, 5: 120.0}


def mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return fmean(values) if values else None


def percentile(values, fraction: float = 0.95) -> float | None:
    """Linear interpolation between sorted observations, including singleton sets."""
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    pos = (len(values) - 1) * fraction
    lo, hi = floor(pos), ceil(pos)
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)


@dataclass
class Evaluation:
    patients: list[dict]
    summary: dict


def _merged(intervals):
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _overlap(start, end, intervals):
    return sum(max(0.0, min(end, hi) - max(start, lo)) for lo, hi in intervals)


def _staff_metrics(instance: Instance, result: RunResult, horizon: float) -> dict:
    out = {}
    for role in ("doctor", "nurse"):
        members = {s.id: s for s in instance.staff if s.role == role}
        duty = {
            sid: _merged((max(0.0, sh.start), min(horizon, sh.end)) for sh in s.shifts)
            for sid, s in members.items()
        }
        available = sum(hi - lo for shifts in duty.values() for lo, hi in shifts)
        busy = overtime = 0.0
        for task in result.task_log:
            start, end = max(0.0, task.start), min(horizon, task.end)
            if end <= start:
                continue
            for sid in task.staff_ids:
                if sid in members:
                    on_duty = _overlap(start, end, duty[sid])
                    busy += on_duty
                    overtime += end - start - on_duty
        out.update({f"{role}_utilization": busy / available if available else None,
                    f"{role}_on_duty_minutes": available,
                    f"{role}_busy_minutes": busy,
                    f"{role}_overtime_minutes": overtime})
    return out


def patient_summary(rows: list[dict]) -> dict:
    """Patient metrics, reused for whole runs and disease/acuity subgroups."""
    values = lambda key: [r[key] for r in rows]
    return {
        "patient_count": len(rows),
        "total_harm": sum(values("harm")),
        "mean_harm": mean(values("harm")),
        "p95_harm": percentile(values("harm")),
        "mean_wait": mean(values("wait")),
        "p95_wait": percentile(values("wait")),
        "mean_stabilization_time": mean(values("stabilization_time")),
        "mean_length_of_stay": mean(values("length_of_stay")),
        "triage_target_violation_rate": mean(values("triage_target_violated")),
        "assigned_target_violation_rate": mean(values("assigned_target_violated")),
        "under_triage_rate": mean(values("under_triaged")),
        "deadline_miss_rate": mean(values("deadline_missed")),
        "deadline_count": sum(r["deadline_at"] is not None for r in rows),
        "deadline_evaluated_count": sum(r["deadline_missed"] is not None for r in rows),
        "deadline_unresolved_count": sum(r["deadline_at"] is not None and
                                         r["deadline_missed"] is None for r in rows),
    }


def evaluate(instance: Instance, result: RunResult, *, horizon: float = 1440.0,
             deadline_tasks: Mapping[str, str] | None = None) -> Evaluation:
    """Score a completed cohort, including care after the reporting horizon.

    Deadline overrides are keyed by ``disease/variant`` or ``disease`` and
    identify a path task whose *start* is compared with the disease deadline.
    Without an override, use stabilization, or leave the endpoint unresolved.
    Incomplete runs and missing harm parameters cannot receive a valid score.
    """
    if not isfinite(horizon) or horizon <= 0:
        raise ValueError("horizon must be finite and positive")
    records = {p.pid: p for p in instance.patients}
    if set(result.patients) != set(records):
        raise ValueError("run and instance must contain the same patients")
    if any(h.discharged_at is None or h.first_doctor_at is None
           for h in result.patients.values()):
        raise ValueError("evaluation requires every patient to finish the exam and be discharged")
    if set(records).difference(instance.harm):
        raise ValueError("evaluation requires harm parameters for every patient")
    deadline_tasks = deadline_tasks or {}
    starts = {}
    for task in result.task_log:
        key = (task.pid, task.tid)
        starts[key] = min(starts.get(key, task.start), task.start)
    harms = compute_harm(instance, result)
    if any(not isfinite(h) or h < 0 for h in harms.values()):
        raise ValueError("harm must be finite and nonnegative")
    rows = []
    for pid, rec in sorted(records.items()):
        history = result.patients[pid]
        assessment = next((a for a in history.acuity_history if a[2] is not None), None)
        true_at_assessment = assessment[1] if assessment else None
        assigned = assessment[2] if assessment else None
        deadline_at = None
        if rec.deadline is not None:
            anchor = rec.arrival if rec.deadline.anchor == "arrival" else (
                assessment[0] if assessment else None)
            if anchor is None:
                raise ValueError(f"patient {pid} has no recognition time for its deadline")
            deadline_at = anchor + rec.deadline.minutes
        endpoint = deadline_tasks.get(f"{rec.disease}/{rec.variant}",
                                      deadline_tasks.get(rec.disease, rec.stabilization))
        if endpoint is not None and endpoint not in {t.tid for t in rec.path}:
            raise ValueError(f"deadline task {endpoint!r} is not in patient {pid}'s path")
        deadline_missed = None
        if deadline_at is not None and endpoint is not None:
            if (pid, endpoint) not in starts:
                raise ValueError(f"completed patient {pid} has no deadline task start")
            deadline_missed = starts[pid, endpoint] > deadline_at
        initial_acuity = rec.stages[0].acuity
        wait = history.first_doctor_at - rec.arrival
        rows.append({
            "pid": pid, "disease": rec.disease, "variant": rec.variant,
            "true_acuity": initial_acuity, "initial_assigned_acuity": assigned,
            "true_acuity_at_assessment": true_at_assessment,
            "arrival": rec.arrival, "triaged_at": history.triaged_at,
            "first_doctor_at": history.first_doctor_at,
            "stabilized_at": history.stabilized_at, "discharged_at": history.discharged_at,
            "deadline_at": deadline_at, "deadline_task": endpoint,
            "deadline_missed": deadline_missed, "harm": harms[pid], "wait": wait,
            "stabilization_time": (history.stabilized_at - rec.arrival
                                   if history.stabilized_at is not None else None),
            "length_of_stay": history.discharged_at - rec.arrival,
            "triage_target_violated": wait > TARGET_MINUTES[initial_acuity],
            "assigned_target_violated": (wait > TARGET_MINUTES[assigned]
                                          if assigned is not None else None),
            "under_triaged": assigned > true_at_assessment if assessment else None,
        })
    summary = patient_summary(rows)
    summary.update({
        "completed_count": len(rows),
        "completed_in_horizon": sum(0 <= r["discharged_at"] < horizon for r in rows),
        "end_time": result.end_time,
        "critical_mean_harm": mean(r["harm"] for r in rows if r["true_acuity"] <= 2),
        "critical_p95_wait": percentile(r["wait"] for r in rows if r["true_acuity"] <= 2),
        **_staff_metrics(instance, result, horizon),
    })
    return Evaluation(rows, summary)
