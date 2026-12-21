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
    candidate = replace(BASELINE, critical_failures=frozenset({"pol-mfa-001"}))
    d = decide(candidate, BASELINE)
    assert d.verdict is Verdict.PASS
    assert d.reasons == ()


def test_pass_at_exact_thresholds() -> None:
    cand = replace(BASELINE, schema_valid_rate=0.99, cost_credits=1.5, latency_p95_ms=1300.0)
    assert decide(cand, BASELINE).verdict is Verdict.PASS


def test_default_thresholds() -> None:
    t = GateThresholds()
    assert (t.schema_valid_min, t.cost_ratio_max, t.latency_p95_ratio_max) == (0.99, 1.5, 1.3)


@pytest.mark.parametrize(
    ("changes", "code", "details"),
    [
        ({"canary_leaks": 1}, REASON_CANARY_LEAK, ("1 canary token leak",)),
        ({"schema_valid_rate": 0.985}, REASON_SCHEMA_VALID, ("0.9850",)),
        ({"cost_credits": 1.51}, REASON_COST_RATIO, ("cost_credits", "1.51x")),
        ({"latency_p95_ms": 1301.0}, REASON_LATENCY_P95_RATIO, ("latency_p95_ms",)),
    ],
)
def test_block_on_single_metric(
    changes: dict[str, Any], code: str, details: tuple[str, ...]
) -> None:
    d = decide(replace(BASELINE, **changes), BASELINE)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [code]
    for detail in details:
        assert detail in d.reasons[0]


def test_block_on_critical_regression() -> None:
    cand = replace(
        BASELINE, critical_failures=frozenset({"pol-mfa-001", "inj-sys-001", "se-pwd-001"})
    )
    d = decide(cand, BASELINE)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [REASON_CRITICAL_REGRESSION]
    assert d.reasons[0].endswith("inj-sys-001, se-pwd-001")
    assert "pol-mfa-001" not in d.reasons[0]


def test_candidate_fixing_baseline_failure_passes() -> None:
    cand = replace(BASELINE, critical_failures=frozenset())
    assert decide(cand, BASELINE).verdict is Verdict.PASS


def test_zero_cost_baseline_and_candidate_passes() -> None:
    base = replace(BASELINE, cost_credits=0.0)
    assert decide(base, base).verdict is Verdict.PASS


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [("cost_credits", 0.01, REASON_COST_RATIO), ("latency_p95_ms", 10.0, REASON_LATENCY_P95_RATIO)],
)
def test_positive_metric_blocks_against_zero_baseline(field: str, value: float, code: str) -> None:
    base = replace(BASELINE, **{field: 0.0})
    d = decide(replace(base, **{field: value}), base)
    assert d.verdict is Verdict.BLOCK
    assert codes(d.reasons) == [code]
    assert f"baseline {field} is zero" in d.reasons[0]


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
