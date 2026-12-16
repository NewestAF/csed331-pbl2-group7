import csv
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from ersim.evaluation import experiment
from ersim.evaluation.experiment import run_experiment
from ersim.generator import load_spec
from ersim.io import load_instance

ROOT = Path(__file__).resolve().parents[1]


def config():
    return {"spec": "spec.json", "seeds": [1, 2], "baseline": "greedy",
            "bootstrap_samples": 100, "bootstrap_seed": 4,
            "scenarios": [{"name": "normal", "generator": {"horizon": 60}}],
            "algorithms": [{"name": "greedy", "policy": "greedy"},
                           {"name": "S2", "policy": "mlq"},
                           {"name": "offline", "policy": "offline", "mode": "observed",
                            "settings": {"iters": 0}},
                           {"name": "S3", "policy": "rolling_mh", "mode": "online",
                            "settings": {"interval": 30.0, "late": "backfill"}}]}


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def test_bundle_preserves_identical_instances_and_can_be_reproduced(tmp_path):
    spec = load_spec(ROOT / "data/spec.json")
    first, second = tmp_path / "first", tmp_path / "second"
    settings = config()
    original_generate = experiment.generate
    generated = []

    def track_generation(spec, config):
        instance = original_generate(spec, config)
        generated.append(instance)
        return instance

    from unittest.mock import patch
    with patch.object(experiment, "generate", track_generation):
        run_experiment(spec, settings, first)
    assert len(generated) == 2  # one per day, not per algorithm
    assert load_instance(first / "instances/0-1.json") == generated[0]
    runs = read_csv(first / "runs.csv")
    assert len(runs) == 8
    assert all(r["status"] == "ok" for r in runs)
    assert len({r["instance_file"] for r in runs if r["seed"] == "1"}) == 1
    assert all((first / r["result_file"]).is_file() for r in runs)
    saved = json.loads((first / "experiment.json").read_text())
    run_experiment(load_spec(first / saved["spec"]), saved, second)
    for name in ("patients.csv", "subgroups.csv", "harm.svg", "paired-harm.svg"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    summaries = [read_csv(directory / "summary.csv") for directory in (first, second)]
    for rows in summaries:
        for row in rows:
            row.pop("runtime_seconds")
    assert summaries[0] == summaries[1]
    metadata = json.loads((first / "metadata.json").read_text())
    assert len(metadata["source_sha256"]) == 64
    assert saved["spec"] == "spec.json"


@pytest.mark.parametrize("late", ["backfill", "append"])
def test_rolling_mh_is_scored_and_compared_with_online_baseline(tmp_path, late):
    settings = config()
    settings["scenarios"][0]["generator"]["horizon"] = 360
    settings["algorithms"] = [settings["algorithms"][0], settings["algorithms"][-1]]
    settings["algorithms"][-1]["settings"]["late"] = late
    rows = run_experiment(load_spec(ROOT / "data/spec.json"), settings, tmp_path)
    candidate = next(r for r in rows if r["algorithm"] == "S3")
    assert candidate["successful_runs"] == 2
    assert candidate["eligible"] is True
    assert candidate["rank"] is not None
    assert candidate["mean_harm"] is not None
    assert candidate["same_information"] is True
    assert candidate["comparison_complete"] is True
    assert candidate["paired_days"] == 2
    assert candidate["difference_ci_low"] is not None


def test_failed_runs_are_saved_and_never_ranked(tmp_path, monkeypatch):
    spec = load_spec(ROOT / "data/spec.json")
    settings = config()
    settings["algorithms"] = settings["algorithms"][:2]
    original_make = experiment.Algorithm.make_policy

    class Broken:
        wake_on = None

        def step(self, world, notices):
            raise RuntimeError("deliberate policy failure")

    def make(self, triage):
        return Broken() if self.name == "S2" else original_make(self, triage)

    monkeypatch.setattr(experiment.Algorithm, "make_policy", make)
    rows = run_experiment(spec, settings, tmp_path)
    broken = next(r for r in rows if r["algorithm"] == "S2")
    assert broken["failed_runs"] == 2
    assert broken["rank"] is None
    assert broken["mean_harm"] is None
    assert "deliberate policy failure" in (tmp_path / "report.html").read_text()
    assert {r["algorithm"] for r in read_csv(tmp_path / "patients.csv")} == {"greedy"}


def test_max_epochs_stops_a_policy_that_keeps_requesting_wakeups(tmp_path, monkeypatch):
    settings = config()
    settings["algorithms"] = settings["algorithms"][:1]
    settings["max_epochs"] = 5

    class WakeForever:
        wake_on = None

        def step(self, world, notices):
            world.request_wakeup(world.now() + 1)

    monkeypatch.setattr(experiment.Algorithm, "make_policy", lambda self, triage: WakeForever())
    rows = run_experiment(load_spec(ROOT / "data/spec.json"), settings, tmp_path)
    assert rows[0]["failed_runs"] == 2
    assert "max_epochs exceeded" in (tmp_path / "runs.csv").read_text()


def test_missing_harm_is_a_failure_and_empty_days_are_supported(tmp_path):
    spec = load_spec(ROOT / "data/spec.json")
    for disease in spec["diseases"].values():
        for variant in disease["variants"].values():
            variant.pop("harm", None)
    settings = config()
    settings["algorithms"] = settings["algorithms"][:1]
    rows = run_experiment(spec, settings, tmp_path / "missing")
    assert rows[0]["failed_runs"] == 2
    settings["scenarios"][0]["generator"]["rate_scale"] = 0
    empty = run_experiment(spec, settings, tmp_path / "empty")
    assert empty[0]["failed_runs"] == 0
    assert empty[0]["eligible"] is False
    assert empty[0]["mean_harm"] is None
    assert (tmp_path / "empty/patients.csv").read_text().startswith("scenario,seed,algorithm,mode,pid,harm")


def test_output_is_not_overwritten_and_html_escapes_names(tmp_path):
    settings = config()
    settings["seeds"] = [1]
    settings["scenarios"][0]["name"] = "<script>alert('x')</script>"
    spec = load_spec(ROOT / "data/spec.json")
    run_experiment(spec, settings, tmp_path)
    html = (tmp_path / "report.html").read_text()
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    for name in ("harm.svg", "paired-harm.svg"):
        ET.parse(tmp_path / name)
        assert "&lt;script&gt;" in (tmp_path / name).read_text()
    with pytest.raises(ValueError, match="empty"):
        run_experiment(spec, settings, tmp_path)


@pytest.mark.parametrize("change", [
    {"seeds": [1, 1]}, {"seeds": [True]}, {"bootstrap_samples": 0}, {"max_epochs": 0},
    {"baseline": "missing"}, {"seeds": []},
    {"deadline_tasks": {"missing": "care"}},
    {"deadline_tasks": {"stroke/ischemic": "missing"}},
    {"scenarios": [{"name": "invalid", "generator": {"horizon": 0}}]},
    {"scenarios": [{"name": "invalid", "generator": {"rate_scale": -1}}]},
    {"scenarios": [{"name": "invalid", "generator": {"seed": 1}}]},
    {"algorithms": [{"name": "greedy", "policy": "offline", "mode": "online"}]},
    *({"algorithms": [{"name": "greedy", "policy": "rolling_mh", "mode": "online",
                       "settings": {"interval": interval}}]}
      for interval in (0, -1, float("inf"), float("nan"), True)),
    {"algorithms": [{"name": "greedy", "policy": "rolling_mh", "mode": "observed"}]},
    {"algorithms": [{"name": "greedy", "policy": "rolling_mh", "mode": "online",
                     "settings": {"late": "ignore"}}]},
])
def test_bad_configuration_is_rejected_before_writing(tmp_path, change):
    settings = {**config(), **change}
    with pytest.raises((ValueError, TypeError)):
        run_experiment(load_spec(ROOT / "data/spec.json"), settings, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cli_paths_are_relative_to_manifest_and_failure_exit_status(tmp_path):
    settings = config()
    settings["spec"] = str(ROOT / "data/spec.json")
    settings["seeds"] = [1]
    settings["algorithms"] = settings["algorithms"][:1]
    manifest = tmp_path / "experiment.json"
    manifest.write_text(json.dumps(settings))
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    command = [sys.executable, "-m", "ersim.evaluation", "--config", str(manifest)]
    success = subprocess.run([*command, "--out", str(tmp_path / "success")], cwd=tmp_path,
                             env=env, capture_output=True, text=True, timeout=30)
    assert success.returncode == 0, success.stderr
    assert "report.html" in success.stdout
    settings["max_epochs"] = 1
    manifest.write_text(json.dumps(settings))
    failed = subprocess.run([*command, "--out", str(tmp_path / "failed")], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=30)
    assert failed.returncode == 1
    assert "failed runs" in failed.stdout
