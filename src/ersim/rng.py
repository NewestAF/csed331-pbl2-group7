from __future__ import annotations

import hashlib
import math
import random


def _rng(seed: int, *key: object) -> random.Random:
    text = "|".join([str(seed), *map(str, key)])
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def counter_uniform(seed: int, *key: object) -> float:
    return _rng(seed, *key).random()


def counter_gauss(seed: int, *key: object) -> float:
    return _rng(seed, *key).gauss(0.0, 1.0)


def lognormal_factor(seed: int, sigma: float, *key: object) -> float:
    if sigma <= 0:
        return 1.0
    return math.exp(sigma * counter_gauss(seed, *key) - sigma * sigma / 2.0)
