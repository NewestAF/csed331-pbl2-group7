# Contributing

## Workflow

`main` is protected. Every change goes through a pull request.

1. Update `main` and create a branch from it: `git switch main && git pull && git switch -c feat/ktas-triage`.
   Branch names: `<type>/<short-description>`, with the same types as commit messages.
2. Commit with [Conventional Commits](https://www.conventionalcommits.org/) prefixes, in English: `feat: add KTAS triage rule`, `fix: ...`, `test: ...`, `docs: ...`, `refactor: ...`, `chore: ...`.
3. Run the tests locally: `.venv/bin/python -m pytest` (Windows CPython: `.venv\Scripts\python -m pytest`).
4. Push the branch and open a pull request to `main`. Use a Conventional Commits title.
5. Merge after the `tests` check passes and at least one teammate approves. Delete the branch after merging.

After a pull request is merged, start new work from an updated `main` on a new branch. Do not keep pushing to a merged branch.

## Where code goes

| What | Where |
| --- | --- |
| Triage rules | `src/ersim/triage/<name>.py`, implementing `ersim.triage.TriageRule` |
| Scheduling policies | `src/ersim/policies/<name>.py`, implementing `ersim.policies.Policy` |
| Tests for them | `tests/triage/test_<name>.py`, `tests/policies/test_<name>.py` |
| Scenario data | `data/` |

A triage rule or policy may only use what [docs/contract.md](docs/contract.md) exposes (`Observation`, `World`, notices and views). Do not read `PatientRecord` fields or `Instance.harm` from a policy, and do not infer hidden diseases from task names.

## Changing the simulator

The simulator core, the generator, the harm computation and their contracts (`src/ersim/*.py`, `docs/contract.md`, `docs/generator.md`, `docs/harm.md`) are shared by everyone. Changes to them need a review from the simulator owner (@NewestAF). If you need something the contract does not offer, open an issue first.
