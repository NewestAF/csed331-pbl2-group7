from ersim import Simulator, run
from ersim.notices import NoticeKind
from ersim.views import PatientStatus

from conftest import (
    GreedyPolicy,
    StubTriage,
    drive,
    expected_observation,
    make_instance,
    make_patient,
    make_stage,
    of_kind,
    only_tids,
    path_task,
    staff,
)


def snapshot(store):
    def before(world, notices):
        if 1 in [v.pid for v in world.patients()]:
            v = world.patient(1)
            store[world.now()] = {
                "acuity": v.acuity,
                "status": v.status,
                "observation": v.observation,
                "observed_at": v.observed_at,
                "ready": [t.tid for t in world.ready_tasks() if t.pid == 1],
            }
    return before


def test_invisible_deterioration_before_triage_changes_nothing_visible():
    record = make_patient(stages=(make_stage(3), make_stage(2)), deterioration_at=(10.0,))
    sim = Simulator(make_instance(record), StubTriage())
    policy = GreedyPolicy(assign=False, wakeups=[20.0])
    drive(sim, policy, until=20.0)
    assert of_kind(policy.received(), NoticeKind.DETERIORATED) == []
    assert 11.0 not in policy.epochs
    view = sim.world.patient(1)
    assert view.acuity is None
    assert view.observation is None
    assert view.status == PatientStatus.WAITING_TRIAGE
    assert [t.tid for t in sim.world.ready_tasks()] == ["triage"]


def test_triage_after_invisible_deterioration_observes_current_stage():
    record = make_patient(stages=(make_stage(3), make_stage(2)), deterioration_at=(10.0,))
    sim = Simulator(make_instance(record), StubTriage())
    drive(sim, GreedyPolicy(assign=False, wakeups=[20.0]), until=20.0, step_last=False)
    sim.world.assign(1, "triage")
    policy = GreedyPolicy(assign=False)
    drive(sim, policy, until=25.0)
    triaged = of_kind(policy.received(), NoticeKind.TRIAGED, 1)
    assert [(n.time, n.data["acuity"]) for n in triaged] == [(25.0, 2)]
    assert sim.world.patient(1).observation == expected_observation(record, 1, 0)


def test_invisible_deterioration_after_triage_before_exam_keeps_old_observation():
    record = make_patient(stages=(make_stage(3), make_stage(2)), deterioration_at=(20.0,))
    sim = Simulator(make_instance(record), StubTriage())
    policy = GreedyPolicy(allow=only_tids("triage"), wakeups=[30.0])
    drive(sim, policy, until=30.0)
    view = sim.world.patient(1)
    assert view.acuity == 3
    assert view.observed_at == 6.0
    assert view.observation == expected_observation(record, 0, 0)
    assert of_kind(policy.received(), NoticeKind.DETERIORATED) == []
    assert 21.0 not in policy.epochs


def test_direct_escalation_before_triage_sets_acuity_one_without_classify():
    record = make_patient(stages=(make_stage(3), make_stage(1)), deterioration_at=(10.0,))
    triage = StubTriage()
    sim = Simulator(make_instance(record), triage)
    views = {}
    policy = GreedyPolicy(assign=False, wakeups=[30.0], before=snapshot(views))
    drive(sim, policy, until=30.0)
    assert 11.0 in policy.epochs
    det = of_kind(policy.received(), NoticeKind.DETERIORATED, 1)
    assert [(n.time, n.data["acuity"]) for n in det] == [(11.0, 1)]
    assert triage.classified == []
    v = views[11.0]
    assert v["acuity"] == 1
    assert v["status"] == PatientStatus.WAITING_EXAM
    assert v["observed_at"] == 11.0
    assert v["observation"] == expected_observation(record, 1, 0)


def test_direct_escalation_before_triage_removes_triage_and_makes_exam_available():
    record = make_patient(stages=(make_stage(3), make_stage(1)), deterioration_at=(10.0,))
    sim = Simulator(make_instance(record), StubTriage())
    drive(sim, GreedyPolicy(assign=False, wakeups=[30.0]), until=30.0)
    world = sim.world
    assert [t.tid for t in world.ready_tasks()] == ["exam"]
    assert not world.can_assign(1, "triage")
    assert world.can_assign(1, "exam")


def test_direct_escalation_after_triage_before_exam_sets_acuity_one():
    record = make_patient(stages=(make_stage(3), make_stage(1)), deterioration_at=(20.0,))
    triage = StubTriage()
    sim = Simulator(make_instance(record), triage)
    policy = GreedyPolicy(allow=only_tids("triage"), wakeups=[30.0])
    drive(sim, policy, until=30.0)
    det = of_kind(policy.received(), NoticeKind.DETERIORATED, 1)
    assert [(n.time, n.data["acuity"]) for n in det] == [(21.0, 1)]
    assert len(triage.classified) == 1
    view = sim.world.patient(1)
    assert view.acuity == 1
    assert view.observed_at == 21.0


def test_escalation_during_running_triage_keeps_triage_and_acuity_one():
    record = make_patient(stages=(make_stage(3), make_stage(1, seen=3)), deterioration_at=(2.0,))
    sim = Simulator(make_instance(record), StubTriage())
    views = {}
    policy = GreedyPolicy(allow=only_tids("triage"), wakeups=[10.0], before=snapshot(views))
    drive(sim, policy, until=10.0)
    received = policy.received()
    det = of_kind(received, NoticeKind.DETERIORATED, 1)
    assert [(n.time, n.data["acuity"]) for n in det] == [(3.0, 1)]
    assert views[3.0]["acuity"] == 1
    triaged = of_kind(received, NoticeKind.TRIAGED, 1)
    assert [(n.time, n.data["acuity"]) for n in triaged] == [(6.0, 1)]
    assert sim.world.patient(1).acuity == 1


def test_post_exam_deterioration_is_visible_and_reclassified():
    record = make_patient(stages=(make_stage(3), make_stage(2)), deterioration_at=(10.0,))
    triage = StubTriage()
    sim = Simulator(make_instance(record), triage)
    policy = GreedyPolicy(wakeups=[15.0])
    drive(sim, policy, until=15.0)
    assert 11.0 in policy.epochs
    det = of_kind(policy.received(), NoticeKind.DETERIORATED, 1)
    assert [(n.time, n.data["acuity"]) for n in det] == [(11.0, 2)]
    assert len(triage.classified) == 2
    view = sim.world.patient(1)
    assert view.acuity == 2
    assert view.observed_at == 11.0
    assert view.observation == expected_observation(record, 1, 1)


def test_post_exam_deterioration_never_downgrades_acuity():
    record = make_patient(stages=(make_stage(3), make_stage(2, seen=4)), deterioration_at=(10.0,))
    sim = Simulator(make_instance(record), StubTriage())
    policy = GreedyPolicy(wakeups=[15.0])
    drive(sim, policy, until=15.0)
    assert [n.time for n in of_kind(policy.received(), NoticeKind.DETERIORATED, 1)] == [11.0]
    assert sim.world.patient(1).acuity == 3


def test_post_exam_deterioration_is_visible_even_without_acuity_change():
    record = make_patient(stages=(make_stage(3), make_stage(3, hr=130)), deterioration_at=(10.0,))
    result = run(make_instance(record), StubTriage(), GreedyPolicy())
    assert [n.time for n in of_kind(result.notices, NoticeKind.DETERIORATED, 1)] == [11.0]


def test_post_exam_deterioration_to_acuity_one_still_calls_classify():
    record = make_patient(stages=(make_stage(3), make_stage(1, seen=2)), deterioration_at=(10.0,))
    triage = StubTriage()
    result = run(make_instance(record), triage, GreedyPolicy())
    assert len(triage.classified) == 2
    det = of_kind(result.notices, NoticeKind.DETERIORATED, 1)
    assert [(n.time, n.data["acuity"]) for n in det] == [(11.0, 2)]


def test_deterioration_stops_when_stabilization_task_starts():
    record = make_patient(
        stages=(make_stage(3), make_stage(2), make_stage(1)),
        deterioration_at=(15.0, 30.0),
        path=(path_task("p1", "stab", 30.0),),
        stabilization="p1",
    )
    inst = make_instance(record, staff_members=(staff("D1"), staff("N1"), staff("N2")))
    result = run(inst, StubTriage(), GreedyPolicy())
    assert [n.time for n in of_kind(result.notices, NoticeKind.DETERIORATED, 1)] == [16.0]
    assert result.patients[1].stabilized_at == 26.0
    assert all(t != 31.0 for t, _, _ in result.patients[1].acuity_history)
