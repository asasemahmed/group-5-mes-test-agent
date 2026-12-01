"""The oracle's verdict from a facts snapshot (design section 6.5).

INCONCLUSIVE  a source could not be read
FAIL          at least one check failed; the counting claim is chosen by CLAIM_PRIORITY
PASS          every check held
"""

from dataclasses import dataclass, field

from src.claims import choose_claim
from src.oracle.facts import Facts
from src.oracle.rules import CheckResult, run_checks


@dataclass
class OracleResult:
    verdict: str
    claim: dict | None = None
    checks: list[CheckResult] = field(default_factory=list)
    reason: str = ""

    @property
    def failed(self) -> list[CheckResult]:
        return [c for c in self.checks if not c.passed]

    def to_dict(self) -> dict:
        return {"verdict": self.verdict, "claim": self.claim, "reason": self.reason,
                "checks": [c.to_dict() for c in self.checks], "failed": [c.id for c in self.failed]}


def evaluate(facts: Facts, scenario) -> OracleResult:
    if not facts.complete:
        reason = "; ".join(f"{source}: {error}" for source, error in sorted(facts.errors.items()))
        return OracleResult("INCONCLUSIVE", reason=f"could not read {reason}")
    if facts.part() is None:
        return OracleResult("INCONCLUSIVE", reason=f"part {facts.part_id} is not in the database")

    checks = run_checks(facts, scenario)
    failed = [c for c in checks if not c.passed]
    if not failed:
        return OracleResult("PASS", checks=checks)
    return OracleResult("FAIL", claim=choose_claim([c.claim for c in failed]), checks=checks,
                        reason="; ".join(f"{c.id}: {c.detail}" for c in failed))
