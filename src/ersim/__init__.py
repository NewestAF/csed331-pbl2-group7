from .result import RunResult
from .sim import Simulator, World


def run(instance, triage, policy, mode: str = "online") -> RunResult:
    sim = Simulator(instance, triage, mode)
    while True:
        notices = sim.next_epoch(getattr(policy, "wake_on", None))
        if notices is None:
            return sim.result()
        policy.step(sim.world, notices)


__all__ = ["RunResult", "Simulator", "World", "run"]
