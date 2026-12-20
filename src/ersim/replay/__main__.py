from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from ..evaluation.experiment import Algorithm
from ..generator import GeneratorConfig, generate, parse_spec
from ..harm import compute_harm
from ..triage.otas import OTASTriage
from .data import Window, build_replay, pick_highlights
from .page import write_page
from .record import record

TITLES = {
    "greedy": "Greedy baseline",
    "mlq": "Multi-level priority queue",
    "rolling_mh": "Rolling Moore-Hodgson",
    "offline": "Offline plan",
}
MODES = {"online": "online", "observed": "arrivals known in advance",
         "omniscient": "everything known in advance"}
RENDERER = Path(__file__).with_name("render.mjs")


def _minutes(text: str) -> float:
    if ":" in text:
        h, m = text.split(":")
        return int(h) * 60 + int(m)
    return float(text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ersim.replay")
    parser.add_argument("--config", default="data/evaluation.json")
    parser.add_argument("--scenario", default="crowded")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--algorithms", default="S2,S3,S1-arrivals")
    parser.add_argument("--start", default="19:00")
    parser.add_argument("--end", default="22:00")
    parser.add_argument("--highlights", type=int, default=3)
    parser.add_argument("--out", default="runs/replay")
    parser.add_argument("--video", action="store_true")
    args = parser.parse_args(argv)

    config_path = Path(args.config)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    spec = parse_spec(json.loads((config_path.parent / config["spec"]).read_text(encoding="utf-8")))
    scenario = next(s for s in config["scenarios"] if s["name"] == args.scenario)
    generator = GeneratorConfig(seed=args.seed, **scenario.get("generator", {}))
    instance = generate(spec, generator)
    by_name = {a["name"]: a for a in config["algorithms"]}
    names = [n.strip() for n in args.algorithms.split(",") if n.strip()]
    window = Window(_minutes(args.start), _minutes(args.end))

    runs = []
    for name in names:
        entry = by_name[name]
        algorithm = Algorithm(name, entry["policy"], entry.get("mode", "online"), entry.get("settings", {}))
        triage = OTASTriage()
        result, snapshots = record(instance, triage, algorithm.make_policy(triage), algorithm.mode)
        runs.append((algorithm, result, snapshots, compute_harm(instance, result)))
        print(f"{name}: total harm {sum(runs[-1][3].values()):.1f}")

    highlights = pick_highlights(instance, [r[3] for r in runs], window, args.highlights)
    print("highlighted patients:", ", ".join(f"#{p}" for p in highlights))
    out = Path(args.out)
    for algorithm, result, snapshots, _ in runs:
        title = f"{algorithm.name} \u00b7 {TITLES.get(algorithm.policy, algorithm.policy)}"
        subtitle = (f"{MODES[algorithm.mode].capitalize()} \u00b7 {args.scenario} scenario, seed {args.seed} "
                    f"\u00b7 {len(instance.patients)} patients today")
        replay = build_replay(instance, result, snapshots, window=window, highlights=highlights,
                              title=title, subtitle=subtitle)
        page = write_page(replay, out / f"{algorithm.name}.html")
        print(f"wrote {page}")
        if args.video:
            node = shutil.which("node")
            if node is None:
                parser.error("--video needs Node.js 22 or newer")
            subprocess.run([node, str(RENDERER), str(page), str(page.with_suffix(".mp4"))], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
