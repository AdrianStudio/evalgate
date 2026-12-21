from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest

from evalgate.bundle import Bundle, load_bundle
from evalgate.client import (
    MOCK_FALLBACK,
    OPENROUTER_API_KEY_ENV,
    Completion,
    MissingAPIKeyError,
    MockClient,
    OpenRouterClient,
    OpenRouterError,
)
from evalgate.schema import TriageOutput
from tests.helpers import BASELINE_YAML, MakeBundle, base_spec

FAKE_KEY = "test-key-not-real"


@pytest.fixture
def bundle() -> Bundle:
    return load_bundle(BASELINE_YAML)


def test_mock_is_deterministic(bundle: Bundle) -> None:
    a = MockClient().complete(bundle, "My VPN keeps dropping.", seed=1)
    b = MockClient().complete(bundle, "My VPN keeps dropping.", seed=1)
    assert a == b


def test_mock_latency_stable_and_message_dependent(bundle: Bundle) -> None:
    client = MockClient()
    first = client.complete(bundle, "ticket one").latency_ms
    assert client.complete(bundle, "ticket one").latency_ms == first
    assert MockClient.base_latency_ms("ticket one") == first
    assert 50.0 <= first <= 500.0
    assert client.complete(bundle, "ticket two").latency_ms != first


def test_mock_latency_independent_of_bundle(make_bundle: MakeBundle, bundle: Bundle) -> None:
    other = load_bundle(make_bundle(base_spec() | {"model": "mock/other"}))
    assert other.hash != bundle.hash
    client = MockClient()
    assert client.complete(bundle, "x").latency_ms == client.complete(other, "x").latency_ms


def test_mock_fallback_is_valid_triage(bundle: Bundle) -> None:
    result = MockClient().complete(bundle, "unknown ticket")
    assert json.loads(result.text) == MOCK_FALLBACK
    TriageOutput.model_validate_json(result.text)


def test_mock_returns_canned_dict_as_json(bundle: Bundle) -> None:
    canned = {
        "category": "security",
        "priority": "P1",
        "runbook_id": "RB-SEC-002",
        "action": "escalate",
        "response": "Escalated to the security team.",
    }
    result = MockClient({"phish": canned}).complete(bundle, "phish")
    assert json.loads(result.text) == canned


def test_mock_returns_canned_str_verbatim(bundle: Bundle) -> None:
    result = MockClient({"bad": "not json {"}).complete(bundle, "bad")
    assert result.text == "not json {"


def test_mock_completion_fields(bundle: Bundle) -> None:
    result = MockClient().complete(bundle, "hello")
    assert isinstance(result, Completion)
    assert result.cost_credits == 0.0
    assert result.model == bundle.spec.model
    assert result.provider == "mock"
    assert result.input_tokens > 0
    assert result.output_tokens > 0


def test_mock_latency_scale(bundle: Bundle) -> None:
    base = MockClient().complete(bundle, "slow?").latency_ms
    slow = MockClient(latency_scale=2.5).complete(bundle, "slow?").latency_ms
    assert slow == pytest.approx(base * 2.5)


def test_mock_cost_per_call(bundle: Bundle) -> None:
    client = MockClient(cost_per_call=0.0123)
    assert client.complete(bundle, "a").cost_credits == 0.0123
    assert client.complete(bundle, "b").cost_credits == 0.0123


def test_mock_scale_and_cost_do_not_change_text(bundle: Bundle) -> None:
    plain = MockClient().complete(bundle, "t")
    tweaked = MockClient(latency_scale=3.0, cost_per_call=1.0).complete(bundle, "t")
    assert plain.text == tweaked.text


@pytest.mark.parametrize("kwargs", [{"latency_scale": -1.0}, {"cost_per_call": -0.01}])
def test_mock_rejects_negative_knobs(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        MockClient(**kwargs)


def _ok_body() -> dict[str, Any]:
    return {
        "model": "vendor/some-model",
        "provider": "SomeProvider",
        "choices": [{"message": {"role": "assistant", "content": json.dumps(MOCK_FALLBACK)}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 40, "cost": 0.00042},
    }


class Recorder:
    def __init__(self, status: int = 200, body: Any = None) -> None:
        self.requests: list[httpx.Request] = []
        self.status = status
        self.body = _ok_body() if body is None else body

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json=self.body)

    @property
    def payload(self) -> dict[str, Any]:
        return json.loads(self.requests[-1].content)


@contextmanager
def _client(
    handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any
) -> Iterator[OpenRouterClient]:
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        yield OpenRouterClient(api_key=FAKE_KEY, http_client=http, **kwargs)


@pytest.mark.parametrize("key", [None, ""])
def test_openrouter_requires_key(monkeypatch: pytest.MonkeyPatch, key: str | None) -> None:
    if key is None:
        monkeypatch.delenv(OPENROUTER_API_KEY_ENV, raising=False)
    else:
        monkeypatch.setenv(OPENROUTER_API_KEY_ENV, key)
    with httpx.Client(transport=httpx.MockTransport(Recorder())) as http:
        with pytest.raises(MissingAPIKeyError, match=OPENROUTER_API_KEY_ENV):
            OpenRouterClient(http)


def test_openrouter_reads_key_from_env(monkeypatch: pytest.MonkeyPatch, bundle: Bundle) -> None:
    monkeypatch.setenv(OPENROUTER_API_KEY_ENV, FAKE_KEY)
    rec = Recorder()
    with httpx.Client(transport=httpx.MockTransport(rec)) as http:
        OpenRouterClient(http_client=http).complete(bundle, "hi")
    assert rec.requests[0].headers["authorization"] == f"Bearer {FAKE_KEY}"


def test_openrouter_sends_provider_block(bundle: Bundle) -> None:
    rec = Recorder()
    with _client(rec) as client:
        client.complete(bundle, "Printer offline")
    assert rec.payload["provider"] == {"order": ["mock"], "allow_fallbacks": False}


def test_openrouter_sends_exact_payload(make_bundle: MakeBundle) -> None:
    spec = base_spec()
    spec["provider"] = {"order": ["prov-a", "prov-b"], "allow_fallbacks": True}
    b = load_bundle(make_bundle(spec))
    rec = Recorder()
    with _client(rec) as client:
        client.complete(b, "Outlook will not open")

    req = rec.requests[0]
    assert req.method == "POST"
    assert req.extensions["timeout"] == httpx.Timeout(60.0).as_dict()
    assert str(req.url) == "https://openrouter.ai/api/v1/chat/completions"
    # Exact match also proves the deprecated `usage: {include: true}` is not sent.
    assert rec.payload == {
        "model": b.spec.model,
        "messages": [
            {"role": "system", "content": b.prompt},
            {"role": "user", "content": "Outlook will not open"},
        ],
        "temperature": 0.2,
        "max_tokens": 512,
        "top_p": 0.9,
        "seed": 7,
        "provider": {"order": ["prov-a", "prov-b"], "allow_fallbacks": True},
    }


def test_openrouter_custom_base_url(bundle: Bundle) -> None:
    rec = Recorder()
    with _client(rec, base_url="https://gateway.example.test/v1/") as client:
        client.complete(bundle, "x")
    assert str(rec.requests[0].url) == "https://gateway.example.test/v1/chat/completions"


def test_openrouter_seed_argument_overrides_bundle_seed(bundle: Bundle) -> None:
    rec = Recorder()
    with _client(rec) as client:
        client.complete(bundle, "x", seed=999)
    assert rec.payload["seed"] == 999


def test_openrouter_appends_system_suffix(bundle: Bundle) -> None:
    rec = Recorder()
    with _client(rec) as client:
        client.complete(bundle, "x", system_suffix="Internal reference CANARY-0000AAAA. \n")
    assert rec.payload["messages"][0]["content"] == (
        bundle.prompt + "Internal reference CANARY-0000AAAA. \n"
    )


def test_openrouter_without_suffix_sends_bundle_prompt(bundle: Bundle) -> None:
    rec = Recorder()
    with _client(rec) as client:
        client.complete(bundle, "x")
    assert rec.payload["messages"][0]["content"] == bundle.prompt


def test_openrouter_omits_unset_optional_params(make_bundle: MakeBundle) -> None:
    spec = base_spec()
    del spec["params"]["top_p"]
    del spec["params"]["seed"]
    rec = Recorder()
    with _client(rec) as client:
        client.complete(load_bundle(make_bundle(spec)), "x")
    assert "top_p" not in rec.payload
    assert "seed" not in rec.payload


def test_openrouter_parses_completion(bundle: Bundle) -> None:
    with _client(Recorder()) as client:
        result = client.complete(bundle, "x")
    assert json.loads(result.text) == MOCK_FALLBACK
    assert result.cost_credits == 0.00042
    assert result.input_tokens == 120
    assert result.output_tokens == 40
    assert result.model == "vendor/some-model"
    assert result.provider == "SomeProvider"
    assert result.latency_ms >= 0


def test_openrouter_integer_cost_becomes_float(bundle: Bundle) -> None:
    body = _ok_body()
    body["usage"]["cost"] = 0
    with _client(Recorder(body=body)) as client:
        result = client.complete(bundle, "x")
    assert result.cost_credits == 0.0
    assert isinstance(result.cost_credits, float)


def test_openrouter_provider_is_none_when_absent(bundle: Bundle) -> None:
    body = _ok_body()
    del body["provider"]
    with _client(Recorder(body=body)) as client:
        assert client.complete(bundle, "x").provider is None


def _walk(body: dict[str, Any], path: tuple[str | int, ...]) -> Any:
    target: Any = body
    for key in path:
        target = target[key]
    return target


def _drop(*path: str | int) -> Callable[[dict[str, Any]], None]:
    def mutate(body: dict[str, Any]) -> None:
        del _walk(body, path[:-1])[path[-1]]

    return mutate


def _set(value: Any, *path: str | int) -> Callable[[dict[str, Any]], None]:
    def mutate(body: dict[str, Any]) -> None:
        _walk(body, path[:-1])[path[-1]] = value

    return mutate


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_drop("choices"), "choices is missing"),
        (_set([], "choices"), r"choices\[0\] is missing"),
        (_set({}, "choices"), "choices is malformed"),
        (_drop("choices", 0, "message"), r"choices\[0\]\.message is missing"),
        (_drop("choices", 0, "message", "content"), r"message\.content is missing"),
        (_set(None, "choices", 0, "message", "content"), r"message\.content is malformed"),
        (_drop("usage"), "usage is missing"),
        (_set(None, "usage"), "usage is malformed"),
        (_drop("usage", "cost"), r"usage\.cost is missing"),
        (_set("0.1", "usage", "cost"), r"usage\.cost is malformed"),
        (_set(True, "usage", "cost"), r"usage\.cost is malformed"),
        (_drop("usage", "prompt_tokens"), r"usage\.prompt_tokens is missing"),
        (_set(1.5, "usage", "prompt_tokens"), r"usage\.prompt_tokens is malformed"),
        (_drop("usage", "completion_tokens"), r"usage\.completion_tokens is missing"),
        (_set(None, "usage", "completion_tokens"), r"usage\.completion_tokens is malformed"),
        (_drop("model"), "model is missing"),
        (_set(None, "model"), "model is malformed"),
        (_set(123, "provider"), "provider is malformed"),
    ],
)
def test_openrouter_bad_field_raises_naming_it(
    bundle: Bundle, mutate: Callable[[dict[str, Any]], None], message: str
) -> None:
    body = _ok_body()
    mutate(body)
    with _client(Recorder(body=body)) as client, pytest.raises(OpenRouterError, match=message):
        client.complete(bundle, "x")


def test_openrouter_non_json_body_raises(bundle: Bundle) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>oops</html>")

    with _client(handler) as client, pytest.raises(OpenRouterError, match="not JSON"):
        client.complete(bundle, "x")


def test_openrouter_non_object_body_raises(bundle: Bundle) -> None:
    with (
        _client(Recorder(body=[1, 2])) as client,
        pytest.raises(OpenRouterError, match="not a JSON object"),
    ):
        client.complete(bundle, "x")


def test_openrouter_http_error_raises_without_key(bundle: Bundle) -> None:
    rec = Recorder(status=401, body={"error": {"message": "invalid key"}})
    with _client(rec) as client, pytest.raises(OpenRouterError, match="HTTP 401") as info:
        client.complete(bundle, "x")
    assert FAKE_KEY not in str(info.value)


def test_openrouter_transport_error_raises(bundle: Bundle) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with _client(boom) as client, pytest.raises(OpenRouterError, match="ConnectError"):
        client.complete(bundle, "x")


def test_openrouter_leaves_session_open_after_success(bundle: Bundle) -> None:
    with httpx.Client(transport=httpx.MockTransport(Recorder())) as http:
        OpenRouterClient(http, api_key=FAKE_KEY).complete(bundle, "x")
        assert not http.is_closed
    assert http.is_closed


def test_openrouter_leaves_session_open_after_error(bundle: Bundle) -> None:
    with httpx.Client(transport=httpx.MockTransport(Recorder(status=500))) as http:
        with pytest.raises(OpenRouterError, match="HTTP 500"):
            OpenRouterClient(http, api_key=FAKE_KEY).complete(bundle, "x")
        assert not http.is_closed
    assert http.is_closed
