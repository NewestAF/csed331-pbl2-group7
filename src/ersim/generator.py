from __future__ import annotations

import json
import math
from dataclasses import dataclass

from .model import (
    Deadline,
    Edge,
    HarmCurve,
    HarmSegment,
    HarmWindow,
    Instance,
    PathTask,
    PatientHarm,
    PatientRecord,
    Shift,
    Stage,
    StaffMember,
    TaskType,
    Vitals,
)
from .rng import _rng

COMMON_TASKS = ("triage", "exam", "retriage")
NOISE_FIELDS = ("sbp", "hr", "rr", "spo2", "temp", "pain")


@dataclass(frozen=True)
class GeneratorConfig:
    seed: int = 0
    horizon: float = 1440.0
    rate_scale: float = 1.0
    atypical_rate: float = 0.0
    noise_scale: float = 1.0
    sigma_scale: float = 1.0
    roster_until: float | None = None


def load_spec(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return parse_spec(json.load(f))


def parse_spec(spec: dict) -> dict:
    catalog = spec["catalog"]
    missing = [t for t in COMMON_TASKS if t not in catalog]
    if missing:
        raise ValueError(f"catalog is missing common task types: {missing}")
    diseases = spec["diseases"]
    _check_weights("diseases", [d["weight"] for d in diseases.values()])
    for dname, disease in diseases.items():
        variants = disease["variants"]
        _check_weights(f"variants of {dname}", [v["weight"] for v in variants.values()])
        for vname, variant in variants.items():
            _check_variant(f"{dname}/{vname}", variant, catalog)
    return spec


def _check_weights(where: str, weights: list[float]) -> None:
    if any(w < 0 for w in weights):
        raise ValueError(f"negative weight in {where}")
    if not weights or sum(weights) <= 0:
        raise ValueError(f"all weights are zero in {where}")


def _check_variant(where: str, variant: dict, catalog: dict) -> None:
    tids: list[str] = []
    for task in variant["path"]:
        tid = task["tid"]
        if task["task_type"] not in catalog:
            raise ValueError(f"{where}: unknown task type {task['task_type']!r}")
        if tid in COMMON_TASKS:
            raise ValueError(f"{where}: reserved tid {tid!r}")
        if tid in tids:
            raise ValueError(f"{where}: duplicate tid {tid!r}")
        tids.append(tid)
    graph = {}
    for task in variant["path"]:
        preds = [p["pred"] for p in task.get("preds", [])]
        for p in preds:
            if p not in tids:
                raise ValueError(f"{where}: unknown pred {p!r}")
        graph[task["tid"]] = preds
    if _has_cycle(graph):
        raise ValueError(f"{where}: path has a cycle")
    stab = variant.get("stabilization")
    if stab is not None and stab not in tids:
        raise ValueError(f"{where}: stabilization {stab!r} is not in the path")
    if len(variant.get("deterioration", [])) != len(variant["stages"]) - 1:
        raise ValueError(f"{where}: deterioration must have one entry per transition")
    if not variant["complaints"]["typical"]:
        raise ValueError(f"{where}: typical complaints are empty")
    if variant.get("harm") is not None:
        _check_harm(where, variant["harm"], tids, len(variant["stages"]))


def _check_harm(where: str, harm: dict, tids: list[str], n_stages: int) -> None:
    milestones = harm["milestones"]
    if any(m not in tids for m in milestones):
        raise ValueError(f"{where}: harm milestone is not a path task")
    if len(set(milestones)) != len(milestones):
        raise ValueError(f"{where}: repeated harm milestone")
    if len(harm["segments"]) != len(milestones) + 1:
        raise ValueError(f"{where}: harm needs one more segment than milestones")
    if len(harm["stage_multipliers"]) != n_stages:
        raise ValueError(f"{where}: harm needs one stage multiplier per stage")
    window = harm.get("window")
    values = [x for s in harm["segments"] for x in (s["grace"], s["slope"])]
    values += list(harm["stage_multipliers"])
    if window is not None:
        values.append(window["lump"])
        if window["milestone"] not in milestones:
            raise ValueError(f"{where}: harm window milestone is not a milestone")
    if any(x < 0 for x in values):
        raise ValueError(f"{where}: negative harm parameter")


def _has_cycle(graph: dict[str, list[str]]) -> bool:
    state: dict[str, int] = {}

    def visit(node: str) -> bool:
        state[node] = 1
        for nxt in graph[node]:
            s = state.get(nxt, 0)
            if s == 1 or (s == 0 and visit(nxt)):
                return True
        state[node] = 2
        return False

    return any(state.get(n, 0) == 0 and visit(n) for n in graph)


def _draw(rng, mean: float, sigma: float) -> float:
    if sigma <= 0:
        return float(mean)
    return mean * math.exp(sigma * rng.gauss(0.0, 1.0) - sigma * sigma / 2.0)


def _pick(rng, items: dict) -> str:
    keys = list(items)
    weights = [items[k]["weight"] for k in keys]
    return rng.choices(keys, weights=weights)[0]


def _arrivals(spec: dict, config: GeneratorConfig) -> list[float]:
    period = spec["arrivals"]["period"]
    rates = spec["arrivals"]["rates"]
    width = period / len(rates)
    rng = _rng(config.seed, "arrivals")
    times: list[float] = []
    start = 0.0
    i = 0
    while start < config.horizon:
        end = min(start + width, config.horizon)
        lam = rates[i % len(rates)] * config.rate_scale / 60.0
        if lam > 0:
            t = start
            while True:
                t += rng.expovariate(lam)
                if t >= end:
                    break
                times.append(t)
        i += 1
        start = i * width
    return times


def _patient(spec: dict, config: GeneratorConfig, pid: int, arrival: float):
    rng = _rng(config.seed, "patient", pid)
    catalog = spec["catalog"]
    s = config.sigma_scale
    dname = _pick(rng, spec["diseases"])
    disease = spec["diseases"][dname]
    vname = _pick(rng, disease["variants"])
    variant = disease["variants"][vname]
    age = rng.randint(int(disease["age"][0]), int(disease["age"][1]))
    stages = tuple(Stage(int(x["acuity"]), Vitals(**x["vitals"])) for x in variant["stages"])
    deterioration = []
    total = 0.0
    for d in variant.get("deterioration", []):
        total += _draw(rng, d["mean"], d["sigma"] * s)
        deterioration.append(total)
    exam = catalog["exam"]
    exam_duration = _draw(rng, exam["expected"], exam["sigma"] * s)
    path = []
    for task in variant["path"]:
        tt = catalog[task["task_type"]]
        duration = _draw(rng, tt["expected"], tt["sigma"] * s)
        edges = []
        for p in task.get("preds", []):
            lag = p.get("lag")
            edges.append(Edge(p["pred"], 0.0 if lag is None else _draw(rng, lag["mean"], lag["sigma"] * s)))
        path.append(PathTask(task["tid"], task["task_type"], duration, tuple(edges)))
    complaints = variant["complaints"]
    atypical = bool(complaints.get("atypical")) and rng.random() < config.atypical_rate
    if atypical:
        complaint = rng.choice(complaints["atypical"])
        bias = {k: float(v) for k, v in variant.get("atypical_bias", {}).items()}
    else:
        complaint = rng.choice(complaints["typical"])
        bias = {}
    offset = {}
    for f, sd in spec.get("offset_sd", {}).items():
        if sd:
            offset[f] = sd * config.noise_scale * rng.gauss(0.0, 1.0)
    dl = variant.get("deadline")
    record = PatientRecord(
        pid=pid,
        arrival=arrival,
        chief_complaint=complaint,
        age=age,
        disease=dname,
        variant=vname,
        stages=stages,
        deterioration_at=tuple(deterioration),
        exam_duration=exam_duration,
        path=tuple(path),
        stabilization=variant.get("stabilization"),
        deadline=None if dl is None else Deadline(dl["anchor"], float(dl["minutes"])),
        offset=offset,
        bias=bias,
    )
    harm = variant.get("harm")
    if harm is None:
        return record, None
    sd = spec.get("grace_multiplier", {}).get("sd", 0.0)
    multiplier = 1.0 + abs(sd * rng.gauss(0.0, 1.0)) if sd else 1.0
    return record, PatientHarm(_curve(harm), multiplier)


def _curve(harm: dict) -> HarmCurve:
    window = harm.get("window")
    return HarmCurve(
        milestones=tuple(harm["milestones"]),
        segments=tuple(HarmSegment(float(s["grace"]), float(s["slope"])) for s in harm["segments"]),
        stage_multipliers=tuple(float(m) for m in harm["stage_multipliers"]),
        window=None if window is None else HarmWindow(
            window["milestone"], float(window["minutes"]), float(window["lump"])),
    )


def _roster(spec: dict, until: float) -> tuple[StaffMember, ...]:
    period = spec["roster"]["period"]
    blocks = spec["roster"]["blocks"]
    occurrences = []
    k = 0
    while k * period < until:
        for idx, b in enumerate(blocks):
            start = k * period + b["start"]
            if start < until:
                occurrences.append((start, k, idx, start - b["start"] + b["end"], b))
        k += 1
    occurrences.sort(key=lambda o: (o[0], o[1], o[2]))
    staff = []
    counts = {"doctor": 0, "nurse": 0}
    for start, _, _, end, b in occurrences:
        for role, prefix, n in (("doctor", "D", b["doctors"]), ("nurse", "N", b["nurses"])):
            for _ in range(n):
                counts[role] += 1
                staff.append(StaffMember(f"{prefix}{counts[role]:03d}", role, (Shift(start, end),)))
    return tuple(staff)


def generate(spec: dict, config: GeneratorConfig | None = None) -> Instance:
    config = config or GeneratorConfig()
    arrivals = _arrivals(spec, config)
    drawn = [_patient(spec, config, i + 1, t) for i, t in enumerate(arrivals)]
    patients = tuple(rec for rec, _ in drawn)
    harm = {rec.pid: ph for rec, ph in drawn if ph is not None}
    until = config.horizon + 1440.0 if config.roster_until is None else config.roster_until
    catalog = {
        name: TaskType(name, int(c["doctors"]), int(c["nurses"]), float(c["expected"]))
        for name, c in spec["catalog"].items()
    }
    obs_noise = {f: float(v) * config.noise_scale for f, v in spec.get("obs_noise", {}).items()}
    return Instance(
        catalog=catalog,
        staff=_roster(spec, until),
        patients=patients,
        seed=config.seed,
        obs_noise=obs_noise,
        duration_sigma=spec["catalog"]["triage"]["sigma"] * config.sigma_scale,
        harm=harm,
    )
