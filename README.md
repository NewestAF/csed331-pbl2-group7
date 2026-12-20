# ersim

Deterministic discrete-event emergency department simulator for the CSED331 PBL2 project (Patient-Centered ER Scheduling with Dynamic Priority).

The simulator hides the true patient state and exposes only what a real ED would see. Triage rules and scheduling policies plug into it; it records everything needed to evaluate them.

## Setup

```
python -m venv .venv
.venv/bin/python -m pip install pytest
.venv/bin/python -m pytest
```

On Windows with the standard CPython installer the interpreter is `.venv\Scripts\python.exe`.

## Usage

```python
from ersim import run

result = run(instance, triage_rule, policy, mode="online")
print(result.to_dict())
```

- `instance`: an `ersim.model.Instance` (patients, staff roster, task catalog, seed).
- `triage_rule`: object with `classify(obs) -> int` and `retriage_intervals() -> dict[int, float]`.
- `policy`: object with `step(world, notices)` and optionally `wake_on`.

Triage rules go in `src/ersim/triage/` and policies in `src/ersim/policies/` (protocols `ersim.triage.TriageRule` and `ersim.policies.Policy`). See [CONTRIBUTING.md](CONTRIBUTING.md) for the pull request workflow.

See [docs/contract.md](docs/contract.md) for the full contract: what a policy can see and do, and how the simulator behaves.

### Instances

```python
from ersim.generator import GeneratorConfig, generate, load_spec
from ersim.io import load_instance, save_instance

instance = generate(load_spec("data/spec.json"), GeneratorConfig(seed=1))
save_instance(instance, "instance.json")
```

From the command line (run from the repository root with `src` on the path):

```
PYTHONPATH=src .venv/bin/python -m ersim.generate --spec data/spec.json --seed 1 --out instance.json
```

See [docs/generator.md](docs/generator.md) for the specification format and generation rules.

### Evaluation and reports

Run the bundled comparison of greedy scheduling, S2, S3 (rolling Moore-Hodgson),
and S1 in both offline modes:

```sh
PYTHONPATH=src .venv/bin/python -m ersim.evaluation --config data/evaluation.json --out runs/evaluation
```

Open `runs/evaluation/report.html` for harm comparisons, paired confidence intervals,
waiting times, deadline coverage, staff utilization and disease/acuity breakdowns.
The directory also contains CSV exports, exact instances, raw results and replayable
settings. Use a new or empty output directory. See [docs/evaluation.md](docs/evaluation.md)
for metric definitions, configuration, failure handling and selecting algorithms.

### Replay videos

Render one video per policy of the same crowded evening, with the waiting queue in each
policy's order and the staff timeline:

```sh
PYTHONPATH=src .venv/bin/python -m ersim.replay --out runs/replay --video
```

See [docs/replay.md](docs/replay.md) for options and what the video shows.

## Status

Simulator core, instance generator (with data in `data/spec.json`), JSON instance files and the cumulative harm computation (`ersim.harm.compute_harm`, see [docs/harm.md](docs/harm.md)) are implemented and covered by the contract tests. Triage rules and scheduling policies are written by their owners, not in this package.
