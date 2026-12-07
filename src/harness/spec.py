"""What one run is: the run spec the supervisor writes and the worker reads (spec.json)."""

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

SPEC_FILE = "spec.json"
APPROACHES = ("playwright_baseline", "pure_agent", "agent_with_verification")
STATES = ("clean", "defect")


@dataclass
class RunSpec:
    run_id: str
    scenario_id: str
    approach: str
    defect_state: str
    run_dir: str
    experiment_id: str = "adhoc"
    repeat: int = 1
    scenario_set: str = "scored"            # "scored", "dev" or "demo"
    tester_timeout_s: float = 180.0         # design 6.2: RUN_TIMEOUT_S
    judge_timeout_s: float = 20.0
    facts_timeout_s: float = 20.0
    startup_allowance_s: float = 30.0
    teardown_allowance_s: float = 15.0
    margin_s: float = 10.0
    headless: bool = True
    demo: bool = False                      # slowed down and explained on screen; never in a benchmark
    # agent approaches only; None means: take it from the settings (src/config.py)
    model: str | None = None
    observation_mode: str | None = None
    max_agent_retries: int | None = None    # pure_agent always uses 0
    agent_max_steps: int | None = None
    llm_max_tokens: int | None = None       # longest answer the model may give; None: the client's 600
    fake_llm: str | None = None             # path to a scripted reply file instead of the real model
    test_hooks: dict = field(default_factory=dict)   # only used by the harness tests

    def __post_init__(self):
        if self.approach not in APPROACHES:
            raise ValueError(f"unknown approach {self.approach!r}")
        if self.defect_state not in STATES:
            raise ValueError(f"defect_state must be one of {STATES}")

    def hard_limit_s(self) -> float:
        """After this long the supervisor kills the worker, whatever it is doing."""
        return (self.startup_allowance_s + self.tester_timeout_s + self.judge_timeout_s
                + self.facts_timeout_s + self.teardown_allowance_s + self.margin_s)

    def save(self) -> None:
        path = Path(self.run_dir)
        path.mkdir(parents=True, exist_ok=True)
        (path / SPEC_FILE).write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, run_dir: Path | str) -> "RunSpec":
        data = json.loads((Path(run_dir) / SPEC_FILE).read_text(encoding="utf-8"))
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})
