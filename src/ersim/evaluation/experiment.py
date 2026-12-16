"""One generated instance per scenario/seed, shared by all algorithm runs."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import time
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
from typing import Callable

from .. import Simulator
from ..generator import GeneratorConfig, generate, parse_spec
from ..io import instance_to_dict
from ..policies.greedy import GreedyPolicy
from ..policies.mlq import MultiLevelPriorityPolicy
from ..policies.offline import OfflinePolicy
from ..policies.rolling_mh import RollingMooreHodgson
from ..triage.otas import OTASTriage
from .metrics import evaluate
from .report import write_report
from .summary import summarize


@dataclass
class Algorithm:
    name: str
    policy: str
    mode: str = "online"
    settings: dict = field(default_factory=dict)

    def make_policy(self, triage):
        if self.policy == "offline" and self.mode in ("observed", "omniscient"):
            return OfflinePolicy(triage, **self.settings)
        if self.mode == "online":
            if self.policy == "greedy":
                if self.settings:
                    raise ValueError("greedy has no settings")
                return GreedyPolicy()
            if self.policy == "mlq":
                return MultiLevelPriorityPolicy(**self.settings)
            if self.policy == "rolling_mh":
                _positive(self.settings.get("interval", 30.0), "rolling_mh interval")
                return RollingMooreHodgson(**self.settings)
        raise ValueError(f"unsupported policy/mode: {self.policy}/{self.mode}")


def _json(path: Path, value, *, sort_keys: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=sort_keys, allow_nan=False) + "\n",
                    encoding="utf-8")


def _positive(value, name, *, integer=False):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not isfinite(value) or value <= 0 or (integer and type(value) is not int)):
        raise ValueError(f"{name} must be a positive {'integer' if integer else 'number'}")


def validate_config(config: dict) -> None:
    """Reject invalid experiments before creating output or starting simulation."""
    seeds = config.get("seeds", [])
    if not seeds or any(type(s) is not int for s in seeds) or len(set(seeds)) != len(seeds):
        raise ValueError("seeds must be a nonempty list of distinct integers")
    for name in ("scenarios", "algorithms"):
        entries = config.get(name, [])
        names = [e.get("name") for e in entries]
        if not names or any(not isinstance(n, str) or not n.strip() for n in names):
            raise ValueError(f"{name} need nonempty names")
        if len(set(names)) != len(names):
            raise ValueError(f"{name} names must be unique")
    if config.get("baseline") not in {a["name"] for a in config["algorithms"]}:
        raise ValueError("baseline must name an algorithm in this experiment")
    _positive(config.get("bootstrap_samples", 2000), "bootstrap_samples", integer=True)
    _positive(config.get("max_epochs", 100000), "max_epochs", integer=True)
    if type(config.get("bootstrap_seed", 0)) is not int:
        raise ValueError("bootstrap_seed must be an integer")
    for scenario in config["scenarios"]:
        options = scenario.get("generator", {})
        if "seed" in options:
            raise ValueError("scenario generator seed belongs in the shared seeds list")
        generator = GeneratorConfig(**options)
        _positive(generator.horizon, "horizon")
        for name in ("rate_scale", "noise_scale", "sigma_scale"):
            value = getattr(generator, name)
            if not isinstance(value, (int, float)) or not 0 <= value < float("inf"):
                raise ValueError(f"{name} must be finite and nonnegative")
        if not 0 <= generator.atypical_rate <= 1:
            raise ValueError("atypical_rate must be between 0 and 1")
        if generator.roster_until is not None:
            _positive(generator.roster_until, "roster_until")
    deadlines = config.get("deadline_tasks", {})
    if not isinstance(deadlines, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                              for k, v in deadlines.items()):
        raise ValueError("deadline_tasks must map disease[/variant] strings to task IDs")
    for item in config["algorithms"]:
        algorithm = Algorithm(**item)
        algorithm.make_policy(OTASTriage())
        if algorithm.policy == "offline":
            _positive(algorithm.settings.get("lookahead", 60.0), "lookahead")
            iterations = algorithm.settings.get("iters", 50)
            if type(iterations) is not int or iterations < 0:
                raise ValueError("offline iters must be a nonnegative integer")
            drift = algorithm.settings.get("replan_drift", 5.0)
            if not isinstance(drift, (int, float)) or not 0 <= drift < float("inf"):
                raise ValueError("replan_drift must be finite and nonnegative")
            if type(algorithm.settings.get("seed", 0)) is not int:
                raise ValueError("offline seed must be an integer")
            retriage = algorithm.settings.get("do_retriage")
            if retriage is not None and type(retriage) is not bool:
                raise ValueError("do_retriage must be null or boolean")


def run_experiment(spec: dict, config: dict, out: str | Path, *,
                   progress: Callable[[dict], None] | None = None) -> list[dict]:
    """Write a complete experiment bundle; return the per-algorithm summaries.

    Simulation/scoring failures are recorded and disqualify the candidate.
    Configuration/generation/output errors raise instead of producing a ranking.
    """
    validate_config(config)
    parse_spec(spec)
    for key, tid in config.get("deadline_tasks", {}).items():
        variants = [variant for disease, data in spec["diseases"].items()
                    for name, variant in data["variants"].items()
                    if key in (disease, f"{disease}/{name}")]
        if not variants:
            raise ValueError(f"unknown disease/variant in deadline_tasks: {key!r}")
        if any(tid not in {t["tid"] for t in v["path"]} for v in variants):
            raise ValueError(f"deadline task {tid!r} is not in every path matched by {key!r}")
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise ValueError("output directory must be empty (existing results are not overwritten)")
    out.mkdir(parents=True, exist_ok=True)
    # Generator draws depend on mapping order (diseases, variants and offsets).
    _json(out / "spec.json", spec, sort_keys=False)
    _json(out / "experiment.json", {**config, "spec": "spec.json"})
    source = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for file in sorted(source.rglob("*.py")):
        digest.update(str(file.relative_to(source)).encode())
        digest.update(file.read_bytes())
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=source, check=True,
                                capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    _json(out / "metadata.json", {"commit": commit, "source_sha256": digest.hexdigest(),
                                  "python": platform.python_version(), "triage": "OTASTriage",
                                  "spec_sha256": hashlib.sha256(
                                      (out / "spec.json").read_bytes()).hexdigest()})
    algorithms = [Algorithm(**a) for a in config["algorithms"]]
    patients, runs = [], []
    for scenario_index, scenario in enumerate(config["scenarios"]):
        for seed in config["seeds"]:
            generator = GeneratorConfig(seed=seed, **scenario.get("generator", {}))
            instance = generate(spec, generator)
            instance_path = f"instances/{scenario_index}-{seed}.json"
            _json(out / instance_path, instance_to_dict(instance))
            for algorithm_index, algorithm in enumerate(algorithms):
                identity = {"scenario": scenario["name"], "seed": seed,
                            "algorithm": algorithm.name, "mode": algorithm.mode}
                row = {**identity, "status": "failed", "error": "",
                       "patient_count": len(instance.patients), "instance_file": instance_path}
                started = time.perf_counter()
                sim = None
                try:
                    triage = OTASTriage()
                    policy = algorithm.make_policy(triage)
                    sim = Simulator(instance, triage, mode=algorithm.mode)
                    for _ in range(config.get("max_epochs", 100000)):
                        notices = sim.next_epoch(getattr(policy, "wake_on", None))
                        if notices is None:
                            break
                        policy.step(sim.world, notices)
                    else:
                        raise RuntimeError("max_epochs exceeded")
                    result = sim.result()
                    evaluation = evaluate(instance, result, horizon=generator.horizon,
                                          deadline_tasks=config.get("deadline_tasks"))
                    row.update(evaluation.summary, status="ok")
                    patients.extend({**identity, **p} for p in evaluation.patients)
                except Exception as error:
                    row["error"] = f"{type(error).__name__}: {error}"
                row["runtime_seconds"] = time.perf_counter() - started
                if sim is not None:
                    result_path = f"results/{scenario_index}-{seed}-{algorithm_index}.json"
                    _json(out / result_path, sim.result().to_dict())
                    row["result_file"] = result_path
                runs.append(row)
                if progress is not None:
                    progress(dict(row))
    summary = summarize(runs, baseline=config["baseline"],
                        samples=config.get("bootstrap_samples", 2000),
                        seed=config.get("bootstrap_seed", 0))
    write_report(out, patients, runs, summary, config)
    return summary
