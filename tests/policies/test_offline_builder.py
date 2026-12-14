from pathlib import Path

from conftest import (GreedyPolicy, StubTriage, drive, make_instance, make_patient, make_stage,
                      only_tids, path_task, staff)

from ersim import Simulator
from ersim.generator import GeneratorConfig, generate, load_spec
from ersim.model import Edge
from ersim.notices import NoticeKind
from ersim.policies.offline.builder import OVERDUE_MINUTES, Memory, build_model
from ersim.triage.otas import OTASTriage

MOCK_SPEC = Path(__file__).resolve().parents[2] / "data" / "mock_spec.json"
PATH = (path_task("draw", "draw", 8.0), path_task("read", "consult", 4.0, [("draw", 30.0)]))


class Recorder(GreedyPolicy):
    """Greedy dispatch that builds a model after every notification."""

    def __init__(self, triage, **kwargs):
        super().__init__(**kwargs)
        self.memory = Memory(triage)
        self.models = {}

    def step(self, world, notices):
        self.memory.update(world, notices)
        self.models[world.now()] = build_model(world, self.memory)
        super().step(world, notices)


def simulate(second, mode="observed", triage=None, allow=None, until=None):
    """Patient 1 only opens the first decision point; patient 2 is the subject."""
    triage = triage or StubTriage()
    instance = make_instance((make_patient(pid=1, arrival=1.0), second),
                             staff_members=[staff(s) for s in ("D1", "D2", "N1", "N2", "N3")])
    sim = Simulator(instance, triage, mode=mode)
    policy = Recorder(triage, allow=allow)
    drive(sim, policy, until=until)
    return sim, policy


def test_future_patient_has_the_whole_chain():
    _, policy = simulate(make_patient(pid=2, arrival=50.0, path=PATH))
    p = policy.models[1.0].patients[2]
    assert list(p.tasks) == ["triage", "exam", "draw", "read"]
    assert p.tasks["triage"].release == 50.0
    assert p.tasks["exam"].preds == (Edge("triage"),)
    assert p.tasks["draw"].preds == (Edge("exam"),)
    assert p.tasks["read"].preds == (Edge("draw", 30.0),)


def test_path_is_remembered_while_the_world_hides_it():
    sim, policy = simulate(make_patient(pid=2, arrival=50.0, path=PATH),
                           allow=lambda w, t: t.pid == 1, until=50.0)
    assert sim.world.patient(2).path == ()
    assert list(policy.models[50.0].patients[2].tasks) == ["triage", "exam", "draw", "read"]


def test_first_patient_has_no_path_until_the_exam_ends():
    _, policy = simulate(make_patient(pid=2, arrival=50.0))
    assert list(policy.models[1.0].patients[1].tasks) == ["triage", "exam"]


def test_running_task_is_fixed_and_finished_tasks_disappear():
    # Patient 2: triage 50-55, exam 55-75, draw 75-83, read from 113.
    _, policy = simulate(make_patient(pid=2, arrival=50.0, path=PATH))
    before = policy.models[75.0].patients[2]
    after = policy.models[83.0].patients[2]
    assert list(before.tasks) == ["draw", "read"]
    assert list(after.tasks) == ["read"]
    assert after.path_size == 2
    assert after.tasks["read"].preds == ()
    assert after.tasks["read"].release == 113.0


def test_overdue_running_task_is_extended():
    third = make_patient(pid=3, arrival=70.0)
    triage = StubTriage()
    instance = make_instance((make_patient(pid=1), make_patient(pid=2, arrival=50.0), third),
                             staff_members=[staff(s) for s in ("D1", "D2", "N1", "N2")])
    sim = Simulator(instance, triage, mode="observed")
    policy = Recorder(triage)
    drive(sim, policy, until=70.0)
    # The exam of patient 2 runs 55-75 but is expected to take 10 minutes.
    exam = policy.models[70.0].patients[2].tasks["exam"]
    assert (exam.fixed_start, exam.duration) == (55.0, 15.0 + OVERDUE_MINUTES)
    assert policy.models[70.0].capacity.available(70.0, "doctor") == 1


def test_lookahead_limits_future_patients():
    triage = StubTriage()
    sim = Simulator(make_instance([make_patient(pid=i, arrival=100.0 * i) for i in (1, 2, 3)]),
                    triage, mode="observed")
    memory = Memory(triage)
    memory.update(sim.world, sim.next_epoch())
    assert list(build_model(sim.world, memory, 150.0).patients) == [1, 2]


def test_observed_model_hides_the_true_state():
    second = make_patient(pid=2, arrival=50.0, stages=(make_stage(3), make_stage(2)),
                          deterioration_at=(40.0,), path=PATH, stabilization="draw",
                          deadline=("arrival", 60.0))
    _, policy = simulate(second)
    p = policy.models[1.0].patients[2]
    assert (p.stabilization, p.deteriorations, p.deadline_at) == (None, (), None)
    assert [p.tasks[t].duration for t in ("exam", "draw", "read")] == [10.0, 5.0, 5.0]


def test_omniscient_model_uses_the_record():
    second = make_patient(pid=2, arrival=50.0, stages=(make_stage(3, seen=5), make_stage(2)),
                          deterioration_at=(40.0,), path=PATH, stabilization="draw",
                          deadline=("arrival", 60.0))
    _, policy = simulate(second, mode="omniscient", allow=only_tids("triage"), until=90.0)
    p = policy.models[1.0].patients[2]
    assert (p.acuity, p.stabilization, p.deteriorations, p.deadline_at) == (
        3, "draw", ((90.0, 2),), 110.0)
    assert [p.tasks[t].duration for t in ("exam", "draw", "read")] == [20.0, 8.0, 4.0]


def test_recognition_deadline_before_and_after_triage():
    second = make_patient(pid=2, arrival=50.0, path=PATH, deadline=("recognition", 60.0))
    _, policy = simulate(second, mode="omniscient")
    assert policy.models[1.0].patients[2].deadline_at == 115.0
    assert policy.models[55.0].patients[2].deadline_at == 115.0


def test_predicted_level_matches_otas_triage():
    triage = OTASTriage()
    instance = generate(load_spec(MOCK_SPEC), GeneratorConfig(seed=0))
    sim = Simulator(instance, triage, mode="observed")
    memory = Memory(triage)
    drive(sim, GreedyPolicy(before=memory.update))
    triaged = {n.pid: n for n in sim.result().notices if n.kind == NoticeKind.TRIAGED}
    # A patient who deteriorates before triage can get another level.
    stable = [r.pid for r in instance.patients
              if r.pid in memory.predicted and r.pid in triaged
              and (not r.deterioration_at
                   or r.arrival + r.deterioration_at[0] > triaged[r.pid].time)]
    assert len(stable) > 100
    assert all(memory.predicted[pid] == triaged[pid].data["acuity"] for pid in stable)
