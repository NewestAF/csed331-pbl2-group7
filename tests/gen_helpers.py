from __future__ import annotations

import copy

from ersim.generator import GeneratorConfig, generate, parse_spec


def stage_spec(acuity: int, hr: float) -> dict:
    return {
        "acuity": acuity,
        "vitals": {"avpu": "A", "sbp": 130, "hr": hr, "rr": 18, "spo2": 97, "temp": 36.8, "pain": 6},
    }


def make_variant(**overrides) -> dict:
    variant = {
        "weight": 1.0,
        "stages": [stage_spec(3, 95), stage_spec(2, 110), stage_spec(1, 130)],
        "deterioration": [{"mean": 30.0, "sigma": 0.5}, {"mean": 45.0, "sigma": 0.5}],
        "path": [
            {"tid": "draw", "task_type": "lab", "preds": []},
            {"tid": "scan", "task_type": "ct",
             "preds": [{"pred": "draw", "lag": {"mean": 15.0, "sigma": 0.4}}]},
            {"tid": "treat", "task_type": "lab",
             "preds": [{"pred": "draw", "lag": None}, {"pred": "scan", "lag": None}]},
        ],
        "stabilization": "treat",
        "deadline": {"anchor": "arrival", "minutes": 120.0},
        "complaints": {"typical": ["chest_pain", "dyspnea"], "atypical": ["fatigue"]},
        "atypical_bias": {"hr": -10.0},
    }
    variant.update(copy.deepcopy(overrides))
    return variant


def make_spec(variant: dict | None = None, **overrides) -> dict:
    spec = {
        "catalog": {
            "triage": {"doctors": 0, "nurses": 1, "expected": 5.0, "sigma": 0.3},
            "exam": {"doctors": 1, "nurses": 0, "expected": 10.0, "sigma": 0.4},
            "retriage": {"doctors": 0, "nurses": 1, "expected": 3.0, "sigma": 0.3},
            "lab": {"doctors": 0, "nurses": 1, "expected": 20.0, "sigma": 0.5},
            "ct": {"doctors": 0, "nurses": 0, "expected": 30.0, "sigma": 0.5},
        },
        "roster": {"period": 1440.0, "blocks": [{"start": 0.0, "end": 1440.0, "doctors": 2, "nurses": 3}]},
        "arrivals": {"period": 1440.0, "rates": [6.0]},
        "obs_noise": {"hr": 2.0, "sbp": 4.0},
        "offset_sd": {"hr": 5.0},
        "diseases": {
            "chest": {"weight": 1.0, "age": [40, 80],
                      "variants": {"main": variant if variant is not None else make_variant()}},
        },
    }
    spec.update(copy.deepcopy(overrides))
    return spec


def generate_from(spec: dict, **config):
    return generate(parse_spec(copy.deepcopy(spec)), GeneratorConfig(**config))


def exact(spec: dict, **config):
    config.setdefault("sigma_scale", 0.0)
    config.setdefault("noise_scale", 0.0)
    return generate_from(spec, **config)


def make_harm(**overrides) -> dict:
    harm = {
        "milestones": ["draw", "treat"],
        "segments": [{"grace": 30.0, "slope": 1.0}, {"grace": 20.0, "slope": 2.0}, {"grace": 0.0, "slope": 0.0}],
        "stage_multipliers": [1.0, 1.5, 2.0],
        "window": {"milestone": "draw", "minutes": 60.0, "lump": 5.0},
    }
    harm.update(copy.deepcopy(overrides))
    return harm
