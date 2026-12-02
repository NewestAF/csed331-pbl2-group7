import pytest

from ersim import Simulator, run

from conftest import (
    GreedyPolicy,
    StubTriage,
    drive,
    expected_observation,
    make_instance,
    make_patient,
    make_stage,
    norm_preds,
    path_task,
)

HIDDEN_ATTRS = ("disease", "variant", "stages", "stage", "true_stage", "deterioration_at",
                "exam_duration", "true_acuity")


def three_patients():
    return (
        make_patient(pid=1, arrival=1.0, disease="stemi", variant="unstable",
                     stages=(make_stage(2), make_stage(1)), deterioration_at=(100.0,),
                     path=(path_task("p1", "draw", 7.0),
                           path_task("p2", "xray", 22.0, preds=[("p1", 10.0)])),
                     stabilization="p2"),
        make_patient(pid=2, arrival=40.0, chief_complaint="laceration", age=33,
                     stages=(make_stage(4, hr=101.4, temp=37.25),),
                     offset={"hr": 2.0}, bias={"sbp": -10.0},
                     path=(path_task("p1", "consult", 9.0),
                           path_task("p2", "meds", 3.0, preds=[("p1", 0.0)]))),
        make_patient(pid=3, arrival=20.0, path=()),
    )


def sim_at_first_arrival(mode, **kwargs):
    inst = make_instance(three_patients(), **kwargs)
    sim = Simulator(inst, StubTriage(), mode=mode)
    drive(sim, GreedyPolicy(assign=False), until=1.0)
    return inst, sim


def test_simulator_defaults_to_online_mode():
    sim = Simulator(make_instance(make_patient()), StubTriage())
    assert sim.world.mode == "online"


def test_online_mode_denies_future_arrivals_and_omniscient():
    _, sim = sim_at_first_arrival("online")
    with pytest.raises(PermissionError):
        sim.world.future_arrivals()
    with pytest.raises(PermissionError):
        sim.world.omniscient(1)


def test_observed_mode_denies_omniscient():
    _, sim = sim_at_first_arrival("observed")
    with pytest.raises(PermissionError):
        sim.world.omniscient(1)


def test_observed_mode_lists_future_arrivals_sorted_by_arrival():
    _, sim = sim_at_first_arrival("observed")
    future = sim.world.future_arrivals()
    assert [(f.pid, f.arrival) for f in future] == [(3, 20.0), (2, 40.0)]


def test_future_arrival_observation_is_k0_from_first_stage():
    inst, sim = sim_at_first_arrival("observed")
    future = {f.pid: f for f in sim.world.future_arrivals()}
    record = inst.patients[1]
    assert future[2].observation == expected_observation(record, 0, 0)


def test_future_arrival_observation_includes_noise_with_k0():
    inst, sim = sim_at_first_arrival("observed", seed=17, obs_noise={"hr": 4.0, "temp": 0.3})
    future = {f.pid: f for f in sim.world.future_arrivals()}
    record = inst.patients[1]
    assert future[2].observation == expected_observation(record, 0, 0, seed=17,
                                                         obs_noise={"hr": 4.0, "temp": 0.3})


def test_future_arrival_path_shows_expected_durations_and_pending_state():
    _, sim = sim_at_first_arrival("observed")
    future = {f.pid: f for f in sim.world.future_arrivals()}
    path = future[2].path
    assert [(p.tid, p.task_type, p.expected, p.state) for p in path] == [
        ("p1", "consult", 5.0, "pending"),
        ("p2", "meds", 5.0, "pending"),
    ]
    assert norm_preds(path[1].preds) == (("p1", 0.0),)
    assert future[3].path == ()


def test_future_arrivals_shrink_as_patients_arrive():
    inst = make_instance(three_patients())
    sim = Simulator(inst, StubTriage(), mode="observed")
    drive(sim, GreedyPolicy(), until=20.0)
    assert [f.pid for f in sim.world.future_arrivals()] == [2]
    drive(sim, GreedyPolicy(), until=40.0)
    assert sim.world.future_arrivals() == []


def test_omniscient_mode_allows_future_arrivals():
    _, sim = sim_at_first_arrival("omniscient")
    assert [f.pid for f in sim.world.future_arrivals()] == [3, 2]


def test_omniscient_returns_full_record_for_any_patient():
    inst, sim = sim_at_first_arrival("omniscient")
    for record in inst.patients:
        assert sim.world.omniscient(record.pid) == record


def assert_no_hidden(view):
    for name in HIDDEN_ATTRS:
        assert not hasattr(view, name), name


def test_views_never_expose_hidden_fields():
    inst = make_instance(three_patients())
    checked = []

    def inspect(world, notices):
        for v in world.patients():
            assert_no_hidden(v)
            checked.append(v.pid)
            for p in v.path:
                assert_no_hidden(p)
                if p.state != "done":
                    assert not hasattr(p, "duration")
            if v.current_task is not None:
                assert_no_hidden(v.current_task)
                assert not hasattr(v.current_task, "duration")
                assert not hasattr(v.current_task, "end")
        for t in world.ready_tasks():
            assert_no_hidden(t)
            assert not hasattr(t, "duration")
        for r in world.in_progress():
            assert_no_hidden(r)
            assert not hasattr(r, "duration")
            assert not hasattr(r, "end")

    run(inst, StubTriage(), GreedyPolicy(before=inspect), mode="online")
    assert checked


def test_future_arrival_view_does_not_expose_hidden_fields():
    _, sim = sim_at_first_arrival("observed")
    for f in sim.world.future_arrivals():
        assert_no_hidden(f)
        for p in f.path:
            assert_no_hidden(p)
            assert not hasattr(p, "duration")


def test_path_and_task_views_show_catalog_expected_not_actual():
    inst = make_instance(three_patients())
    seen = {}

    def inspect(world, notices):
        for t in world.ready_tasks():
            seen[(t.pid, t.tid)] = t.expected
        for v in world.patients():
            for p in v.path:
                seen[(v.pid, "path", p.tid)] = p.expected

    run(inst, StubTriage(), GreedyPolicy(before=inspect))
    assert seen[(1, "exam")] == 10.0
    assert seen[(1, "p2")] == 15.0
    assert seen[(1, "path", "p1")] == 5.0
    assert seen[(1, "path", "p2")] == 15.0
