import pytest

from conftest import StubTriage, make_instance, make_patient, make_stage, path_task, staff

from ersim import run
from ersim.policies.mlq import MultiLevelPriorityPolicy


def test_mlq_uses_acuity_after_retriage():
    earlier = make_patient(pid=1, arrival=1.0)
    later = make_patient(
        pid=2,
        arrival=2.0,
        stages=(make_stage(3), make_stage(2)),
        deterioration_at=(10.0,),
    )
    instance = make_instance(
        (earlier, later), staff_members=(staff("D1", shifts=[(20.0, 100.0)]), staff("N1"))
    )
    triage = StubTriage(intervals={1: 0, 2: 0, 3: 6, 4: 0, 5: 0})

    result = run(instance, triage, MultiLevelPriorityPolicy())

    assert result.patients[2].first_doctor_at == 20.0
    assert result.patients[1].first_doctor_at > 20.0


def test_mlq_skips_task_with_insufficient_staff():
    urgent = make_patient(
        pid=1, stages=(make_stage(1),), exam_duration=3.0,
        path=(path_task("stabilize", "stab", 5.0),),
    )
    routine = make_patient(pid=2, arrival=3.0)
    instance = make_instance(
        (urgent, routine),
        staff_members=(staff("D1"), staff("N1"), staff("N2", shifts=[(20.0, 100.0)])),
    )

    result = run(instance, StubTriage(), MultiLevelPriorityPolicy())
    stabilization = next(task for task in result.task_log if task.tid == "stabilize")

    assert result.patients[2].first_doctor_at == 11.0
    assert stabilization.start > 11.0


@pytest.mark.parametrize(
    "earlier_deadline, later_deadline, first_pid",
    [
        (30.0, 26.0, 2),  # The tighter deadline outweighs one minute of waiting.
        (26.0, 25.0, 1),  # A one-minute slack difference need not overturn waiting.
        (None, 30.0, 2),  # The five-minute slack point gives a half bonus.
        (None, 30.1, 2),  # Crossing that point does not drop the bonus.
        (None, 23.0, 2),  # A task expected to finish just late still gets a bonus.
        (None, 10.0, 1),  # A much older deadline yields a smaller bonus.
        (None, 55.0, 1),  # A distant deadline leaves waiting in control.
    ],
)
def test_mlq_balances_deadline_slack_and_waiting(earlier_deadline, later_deadline, first_pid):
    earlier = make_patient(
        pid=1, arrival=1.0, exam_duration=6.0,
        deadline=("arrival", earlier_deadline - 1.0) if earlier_deadline is not None else None,
        path=(path_task("give_meds", "meds", 5.0),),
    )
    later = make_patient(
        pid=2, arrival=2.0, exam_duration=3.0,
        deadline=("arrival", later_deadline - 2.0) if later_deadline is not None else None,
        path=(path_task("give_meds", "meds", 5.0),),
    )
    instance = make_instance(
        (earlier, later),
        staff_members=(staff("D1"), staff("D2"), staff("N1", shifts=[(0.0, 12.0), (20.0, 100.0)])),
    )

    result = run(instance, StubTriage(), MultiLevelPriorityPolicy())
    meds = [(task.pid, task.start) for task in result.task_log if task.tid == "give_meds"]

    assert meds[0] == (first_pid, 20.0)


@pytest.mark.parametrize(
    "deterioration_delay, nurse_returns, first_pid",
    [
        (17.0, 20.0, 2),  # The recent notice outweighs one minute of extra waiting.
        (17.0, 50.0, 1),  # Its bonus has decayed by the time the nurse is free.
        (19.0, 20.0, 1),  # The change has not been observed at dispatch time.
    ],
)
def test_mlq_uses_recent_observed_deterioration(deterioration_delay, nurse_returns, first_pid):
    earlier = make_patient(
        pid=1, arrival=1.0, exam_duration=6.0, path=(path_task("give_meds", "meds", 5.0),),
    )
    later = make_patient(
        pid=2, arrival=2.0, exam_duration=3.0,
        stages=(make_stage(3), make_stage(2, seen=3)), deterioration_at=(deterioration_delay,),
        path=(path_task("give_meds", "meds", 5.0),),
    )
    instance = make_instance(
        (earlier, later),
        staff_members=(staff("D1"), staff("D2"),
                       staff("N1", shifts=[(0.0, 12.0), (nurse_returns, 100.0)])),
    )

    result = run(instance, StubTriage(), MultiLevelPriorityPolicy())
    meds = [(task.pid, task.start) for task in result.task_log if task.tid == "give_meds"]

    assert meds[0] == (first_pid, nurse_returns)


def test_mlq_carries_arrival_wait_into_treatment():
    earlier_arrival = make_patient(
        pid=1, arrival=1.0, exam_duration=9.0, path=(path_task("give_meds", "meds", 5.0),)
    )
    earlier_ready = make_patient(
        pid=2, arrival=2.0, exam_duration=3.0, path=(path_task("give_meds", "meds", 5.0),)
    )
    instance = make_instance(
        (earlier_arrival, earlier_ready),
        staff_members=(staff("D1"), staff("D2"), staff("N1", shifts=[(0.0, 12.0), (20.0, 100.0)])),
    )

    result = run(instance, StubTriage(), MultiLevelPriorityPolicy())
    meds = [(task.pid, task.start) for task in result.task_log if task.tid == "give_meds"]

    assert meds == [(1, 20.0), (2, 25.0)]


def test_mlq_measures_exam_wait_from_readiness():
    earlier_arrival = make_patient(pid=1, arrival=1.0, stages=(make_stage(1),))
    earlier_exam = make_patient(
        pid=2, arrival=2.0,
        stages=(make_stage(3), make_stage(1)), deterioration_at=(2.0,),
    )
    instance = make_instance(
        (earlier_arrival, earlier_exam),
        staff_members=(staff("D1", shifts=[(8.0, 100.0)]), staff("N1")),
    )

    result = run(instance, StubTriage(), MultiLevelPriorityPolicy())

    assert result.patients[2].first_doctor_at == 8.0
    assert result.patients[1].first_doctor_at > 8.0


def test_mlq_preserves_exam_ready_time_during_retriage():
    instance = make_instance(
        (make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=2.0)),
        staff_members=(staff("D1", shifts=[(16.0, 150.0)]),
                       staff("N1"), staff("N2", shifts=[(13.0, 14.0)])),
    )
    triage = StubTriage(intervals={1: 0, 2: 0, 3: 6, 4: 0, 5: 0})

    result = run(instance, triage, MultiLevelPriorityPolicy())

    assert result.patients[1].first_doctor_at == 16.0
    assert result.patients[2].first_doctor_at > 16.0


@pytest.mark.parametrize(
    "competing_acuity, doctor_starts, first_pid",
    [
        (4, 35.0, 2),
        (4, 36.0, 1),
        (3, 65.0, 2),
        (3, 66.0, 1),
        (2, 120.0, 2),
    ],
)
def test_mlq_ages_exam_wait_without_changing_triage_acuity(
    competing_acuity, doctor_starts, first_pid,
):
    earlier = make_patient(pid=1, arrival=1.0, stages=(make_stage(5),))
    later = make_patient(pid=2, arrival=2.0, stages=(make_stage(competing_acuity),))
    instance = make_instance(
        (earlier, later),
        staff_members=(staff("D1", shifts=[(doctor_starts, 250.0)]), staff("N1")),
    )

    result = run(instance, StubTriage(), MultiLevelPriorityPolicy())
    exams = [(task.pid, task.start) for task in result.task_log if task.tid == "exam"]

    assert exams[0] == (first_pid, doctor_starts)
    assert result.patients[1].acuity_history[-1][2] == 5


def test_mlq_ages_retriage_from_its_due_time():
    earlier_due = make_patient(pid=1, arrival=1.0, stages=(make_stage(4),))
    later_due = make_patient(pid=2, arrival=2.0, stages=(make_stage(3),))
    instance = make_instance(
        (earlier_due, later_due),
        staff_members=(staff("D1", shifts=[(80.0, 150.0)]),
                       staff("N1", shifts=[(0.0, 11.0), (46.0, 150.0)])),
    )
    triage = StubTriage(intervals={1: 0, 2: 0, 3: 35, 4: 5, 5: 0})

    result = run(instance, triage, MultiLevelPriorityPolicy())
    retriages = [(task.pid, task.start) for task in result.task_log if task.tid == "retriage"]

    assert retriages[:2] == [(1, 46.0), (2, 49.0)]


def test_mlq_can_cancel_retriage_in_a_lower_queue_when_exam_starts():
    patient = make_patient(stages=(make_stage(4),))
    instance = make_instance(
        patient,
        staff_members=(staff("D1", shifts=[(36.0, 100.0)]),
                       staff("N1", shifts=[(0.0, 6.0), (36.0, 100.0)])),
    )
    triage = StubTriage(intervals={1: 0, 2: 0, 3: 0, 4: 15, 5: 0})

    result = run(instance, triage, MultiLevelPriorityPolicy())

    assert result.patients[1].first_doctor_at == 36.0
    assert [task.tid for task in result.task_log] == ["triage", "exam"]


def test_mlq_keeps_post_exam_treatment_in_its_acuity_queue():
    earlier = make_patient(
        pid=1, arrival=1.0, stages=(make_stage(5),), path=(path_task("meds", "meds", 5.0),)
    )
    later = make_patient(
        pid=2, arrival=2.0, stages=(make_stage(3),), path=(path_task("meds", "meds", 5.0),)
    )
    instance = make_instance(
        (earlier, later),
        staff_members=(staff("D1"), staff("D2"), staff("N1", shifts=[(0.0, 26.0), (90.0, 150.0)])),
    )

    result = run(instance, StubTriage(), MultiLevelPriorityPolicy())
    meds = [(task.pid, task.start) for task in result.task_log if task.tid == "meds"]

    assert meds == [(2, 90.0), (1, 95.0)]


def test_mlq_measures_each_retriage_wait_from_its_own_due_time():
    instance = make_instance(
        (make_patient(pid=1, arrival=1.0), make_patient(pid=2, arrival=2.0)),
        staff_members=(staff("D1", shifts=[(31.0, 150.0)]),
                       staff("N1", shifts=[(0.0, 15.0), (25.0, 150.0)])),
    )
    triage = StubTriage(intervals={1: 0, 2: 0, 3: 6, 4: 0, 5: 0})

    result = run(instance, triage, MultiLevelPriorityPolicy())
    retriages = [(task.pid, task.start) for task in result.task_log if task.tid == "retriage"]

    assert retriages[:3] == [(1, 12.0), (2, 25.0), (1, 28.0)]


def test_mlq_uses_pain_when_waiting_times_match():
    less_pain = make_patient(pid=1, stages=(make_stage(3, pain=2),))
    more_pain = make_patient(pid=2, stages=(make_stage(3, pain=8),))
    instance = make_instance(
        (less_pain, more_pain),
        staff_members=(staff("D1", shifts=[(12.0, 100.0)]), staff("N1"), staff("N2")),
    )

    result = run(instance, StubTriage(), MultiLevelPriorityPolicy())

    assert result.patients[2].first_doctor_at == 12.0
    assert result.patients[1].first_doctor_at > 12.0
