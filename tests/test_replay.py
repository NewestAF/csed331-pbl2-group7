import json
from pathlib import Path

import pytest

from ersim import run
from ersim.evaluation.experiment import Algorithm
from ersim.generator import GeneratorConfig, generate, load_spec
from ersim.harm import compute_harm
from ersim.replay import Window, build_replay, order_queue, pick_highlights, record, write_page
from ersim.replay.data import _moves, harm_at, time_map
from ersim.triage.otas import OTASTriage

SPEC = Path(__file__).resolve().parent.parent / "data" / "spec.json"
ALGORITHMS = [
    Algorithm("greedy", "greedy"),
    Algorithm("S2", "mlq"),
    Algorithm("S3", "rolling_mh"),
    Algorithm("S1", "offline", "observed", {"iters": 5}),
]


@pytest.fixture(scope="module")
def instance():
    return generate(load_spec(SPEC), GeneratorConfig(seed=3, horizon=240.0, rate_scale=1.6))


def test_order_queue_follows_ranking_then_ready_order():
    ready = [(1, "exam"), (2, "triage"), (3, "exam")]
    assert order_queue(ready, [(3, "exam"), (9, "ct"), (1, "exam")]) == [
        (3, "exam"), (1, "exam"), (2, "triage")]
    assert order_queue(ready, None) == ready


def test_moves_counts_pushed_back_and_jumped():
    prev = (("a",), ("b",), ("c",))
    cur = (("c",), ("new",), ("a",), ("b",))
    moves = _moves(prev, cur)
    assert moves[("c",)] == (0, 2)
    assert moves[("new",)] == (0, 2)
    assert moves[("a",)] == (2, 0)


@pytest.mark.parametrize("algorithm", ALGORITHMS, ids=lambda a: a.name)
def test_recording_does_not_change_the_run(instance, algorithm):
    triage = OTASTriage()
    expected = run(instance, triage, algorithm.make_policy(triage), mode=algorithm.mode)
    triage = OTASTriage()
    result, snapshots = record(instance, triage, algorithm.make_policy(triage), algorithm.mode)
    assert result.to_dict() == expected.to_dict()
    assert [s.time for s in snapshots] == result.epochs


@pytest.mark.parametrize("algorithm", ALGORITHMS[1:], ids=lambda a: a.name)
def test_policies_rank_every_waiting_task(instance, algorithm):
    triage = OTASTriage()
    policy = algorithm.make_policy(triage)
    _, snapshots = record(instance, triage, policy, algorithm.mode)
    assert any(len(s.queue) > 1 for s in snapshots)
    assert all(len(set(s.queue)) == len(s.queue) for s in snapshots)


@pytest.mark.parametrize("algorithm", ALGORITHMS[:3], ids=lambda a: a.name)
def test_snapshots_place_each_task_once(instance, algorithm):
    triage = OTASTriage()
    result, snapshots = record(instance, triage, algorithm.make_policy(triage), algorithm.mode)
    starts = {(e.pid, e.tid, e.start) for e in result.task_log}
    assert any(s.held for s in snapshots)
    for s in snapshots:
        keys = [*s.queue, *s.held, *s.running]
        assert len(keys) == len(set(keys))
        assert not {pid for pid, _ in s.queue} & {pid for pid, _ in s.running}
        for pid, tid in s.running:
            assert any(p == pid and t == tid and start <= s.time for p, t, start in starts)


def test_harm_at_end_matches_compute_harm(instance):
    triage = OTASTriage()
    result = run(instance, triage, ALGORITHMS[1].make_policy(triage))
    harm = compute_harm(instance, result)
    for pid, value in harm.items():
        assert harm_at(instance, result, pid, result.end_time + 1.0) == pytest.approx(value)
        assert harm_at(instance, result, pid, result.patients[pid].arrival) == 0.0


def test_time_map_slows_down_inside_slow_intervals():
    fast = time_map(Window(0.0, 60.0), [])
    slow = time_map(Window(0.0, 60.0), [(10.0, 20.0)])
    assert fast[-1] == slow[-1] == 60.0
    assert len(slow) > len(fast)
    assert all(a <= b for a, b in zip(slow, slow[1:]))


def test_page_embeds_replay_data(instance, tmp_path):
    window = Window(60.0, 180.0)
    runs = []
    for algorithm in ALGORITHMS[1:3]:
        triage = OTASTriage()
        result, snapshots = record(instance, triage, algorithm.make_policy(triage), algorithm.mode)
        runs.append((result, snapshots, compute_harm(instance, result)))
    highlights = pick_highlights(instance, [r[2] for r in runs], window, 2)
    assert len(highlights) == 2
    result, snapshots, _ = runs[0]
    replay = build_replay(instance, result, snapshots, window=window, highlights=highlights,
                          title="S2 </script>", subtitle="test")
    assert len(replay["total"]) == 121
    assert all(str(pid) in json.loads(json.dumps(replay))["patients"] for pid in highlights)
    assert all(window.start <= c[0] <= window.end for c in replay["captions"])
    page = write_page(replay, tmp_path / "S2.html").read_text(encoding="utf-8")
    data = page.split('<script id="data" type="application/json">')[1].split("</script>")[0]
    assert json.loads(data)["title"] == "S2 </script>"
