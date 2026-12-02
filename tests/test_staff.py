import pytest

from ersim import Simulator, run
from ersim.errors import AssignmentError
from ersim.notices import NoticeKind

from conftest import (
    GreedyPolicy,
    StubTriage,
    drive,
    make_instance,
    make_patient,
    of_kind,
    only_tids,
    path_task,
    staff,
)


def two_arrivals_instance(staff_members):
    return make_instance((make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=1.0)),
                         staff_members=staff_members)


def test_available_staff_lists_idle_on_duty_ids_sorted_by_role():
    inst = make_instance(make_patient(arrival=1.0),
                         staff_members=(staff("N3"), staff("D2"), staff("N1"), staff("D1"), staff("N2")))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(assign=False), until=1.0)
    avail = sim.world.available_staff()
    assert avail["doctor"] == ["D1", "D2"]
    assert avail["nurse"] == ["N1", "N2", "N3"]


def test_assign_deducts_staff_immediately_within_one_step():
    inst = two_arrivals_instance((staff("D1"), staff("N1"), staff("N2")))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(assign=False), until=1.0)
    world = sim.world
    world.assign(1, "triage")
    assert world.available_staff()["nurse"] == ["N2"]
    world.assign(2, "triage")
    assert world.available_staff().get("nurse", []) == []


def test_assign_takes_lowest_idle_staff_id():
    inst = make_instance(make_patient(arrival=1.0),
                         staff_members=(staff("D1"), staff("N3"), staff("N2"), staff("N1")))
    result = run(inst, StubTriage(), GreedyPolicy())
    triage = [e for e in result.task_log if e.tid == "triage"][0]
    assert list(triage.staff_ids) == ["N1"]


def test_second_assignment_takes_next_lowest_id():
    inst = two_arrivals_instance((staff("D1"), staff("N2"), staff("N1"), staff("N3")))
    result = run(inst, StubTriage(), GreedyPolicy())
    triage = {e.pid: list(e.staff_ids) for e in result.task_log if e.tid == "triage"}
    assert triage == {1: ["N1"], 2: ["N2"]}


def test_multi_staff_task_takes_lowest_ids_of_each_role():
    inst = make_instance(
        make_patient(path=(path_task("p1", "stab", 30.0),)),
        staff_members=(staff("D2"), staff("D1"), staff("N3"), staff("N2"), staff("N1")),
    )
    result = run(inst, StubTriage(), GreedyPolicy())
    stab = [e for e in result.task_log if e.tid == "p1"][0]
    assert sorted(stab.staff_ids) == ["D1", "N1", "N2"]
    assert (stab.start, stab.end) == (26.0, 56.0)


def test_insufficient_staff_keeps_task_ready_but_not_assignable():
    inst = make_instance(make_patient(path=(path_task("p1", "stab", 30.0),)),
                         staff_members=(staff("D1"), staff("N1")))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(), until=26.0, step_last=False)
    world = sim.world
    tasks = [(t.pid, t.tid, t.task_type, t.doctors, t.nurses, t.expected) for t in world.ready_tasks()]
    assert tasks == [(1, "p1", "stab", 1, 2, 30.0)]
    assert not world.can_assign(1, "p1")
    with pytest.raises(AssignmentError):
        world.assign(1, "p1")


def test_staff_released_at_task_completion():
    inst = make_instance(make_patient(arrival=1.0))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(allow=only_tids("triage"), wakeups=[3.0]), until=3.0)
    assert sim.world.available_staff().get("nurse", []) == []
    drive(sim, GreedyPolicy(assign=False), until=6.0)
    assert sim.world.available_staff()["nurse"] == ["N1"]


def test_staff_not_yet_on_duty_cannot_be_assigned():
    inst = make_instance(make_patient(arrival=1.0),
                         staff_members=(staff("D1"), staff("N1", shifts=[(10.0, 10000.0)])))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(assign=False), until=1.0)
    assert sim.world.available_staff().get("nurse", []) == []
    assert not sim.world.can_assign(1, "triage")


def test_shift_start_makes_member_available_and_triage_starts_then():
    inst = make_instance(make_patient(arrival=1.0),
                         staff_members=(staff("D1"), staff("N1", shifts=[(10.0, 10000.0)])))
    result = run(inst, StubTriage(), GreedyPolicy())
    triage = [e for e in result.task_log if e.tid == "triage"][0]
    assert (triage.start, triage.end) == (10.0, 15.0)


def test_member_is_unavailable_during_gap_between_shifts():
    inst = make_instance(
        make_patient(path=(path_task("p1", "xray", 200.0),)),
        staff_members=(staff("D1"), staff("N1"), staff("N2", shifts=[(0.0, 50.0), (100.0, 300.0)])),
    )
    seen = {}
    policy = GreedyPolicy(wakeups=[49.0, 50.0, 99.0, 100.0],
                          before=lambda w, n: seen.setdefault(w.now(), list(w.available_staff()["nurse"])))
    run(inst, StubTriage(), policy)
    assert seen[49.0] == ["N1", "N2"]
    assert seen[50.0] == ["N1"]
    assert seen[99.0] == ["N1"]
    assert seen[100.0] == ["N1", "N2"]


def test_member_whose_shift_ends_while_busy_finishes_task_then_is_unavailable():
    inst = make_instance(make_patient(arrival=1.0),
                         staff_members=(staff("D1"), staff("N1", shifts=[(0.0, 3.0)]), staff("N2")))
    seen = {}
    policy = GreedyPolicy(before=lambda w, n: seen.setdefault(w.now(), list(w.available_staff()["nurse"])))
    result = run(inst, StubTriage(), policy)
    triage = [e for e in result.task_log if e.tid == "triage"][0]
    assert list(triage.staff_ids) == ["N1"]
    assert (triage.start, triage.end) == (1.0, 6.0)
    assert seen[3.0] == ["N2"]
    assert seen[6.0] == ["N2"]


def test_staff_changed_published_once_per_shift_boundary_time():
    inst = make_instance(
        make_patient(path=(path_task("p1", "xray", 300.0),)),
        staff_members=(
            staff("D1"), staff("N1"),
            staff("N2", shifts=[(0.0, 100.0)]),
            staff("N3", shifts=[(0.0, 100.0)]),
            staff("D2", shifts=[(100.0, 200.0)]),
            staff("D3", shifts=[(150.0, 200.0)]),
        ),
    )
    result = run(inst, StubTriage(), GreedyPolicy())
    changes = of_kind(result.notices, NoticeKind.STAFF_CHANGED)
    times = [n.time for n in changes if 0.0 < n.time < result.end_time]
    assert times == [100.0, 150.0, 200.0]
    assert all(n.pid is None for n in changes)


def test_staff_changed_wakes_policy_by_default():
    inst = make_instance(make_patient(path=(path_task("p1", "xray", 300.0),)),
                         staff_members=(staff("D1"), staff("N1"), staff("N2", shifts=[(0.0, 77.0)])))
    policy = GreedyPolicy()
    run(inst, StubTriage(), policy)
    assert 77.0 in policy.epochs
