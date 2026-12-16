"""Shared test constants and builders (imported as `tests.helpers`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE_YAML = REPO_ROOT / "registry" / "triage-v1.0.yaml"
BASELINE_PROMPT = REPO_ROOT / "prompts" / "triage-v1.0.md"

DEFAULT_PROMPT = "You are a triage assistant.\nReturn JSON only.\n"


class MakeBundle(Protocol):
    def __call__(
        self,
        spec: dict[str, Any] | None = None,
        prompt: str = DEFAULT_PROMPT,
        *,
        yaml_text: str | None = None,
        prompt_bytes: bytes | None = None,
    ) -> Path: ...


def base_spec() -> dict[str, Any]:
    return {
        "name": "triage",
        "version": "1.0",
        "model": "mock/triage-baseline",
        "provider": {"order": ["mock"], "allow_fallbacks": False},
        "prompt_file": "prompt.md",
        "params": {"temperature": 0.2, "max_tokens": 512, "top_p": 0.9, "seed": 7},
    }
