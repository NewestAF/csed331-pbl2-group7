from __future__ import annotations

from bisect import bisect_right

from .model import Instance, PatientHarm, PatientRecord


def compute_harm(instance: Instance, result) -> dict[int, float]:
    starts: dict[int, dict[str, float]] = {}
    for entry in result.task_log:
        tasks = starts.setdefault(entry.pid, {})
        if entry.tid not in tasks or entry.start < tasks[entry.tid]:
            tasks[entry.tid] = entry.start
    out: dict[int, float] = {}
    for rec in instance.patients:
        ph = instance.harm.get(rec.pid)
        if ph is None:
            out[rec.pid] = 0.0
            continue
        history = result.patients.get(rec.pid)
        end = result.end_time
        stabilized_at = None
        if history is not None:
            if history.discharged_at is not None:
                end = history.discharged_at
            stabilized_at = history.stabilized_at
        out[rec.pid] = _patient_harm(rec, ph, starts.get(rec.pid, {}), stabilized_at, end)
    return out


def _patient_harm(rec: PatientRecord, ph: PatientHarm, starts: dict[str, float],
                  stabilized_at: float | None, end: float) -> float:
    curve = ph.curve
    a = rec.arrival
    if end <= a:
        return 0.0
    seg_starts = [a] + sorted(starts[m] for m in curve.milestones if m in starts)
    transitions = []
    for d in rec.deterioration_at:
        x = a + d
        if stabilized_at is not None and x > stabilized_at:
            break
        transitions.append(x)
    grace_ends = [s + seg.grace * ph.grace_multiplier
                  for s, seg in zip(seg_starts, curve.segments)]
    window = curve.window
    total = 0.0
    close = ms_start = None
    if window is not None:
        close = a + window.minutes
        ms_start = starts.get(window.milestone)
        if close <= end and (ms_start is None or ms_start > close):
            total += window.lump
        else:
            close = None
    points = {a, end, *seg_starts, *transitions, *grace_ends}
    if close is not None:
        points.add(close)
        if ms_start is not None:
            points.add(ms_start)
    cuts = sorted(p for p in points if a <= p <= end)
    for lo, hi in zip(cuts, cuts[1:]):
        if hi <= lo:
            continue
        t = (lo + hi) / 2.0
        if close is not None and t > close and (ms_start is None or t < ms_start):
            continue
        k = bisect_right(seg_starts, t) - 1
        if t < grace_ends[k]:
            continue
        stage = bisect_right(transitions, t)
        total += curve.segments[k].slope * curve.stage_multipliers[stage] * (hi - lo)
    return total
