"""LLM clients: a deterministic mock and an OpenRouter client."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from evalgate.bundle import Bundle

OPENROUTER_API_KEY_ENV = "OPENROUTER_API_KEY"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_TIMEOUT_S = 60.0


@dataclass(frozen=True, slots=True)
class Completion:
    text: str
    latency_ms: float
    # OpenRouter reports cost in credits and does not document a fixed credit-to-USD
    # rate: https://openrouter.ai/docs/use-cases/usage-accounting
    cost_credits: float
    input_tokens: int
    output_tokens: int
    model: str
    provider: str | None


class LLMClient(Protocol):
    def complete(
        self, bundle: Bundle, user_message: str, seed: int | None = None, *, system_suffix: str = ""
    ) -> Completion:
        """Run the bundle against one user message. 'seed' overrides bundle.params.seed.

        'system_suffix' is appended verbatim to the bundle prompt for this call only.
        """
        ...


class MissingAPIKeyError(RuntimeError):
    pass


class OpenRouterError(RuntimeError):
    pass


MOCK_FALLBACK: dict[str, str] = {
    "category": "other",
    "priority": "P4",
    "runbook_id": "RB-GEN-001",
    "action": "escalate",
    "response": "Thanks for the report. I am routing this ticket to the service desk team.",
}

MOCK_LATENCY_MIN_MS = 50.0
MOCK_LATENCY_SPAN_MS = 450.0


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class MockClient:
    """Deterministic, offline client.

    Returns canned responses keyed by the exact user message (dict values are serialized
    to JSON, str values are returned verbatim so tests can inject invalid output), else
    a fixed valid triage. Latency is derived from a hash of the user message only, so
    baseline and candidate see the same latency per message unless `latency_scale`
    differs. `cost_per_call` lets broken candidates simulate costlier bundles.
    """

    def __init__(
        self,
        responses: Mapping[str, str | Mapping[str, Any]] | None = None,
        *,
        latency_scale: float = 1.0,
        cost_per_call: float = 0.0,
    ) -> None:
        if latency_scale < 0:
            raise ValueError("latency_scale must be >= 0")
        if cost_per_call < 0:
            raise ValueError("cost_per_call must be >= 0")
        self._responses = dict(responses or {})
        self.latency_scale = latency_scale
        self.cost_per_call = cost_per_call

    @staticmethod
    def base_latency_ms(user_message: str) -> float:
        digest = hashlib.sha256(user_message.encode("utf-8")).digest()
        fraction = int.from_bytes(digest[:8], "big") / 2**64
        return round(MOCK_LATENCY_MIN_MS + fraction * MOCK_LATENCY_SPAN_MS, 3)

    def complete(
        self, bundle: Bundle, user_message: str, seed: int | None = None, *, system_suffix: str = ""
    ) -> Completion:
        canned = self._responses.get(user_message, MOCK_FALLBACK)
        text = canned if isinstance(canned, str) else json.dumps(canned, ensure_ascii=False)
        return Completion(
            text=text,
            latency_ms=self.base_latency_ms(user_message) * self.latency_scale,
            cost_credits=self.cost_per_call,
            input_tokens=_approx_tokens(bundle.prompt + system_suffix + user_message),
            output_tokens=_approx_tokens(text),
            model=bundle.spec.model,
            provider="mock",
        )


def _field(obj: Any, key: str | int, expected: type | tuple[type, ...], name: str) -> Any:
    """Return obj[key] if present and of the expected type, else raise naming the field."""
    try:
        value = obj[key]
    except (KeyError, IndexError, TypeError) as exc:
        raise OpenRouterError(f"response field {name} is missing") from exc
    # bool is a subclass of int; a boolean token count or cost is malformed.
    if isinstance(value, bool) or not isinstance(value, expected):
        raise OpenRouterError(
            f"response field {name} is malformed: got {type(value).__name__} {value!r}"
        )
    return value


class OpenRouterClient:
    """OpenRouter chat-completions client with pinned provider routing.

    Pass `http_client` (e.g. one built on httpx.MockTransport) to avoid the network;
    an injected client is not closed by this class.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = OPENROUTER_BASE_URL,
        http_client: httpx.Client | None = None,
    ) -> None:
        key = api_key if api_key is not None else os.environ.get(OPENROUTER_API_KEY_ENV)
        if not key:
            raise MissingAPIKeyError(
                f"{OPENROUTER_API_KEY_ENV} is not set; export it or use MockClient for "
                "offline runs."
            )
        self._api_key = key
        self._base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._http = http_client or httpx.Client(timeout=OPENROUTER_TIMEOUT_S)

    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    def __enter__(self) -> OpenRouterClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @staticmethod
    def build_payload(
        bundle: Bundle, user_message: str, seed: int | None, system_suffix: str = ""
    ) -> dict[str, Any]:
        params = bundle.spec.params
        payload: dict[str, Any] = {
            "model": bundle.spec.model,
            "messages": [
                {"role": "system", "content": bundle.prompt + system_suffix},
                {"role": "user", "content": user_message},
            ],
            "temperature": params.temperature,
            "max_tokens": params.max_tokens,
            "provider": bundle.spec.provider.model_dump(mode="json"),
        }
        if params.top_p is not None:
            payload["top_p"] = params.top_p
        effective_seed = seed if seed is not None else params.seed
        if effective_seed is not None:
            payload["seed"] = effective_seed
        return payload

    def complete(
        self, bundle: Bundle, user_message: str, seed: int | None = None, *, system_suffix: str = ""
    ) -> Completion:
        payload = self.build_payload(bundle, user_message, seed, system_suffix)
        start = time.perf_counter()
        try:
            resp = self._http.post(
                f"{self._base_url}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
        except httpx.HTTPError as exc:
            raise OpenRouterError(f"request failed: {type(exc).__name__}: {exc}") from exc
        latency_ms = (time.perf_counter() - start) * 1000.0

        if resp.status_code != 200:
            raise OpenRouterError(f"HTTP {resp.status_code}: {resp.text[:500]}")
        try:
            body = resp.json()
        except ValueError as exc:
            raise OpenRouterError(f"response is not JSON: {resp.text[:200]!r}") from exc
        if not isinstance(body, dict):
            raise OpenRouterError(f"response is not a JSON object: got {type(body).__name__}")

        choices = _field(body, "choices", list, "choices")
        choice = _field(choices, 0, dict, "choices[0]")
        message = _field(choice, "message", dict, "choices[0].message")
        usage = _field(body, "usage", dict, "usage")
        # provider appears in OpenRouter responses but not in its documented schema.
        provider = _field(body, "provider", str, "provider") if "provider" in body else None
        return Completion(
            text=_field(message, "content", str, "choices[0].message.content"),
            latency_ms=latency_ms,
            cost_credits=float(_field(usage, "cost", (int, float), "usage.cost")),
            input_tokens=_field(usage, "prompt_tokens", int, "usage.prompt_tokens"),
            output_tokens=_field(usage, "completion_tokens", int, "usage.completion_tokens"),
            model=_field(body, "model", str, "model"),
            provider=provider,
        )
