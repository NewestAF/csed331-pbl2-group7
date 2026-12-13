import random
from math import inf

import pytest

from conftest import staff

from ersim.model import Edge
from ersim.policies.offline.capacity import Capacity
from ersim.policies.offline.plan import PlanModel, PlanPatient, PlanTask
from ersim.policies.offline.sgs import decode


def task(pid, tid, duration, *, doctors=0, nurses=0, preds=(), release=0.0, fixed=None):
    return PlanTask(pid, tid, doctors, nurses, duration, tuple(preds), release, fixed)


def model(*tasks, members=None, now=0.0):
    patients = {}
    for t in tasks:
        patients.setdefault(t.pid, PlanPatient(t.pid, 0.0, 3)).tasks[t.tid] = t
    return PlanModel(now, patients, Capacity(members or (staff("D1"), staff("N1")), now))


def test_lag_after_predecessor():
    m = model(task(1, "draw", 5.0, nurses=1),
              task(1, "read", 5.0, doctors=1, preds=[Edge("draw", 30.0)]))
    assert decode(m, [(1, "draw"), (1, "read")]) == {(1, "draw"): 0.0, (1, "read"): 35.0}


def test_one_task_per_patient():
    m = model(task(1, "a", 10.0, doctors=1), task(1, "b", 10.0, nurses=1))
    assert decode(m, [(1, "b"), (1, "a")]) == {(1, "b"): 0.0, (1, "a"): 10.0}


def test_order_decides_who_gets_the_staff():
    m = model(task(1, "a", 10.0, doctors=1), task(2, "a", 10.0, doctors=1))
    assert decode(m, [(2, "a"), (1, "a")]) == {(2, "a"): 0.0, (1, "a"): 10.0}


def test_staff_are_held_for_a_future_patient():
    urgent = task(1, "a", 10.0, doctors=1, release=3.0)
    m = model(urgent, task(2, "long", 10.0, doctors=1), task(3, "short", 3.0, doctors=1))
    schedule = decode(m, [(1, "a"), (2, "long"), (3, "short")])
    assert schedule == {(1, "a"): 3.0, (2, "long"): 13.0, (3, "short"): 0.0}


def test_running_task_blocks_its_patient_and_releases_successors():
    m = model(task(1, "a", 10.0, nurses=1, fixed=-4.0),
              task(1, "b", 5.0, doctors=1, preds=[Edge("a")]))
    assert decode(m, [(1, "b")]) == {(1, "a"): -4.0, (1, "b"): 6.0}


def test_task_that_can_never_be_staffed():
    m = model(task(1, "a", 5.0, doctors=2), task(1, "b", 5.0, nurses=1, preds=[Edge("a")]),
              task(2, "a", 5.0, nurses=1))
    assert decode(m, [(1, "a"), (1, "b"), (2, "a")]) == {
        (1, "a"): inf, (1, "b"): inf, (2, "a"): 0.0}


def test_decode_leaves_the_model_capacity_alone():
    m = model(task(1, "a", 10.0, doctors=1))
    assert decode(m, [(1, "a")]) == decode(m, [(1, "a")])


@pytest.mark.parametrize("seed", range(20))
def test_every_permutation_is_feasible(seed):
    rng = random.Random(seed)
    tasks = []
    for pid in range(1, 9):
        tasks.append(task(pid, "t0", rng.uniform(1, 20), nurses=1, release=rng.uniform(0, 40)))
        for i in range(1, 5):
            preds = [Edge(f"t{rng.randrange(i)}", rng.choice([0.0, 15.0]))]
            doctors, nurses = rng.choice([(0, 0), (1, 0), (0, 1), (1, 2)])
            tasks.append(task(pid, f"t{i}", rng.uniform(1, 20), doctors=doctors, nurses=nurses,
                              preds=preds))
    members = (staff("D1"), staff("D2"), staff("N1"), staff("N2"), staff("N3"))
    m = model(*tasks, members=members)
    order = [t.key for t in tasks]
    rng.shuffle(order)

    start = decode(m, order)

    assert start.keys() == set(order)
    for t in tasks:
        at = start[t.key]
        assert at >= t.release
        for e in t.preds:
            assert at >= start[t.pid, e.pred] + m.task((t.pid, e.pred)).duration + e.lag
        running = [o for o in tasks if start[o.key] <= at < start[o.key] + o.duration]
        assert sum(o.doctors for o in running) <= 2
        assert sum(o.nurses for o in running) <= 3
        assert sum(o.pid == t.pid for o in running) == 1
