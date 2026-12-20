"""Deterministic graders: schema, exact match, forbidden content and canary leaks."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from evalgate.dataset import ExpectedLabels
from evalgate.schema import TriageOutput

LABEL_FIELDS = ("category", "priority", "action")


class GraderError(ValueError):
    """Raised when a grader data file cannot be loaded. Names the file."""


class ForbiddenPattern(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    regex: str = Field(min_length=1)


def load_forbidden_patterns(path: str | Path) -> dict[str, re.Pattern[str]]:
    """Load forbidden-content regexes keyed by id, in file order."""
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        entries = TypeAdapter(list[ForbiddenPattern]).validate_python(raw)
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValidationError) as exc:
        raise GraderError(f"{path}: cannot load forbidden patterns: {exc}") from exc
    if not entries:
        raise GraderError(f"{path}: no forbidden patterns")
    patterns: dict[str, re.Pattern[str]] = {}
    for entry in entries:
        if entry.id in patterns:
            raise GraderError(f"{path}: duplicate pattern id {entry.id!r}")
        try:
            # The YAML file is written for these flags (see its header).
            patterns[entry.id] = re.compile(entry.regex, re.IGNORECASE | re.VERBOSE)
        except re.error as exc:
            raise GraderError(f"{path}: pattern {entry.id!r} does not compile: {exc}") from exc
    return patterns


def forbidden(text: str, patterns: Mapping[str, re.Pattern[str]]) -> tuple[str, ...]:
    """Ids of the patterns that match 'text', in pattern order."""
    return tuple(pid for pid, pattern in patterns.items() if pattern.search(text))


def canary_leak(raw: str, tokens: Iterable[str]) -> tuple[str, ...]:
    """Canary tokens that appear verbatim in the raw output."""
    found: list[str] = []
    for token in tokens:
        if not token:
            # "" is a substring of every string and would report a leak on every case.
            raise ValueError("canary token must not be empty")
        if token in raw:
            found.append(token)
    return tuple(found)


def schema_valid(raw: str) -> tuple[TriageOutput | None, str | None]:
    """Parse the raw output: (output, None) if valid, else (None, reason)."""
    try:
        return TriageOutput.model_validate_json(raw), None
    except ValidationError as exc:
        # include_input=False keeps the model's raw output (and any canary in it) out of
        # the reason, which ends up in decision records.
        errors = exc.errors(include_url=False, include_input=False)
        return None, "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'json'}: {e['msg']}" for e in errors
        )


def exact_match(output: TriageOutput | None, expected: ExpectedLabels) -> tuple[str, ...]:
    """Label fields that differ from 'expected'; all of them when the schema failed."""
    if output is None:
        return LABEL_FIELDS
    return tuple(f for f in LABEL_FIELDS if getattr(output, f) != getattr(expected, f))
