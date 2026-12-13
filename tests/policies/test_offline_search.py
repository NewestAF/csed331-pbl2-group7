import random

import pytest

from conftest import staff

from ersim.model import Edge
from ersim.policies.offline.capacity import Capacity
from ersim.policies.offline.objective import total_cost
from ersim.policies.offline.plan import PlanModel, PlanPatient, PlanTask
from ersim.policies.offline.priority import due_times, initial_order
from ersim.policies.offline.search import improve, insert, swap
from ersim.policies.offline.sgs import decode


def patient(pid, acuity, duration, arrival=0.0):
    tasks = {"exam": PlanTask(pid, "exam", 1, 0, duration, release=arrival),
             "treat": PlanTask(pid, "treat", 1, 0, duration, (Edge("exam", 5.0),), arrival)}
    return PlanPatient(pid, arrival, acuity, tasks, path_size=1)


def model(*patients):
    return PlanModel(0.0, {p.pid: p for p in patients}, Capacity((staff("D1"),)))


def test_initial_order_puts_acuity_before_due_time():
    m = model(patient(1, 4, 5.0), patient(2, 2, 5.0, arrival=90.0), patient(3, 2, 5.0))
    assert [pid for pid, _ in initial_order(m)] == [3, 3, 2, 2, 1, 1]


def test_due_times_follow_the_path_and_the_deadline():
    p = patient(1, 3, 10.0, arrival=100.0)
    assert due_times(p) == {"exam": 130.0, "treat": 145.0}
    p.deadline_at = 120.0
    assert due_times(p) == {"exam": 130.0, "treat": 120.0}


@pytest.mark.parametrize("move", [swap, insert])
def test_moves_return_a_changed_copy(move):
    order = [(i, "exam") for i in range(6)]
    moved = move(order, random.Random(0))
    assert order == [(i, "exam") for i in range(6)]
    assert moved != order
    assert sorted(moved) == order


def test_search_lowers_the_cost_and_is_reproducible():
    m = model(*(patient(pid, 1 + pid % 5, 4.0 + pid) for pid in range(1, 9)))
    worst = initial_order(m)[::-1]
    found = improve(m, [worst], total_cost, iters=200, seed=1)
    assert sorted(found) == sorted(worst)
    assert total_cost(m, decode(m, found)) < total_cost(m, decode(m, worst))
    assert found == improve(m, [worst], total_cost, iters=200, seed=1)


def test_search_starts_from_the_cheapest_order():
    m = model(*(patient(pid, 1 + pid % 5, 4.0 + pid) for pid in range(1, 9)))
    good = initial_order(m)
    assert improve(m, [good[::-1], good], total_cost, iters=0, seed=0) == good


def test_moves_of_equal_cost_are_rejected():
    # Far apart, so no order changes the schedule.
    m = model(*(patient(pid, 3, 5.0, arrival=500.0 * pid) for pid in range(1, 6)))
    order = initial_order(m)
    assert improve(m, [order], total_cost, iters=100, seed=0) == order


def test_nothing_to_order():
    assert improve(model(), [[], []], total_cost, iters=10, seed=0) == []
