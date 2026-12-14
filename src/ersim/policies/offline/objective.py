"""Cost of a planned schedule.

Harm parameters are hidden from policies in every mode, so the planner uses a
proxy built only from visible quantities. It adds up, per patient:

- exam delay past the target time of the acuity,
- treatment delay: how long each share of the care path stays unstarted,
- path tasks started after the disease deadline,
- omniscient mode: the higher weight after each deterioration, until stabilization.

Finished work adds the same constant to every schedule and is left out.
"""

from __future__ import annotations

from math import inf

from .plan import PlanModel, PlanPatient, Schedule

# Target minutes from arrival to the initial exam, by acuity.
TARGET = {1: 0.0, 2: 10.0, 3: 30.0, 4: 60.0, 5: 120.0}

# Cost per minute of delay, by acuity. The steps must be large: with small ones the
# search lets many quick tasks of mild patients go ahead of one severe patient.
WEIGHT = {1: 625.0, 2: 125.0, 3: 25.0, 4: 5.0, 5: 1.0}

# A missed deadline costs as much as this many minutes of delay.
DEADLINE_MINUTES = 60.0

# Stands in for a start that never happens, so that costs stay finite.
NEVER = 1e6


def _start(sched: Schedule, p: PlanPatient, tid: str) -> float:
    start = sched[p.pid, tid]
    return NEVER if start == inf else start


def exam_delay_cost(p: PlanPatient, sched: Schedule) -> float:
    if "exam" not in p.tasks:
        return 0.0
    late = _start(sched, p, "exam") - (p.arrival + TARGET[p.acuity])
    return WEIGHT[p.acuity] * max(0.0, late)


def treatment_delay_cost(p: PlanPatient, sched: Schedule) -> float:
    """Weighted sum of path task starts after arrival, divided by the path length."""
    if not p.path_size:
        return 0.0
    total = sum(_start(sched, p, tid) - p.arrival for tid in p.tasks
                if tid not in ("triage", "exam", "retriage"))
    return WEIGHT[p.acuity] * total / p.path_size


def deadline_cost(p: PlanPatient, sched: Schedule) -> float:
    """The contract does not say which task the deadline is about. With a known
    stabilization task it is that one, otherwise each path task counts equally."""
    if p.deadline_at is None or not p.path_size:
        return 0.0
    if p.stabilization is not None:
        late = p.stabilization in p.tasks and _start(sched, p, p.stabilization) > p.deadline_at
        return DEADLINE_MINUTES * WEIGHT[p.acuity] if late else 0.0
    late_tasks = sum(1 for tid in p.tasks if tid not in ("triage", "exam", "retriage")
                     and _start(sched, p, tid) > p.deadline_at)
    return DEADLINE_MINUTES * WEIGHT[p.acuity] * late_tasks / p.path_size


def deterioration_cost(p: PlanPatient, sched: Schedule) -> float:
    if p.stabilization is None or p.stabilization not in p.tasks:
        return 0.0
    start = _start(sched, p, p.stabilization)
    cost = 0.0
    weight = WEIGHT[p.acuity]
    for time, acuity in p.deteriorations:
        cost += (WEIGHT[acuity] - weight) * max(0.0, start - time)
        weight = WEIGHT[acuity]
    return cost


def patient_cost(p: PlanPatient, sched: Schedule) -> float:
    return (exam_delay_cost(p, sched) + treatment_delay_cost(p, sched)
            + deadline_cost(p, sched) + deterioration_cost(p, sched))


def total_cost(model: PlanModel, sched: Schedule) -> float:
    return sum(patient_cost(p, sched) for p in model.patients.values())
