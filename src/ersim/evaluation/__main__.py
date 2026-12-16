from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..generator import load_spec
from .experiment import run_experiment


def _progress(row: dict) -> None:
    print(f"{row['scenario']} seed={row['seed']} {row['algorithm']} ({row['mode']}): "
          f"{row['status']} [{row['runtime_seconds']:.2f}s]", flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ersim.evaluation")
    parser.add_argument("--config", required=True, type=Path,
                        help="experiment JSON; its spec path is relative to this file")
    parser.add_argument("--out", required=True, type=Path, help="new or empty output directory")
    args = parser.parse_args(argv)
    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        spec = load_spec(args.config.parent / config["spec"])
        summary = run_experiment(spec, config, args.out, progress=_progress)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))
    print(f"Report: {args.out / 'report.html'}")
    failures = sum(row["failed_runs"] for row in summary)
    if failures:
        print(f"{failures} failed runs recorded; affected candidates are not ranked.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
