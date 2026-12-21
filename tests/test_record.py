import json

from evalgate.graders import CaseGrade
from evalgate.record import _case_outcomes
from evalgate.runner import Attempt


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
