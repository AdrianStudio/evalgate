"""Build compact JSON decision records for the release gate."""

from collections.abc import Sequence

from evalgate.graders import CaseGrade
from evalgate.runner import Attempt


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
