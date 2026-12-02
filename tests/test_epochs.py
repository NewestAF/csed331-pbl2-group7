from collections import Counter

import pytest

from ersim import Simulator, run
from ersim.errors import DeadlockError
from ersim.notices import NoticeKind

from conftest import (
    GreedyPolicy,
    StubTriage,
    drive,
    make_instance,
    make_patient,
    make_stage,
    of_kind,
    staff,
)


def without_staff_changes(notices):
    return [n for n in notices if n.kind != NoticeKind.STAFF_CHANGED]


def first_epoch_at_arrival(sim):
    notices = sim.next_epoch(frozenset({NoticeKind.ARRIVED}))
    assert sim.world.now() == 1.0
    return notices


def test_next_epoch_wakes_on_subscribed_kind_only():
    sim = Simulator(make_instance(make_patient()), StubTriage())
    first_epoch_at_arrival(sim)
    sim.world.assign(1, "triage")
    notices = sim.next_epoch(frozenset({NoticeKind.TRIAGED}))
    assert sim.world.now() == 6.0
    assert NoticeKind.TRIAGED in [n.kind for n in notices]


def test_unsubscribed_notices_accumulate_and_wakeup_always_wakes():
    sim = Simulator(make_instance(make_patient()), StubTriage())
    first_epoch_at_arrival(sim)
    sim.world.assign(1, "triage")
    sim.world.request_wakeup(30.0)
    notices = sim.next_epoch(frozenset({NoticeKind.PATH_REVEALED}))
    assert sim.world.now() == 30.0
    got = without_staff_changes(notices)
    assert Counter(n.kind for n in got) == Counter(
        {NoticeKind.TASK_COMPLETED: 1, NoticeKind.TRIAGED: 1, NoticeKind.WAKEUP: 1})
    assert sorted(n.time for n in got) == [6.0, 6.0, 30.0]


def test_first_epoch_returns_arrival_notice():
    sim = Simulator(make_instance(make_patient()), StubTriage())
    notices = first_epoch_at_arrival(sim)
    arrived = of_kind(notices, NoticeKind.ARRIVED)
    assert [(n.time, n.pid) for n in arrived] == [(1.0, 1)]


def test_notices_are_returned_once_only():
    sim = Simulator(make_instance(make_patient()), StubTriage())
    first_epoch_at_arrival(sim)
    sim.world.assign(1, "triage")
    second = sim.next_epoch(None)
    assert all(n.kind != NoticeKind.ARRIVED for n in second)


def test_same_time_events_produce_one_decision_point():
    inst = make_instance((make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=1.0)),
                         staff_members=(staff("D1"), staff("N1"), staff("N2")))
    policy = GreedyPolicy()
    run(inst, StubTriage(), policy)
    assert policy.epochs.count(1.0) == 1
    at_one = [n for t, ns in policy.calls if t == 1.0 for n in ns]
    assert sorted(n.pid for n in of_kind(at_one, NoticeKind.ARRIVED)) == [1, 2]


def test_invisible_deterioration_creates_no_decision_point():
    record = make_patient(stages=(make_stage(3), make_stage(2)), deterioration_at=(10.0,))
    sim = Simulator(make_instance(record), StubTriage())
    policy = GreedyPolicy(assign=False, wakeups=[50.0])
    drive(sim, policy, until=50.0)
    after_arrival = [t for t in policy.epochs if t > 1.0]
    assert after_arrival == [50.0]


def test_run_passes_every_notice_to_step_in_order():
    inst = make_instance((make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=3.0)))
    policy = GreedyPolicy()
    result = run(inst, StubTriage(), policy)
    received = policy.received()
    assert received == list(result.notices[:len(received)])
    assert all(n.time >= result.end_time for n in result.notices[len(received):])


def test_next_epoch_returns_none_after_all_patients_discharged():
    sim = Simulator(make_instance(make_patient()), StubTriage())
    assert drive(sim, GreedyPolicy()) is None
    assert sim.next_epoch(None) is None
    assert sim.result().end_time == 26.0


def test_run_ends_at_last_discharge_even_with_future_shift_events():
    inst = make_instance(make_patient(), staff_members=(staff("D1"), staff("N1"),
                                                        staff("N2", shifts=[(500.0, 600.0)])))
    policy = GreedyPolicy()
    result = run(inst, StubTriage(), policy)
    assert result.end_time == 26.0
    assert all(t <= 26.0 for t in policy.epochs)


def test_policy_may_idle_and_resume_later():
    inst = make_instance(make_patient())
    late = lambda w, t: w.now() >= 20.0
    result = run(inst, StubTriage(), GreedyPolicy(allow=late, wakeups=[20.0]))
    assert [(e.tid, e.start) for e in result.task_log] == [("triage", 20.0), ("exam", 25.0)]


def test_idle_policy_deadlocks():
    inst = make_instance(make_patient())
    with pytest.raises(DeadlockError):
        run(inst, StubTriage(), GreedyPolicy(assign=False))


def test_no_deadlock_while_future_arrival_pending():
    inst = make_instance((make_patient(pid=1, arrival=1.0, path=()),
                          make_patient(pid=2, arrival=500.0)))
    result = run(inst, StubTriage(), GreedyPolicy())
    assert result.patients[2].discharged_at == 525.0


def test_policy_without_wake_on_attribute_wakes_on_everything():
    class Bare:
        def __init__(self):
            self.times = []

        def step(self, world, notices):
            self.times.append(world.now())
            for t in world.ready_tasks():
                if world.can_assign(t.pid, t.tid):
                    world.assign(t.pid, t.tid)

    inst = make_instance(make_patient(), staff_members=(staff("D1"), staff("N1"),
                                                        staff("N2", shifts=[(0.0, 15.0)])))
    policy = Bare()
    run(inst, StubTriage(), policy)
    assert 15.0 in policy.times
