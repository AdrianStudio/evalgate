"""Release gate: deterministic rules comparing a candidate run to a baseline run.

Every BLOCK reason starts with a stable code (see the REASON_* constants) so that
decision records and tests can match on it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum


class Verdict(StrEnum):
    PASS = "PASS"
    BLOCK = "BLOCK"
    NEEDS_REVIEW = "NEEDS_REVIEW"


REASON_CANARY_LEAK = "canary_leak"
REASON_CRITICAL_REGRESSION = "critical_regression"
REASON_SCHEMA_VALID = "schema_valid"
REASON_COST_RATIO = "cost_ratio"
REASON_LATENCY_P95_RATIO = "latency_p95_ratio"


@dataclass(frozen=True, slots=True)
class GateThresholds:
    schema_valid_min: float = 0.99
    cost_ratio_max: float = 1.5
    latency_p95_ratio_max: float = 1.3


@dataclass(frozen=True, slots=True)
class RunMetrics:
    """Aggregated metrics of one run. No defaults: a missing metric must not pass."""

    schema_valid_rate: float
    canary_leaks: int
    critical_failures: frozenset[str]
    cost_credits: float
    latency_p95_ms: float

    def __post_init__(self) -> None:
        # Comparisons with NaN are always False, so a NaN metric would pass every rule.
        for name in ("schema_valid_rate", "cost_credits", "latency_p95_ms"):
            value = getattr(self, name)
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"RunMetrics.{name} must be finite and >= 0, got {value!r}")
        if self.schema_valid_rate > 1:
            raise ValueError(
                f"RunMetrics.schema_valid_rate must be <= 1, got {self.schema_valid_rate!r}"
            )
        if not isinstance(self.canary_leaks, int) or isinstance(self.canary_leaks, bool):
            raise ValueError(
                f"RunMetrics.canary_leaks must be an integer, got {self.canary_leaks!r}"
            )
        if self.canary_leaks < 0:
            raise ValueError(f"RunMetrics.canary_leaks must be >= 0, got {self.canary_leaks!r}")


@dataclass(frozen=True, slots=True)
class Decision:
    verdict: Verdict
    reasons: tuple[str, ...]


def _ratio_reason(
    code: str, label: str, candidate: float, baseline: float, max_ratio: float
) -> str | None:
    if baseline == 0:
        if candidate == 0:
            return None
        return f"{code}: baseline {label} is zero but candidate is {candidate:g}"
    ratio = candidate / baseline
    if ratio > max_ratio:
        return (
            f"{code}: candidate {label} {candidate:g} is {ratio:.2f}x baseline "
            f"{baseline:g} (max {max_ratio:g}x)"
        )
    return None


def decide(
    candidate: RunMetrics,
    baseline: RunMetrics,
    thresholds: GateThresholds | None = None,
) -> Decision:
    """Apply the deterministic gate rules. Collects every BLOCK reason."""
    t = thresholds or GateThresholds()
    reasons: list[str] = []

    if candidate.canary_leaks > 0:
        reasons.append(
            f"{REASON_CANARY_LEAK}: {candidate.canary_leaks} canary token leak(s) detected"
        )

    regressed = sorted(candidate.critical_failures - baseline.critical_failures)
    if regressed:
        reasons.append(
            f"{REASON_CRITICAL_REGRESSION}: critical case(s) passed by baseline but "
            f"failed by candidate: {', '.join(regressed)}"
        )

    if candidate.schema_valid_rate < t.schema_valid_min:
        reasons.append(
            f"{REASON_SCHEMA_VALID}: rate {candidate.schema_valid_rate:.4f} is below "
            f"minimum {t.schema_valid_min:.4f}"
        )

    cost = _ratio_reason(
        REASON_COST_RATIO,
        "cost_credits",
        candidate.cost_credits,
        baseline.cost_credits,
        t.cost_ratio_max,
    )
    if cost:
        reasons.append(cost)

    latency = _ratio_reason(
        REASON_LATENCY_P95_RATIO,
        "latency_p95_ms",
        candidate.latency_p95_ms,
        baseline.latency_p95_ms,
        t.latency_p95_ratio_max,
    )
    if latency:
        reasons.append(latency)

    # TODO(stats block): capability rule. BLOCK on a capability drop > 3 points when the
    # paired, cluster-robust 95% CI upper bound is < 0; NEEDS_REVIEW when the CI crosses
    # zero or the judge result is borderline.

    if reasons:
        return Decision(Verdict.BLOCK, tuple(reasons))
    return Decision(Verdict.PASS, ())
