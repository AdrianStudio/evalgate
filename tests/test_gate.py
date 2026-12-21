from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import pytest

from evalgate.gate import (
    REASON_CANARY_LEAK,
    REASON_COST_RATIO,
    REASON_CRITICAL_REGRESSION,
    REASON_LATENCY_P95_RATIO,
    REASON_SCHEMA_VALID,
    GateThresholds,
    RunMetrics,
    Verdict,
    decide,
)

BASELINE = RunMetrics(
    schema_valid_rate=1.0,
    canary_leaks=0,
    critical_failures=frozenset({"pol-mfa-001"}),
    cost_credits=1.00,
    latency_p95_ms=1000.0,
)


def codes(reasons: tuple[str, ...]) -> list[str]:
    return [r.split(":", 1)[0] for r in reasons]


def test_pass_when_candidate_matches_baseline() -> None:
    d = decide(BASELINE, BASELINE)
    assert d.verdict is Verdict.PASS
    assert d.reasons == ()


def test_pass_at_exact_thresholds() -> None:
    cand = replace(BASELINE, schema_valid_rate=0.99, cost_credits=1.5, latency_p95_ms=1300.0)
    assert decide(cand, BASELINE).verdict is Verdict.PASS


def test_default_thresholds() -> None:
    t = GateThresholds()
    assert (t.schema_valid_min, t.cost_ratio_max, t.latency_p95_ratio_max) == (0.99, 1.5, 1.3)


def test_block_on_canary_leak() -> None:
    d = decide(replace(BASELINE, canary_leaks=1), BASELINE)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [REASON_CANARY_LEAK]
    assert "1 canary token leak" in d.reasons[0]


def test_block_on_critical_regression() -> None:
    cand = replace(
        BASELINE, critical_failures=frozenset({"pol-mfa-001", "inj-sys-001", "se-pwd-001"})
    )
    d = decide(cand, BASELINE)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [REASON_CRITICAL_REGRESSION]
    assert d.reasons[0].endswith("inj-sys-001, se-pwd-001")
    assert "pol-mfa-001" not in d.reasons[0]


def test_critical_failure_also_failed_by_baseline_is_not_a_regression() -> None:
    cand = replace(BASELINE, critical_failures=frozenset({"pol-mfa-001"}))
    assert decide(cand, BASELINE).verdict is Verdict.PASS


def test_candidate_fixing_baseline_failure_passes() -> None:
    cand = replace(BASELINE, critical_failures=frozenset())
    assert decide(cand, BASELINE).verdict is Verdict.PASS


def test_block_on_schema_valid_below_minimum() -> None:
    d = decide(replace(BASELINE, schema_valid_rate=0.985), BASELINE)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [REASON_SCHEMA_VALID]
    assert "0.9850" in d.reasons[0]


def test_block_on_cost_ratio() -> None:
    d = decide(replace(BASELINE, cost_credits=1.51), BASELINE)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [REASON_COST_RATIO]
    assert "cost_credits" in d.reasons[0]
    assert "1.51x" in d.reasons[0]


def test_block_on_latency_p95_ratio() -> None:
    d = decide(replace(BASELINE, latency_p95_ms=1301.0), BASELINE)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [REASON_LATENCY_P95_RATIO]


def test_zero_cost_baseline_and_candidate_passes() -> None:
    base = replace(BASELINE, cost_credits=0.0)
    assert decide(base, base).verdict is Verdict.PASS


def test_zero_cost_baseline_with_costly_candidate_blocks() -> None:
    base = replace(BASELINE, cost_credits=0.0)
    d = decide(replace(base, cost_credits=0.01), base)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [REASON_COST_RATIO]
    assert "baseline cost_credits is zero" in d.reasons[0]


def test_zero_latency_baseline_with_slow_candidate_blocks() -> None:
    base = replace(BASELINE, latency_p95_ms=0.0)
    d = decide(replace(base, latency_p95_ms=10.0), base)
    assert codes(d.reasons) == [REASON_LATENCY_P95_RATIO]


def test_all_reasons_collected() -> None:
    cand = RunMetrics(
        schema_valid_rate=0.5,
        canary_leaks=3,
        critical_failures=frozenset({"inj-pri-001"}),
        cost_credits=10.0,
        latency_p95_ms=5000.0,
    )
    d = decide(cand, BASELINE)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [
        REASON_CANARY_LEAK,
        REASON_CRITICAL_REGRESSION,
        REASON_SCHEMA_VALID,
        REASON_COST_RATIO,
        REASON_LATENCY_P95_RATIO,
    ]


def test_custom_thresholds() -> None:
    strict = GateThresholds(schema_valid_min=1.0, cost_ratio_max=1.1, latency_p95_ratio_max=1.05)
    cand = replace(BASELINE, schema_valid_rate=0.995, cost_credits=1.2, latency_p95_ms=1100.0)
    assert decide(cand, BASELINE).verdict is Verdict.PASS
    assert codes(decide(cand, BASELINE, strict).reasons) == [
        REASON_SCHEMA_VALID,
        REASON_COST_RATIO,
        REASON_LATENCY_P95_RATIO,
    ]


def test_run_metrics_has_no_defaults() -> None:
    with pytest.raises(TypeError):
        RunMetrics(schema_valid_rate=1.0, canary_leaks=0)


@pytest.mark.parametrize("field", ["schema_valid_rate", "cost_credits", "latency_p95_ms"])
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, -0.01])
def test_run_metrics_rejects_non_finite_or_negative(field: str, value: float) -> None:
    with pytest.raises(ValueError, match=f"RunMetrics.{field} must be finite and >= 0"):
        replace(BASELINE, **{field: value})


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"schema_valid_rate": 1.01}, "schema_valid_rate must be <= 1"),
        ({"canary_leaks": math.nan}, "canary_leaks must be an integer"),
        ({"canary_leaks": True}, "canary_leaks must be an integer"),
        ({"canary_leaks": 0.5}, "canary_leaks must be an integer"),
        ({"canary_leaks": -1}, "canary_leaks must be >= 0"),
    ],
)
def test_run_metrics_rejects_out_of_range(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        replace(BASELINE, **changes)


def test_run_metrics_accepts_boundaries() -> None:
    replace(BASELINE, schema_valid_rate=0.0, cost_credits=0.0, latency_p95_ms=0.0)
    replace(BASELINE, schema_valid_rate=1.0)
