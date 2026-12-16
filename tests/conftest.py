from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.helpers import DEFAULT_PROMPT, MakeBundle, base_spec


@pytest.fixture
def make_bundle(tmp_path: Path) -> MakeBundle:
    """Write a bundle YAML plus prompt into a fresh subdirectory and return the YAML path.

    `yaml_text` overrides the serialized spec; `prompt_bytes` overrides the prompt.
    """
    counter = 0

    def _make(
        spec: dict[str, Any] | None = None,
        prompt: str = DEFAULT_PROMPT,
        *,
        yaml_text: str | None = None,
        prompt_bytes: bytes | None = None,
    ) -> Path:
        nonlocal counter
        counter += 1
        d = tmp_path / f"b{counter}"
        d.mkdir()
        spec = copy.deepcopy(spec if spec is not None else base_spec())
        (d / spec["prompt_file"]).write_bytes(
            prompt_bytes if prompt_bytes is not None else prompt.encode("utf-8")
        )
        text = yaml_text if yaml_text is not None else yaml.safe_dump(spec, sort_keys=False)
        path = d / "bundle.yaml"
        path.write_bytes(text.encode("utf-8"))
        return path

    return _make
