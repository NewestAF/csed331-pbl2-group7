"""Local search over priority orders.

The search stops after a fixed number of iterations, not after a time limit,
and draws only from ``random.Random(seed)``, so runs are reproducible.
"""

from __future__ import annotations

import random
from typing import Callable

from .plan import PlanModel, Schedule, TaskKey
from .sgs import decode

CostFn = Callable[[PlanModel, Schedule], float]


def swap(order: list[TaskKey], rng: random.Random) -> list[TaskKey]:
    """Copy of ``order`` with two tasks exchanged."""
    i, j = rng.sample(range(len(order)), 2)
    out = order[:]
    out[i], out[j] = out[j], out[i]
    return out


def insert(order: list[TaskKey], rng: random.Random) -> list[TaskKey]:
    """Copy of ``order`` with one task moved to another position."""
    i, j = rng.sample(range(len(order)), 2)
    out = order[:]
    out.insert(j, out.pop(i))
    return out


def improve(model: PlanModel, starts: list[list[TaskKey]], cost_fn: CostFn, *,
            iters: int, seed: int) -> list[TaskKey]:
    """Take the cheapest of ``starts`` (the first one on ties) and try ``iters``
    random moves, keeping each one that lowers the cost.

    Moves of equal cost are rejected. Most of them shuffle tasks that do not
    compete yet, and the shuffled order would hurt once those tasks matter.
    """
    best = starts[0]
    if len(best) < 2:
        return best
    costs = [cost_fn(model, decode(model, order)) for order in starts]
    best_cost = min(costs)
    best = starts[costs.index(best_cost)]
    rng = random.Random(seed)
    for _ in range(iters):
        candidate = (swap if rng.random() < 0.5 else insert)(best, rng)
        cost = cost_fn(model, decode(model, candidate))
        if cost < best_cost:
            best, best_cost = candidate, cost
    return best
