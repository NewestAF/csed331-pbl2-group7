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

See [docs/contract.md](docs/contract.md) for the full contract: what a policy can see and do, and how the simulator behaves.

## Status

Simulator core is implemented and covered by the contract tests. Not yet implemented: instance generator with mock data, JSON instance input/output, harm (loss) computation. Triage rules and scheduling policies are written by their owners, not in this package.
