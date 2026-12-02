import pytest

from ersim import Simulator, run
from ersim.notices import NoticeKind
from ersim.views import PatientStatus

from conftest import (
    GreedyPolicy,
    StubTriage,
    drive,
    make_instance,
    make_patient,
    make_stage,
    of_kind,
    only_tids,
)


def intervals(**by_acuity):
    out = {a: 0.0 for a in range(1, 6)}
    for key, value in by_acuity.items():
        out[int(key[1:])] = value
    return out


def record_due(world, store):
    if any(v.pid == 1 for v in world.patients()):
        store.setdefault(world.now(), world.patient(1).retriage_due_at)


def test_retriage_scheduled_after_triage_from_interval():
    sim = Simulator(make_instance(make_patient()), StubTriage(intervals=intervals(a3=30.0)))
    drive(sim, GreedyPolicy(allow=only_tids("triage")), until=6.0)
    view = sim.world.patient(1)
    assert view.retriage_due_at == 36.0


def test_retriage_becomes_available_at_due_time_with_notice():
    sim = Simulator(make_instance(make_patient()), StubTriage(intervals=intervals(a3=30.0)))
    policy = GreedyPolicy(allow=only_tids("triage"))
    drive(sim, policy, until=36.0)
    due = of_kind(policy.received(), NoticeKind.RETRIAGE_DUE, 1)
    assert [n.time for n in due] == [36.0]
    tasks = [(t.pid, t.tid, t.task_type, t.doctors, t.nurses, t.expected)
             for t in sim.world.ready_tasks()]
    assert (1, "retriage", "retriage", 0, 1, 3.0) in tasks
    assert sim.world.patient(1).status == PatientStatus.WAITING_EXAM


def test_retriage_not_available_before_due_time():
    sim = Simulator(make_instance(make_patient()), StubTriage(intervals=intervals(a3=30.0)))
    drive(sim, GreedyPolicy(allow=only_tids("triage"), wakeups=[35.0]), until=35.0)
    assert not sim.world.can_assign(1, "retriage")
    assert [t.tid for t in sim.world.ready_tasks()] == ["exam"]


def test_retriage_completion_publishes_retriaged_and_reschedules():
    triage = StubTriage(intervals=intervals(a3=30.0))
    sim = Simulator(make_instance(make_patient()), triage)
    policy = GreedyPolicy(allow=only_tids("triage", "retriage"))
    drive(sim, policy, until=39.0)
    retriaged = of_kind(policy.received(), NoticeKind.RETRIAGED, 1)
    assert [(n.time, n.data["acuity"]) for n in retriaged] == [(39.0, 3)]
    view = sim.world.patient(1)
    assert view.retriage_due_at == 69.0
    assert view.observed_at == 39.0
    assert len(triage.classified) == 2


@pytest.mark.parametrize("value", [0.0, -1.0])
def test_non_positive_interval_disables_retriage(value):
    sim = Simulator(make_instance(make_patient()), StubTriage(intervals=intervals(a3=value)))
    policy = GreedyPolicy(allow=only_tids("triage"), wakeups=[500.0])
    drive(sim, policy, until=500.0)
    assert sim.world.patient(1).retriage_due_at is None
    assert of_kind(policy.received(), NoticeKind.RETRIAGE_DUE) == []


def test_interval_is_taken_from_assigned_acuity():
    record = make_patient(stages=(make_stage(3, seen=2),))
    sim = Simulator(make_instance(record), StubTriage(intervals=intervals(a2=15.0, a3=30.0)))
    drive(sim, GreedyPolicy(allow=only_tids("triage")), until=6.0)
    assert sim.world.patient(1).retriage_due_at == 21.0


def test_retriage_cancelled_when_exam_starts_before_due():
    triage = StubTriage(intervals=intervals(a3=30.0))
    result = run(make_instance(make_patient(exam_duration=60.0)), triage, GreedyPolicy())
    assert of_kind(result.notices, NoticeKind.RETRIAGE_DUE) == []
    assert all(e.tid != "retriage" for e in result.task_log)


def test_pending_retriage_cancelled_when_exam_starts():
    sim = Simulator(make_instance(make_patient(exam_duration=60.0)),
                    StubTriage(intervals=intervals(a3=10.0)))
    late_exam = lambda w, t: t.tid == "triage" or (t.tid == "exam" and w.now() >= 20.0)
    policy = GreedyPolicy(allow=late_exam, wakeups=[20.0, 100.0])
    drive(sim, policy, until=20.0)
    world = sim.world
    assert world.patient(1).status == PatientStatus.IN_TREATMENT
    assert not world.can_assign(1, "retriage")
    drive(sim, policy, until=100.0)
    due_times = [n.time for n in of_kind(policy.received(), NoticeKind.RETRIAGE_DUE, 1)]
    assert due_times == [16.0]


def test_rescheduling_replaces_previous_schedule():
    record = make_patient(stages=(make_stage(3), make_stage(1)), deterioration_at=(20.0,))
    sim = Simulator(make_instance(record), StubTriage(intervals=intervals(a1=5.0, a3=30.0)))
    views = {}
    policy = GreedyPolicy(allow=only_tids("triage"), wakeups=[50.0],
                          before=lambda w, n: record_due(w, views))
    drive(sim, policy, until=50.0)
    assert views[21.0] == 26.0
    due_times = [n.time for n in of_kind(policy.received(), NoticeKind.RETRIAGE_DUE, 1)]
    assert due_times == [26.0]


def test_at_most_one_retriage_pending_per_patient():
    record = make_patient(stages=(make_stage(3), make_stage(1)), deterioration_at=(20.0,))
    sim = Simulator(make_instance(record), StubTriage(intervals=intervals(a1=5.0, a3=10.0)))
    policy = GreedyPolicy(allow=only_tids("triage"), wakeups=[30.0])
    drive(sim, policy, until=30.0)
    tids = [t.tid for t in sim.world.ready_tasks() if t.pid == 1]
    assert tids.count("retriage") == 1
    assert "exam" in tids


def test_retriage_never_downgrades_acuity():
    triage = StubTriage(intervals=intervals(a2=10.0, a4=0.0), sequence=[2, 4])
    sim = Simulator(make_instance(make_patient()), triage)
    policy = GreedyPolicy(allow=only_tids("triage", "retriage"))
    drive(sim, policy, until=19.0)
    retriaged = of_kind(policy.received(), NoticeKind.RETRIAGED, 1)
    assert [(n.time, n.data["acuity"]) for n in retriaged] == [(19.0, 2)]
    view = sim.world.patient(1)
    assert view.acuity == 2
    assert view.retriage_due_at == 29.0


def test_retriage_can_upgrade_acuity_and_uses_new_interval():
    triage = StubTriage(intervals=intervals(a3=10.0, a2=20.0), sequence=[3, 2])
    sim = Simulator(make_instance(make_patient()), triage)
    policy = GreedyPolicy(allow=only_tids("triage", "retriage"))
    drive(sim, policy, until=19.0)
    retriaged = of_kind(policy.received(), NoticeKind.RETRIAGED, 1)
    assert [(n.time, n.data["acuity"]) for n in retriaged] == [(19.0, 2)]
    assert sim.world.patient(1).retriage_due_at == 39.0


def test_retriage_scheduled_after_direct_escalation_before_triage():
    record = make_patient(stages=(make_stage(3), make_stage(1)), deterioration_at=(10.0,))
    sim = Simulator(make_instance(record), StubTriage(intervals=intervals(a1=5.0)))
    policy = GreedyPolicy(assign=False, wakeups=[30.0])
    drive(sim, policy, until=30.0)
    due_times = [n.time for n in of_kind(policy.received(), NoticeKind.RETRIAGE_DUE, 1)]
    assert due_times == [16.0]
