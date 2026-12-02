import pytest

from ersim import Simulator, run
from ersim.notices import NoticeKind
from ersim.views import PatientStatus
from ersim.rng import lognormal_factor

from conftest import (
    GreedyPolicy,
    StubTriage,
    drive,
    make_instance,
    make_patient,
    make_stage,
    norm_preds,
    of_kind,
    only_tids,
    path_task,
    staff,
)


def diamond_patient(**kwargs):
    return make_patient(
        path=(
            path_task("p1", "draw", 7.0),
            path_task("p2", "xray", 15.0, preds=[("p1", 10.0)]),
            path_task("p3", "meds", 5.0, preds=[("p1", 0.0)]),
            path_task("p4", "consult", 5.0, preds=[("p2", 0.0), ("p3", 5.0)]),
        ),
        **kwargs,
    )


def log_rows(result, pid=1):
    return [(e.tid, e.start, e.end) for e in result.task_log if e.pid == pid]


def test_single_patient_with_empty_path_is_discharged_when_exam_completes():
    inst = make_instance(make_patient(arrival=1.0, exam_duration=20.0))
    result = run(inst, StubTriage(), GreedyPolicy())
    assert log_rows(result) == [("triage", 1.0, 6.0), ("exam", 6.0, 26.0)]
    assert result.patients[1].discharged_at == 26.0
    assert result.end_time == 26.0


def test_empty_path_publishes_discharged_and_no_task_ready():
    inst = make_instance(make_patient(arrival=1.0, exam_duration=20.0))
    result = run(inst, StubTriage(), GreedyPolicy())
    assert [n.time for n in of_kind(result.notices, NoticeKind.DISCHARGED, 1)] == [26.0]
    assert of_kind(result.notices, NoticeKind.TASK_READY, 1) == []


def test_path_tasks_follow_predecessors_and_lags():
    inst = make_instance(diamond_patient())
    result = run(inst, StubTriage(), GreedyPolicy())
    assert log_rows(result) == [
        ("triage", 1.0, 6.0),
        ("exam", 6.0, 26.0),
        ("p1", 26.0, 33.0),
        ("p3", 33.0, 38.0),
        ("p2", 43.0, 58.0),
        ("p4", 58.0, 63.0),
    ]
    assert result.end_time == 63.0


def test_task_ready_is_published_when_each_path_task_becomes_available():
    inst = make_instance(diamond_patient())
    result = run(inst, StubTriage(), GreedyPolicy())
    ready = [(n.time, n.data["tid"]) for n in of_kind(result.notices, NoticeKind.TASK_READY, 1)]
    assert sorted(ready) == [(26.0, "p1"), (33.0, "p3"), (43.0, "p2"), (58.0, "p4")]


def test_task_with_multiple_predecessors_waits_for_latest_lag():
    inst = make_instance(make_patient(path=(
        path_task("p1", "draw", 5.0),
        path_task("p2", "meds", 5.0),
        path_task("p3", "consult", 5.0, preds=[("p1", 30.0), ("p2", 2.0)]),
    )))
    result = run(inst, StubTriage(), GreedyPolicy())
    assert log_rows(result)[2:] == [("p1", 26.0, 31.0), ("p2", 31.0, 36.0), ("p3", 61.0, 66.0)]


def test_patient_runs_at_most_one_task_at_a_time():
    inst = make_instance(make_patient(path=(
        path_task("p1", "xray", 15.0),
        path_task("p2", "meds", 5.0),
        path_task("p3", "draw", 5.0),
    )))
    result = run(inst, StubTriage(), GreedyPolicy())
    rows = sorted(log_rows(result), key=lambda r: r[1])
    for (_, _, end), (_, start, _) in zip(rows, rows[1:]):
        assert start >= end
    assert log_rows(result)[2:] == [("p1", 26.0, 41.0), ("p2", 41.0, 46.0), ("p3", 46.0, 51.0)]


def test_zero_staff_task_runs_with_no_staff_and_occupies_patient():
    inst = make_instance(make_patient(path=(
        path_task("p1", "xray", 15.0),
        path_task("p2", "meds", 5.0),
    )))
    result = run(inst, StubTriage(), GreedyPolicy())
    xray = [e for e in result.task_log if e.tid == "p1"][0]
    assert list(xray.staff_ids) == []
    assert (xray.start, xray.end) == (26.0, 41.0)
    meds = [e for e in result.task_log if e.tid == "p2"][0]
    assert meds.start == 41.0


def test_zero_staff_task_can_be_assigned_when_no_staff_is_idle():
    inst = make_instance(make_patient(path=(path_task("p1", "xray", 15.0),)),
                         staff_members=(staff("D1", shifts=[(0.0, 26.0)]),
                                        staff("N1", shifts=[(0.0, 20.0)])))
    sim = Simulator(inst, StubTriage())
    policy = GreedyPolicy(allow=only_tids("triage", "exam"))
    drive(sim, policy, until=26.0)
    world = sim.world
    assert world.now() == 26.0
    assert world.available_staff().get("nurse", []) == []
    assert world.available_staff().get("doctor", []) == []
    assert world.can_assign(1, "p1")
    world.assign(1, "p1")
    assert [(r.pid, r.tid) for r in world.in_progress()] == [(1, "p1")]


def test_arrival_makes_triage_available_and_status_waiting_triage():
    inst = make_instance(make_patient(arrival=1.0))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(assign=False), until=1.0)
    world = sim.world
    view = world.patient(1)
    assert view.status == PatientStatus.WAITING_TRIAGE
    assert view.acuity is None
    assert view.observation is None
    assert view.observed_at is None
    assert view.path == ()
    tasks = world.ready_tasks()
    assert [(t.pid, t.tid, t.task_type, t.doctors, t.nurses, t.expected) for t in tasks] == [
        (1, "triage", "triage", 0, 1, 5.0)
    ]


def test_triage_completion_sets_acuity_and_makes_exam_available():
    inst = make_instance(make_patient(arrival=1.0))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(allow=only_tids("triage")), until=6.0)
    world = sim.world
    view = world.patient(1)
    assert view.status == PatientStatus.WAITING_EXAM
    assert view.acuity == 3
    assert view.observed_at == 6.0
    assert [(t.pid, t.tid, t.expected) for t in world.ready_tasks()] == [(1, "exam", 10.0)]


def test_exam_start_sets_status_in_treatment():
    inst = make_instance(make_patient(arrival=1.0))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(wakeups=[10.0]), until=10.0)
    view = sim.world.patient(1)
    assert view.status == PatientStatus.IN_TREATMENT
    assert view.current_task is not None
    assert view.current_task.tid == "exam"


def test_discharged_patient_remains_queryable_but_leaves_patient_list():
    inst = make_instance((make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=100.0)))
    sim = Simulator(inst, StubTriage())
    policy = GreedyPolicy(allow=lambda w, t: t.pid == 1)
    drive(sim, policy, until=100.0, step_last=False)
    world = sim.world
    assert world.patient(1).status == PatientStatus.DISCHARGED
    assert [v.pid for v in world.patients()] == [2]


def test_patients_lists_arrived_undischarged_sorted_by_pid():
    inst = make_instance((
        make_patient(pid=3, arrival=1.0),
        make_patient(pid=1, arrival=2.0),
        make_patient(pid=2, arrival=50.0),
    ))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(assign=False, wakeups=[10.0]), until=10.0)
    assert [v.pid for v in sim.world.patients()] == [1, 3]


def test_patient_lookup_raises_key_error_before_arrival():
    inst = make_instance((make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=50.0)))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(assign=False), until=1.0)
    with pytest.raises(KeyError):
        sim.world.patient(2)


def test_path_view_is_revealed_after_exam_with_expected_durations_and_states():
    inst = make_instance(diamond_patient())
    sim = Simulator(inst, StubTriage())
    policy = GreedyPolicy(allow=only_tids("triage", "exam"), wakeups=[20.0])
    drive(sim, policy, until=20.0)
    assert sim.world.patient(1).path == ()
    drive(sim, policy, until=26.0)
    path = {p.tid: p for p in sim.world.patient(1).path}
    assert set(path) == {"p1", "p2", "p3", "p4"}
    assert path["p1"].state == "ready"
    assert path["p2"].state == "pending"
    assert path["p1"].task_type == "draw"
    assert path["p1"].expected == 5.0
    assert path["p2"].expected == 15.0
    assert norm_preds(path["p4"].preds) == (("p2", 0.0), ("p3", 5.0))


def test_path_view_states_progress_running_then_done():
    inst = make_instance(diamond_patient())
    sim = Simulator(inst, StubTriage())
    policy = GreedyPolicy(wakeups=[30.0, 35.0])
    drive(sim, policy, until=30.0)
    path = {p.tid: p.state for p in sim.world.patient(1).path}
    assert path["p1"] == "running"
    drive(sim, policy, until=35.0)
    path = {p.tid: p.state for p in sim.world.patient(1).path}
    assert path["p1"] == "done"
    assert path["p3"] == "running"
    assert path["p2"] == "pending"


def test_in_progress_reports_start_elapsed_and_staff():
    inst = make_instance(make_patient(arrival=1.0))
    sim = Simulator(inst, StubTriage())
    drive(sim, GreedyPolicy(wakeups=[4.0]), until=4.0)
    running = sim.world.in_progress()
    assert len(running) == 1
    r = running[0]
    assert (r.pid, r.tid, r.task_type, r.start) == (1, "triage", "triage", 1.0)
    assert r.elapsed == pytest.approx(3.0)
    assert list(r.staff_ids) == ["N1"]
    assert sim.world.patient(1).current_task.tid == "triage"


def test_task_completion_and_arrival_at_same_time_share_released_staff():
    inst = make_instance((make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=6.0)))
    result = run(inst, StubTriage(), GreedyPolicy())
    triage2 = [e for e in result.task_log if e.pid == 2 and e.tid == "triage"][0]
    assert triage2.start == 6.0
    assert list(triage2.staff_ids) == ["N1"]


def test_same_time_arrivals_are_published_in_patient_id_order():
    inst = make_instance((make_patient(pid=2, arrival=1.0), make_patient(pid=1, arrival=1.0)))
    result = run(inst, StubTriage(), GreedyPolicy())
    assert [n.pid for n in of_kind(result.notices, NoticeKind.ARRIVED)] == [1, 2]


def test_completion_is_applied_before_deterioration_at_same_time():
    inst = make_instance(make_patient(
        arrival=1.0,
        stages=(make_stage(3), make_stage(2)),
        deterioration_at=(5.0,),
    ))
    result = run(inst, StubTriage(), GreedyPolicy())
    triaged = of_kind(result.notices, NoticeKind.TRIAGED, 1)
    assert [(n.time, n.data["acuity"]) for n in triaged] == [(6.0, 3)]


def test_task_completed_reports_actual_duration():
    inst = make_instance(make_patient(exam_duration=20.0, path=(path_task("p1", "xray", 12.0),)))
    result = run(inst, StubTriage(), GreedyPolicy())
    done = {n.data["tid"]: n for n in of_kind(result.notices, NoticeKind.TASK_COMPLETED, 1)}
    assert done["exam"].data["duration"] == 20.0
    assert done["exam"].data["task_type"] == "exam"
    assert done["p1"].data["duration"] == 12.0
    assert done["p1"].data["task_type"] == "xray"
    assert done["triage"].data["duration"] == 5.0
    assert done["exam"].time == 26.0


def test_triage_duration_uses_lognormal_factor_of_seed():
    inst = make_instance(make_patient(pid=4, arrival=1.0), seed=11, duration_sigma=0.4)
    result = run(inst, StubTriage(), GreedyPolicy())
    factor = lognormal_factor(11, 0.4, "duration", 4, "triage", 0)
    triage = [e for e in result.task_log if e.tid == "triage"][0]
    assert triage.end == pytest.approx(1.0 + 5.0 * factor)
    exam = [e for e in result.task_log if e.tid == "exam"][0]
    assert exam.end - exam.start == pytest.approx(20.0)


def test_path_and_exam_durations_ignore_duration_sigma():
    inst = make_instance(make_patient(exam_duration=20.0, path=(path_task("p1", "xray", 12.0),)),
                         seed=5, duration_sigma=0.8)
    result = run(inst, StubTriage(), GreedyPolicy())
    durations = {e.tid: e.end - e.start for e in result.task_log}
    assert durations["exam"] == pytest.approx(20.0)
    assert durations["p1"] == pytest.approx(12.0)


def test_retriage_durations_use_nth_retriage_factor():
    inst = make_instance(make_patient(pid=2, arrival=1.0), seed=9, duration_sigma=0.5)
    triage = StubTriage(intervals={1: 0, 2: 0, 3: 10.0, 4: 0, 5: 0})
    sim = Simulator(inst, triage)
    policy = GreedyPolicy(allow=only_tids("triage", "retriage"), wakeups=[200.0])
    drive(sim, policy, until=200.0)
    done = [n for n in policy.received()
            if n.kind == NoticeKind.TASK_COMPLETED and n.data["tid"] == "retriage"]
    assert len(done) >= 2
    f0 = lognormal_factor(9, 0.5, "duration", 2, "retriage", 0)
    f1 = lognormal_factor(9, 0.5, "duration", 2, "retriage", 1)
    assert done[0].data["duration"] == pytest.approx(3.0 * f0)
    assert done[1].data["duration"] == pytest.approx(3.0 * f1)
