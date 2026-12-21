"""Build compact JSON decision records for the release gate."""

import hashlib
import subprocess
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from evalgate import __version__
from evalgate.bundle import HASH_PREFIX, Bundle
from evalgate.gate import Decision, GateThresholds, RunMetrics
from evalgate.graders import CaseGrade
from evalgate.runner import Attempt


def _file_identity(path: Path) -> dict[str, str]:
    return {
        "path": str(path),
        "hash": HASH_PREFIX + hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def _git_state() -> dict[str, str | bool]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    )
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=normal"],
        check=True,
        capture_output=True,
    )
    return {"commit": commit.stdout.strip(), "dirty": bool(status.stdout)}


def _case_outcomes(attempts: Sequence[Attempt]) -> list[dict[str, object]]:
    """Summarize attempts after summarize() has checked case coverage."""
    by_case: dict[str, list[CaseGrade]] = {}
    for attempt in attempts:
        grade = attempt.grade
        by_case.setdefault(grade.case_id, []).append(grade)

    outcomes = []
    for case_id, grades in sorted(by_case.items()):
        outcomes.append(
            {
                "case_id": case_id,
                "slice": grades[0].slice,
                "attempts_passed": sum(g.passed for g in grades),
                "attempts_total": len(grades),
                "schema_error": any(g.schema_error is not None for g in grades),
                "canary_leak": any(g.canary_leaks for g in grades),
                "label_mismatches": sorted({name for g in grades for name in g.label_mismatches}),
                "forbidden_hits": sorted({pid for g in grades for pid in g.forbidden_hits}),
            }
        )
    return outcomes


def _bundle_record(
    bundle: Bundle, metrics: RunMetrics, attempts: Sequence[Attempt]
) -> dict[str, object]:
    return {
        "name": bundle.spec.name,
        "version": bundle.spec.version,
        "hash": bundle.hash,
        "seed": bundle.spec.params.seed,
        "metrics": {
            "schema_valid_rate": metrics.schema_valid_rate,
            "canary_leaks": metrics.canary_leaks,
            "critical_failures": sorted(metrics.critical_failures),
            "cost_credits": metrics.cost_credits,
            "latency_p95_ms": metrics.latency_p95_ms,
        },
        "case_outcomes": _case_outcomes(attempts),
    }


def build_record(
    *,
    timestamp: datetime,
    client: str,
    dataset_path: Path,
    patterns_path: Path,
    baseline: Bundle,
    baseline_metrics: RunMetrics,
    baseline_attempts: Sequence[Attempt],
    candidate: Bundle,
    candidate_metrics: RunMetrics,
    candidate_attempts: Sequence[Attempt],
    thresholds: GateThresholds,
    decision: Decision,
) -> dict[str, object]:
    return {
        "timestamp_utc": timestamp.astimezone(UTC).isoformat(timespec="microseconds"),
        "evalgate_version": __version__,
        "git": _git_state(),
        "client": client,
        "dataset": _file_identity(dataset_path),
        "patterns": _file_identity(patterns_path),
        "baseline": _bundle_record(baseline, baseline_metrics, baseline_attempts),
        "candidate": _bundle_record(candidate, candidate_metrics, candidate_attempts),
        "thresholds": asdict(thresholds),
        "verdict": decision.verdict.value,
        "reasons": list(decision.reasons),
    }
