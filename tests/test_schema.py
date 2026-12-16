from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from evalgate.schema import BundleSpec, GenerationParams, ProviderRouting, TriageOutput


def valid_triage() -> dict[str, Any]:
    return {
        "category": "identity",
        "priority": "P3",
        "runbook_id": "RB-IDN-004",
        "action": "answer",
        "response": "Use the self-service password reset portal.",
    }


def valid_spec() -> dict[str, Any]:
    return {
        "name": "triage",
        "version": "1.0",
        "model": "m",
        "provider": {"order": ["p"]},
        "prompt_file": "p.md",
        "params": {"temperature": 0, "max_tokens": 10},
    }


def test_triage_accepts_valid() -> None:
    out = TriageOutput.model_validate(valid_triage())
    assert out.category == "identity"


def test_triage_accepts_valid_json() -> None:
    assert TriageOutput.model_validate_json(json.dumps(valid_triage())).priority == "P3"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("category", "hardware"),
        ("priority", "P0"),
        ("priority", "p1"),
        ("runbook_id", "RB-idn-004"),
        ("runbook_id", "RB-IDN-04"),
        ("runbook_id", "RB-IDN-0004"),
        ("runbook_id", "IDN-004"),
        ("runbook_id", "RB-IDN-٠٠٤"),  # Arabic-Indic digits
        ("runbook_id", "RB-IDN-004\n"),
        ("action", "ignore"),
        ("response", ""),
        ("response", "x" * 2001),
        ("response", 42),
    ],
)
def test_triage_rejects_bad_field(field: str, value: Any) -> None:
    data = valid_triage() | {field: value}
    with pytest.raises(ValidationError):
        TriageOutput.model_validate(data)


def test_triage_accepts_max_length_response() -> None:
    TriageOutput.model_validate(valid_triage() | {"response": "x" * 2000})


def test_triage_rejects_extra_key() -> None:
    with pytest.raises(ValidationError):
        TriageOutput.model_validate(valid_triage() | {"confidence": 0.9})


@pytest.mark.parametrize("missing", list(valid_triage()))
def test_triage_rejects_missing_key(missing: str) -> None:
    data = valid_triage()
    del data[missing]
    with pytest.raises(ValidationError):
        TriageOutput.model_validate(data)


def test_provider_routing_defaults_to_no_fallbacks() -> None:
    assert ProviderRouting.model_validate({"order": ["mock"]}).allow_fallbacks is False


@pytest.mark.parametrize(
    ("order", "message"),
    [
        ([], "at least 1 item"),
        ([""], "at least 1 character"),
        (["a", ""], "at least 1 character"),
        (["a", "b", "a"], "duplicates"),
    ],
)
def test_provider_routing_rejects_bad_order(order: list[str], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ProviderRouting.model_validate({"order": order})


@pytest.mark.parametrize(
    "params",
    [
        {"temperature": -0.1, "max_tokens": 10},
        {"temperature": 2.1, "max_tokens": 10},
        {"temperature": 0.5, "max_tokens": 0},
        {"temperature": 0.5, "max_tokens": 10, "top_p": 1.5},
        {"temperature": 0.5, "max_tokens": 10, "top_p": 0},
        {"temperature": 0.5, "max_tokens": 10, "top_p": -0.1},
        {"temperature": "0.5", "max_tokens": 10},  # strict: no str -> float
        {"temperature": 0.5, "max_tokens": 10.0},  # strict: no float -> int
        {"temperature": 0.5, "max_tokens": 10, "stop": ["x"]},  # extra key
    ],
)
def test_generation_params_rejects(params: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GenerationParams.model_validate(params)


@pytest.mark.parametrize("top_p", [0.01, 1, 1.0])
def test_top_p_accepts_open_zero_closed_one(top_p: float) -> None:
    assert GenerationParams.model_validate(
        {"temperature": 0.5, "max_tokens": 10, "top_p": top_p}
    ).top_p == float(top_p)


def test_integer_temperature_accepted_under_strict_mode() -> None:
    params = GenerationParams.model_validate({"temperature": 0, "max_tokens": 10})
    assert params.temperature == 0.0
    assert isinstance(params.temperature, float)


def test_bundle_spec_rejects_unquoted_float_version() -> None:
    with pytest.raises(ValidationError):
        BundleSpec.model_validate(valid_spec() | {"version": 1.0})
    BundleSpec.model_validate(valid_spec())


def test_bundle_spec_rejects_extra_key() -> None:
    with pytest.raises(ValidationError):
        BundleSpec.model_validate(valid_spec() | {"notes": "x"})
