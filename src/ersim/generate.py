from __future__ import annotations

import argparse

from .generator import GeneratorConfig, generate, load_spec
from .io import save_instance


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ersim.generate")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", required=True)
    parser.add_argument("--horizon", type=float, default=1440.0)
    parser.add_argument("--rate-scale", type=float, default=1.0)
    parser.add_argument("--atypical-rate", type=float, default=0.0)
    parser.add_argument("--noise-scale", type=float, default=1.0)
    parser.add_argument("--sigma-scale", type=float, default=1.0)
    args = parser.parse_args(argv)
    config = GeneratorConfig(
        seed=args.seed,
        horizon=args.horizon,
        rate_scale=args.rate_scale,
        atypical_rate=args.atypical_rate,
        noise_scale=args.noise_scale,
        sigma_scale=args.sigma_scale,
    )
    save_instance(generate(load_spec(args.spec), config), args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
