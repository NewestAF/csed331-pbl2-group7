import json
from collections import Counter

from ersim import RunResult, run
from ersim.notices import Notice, NoticeKind

from conftest import (
    GreedyPolicy,
    StubTriage,
    make_instance,
    make_patient,
    make_stage,
    of_kind,
    path_task,
    staff,
)


def two_patient_instance():
    return make_instance(
        (make_patient(pid=1, arrival=1.0, exam_duration=20.0),
         make_patient(pid=2, arrival=2.0, exam_duration=5.0)),
        staff_members=(staff("D1"), staff("D2"), staff("N1"), staff("N2")),
    )


def test_task_log_is_in_completion_order_with_staff():
    result = run(two_patient_instance(), StubTriage(), GreedyPolicy())
    rows = [(e.pid, e.tid, e.task_type, e.start, e.end, list(e.staff_ids)) for e in result.task_log]
    assert rows == [
        (1, "triage", "triage", 1.0, 6.0, ["N1"]),
        (2, "triage", "triage", 2.0, 7.0, ["N2"]),
        (2, "exam", "exam", 7.0, 12.0, ["D2"]),
        (1, "exam", "exam", 6.0, 26.0, ["D1"]),
    ]


def test_end_time_is_last_discharge():
    result = run(two_patient_instance(), StubTriage(), GreedyPolicy())
    assert result.end_time == 26.0


def test_patient_history_times():
    result = run(two_patient_instance(), StubTriage(), GreedyPolicy())
    h1, h2 = result.patients[1], result.patients[2]
    assert (h1.arrival, h1.triaged_at, h1.first_doctor_at, h1.discharged_at) == (1.0, 6.0, 6.0, 26.0)
    assert (h2.arrival, h2.triaged_at, h2.first_doctor_at, h2.discharged_at) == (2.0, 7.0, 7.0, 12.0)
    assert h1.stabilized_at is None
    assert h1.deadline_at is None
    assert set(result.patients) == {1, 2}


def test_first_doctor_at_is_exam_start_not_triage():
    inst = make_instance(make_patient())
    late_exam = lambda w, t: t.tid != "exam" or w.now() >= 40.0
    result = run(inst, StubTriage(), GreedyPolicy(allow=late_exam, wakeups=[40.0]))
    assert result.patients[1].first_doctor_at == 40.0
    assert result.patients[1].triaged_at == 6.0


def test_stabilized_at_is_stabilization_task_start():
    record = make_patient(path=(path_task("p1", "draw", 5.0), path_task("p2", "meds", 5.0, preds=["p1"])),
                          stabilization="p2")
    result = run(make_instance(record), StubTriage(), GreedyPolicy())
    assert result.patients[1].stabilized_at == 31.0
    assert result.patients[1].discharged_at == 36.0


def test_acuity_history_records_arrival_triage_and_invisible_change():
    record = make_patient(stages=(make_stage(3), make_stage(2)), deterioration_at=(20.0,))
    late_exam = lambda w, t: t.tid != "exam" or w.now() >= 30.0
    result = run(make_instance(record), StubTriage(), GreedyPolicy(allow=late_exam, wakeups=[30.0]))
    history = [tuple(x) for x in result.patients[1].acuity_history]
    assert history == [(1.0, 3, None), (6.0, 3, 3), (21.0, 2, 3)]


def test_acuity_history_records_visible_change():
    record = make_patient(stages=(make_stage(3), make_stage(2)), deterioration_at=(10.0,))
    result = run(make_instance(record), StubTriage(), GreedyPolicy())
    history = [tuple(x) for x in result.patients[1].acuity_history]
    assert history[:2] == [(1.0, 3, None), (6.0, 3, 3)]
    assert history[-1] == (11.0, 2, 2)
    assert all(t in (1.0, 6.0, 11.0) for t, _, _ in history)


def test_acuity_history_has_no_entry_when_nothing_changes():
    result = run(make_instance(make_patient()), StubTriage(), GreedyPolicy())
    history = [tuple(x) for x in result.patients[1].acuity_history]
    assert history == [(1.0, 3, None), (6.0, 3, 3)]


def test_acuity_history_records_under_triage():
    record = make_patient(stages=(make_stage(2, seen=4),))
    result = run(make_instance(record), StubTriage(), GreedyPolicy())
    history = [tuple(x) for x in result.patients[1].acuity_history]
    assert history == [(1.0, 2, None), (6.0, 2, 4)]


def test_notices_are_notice_objects_in_time_order():
    result = run(two_patient_instance(), StubTriage(), GreedyPolicy())
    assert all(isinstance(n, Notice) for n in result.notices)
    times = [n.time for n in result.notices]
    assert times == sorted(times)


def test_notices_for_single_patient_flow():
    record = make_patient(path=(path_task("p1", "draw", 7.0),))
    result = run(make_instance(record), StubTriage(), GreedyPolicy())
    mine = [n for n in result.notices if n.pid == 1]
    by_time = {}
    for n in mine:
        by_time.setdefault(n.time, Counter())[n.kind] += 1
    assert by_time == {
        1.0: Counter({NoticeKind.ARRIVED: 1}),
        6.0: Counter({NoticeKind.TASK_COMPLETED: 1, NoticeKind.TRIAGED: 1}),
        26.0: Counter({NoticeKind.TASK_COMPLETED: 1, NoticeKind.PATH_REVEALED: 1,
                       NoticeKind.TASK_READY: 1}),
        33.0: Counter({NoticeKind.TASK_COMPLETED: 1, NoticeKind.DISCHARGED: 1}),
    }


def test_notice_data_fields():
    record = make_patient(path=(path_task("p1", "draw", 7.0),))
    result = run(make_instance(record), StubTriage(), GreedyPolicy())
    triaged = of_kind(result.notices, NoticeKind.TRIAGED, 1)[0]
    assert triaged.data["acuity"] == 3
    revealed = of_kind(result.notices, NoticeKind.PATH_REVEALED, 1)[0]
    assert revealed.data["deadline_at"] is None
    ready = of_kind(result.notices, NoticeKind.TASK_READY, 1)[0]
    assert ready.data["tid"] == "p1"
    completed = [n for n in of_kind(result.notices, NoticeKind.TASK_COMPLETED, 1) if n.data["tid"] == "p1"]
    data = completed[0].data
    assert (data["tid"], data["task_type"], data["duration"]) == ("p1", "draw", 7.0)


def test_epochs_are_policy_call_times():
    policy = GreedyPolicy()
    result = run(two_patient_instance(), StubTriage(), policy)
    assert list(result.epochs) == policy.epochs
    assert 1.0 in result.epochs and 2.0 in result.epochs


def test_to_dict_is_json_serialisable_with_all_sections():
    record = make_patient(path=(path_task("p1", "draw", 7.0),), deadline=("arrival", 60.0),
                          stages=(make_stage(3), make_stage(2)), deterioration_at=(10.0,))
    result = run(make_instance(record), StubTriage(), GreedyPolicy())
    d = result.to_dict()
    text = json.dumps(d)
    assert isinstance(text, str)
    for key in ("mode", "end_time", "staff", "task_log", "patients", "notices", "epochs"):
        assert key in d
    assert d["mode"] == "online"
    assert d["end_time"] == 33.0
    assert len(d["task_log"]) == 3
    assert len(d["notices"]) == len(result.notices)
    assert len(d["epochs"]) == len(result.epochs)


def test_same_instance_twice_gives_identical_to_dict():
    record = make_patient(path=(path_task("p1", "draw", 7.0), path_task("p2", "xray", 9.0, preds=["p1"])),
                          stages=(make_stage(3), make_stage(2)), deterioration_at=(30.0,))
    inst = make_instance((record, make_patient(pid=2, arrival=3.0)), seed=5,
                         obs_noise={"hr": 3.0, "temp": 0.2}, duration_sigma=0.3)
    first = run(inst, StubTriage(intervals={1: 5, 2: 10, 3: 15, 4: 0, 5: 0}), GreedyPolicy())
    second = run(inst, StubTriage(intervals={1: 5, 2: 10, 3: 15, 4: 0, 5: 0}), GreedyPolicy())
    assert json.dumps(first.to_dict(), sort_keys=True) == json.dumps(second.to_dict(), sort_keys=True)
