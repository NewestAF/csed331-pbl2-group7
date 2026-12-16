from dataclasses import replace

import pytest

from conftest import make_instance, make_patient, make_stage, path_task, staff
from ersim.evaluation import evaluate
from ersim.model import HarmCurve, HarmSegment, PatientHarm
from ersim.result import PatientHistory, RunResult, TaskLogEntry


def scored_instance(records, **kwargs):
    instance = make_instance(records, **kwargs)
    return replace(instance, harm={p.pid: PatientHarm(HarmCurve(
        (), (HarmSegment(0.0, 1.0),), tuple(1.0 for _ in p.stages)))
        for p in instance.patients})


def result(histories, tasks=()):
    return RunResult("online", max((h.discharged_at or 0 for h in histories.values()), default=0),
                     (), list(tasks), histories, [], [])


def test_metrics_use_patient_truth_and_full_care_beyond_horizon():
    first = make_patient(pid=1, arrival=0, stages=(make_stage(2),),
                         path=(path_task("care", "meds", 5),), stabilization="care",
                         deadline=("recognition", 10))
    second = make_patient(pid=2, arrival=10, stages=(make_stage(4),))
    instance = scored_instance((first, second))
    histories = {
        1: PatientHistory(0, 5, 15, 20, 30, 15, [(0, 2, None), (5, 2, 4)]),
        2: PatientHistory(10, 12, 20, None, 40, None, [(10, 4, None), (12, 4, 4)]),
    }
    metrics = evaluate(instance, result(histories, [TaskLogEntry(1, "care", "meds", 20, 25, ())]),
                       horizon=35)
    assert metrics.summary["total_harm"] == 60
    assert metrics.summary["mean_harm"] == 30
    assert metrics.summary["mean_wait"] == 12.5
    assert metrics.summary["p95_wait"] == pytest.approx(14.75)
    assert metrics.summary["mean_length_of_stay"] == 30
    assert metrics.summary["completed_in_horizon"] == 1
    assert metrics.summary["triage_target_violation_rate"] == 0.5
    assert metrics.summary["assigned_target_violation_rate"] == 0
    assert metrics.summary["under_triage_rate"] == 0.5
    assert metrics.summary["deadline_miss_rate"] == 1
    assert metrics.summary["deadline_count"] == 1
    assert metrics.summary["critical_mean_harm"] == 30
    assert metrics.patients[0]["deadline_at"] == 15


def test_undertriage_uses_true_acuity_at_first_assignment_not_at_arrival():
    patient = make_patient(stages=(make_stage(4), make_stage(2)), deterioration_at=(5,))
    history = PatientHistory(1, 10, 20, None, 30, None,
                             [(1, 4, None), (6, 2, None), (10, 2, 3), (15, 2, 2)])
    metrics = evaluate(scored_instance((patient,)), result({1: history}))
    assert metrics.patients[0]["under_triaged"] is True
    assert metrics.patients[0]["true_acuity"] == 4
    assert metrics.patients[0]["true_acuity_at_assessment"] == 2


def test_deadline_unknown_endpoint_and_explicit_boundary():
    patient = make_patient(arrival=0, deadline=("arrival", 10),
                           path=(path_task("care", "meds", 5),))
    instance = scored_instance((patient,))
    completed = result({1: PatientHistory(0, 1, 2, None, 15)},
                       [TaskLogEntry(1, "care", "meds", 10, 15, ())])
    unknown = evaluate(instance, completed)
    assert unknown.summary["deadline_miss_rate"] is None
    assert unknown.summary["deadline_unresolved_count"] == 1
    exact = evaluate(instance, completed, deadline_tasks={"dz/vt": "care"})
    assert exact.summary["deadline_miss_rate"] == 0
    assert exact.summary["deadline_evaluated_count"] == 1
    with pytest.raises(ValueError, match="not in patient"):
        evaluate(instance, completed, deadline_tasks={"dz": "missing"})


def test_utilization_clips_horizon_merges_shifts_and_reports_overtime():
    roster = (staff("D1", shifts=[(0, 10), (5, 15)]), staff("N1", shifts=[(10, 30)]))
    instance = scored_instance((make_patient(arrival=0),), staff_members=roster)
    completed = result({1: PatientHistory(0, 1, 2, None, 30)}, [
        TaskLogEntry(1, "care", "consult", 12, 25, ("D1", "N1")),
    ])
    summary = evaluate(instance, completed, horizon=20).summary
    assert summary["doctor_on_duty_minutes"] == 15
    assert summary["doctor_busy_minutes"] == 3
    assert summary["doctor_utilization"] == 0.2
    assert summary["doctor_overtime_minutes"] == 5
    assert summary["nurse_on_duty_minutes"] == 10
    assert summary["nurse_utilization"] == 0.8
    assert summary["nurse_overtime_minutes"] == 0


def test_zero_time_events_are_not_missing_and_horizon_is_half_open():
    instance = scored_instance((make_patient(arrival=0, stages=(make_stage(1),)),))
    metrics = evaluate(instance, result({1: PatientHistory(0, 0, 0, None, 10,
                                                          acuity_history=[(0, 1, 1)])}), horizon=10)
    assert metrics.summary["mean_wait"] == 0
    assert metrics.summary["under_triage_rate"] == 0
    assert metrics.summary["completed_in_horizon"] == 0


def test_empty_cohort_has_no_mean_or_rate():
    metrics = evaluate(scored_instance((), staff_members=()), result({}))
    assert metrics.summary["total_harm"] == 0
    assert metrics.summary["mean_harm"] is None
    assert metrics.summary["under_triage_rate"] is None
    assert metrics.summary["doctor_utilization"] is None


@pytest.mark.parametrize("problem", ["incomplete", "missing_patient", "missing_harm"])
def test_invalid_cohort_cannot_receive_a_score(problem):
    instance = scored_instance((make_patient(),))
    histories = {1: PatientHistory(1, 2, 3, None, 10)}
    if problem == "incomplete":
        histories[1].discharged_at = None
    elif problem == "missing_patient":
        histories.clear()
    else:
        instance = replace(instance, harm={})
    with pytest.raises(ValueError):
        evaluate(instance, result(histories))
