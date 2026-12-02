import pytest

from ersim import Simulator, run
from ersim.errors import AssignmentError

from conftest import (
    GreedyPolicy,
    StubTriage,
    drive,
    make_instance,
    make_patient,
    only_tids,
    path_task,
    staff,
)


def arrived_sim(*patients, staff_members=None):
    inst = make_instance(patients or (make_patient(arrival=1.0),), staff_members=staff_members)
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(assign=False), until=1.0)
    return sim


def test_assign_unknown_patient_raises():
    sim = arrived_sim()
    assert not sim.world.can_assign(999, "triage")
    with pytest.raises(AssignmentError):
        sim.world.assign(999, "triage")


def test_assign_patient_not_yet_arrived_raises():
    sim = arrived_sim(make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=50.0))
    assert not sim.world.can_assign(2, "triage")
    with pytest.raises(AssignmentError):
        sim.world.assign(2, "triage")


def test_assign_discharged_patient_raises():
    inst = make_instance((make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=100.0)))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(allow=lambda w, t: t.pid == 1), until=100.0, step_last=False)
    world = sim.world
    for tid in ("triage", "exam", "retriage"):
        assert not world.can_assign(1, tid)
        with pytest.raises(AssignmentError):
            world.assign(1, tid)


def test_assign_busy_patient_raises_even_if_task_available():
    inst = make_instance(make_patient(path=(path_task("p1", "xray", 15.0), path_task("p2", "meds", 5.0))))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(allow=only_tids("triage", "exam")), until=26.0, step_last=False)
    world = sim.world
    assert [t.tid for t in world.ready_tasks()] == ["p1", "p2"]
    world.assign(1, "p1")
    assert world.ready_tasks() == []
    assert not world.can_assign(1, "p2")
    with pytest.raises(AssignmentError):
        world.assign(1, "p2")


@pytest.mark.parametrize("tid", ["exam", "p1", "nonexistent"])
def test_assign_task_not_available_raises(tid):
    sim = arrived_sim(make_patient(arrival=1.0, path=(path_task("p1", "xray", 15.0),)))
    assert not sim.world.can_assign(1, tid)
    with pytest.raises(AssignmentError):
        sim.world.assign(1, tid)


def test_assign_path_task_before_predecessor_done_raises():
    inst = make_instance(make_patient(path=(path_task("p1", "draw", 5.0),
                                            path_task("p2", "xray", 15.0, preds=[("p1", 0.0)]))))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(allow=only_tids("triage", "exam")), until=26.0, step_last=False)
    assert not sim.world.can_assign(1, "p2")
    with pytest.raises(AssignmentError):
        sim.world.assign(1, "p2")


def test_assign_path_task_during_lag_raises():
    inst = make_instance(make_patient(path=(path_task("p1", "draw", 5.0),
                                            path_task("p2", "xray", 15.0, preds=[("p1", 10.0)]))),
                         )
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(wakeups=[35.0]), until=35.0, step_last=False)
    assert not sim.world.can_assign(1, "p2")
    with pytest.raises(AssignmentError):
        sim.world.assign(1, "p2")


def test_assign_without_enough_staff_raises():
    sim = arrived_sim(staff_members=(staff("D1"),))
    assert [t.tid for t in sim.world.ready_tasks()] == ["triage"]
    assert not sim.world.can_assign(1, "triage")
    with pytest.raises(AssignmentError):
        sim.world.assign(1, "triage")


def test_failed_assign_changes_nothing():
    sim = arrived_sim(make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=1.0),
                      staff_members=(staff("D1"), staff("N1")))
    world = sim.world
    world.assign(1, "triage")
    before = (world.available_staff(), [(t.pid, t.tid) for t in world.ready_tasks()],
              [(r.pid, r.tid) for r in world.in_progress()])
    with pytest.raises(AssignmentError):
        world.assign(2, "triage")
    after = (world.available_staff(), [(t.pid, t.tid) for t in world.ready_tasks()],
             [(r.pid, r.tid) for r in world.in_progress()])
    assert before == after


def test_successful_assign_starts_task_now():
    sim = arrived_sim()
    sim.world.assign(1, "triage")
    running = sim.world.in_progress()
    assert [(r.pid, r.tid, r.start) for r in running] == [(1, "triage", 1.0)]


def test_can_assign_does_not_change_state():
    sim = arrived_sim()
    world = sim.world
    staff_before = world.available_staff()
    assert world.can_assign(1, "triage")
    assert world.can_assign(1, "triage")
    assert world.available_staff() == staff_before
    assert world.in_progress() == []


class AuditPolicy:
    wake_on = None

    def __init__(self, pids, tids):
        self.pids = pids
        self.tids = tids
        self.mismatches = []
        self.successes = 0

    def step(self, world, notices):
        for pid in self.pids:
            for tid in self.tids:
                predicted = world.can_assign(pid, tid)
                try:
                    world.assign(pid, tid)
                    ok = True
                except AssignmentError:
                    ok = False
                if ok:
                    self.successes += 1
                if predicted != ok:
                    self.mismatches.append((world.now(), pid, tid, predicted, ok))


def test_can_assign_agrees_with_assign_throughout_a_run():
    patients = (
        make_patient(pid=1, arrival=1.0, path=(path_task("p1", "draw", 5.0),
                                              path_task("p2", "xray", 15.0, preds=[("p1", 4.0)]))),
        make_patient(pid=2, arrival=2.0, path=(path_task("p1", "stab", 30.0),
                                              path_task("p2", "meds", 5.0))),
        make_patient(pid=3, arrival=3.0, path=()),
        make_patient(pid=4, arrival=60.0, path=(path_task("p1", "consult", 5.0),)),
    )
    inst = make_instance(patients, staff_members=(staff("D1"), staff("N1"), staff("N2")))
    triage = StubTriage(intervals={1: 0, 2: 0, 3: 7.0, 4: 0, 5: 0})
    policy = AuditPolicy([1, 2, 3, 4, 99], ["exam", "p1", "p2", "retriage", "triage", "zzz"])
    run(inst, triage, policy)
    assert policy.mismatches == []
    assert policy.successes > 0


def test_request_wakeup_at_or_before_now_raises_value_error():
    sim = arrived_sim()
    world = sim.world
    with pytest.raises(ValueError):
        world.request_wakeup(1.0)
    with pytest.raises(ValueError):
        world.request_wakeup(0.5)


def test_request_wakeup_calls_policy_at_that_time():
    inst = make_instance(make_patient(arrival=1.0))
    policy = GreedyPolicy(wakeups=[13.5])
    result = run(inst, StubTriage(), policy)
    assert 13.5 in policy.epochs
    wake = [n for n in result.notices if n.time == 13.5]
    assert [(n.kind.name, n.pid) for n in wake] == [("WAKEUP", None)]
