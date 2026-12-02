from ersim import Simulator, run
from ersim.model import Observation
from ersim.notices import NoticeKind

from conftest import (
    GreedyPolicy,
    StubTriage,
    drive,
    expected_observation,
    make_instance,
    make_patient,
    make_stage,
    only_tids,
)

NOISE = {"hr": 5.0, "temp": 0.4, "sbp": 7.0}


def constant_triage(**kwargs):
    return StubTriage(fn=lambda obs: 3, **kwargs)


def triage_observation(record, **instance_kwargs):
    sim = Simulator(make_instance(record, **instance_kwargs), constant_triage())
    drive(sim, GreedyPolicy(allow=only_tids("triage")), until=6.0)
    view = sim.world.patient(record.pid)
    assert view.observed_at == 6.0
    return view.observation


def test_observation_adds_offset_and_bias_without_noise():
    record = make_patient(
        stages=(make_stage(3, sbp=118, hr=80, rr=16, spo2=97, temp=36.6, pain=4),),
        offset={"sbp": 2.0, "temp": 0.5}, bias={"hr": -3.0, "pain": 1.0},
    )
    assert triage_observation(record) == Observation(
        chief_complaint="general_weakness", age=50, pain_score=5, avpu="A",
        sbp=120, hr=77, rr=16, spo2=97, temp=37.1)


def test_observation_rounds_half_up():
    record = make_patient(
        stages=(make_stage(3, sbp=120.5, hr=80.5, rr=15.5, spo2=96.5, temp=36.25, pain=2.5),),
    )
    obs = triage_observation(record)
    assert (obs.sbp, obs.hr, obs.rr, obs.spo2, obs.temp, obs.pain_score) == (121, 81, 16, 97, 36.3, 3)


def test_observation_integer_fields_are_ints():
    record = make_patient(stages=(make_stage(3, sbp=120.4, hr=80.2, rr=15.9, spo2=96.1, pain=2.2),))
    obs = triage_observation(record)
    for value in (obs.sbp, obs.hr, obs.rr, obs.spo2, obs.pain_score):
        assert isinstance(value, int)
    assert (obs.sbp, obs.hr, obs.rr, obs.spo2, obs.pain_score) == (120, 80, 16, 96, 2)


def test_observation_clamps_high_values():
    record = make_patient(stages=(make_stage(3, sbp=300, hr=250, rr=60, spo2=105, temp=45.0, pain=12),))
    obs = triage_observation(record)
    assert (obs.sbp, obs.hr, obs.rr, obs.spo2, obs.temp, obs.pain_score) == (240, 220, 50, 100, 42.0, 10)


def test_offset_and_bias_apply_before_clamping():
    record = make_patient(stages=(make_stage(3, spo2=98),), offset={"spo2": 3.0}, bias={"spo2": 1.0})
    assert triage_observation(record).spo2 == 100


def test_pain_is_zero_when_avpu_is_p():
    record = make_patient(stages=(make_stage(3, avpu="P", pain=8),))
    obs = triage_observation(record)
    assert obs.avpu == "P"
    assert obs.pain_score == 0


def test_chief_complaint_and_age_come_from_record():
    record = make_patient(chief_complaint="cardiac_chest_pain", age=71)
    obs = triage_observation(record)
    assert (obs.chief_complaint, obs.age) == ("cardiac_chest_pain", 71)


def test_triage_observation_with_noise_matches_formula_with_k0():
    record = make_patient(pid=5)
    obs = triage_observation(record, seed=7, obs_noise=NOISE)
    assert obs == expected_observation(record, 0, 0, seed=7, obs_noise=NOISE)


def test_fields_without_noise_entry_are_noise_free():
    record = make_patient(pid=5, stages=(make_stage(3, rr=17, spo2=95, pain=4),))
    obs = triage_observation(record, seed=7, obs_noise={"hr": 9.0})
    assert (obs.rr, obs.spo2, obs.pain_score, obs.sbp, obs.temp) == (17, 95, 4, 120, 36.5)


def observations_by_time(record, until, seed, noise, triage, policy):
    sim = Simulator(make_instance(record, seed=seed, obs_noise=noise), triage)
    store = {}

    def before(world, notices):
        if any(v.pid == record.pid for v in world.patients()):
            v = world.patient(record.pid)
            if v.observed_at is not None:
                store[v.observed_at] = v.observation

    policy.before = before
    drive(sim, policy, until=until)
    return store


def test_observation_index_increments_on_each_retriage():
    record = make_patient(pid=2)
    triage = constant_triage(intervals={1: 0, 2: 0, 3: 10.0, 4: 0, 5: 0})
    policy = GreedyPolicy(allow=only_tids("triage", "retriage"))
    obs = observations_by_time(record, 32.0, 7, NOISE, triage, policy)
    assert obs[6.0] == expected_observation(record, 0, 0, seed=7, obs_noise=NOISE)
    assert obs[19.0] == expected_observation(record, 0, 1, seed=7, obs_noise=NOISE)
    assert obs[32.0] == expected_observation(record, 0, 2, seed=7, obs_noise=NOISE)


def test_direct_escalation_takes_an_observation():
    record = make_patient(pid=3, stages=(make_stage(3), make_stage(1)), deterioration_at=(2.0,))
    policy = GreedyPolicy(allow=only_tids("triage"), wakeups=[10.0])
    obs = observations_by_time(record, 10.0, 4, NOISE, constant_triage(), policy)
    assert obs[3.0] == expected_observation(record, 1, 0, seed=4, obs_noise=NOISE)
    assert obs[6.0] == expected_observation(record, 1, 1, seed=4, obs_noise=NOISE)


def test_post_exam_deterioration_takes_next_observation():
    record = make_patient(pid=6, stages=(make_stage(3), make_stage(2)), deterioration_at=(10.0,))
    policy = GreedyPolicy(wakeups=[15.0])
    obs = observations_by_time(record, 15.0, 8, NOISE, constant_triage(), policy)
    assert obs[6.0] == expected_observation(record, 0, 0, seed=8, obs_noise=NOISE)
    assert obs[11.0] == expected_observation(record, 1, 1, seed=8, obs_noise=NOISE)


def test_invisible_deterioration_takes_no_observation():
    record = make_patient(pid=6, stages=(make_stage(3), make_stage(2)), deterioration_at=(10.0,))
    triage = constant_triage(intervals={1: 0, 2: 0, 3: 20.0, 4: 0, 5: 0})
    policy = GreedyPolicy(allow=only_tids("triage", "retriage"))
    obs = observations_by_time(record, 29.0, 8, NOISE, triage, policy)
    assert obs[29.0] == expected_observation(record, 1, 1, seed=8, obs_noise=NOISE)


def test_future_arrival_preview_does_not_consume_observation_index():
    record = make_patient(pid=2, arrival=10.0)
    inst = make_instance((make_patient(pid=1, arrival=1.0), record), seed=7, obs_noise=NOISE)
    sim = Simulator(inst, constant_triage(), mode="observed")
    policy = GreedyPolicy(allow=lambda w, t: t.pid == 1 or t.tid == "triage")
    drive(sim, policy, until=1.0)
    preview = {f.pid: f.observation for f in sim.world.future_arrivals()}[2]
    drive(sim, policy, until=15.0)
    assert sim.world.patient(2).observation == preview
    assert preview == expected_observation(record, 0, 0, seed=7, obs_noise=NOISE)


def test_triaged_notice_follows_classify_of_observation():
    record = make_patient(stages=(make_stage(3, hr=130),))
    triage = StubTriage(fn=lambda obs: 2 if obs.hr >= 120 else 4)
    result = run(make_instance(record), triage, GreedyPolicy())
    triaged = [n for n in result.notices if n.kind == NoticeKind.TRIAGED]
    assert [n.data["acuity"] for n in triaged] == [2]
    assert triage.classified[0].hr == 130
