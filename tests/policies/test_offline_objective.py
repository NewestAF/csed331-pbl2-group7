import pytest

from ersim.policies.offline import objective as obj
from ersim.policies.offline.plan import PlanPatient, PlanTask


def patient(acuity=3, tids=("exam", "x", "y"), **kwargs):
    tasks = {tid: PlanTask(1, tid, 0, 0, 5.0) for tid in tids}
    return PlanPatient(1, 100.0, acuity, tasks, path_size=2, **kwargs)


def starts(**at):
    return {(1, tid): t for tid, t in at.items()}


def test_exam_is_free_until_the_target_time():
    p = patient(acuity=3)
    assert obj.exam_delay_cost(p, starts(exam=130.0)) == 0.0
    assert obj.exam_delay_cost(p, starts(exam=132.0)) == 2 * obj.WEIGHT[3]


def test_finished_exam_costs_nothing():
    assert obj.exam_delay_cost(patient(tids=("x",)), starts(x=500.0)) == 0.0


def test_treatment_delay_is_shared_over_the_whole_path():
    p = patient(acuity=3, tids=("y",))  # x is done
    assert obj.treatment_delay_cost(p, starts(y=110.0)) == obj.WEIGHT[3] * 10.0 / 2


def test_urgent_delay_costs_more():
    at = starts(exam=100.0, x=150.0, y=160.0)
    costs = [obj.patient_cost(patient(acuity=a), at) for a in range(1, 6)]
    assert costs == sorted(costs, reverse=True)


def test_deadline_counts_late_path_tasks():
    p = patient(deadline_at=160.0)
    assert obj.deadline_cost(p, starts(x=150.0, y=160.0)) == 0.0
    assert obj.deadline_cost(p, starts(x=150.0, y=161.0)) == obj.DEADLINE_MINUTES * obj.WEIGHT[3] / 2


def test_deadline_is_about_stabilization_when_known():
    p = patient(deadline_at=160.0, stabilization="x")
    assert obj.deadline_cost(p, starts(x=150.0, y=300.0)) == 0.0
    assert obj.deadline_cost(p, starts(x=161.0, y=300.0)) == obj.DEADLINE_MINUTES * obj.WEIGHT[3]


@pytest.mark.parametrize("stabilized, minutes_at_2, minutes_at_1",
                         [(110.0, 0.0, 0.0), (130.0, 10.0, 0.0), (200.0, 60.0, 20.0)])
def test_weight_rises_with_each_deterioration(stabilized, minutes_at_2, minutes_at_1):
    p = patient(acuity=3, stabilization="x", deteriorations=((120.0, 2), (180.0, 1)))
    extra = {a: obj.WEIGHT[a] - obj.WEIGHT[3] for a in (1, 2)}
    cost = obj.deterioration_cost(p, starts(x=stabilized))
    assert cost == minutes_at_2 * extra[2] + minutes_at_1 * extra[1]


def test_unstaffable_task_has_finite_cost():
    cost = obj.patient_cost(patient(), starts(exam=float("inf"), x=float("inf"), y=float("inf")))
    assert 0 < cost < float("inf")
