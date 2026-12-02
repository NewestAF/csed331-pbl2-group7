from ersim import Simulator, run
from ersim.notices import NoticeKind

from conftest import (
    GreedyPolicy,
    StubTriage,
    drive,
    make_instance,
    make_patient,
    make_stage,
    of_kind,
    only_tids,
    path_task,
)


def with_path(**kwargs):
    return make_patient(path=(path_task("p1", "draw", 7.0),), **kwargs)


def revealed_deadline(result, pid=1):
    notices = of_kind(result.notices, NoticeKind.PATH_REVEALED, pid)
    assert len(notices) == 1
    return notices[0].time, notices[0].data["deadline_at"]


def test_arrival_anchor_deadline_is_arrival_plus_minutes():
    result = run(make_instance(with_path(deadline=("arrival", 60.0))), StubTriage(), GreedyPolicy())
    assert revealed_deadline(result) == (26.0, 61.0)
    assert result.patients[1].deadline_at == 61.0


def test_recognition_anchor_uses_triage_completion():
    result = run(make_instance(with_path(deadline=("recognition", 60.0))), StubTriage(), GreedyPolicy())
    assert revealed_deadline(result) == (26.0, 66.0)
    assert result.patients[1].deadline_at == 66.0


def test_recognition_anchor_uses_direct_escalation_time():
    record = with_path(deadline=("recognition", 60.0), stages=(make_stage(3), make_stage(1)),
                       deterioration_at=(10.0,))
    result = run(make_instance(record), StubTriage(), GreedyPolicy(allow=only_tids("exam", "p1")))
    assert revealed_deadline(result) == (31.0, 71.0)


def test_recognition_anchor_uses_escalation_during_triage():
    record = with_path(deadline=("recognition", 60.0), stages=(make_stage(3), make_stage(1)),
                       deterioration_at=(2.0,))
    result = run(make_instance(record), StubTriage(), GreedyPolicy())
    assert revealed_deadline(result)[1] == 63.0


def test_recognition_anchor_ignores_later_retriage():
    triage = StubTriage(sequence=[3, 2], intervals={1: 0, 2: 0, 3: 10.0, 4: 0, 5: 0})
    late_exam = lambda w, t: t.tid != "exam" or w.now() >= 20.0
    record = with_path(deadline=("recognition", 60.0))
    result = run(make_instance(record), triage, GreedyPolicy(allow=late_exam, wakeups=[20.0]))
    assert revealed_deadline(result) == (40.0, 66.0)


def test_patient_without_deadline_has_none():
    result = run(make_instance(with_path()), StubTriage(), GreedyPolicy())
    assert revealed_deadline(result) == (26.0, None)
    assert result.patients[1].deadline_at is None


def test_deadline_hidden_from_view_until_exam_completes():
    sim = Simulator(make_instance(with_path(deadline=("arrival", 60.0))), StubTriage())
    policy = GreedyPolicy(wakeups=[3.0, 10.0])
    drive(sim, policy, until=3.0)
    assert sim.world.patient(1).deadline_at is None
    drive(sim, policy, until=10.0)
    assert sim.world.patient(1).deadline_at is None
    drive(sim, policy, until=26.0)
    assert sim.world.patient(1).deadline_at == 61.0
