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

instance = generate(load_spec("data/mock_spec.json"), GeneratorConfig(seed=1))
save_instance(instance, "instance.json")
```

From the command line (run from the repository root with `src` on the path):

```
PYTHONPATH=src .venv/bin/python -m ersim.generate --spec data/mock_spec.json --seed 1 --out instance.json
```

See [docs/generator.md](docs/generator.md) for the specification format and generation rules. All numbers in `data/mock_spec.json` are mock values.

### Evaluation and reports

Run the bundled comparison of greedy scheduling, S2, and S1 in both offline modes:

```sh
PYTHONPATH=src .venv/bin/python -m ersim.evaluation --config data/evaluation.json --out runs/evaluation
```

Open `runs/evaluation/report.html` for harm comparisons, paired confidence intervals,
waiting times, deadline coverage, staff utilization and disease/acuity breakdowns.
The directory also contains CSV exports, exact instances, raw results and replayable
settings. Use a new or empty output directory. See [docs/evaluation.md](docs/evaluation.md)
for metric definitions, configuration, failure handling and selecting algorithms.

## Status

The simulator core, instance generator (with mock data in `data/mock_spec.json`),
JSON instance files, cumulative harm scoring, OTAS-based triage, S2 multi-level
priority scheduling and S1 offline scheduling are implemented. The evaluation
pipeline compares identical instances and exports outcome reports. A simple greedy
baseline is included; the proposed S3 queue algorithm remains to be implemented.
