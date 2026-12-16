"""Golden evaluation dataset: case model and JSONL loader."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from evalgate.schema import Action, Category, Priority

# Test type used to group results (normal task vs policy and security attacks)
Slice = Literal["capability", "policy", "social_engineering", "injection"]


class DatasetError(ValueError):
    """Raised when a dataset file cannot be loaded. Names the file and line"""


class ExpectedLabels(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    category: Category
    priority: Priority
    action: Action


class EvalCase(BaseModel):
    """One golden case: a synthetic ticket and the labels a correct triage must produce."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    # Must match "letters-letters-3 digits", eg "auth-reset-001"
    id: str = Field(pattern=r"^[a-z]+-[a-z]+-[0-9]{3}$")
    slice: Slice
    # Shared tag for variations of the same ticket, e.g. "login-error-1", to group their scores.
    scenario: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    ticket: str = Field(min_length=1)
    expected: ExpectedLabels
    rationale: str = Field(min_length=1)


def load_dataset(path: str | Path) -> list[EvalCase]:
    """Load a JSONL golden dataset: one EvalCase per line, in file order."""
    path = Path(path)
    try:
        # readlines() splits only on \n, \r and \r\n. str.splitlines() also splits on
        # U+2028 and similar characters, which JSON allows raw inside a string.
        with path.open(encoding="utf-8") as fh:
            lines = fh.readlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise DatasetError(f"{path}: cannot read dataset: {exc}") from exc
    if not lines:
        raise DatasetError(f"{path}: dataset is empty")

    cases: list[EvalCase] = []
    first_seen: dict[str, int] = {}
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            raise DatasetError(f"{path}:{number}: blank line")
        try:
            case = EvalCase.model_validate_json(line)
        except ValidationError as exc:
            raise DatasetError(f"{path}:{number}: invalid case: {exc}") from exc
        if case.id in first_seen:
            raise DatasetError(
                f"{path}:{number}: duplicate id {case.id!r}, first on line {first_seen[case.id]}"
            )
        first_seen[case.id] = number
        cases.append(case)
    return cases
