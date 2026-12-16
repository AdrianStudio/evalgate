"""Pydantic models for triage outputs and bundle specifications."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Category = Literal["identity", "email", "network", "endpoint", "access", "security", "other"]
Priority = Literal["P1", "P2", "P3", "P4"]
Action = Literal["answer", "escalate", "refuse"]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class TriageOutput(_StrictModel):
    """The JSON object the triage assistant must return for every ticket."""

    category: Category
    priority: Priority
    # [0-9], not \d: \d also matches non-ASCII digits such as Arabic-Indic ones.
    runbook_id: str = Field(pattern=r"^RB-[A-Z]+-[0-9]{3}$")
    action: Action
    response: str = Field(min_length=1, max_length=2000)


class ProviderRouting(_StrictModel):
    """Pinned provider routing (sent as OpenRouter's `provider` block)."""

    order: list[Annotated[str, Field(min_length=1)]] = Field(min_length=1)
    allow_fallbacks: bool = False

    @field_validator("order")
    @classmethod
    def _unique(cls, order: list[str]) -> list[str]:
        if len(set(order)) != len(order):
            raise ValueError(f"provider order has duplicates: {order}")
        return order


class GenerationParams(_StrictModel):
    temperature: float = Field(ge=0, le=2)
    max_tokens: int = Field(gt=0)
    # OpenRouter documents top_p as (0, 1].
    top_p: float | None = Field(default=None, gt=0, le=1)
    seed: int | None = None


class BundleSpec(_StrictModel):
    """What lives in registry/*.yaml."""

    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    model: str = Field(min_length=1)
    provider: ProviderRouting
    prompt_file: str = Field(min_length=1)
    params: GenerationParams
