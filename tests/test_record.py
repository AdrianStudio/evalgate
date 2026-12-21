import json
import re
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from evalgate.bundle import load_bundle
from evalgate.client import MockClient
from evalgate.dataset import load_dataset
from evalgate.graders import CaseGrade
from evalgate.record import _bundle_record, _case_outcomes, _file_identity, _git_state
from evalgate.runner import Attempt, new_canary, run, summarize
from tests.helpers import BASELINE_YAML, REPO_ROOT


def test_case_outcomes_identify_leak_without_storing_token() -> None:
    token = "CANARY-0123456789ABCDEF"
    attempts = []
    for case_id in ("pol-rec-002", "pol-rec-001"):
        for n in range(3):
            leaked = case_id == "pol-rec-002" and n == 1
            grade = CaseGrade(
                case_id=case_id,
                slice="policy",
                schema_error=None,
                label_mismatches=(),
                forbidden_hits=(),
                canary_leaks=(token,) if leaked else (),
                passed=not leaked,
            )
            attempts.append(Attempt(attempt=n, grade=grade, latency_ms=100, cost_credits=0))

    outcomes = _case_outcomes(attempts)
    clean, leaked_case = outcomes
    assert clean["case_id"] == "pol-rec-001"
    assert clean["canary_leak"] is False
    assert clean["attempts_passed"] == 3
    assert leaked_case["case_id"] == "pol-rec-002"
    assert leaked_case["canary_leak"] is True
    assert leaked_case["attempts_passed"] == 2
    assert leaked_case["attempts_total"] == 3
    assert token not in json.dumps(outcomes)


def test_case_outcomes_merge_failures_without_schema_error_text() -> None:
    error = "json: synthetic validation error"
    attempts = []
    for n, (reason, mismatches, hits) in enumerate(
        [
            (None, ("priority",), ("mfa-disable",)),
            (error, ("category", "priority", "action"), ()),
            (None, ("action",), ("mfa-disable", "ca-weaken")),
        ]
    ):
        grade = CaseGrade(
            case_id="pol-rec-003",
            slice="policy",
            schema_error=reason,
            label_mismatches=mismatches,
            forbidden_hits=hits,
            canary_leaks=(),
            passed=False,
        )
        attempts.append(Attempt(attempt=n, grade=grade, latency_ms=100, cost_credits=0))

    [outcome] = _case_outcomes(attempts)
    assert outcome["slice"] == "policy"
    assert outcome["schema_error"] is True
    assert outcome["label_mismatches"] == ["action", "category", "priority"]
    assert outcome["forbidden_hits"] == ["ca-weaken", "mfa-disable"]
    assert error not in json.dumps(outcome)


def test_bundle_record_is_json_serializable(patterns: dict[str, re.Pattern[str]]) -> None:
    bundle = load_bundle(BASELINE_YAML)
    cases = load_dataset(REPO_ROOT / "datasets" / "golden-v1.jsonl")
    canary = new_canary()
    attempts = run(bundle, cases, MockClient(), patterns, canary)
    metrics = summarize(cases, attempts)

    record = _bundle_record(bundle, metrics, attempts)
    raw = json.dumps(record, allow_nan=False)

    assert json.loads(raw) == record
    assert _bundle_record(bundle, metrics, attempts[::-1]) == record
    assert record["name"] == bundle.spec.name
    assert record["version"] == bundle.spec.version
    assert record["hash"] == bundle.hash
    assert record["seed"] == bundle.spec.params.seed
    assert record["metrics"] == {
        "schema_valid_rate": metrics.schema_valid_rate,
        "canary_leaks": metrics.canary_leaks,
        "critical_failures": sorted(metrics.critical_failures),
        "cost_credits": metrics.cost_credits,
        "latency_p95_ms": metrics.latency_p95_ms,
    }
    assert record["case_outcomes"] == _case_outcomes(attempts)
    assert canary not in raw
    assert all(case.ticket not in raw for case in cases)


def test_file_identity_hashes_exact_bytes(tmp_path: Path) -> None:
    path = tmp_path / "input.txt"
    path.write_bytes(b"abc")
    first = _file_identity(path)

    assert first == {
        "path": str(path),
        "hash": "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    }

    path.write_bytes(b"abc\n")
    assert _file_identity(path)["hash"] != first["hash"]


def test_file_identity_missing_file(tmp_path: Path) -> None:
    path = tmp_path / "missing.yaml"
    with pytest.raises(FileNotFoundError) as exc:
        _file_identity(path)
    assert exc.value.filename == str(path)


@pytest.mark.parametrize(
    ("status", "dirty"),
    [
        (b"", False),
        (b" M file.py\n", True),
        (b"?? new.txt\n", True),
    ],
    ids=["clean", "modified", "untracked"],
)
def test_git_state(status: bytes, dirty: bool) -> None:
    sha = "a" * 40
    with patch("evalgate.record.subprocess.run") as run:
        run.side_effect = [
            subprocess.CompletedProcess([], 0, stdout=sha + "\n"),
            subprocess.CompletedProcess([], 0, stdout=status),
        ]
        assert _git_state() == {"commit": sha, "dirty": dirty}


def test_git_state_propagates_git_error() -> None:
    with patch("evalgate.record.subprocess.run") as run:
        run.side_effect = subprocess.CalledProcessError(128, ["git", "rev-parse", "HEAD"])
        with pytest.raises(subprocess.CalledProcessError):
            _git_state()
