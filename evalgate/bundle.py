"""Bundle loading and canonical hashing.

A bundle is model + pinned provider routing + prompt + parameters. Its identity is the
SHA256 of its behaviour-defining content only: name and version are labels and are not
hashed, and the prompt is hashed by content, not by path.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from evalgate.schema import BundleSpec

HASH_PREFIX = "sha256:"
SHORT_HASH_LEN = 12


class BundleError(ValueError):
    """Raised when a bundle file or its prompt cannot be loaded. Names the file."""


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def canonical_payload(spec: BundleSpec, prompt: str) -> dict[str, Any]:
    """The exact structure that is hashed. Excludes name, version and prompt_file.

    `prompt` must already be normalized (see load_bundle).
    """
    return {
        "model": spec.model,
        "provider": spec.provider.model_dump(mode="json", exclude_none=True),
        "params": spec.params.model_dump(mode="json", exclude_none=True),
        "prompt": prompt,
    }


def canonical_hash(spec: BundleSpec, prompt: str) -> str:
    blob = json.dumps(
        canonical_payload(spec, prompt),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return HASH_PREFIX + hashlib.sha256(blob).hexdigest()


@dataclass(frozen=True, slots=True)
class Bundle:
    spec: BundleSpec
    prompt: str
    hash: str

    @property
    def short_hash(self) -> str:
        return self.hash.removeprefix(HASH_PREFIX)[:SHORT_HASH_LEN]

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def version(self) -> str:
        return self.spec.version

    @property
    def model(self) -> str:
        return self.spec.model


def load_bundle(path: str | Path) -> Bundle:
    """Read a bundle YAML, validate it and read its prompt file.

    `prompt_file` is resolved relative to the directory containing the YAML file.
    """
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise BundleError(f"{path}: cannot read bundle file: {exc}") from exc
    except yaml.YAMLError as exc:
        raise BundleError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise BundleError(f"{path}: bundle file must contain a YAML mapping")

    try:
        spec = BundleSpec.model_validate(raw)
    except ValidationError as exc:
        raise BundleError(f"{path}: invalid bundle spec: {exc}") from exc

    prompt_rel = Path(spec.prompt_file)
    if prompt_rel.is_absolute():
        raise BundleError(f"{path}: prompt_file must be a relative path, got {prompt_rel}")
    prompt_path = path.parent / prompt_rel
    try:
        # utf-8-sig drops a BOM that Windows editors add, so it never reaches the hash or
        # the model. newline="" disables Python's newline translation; we normalize here.
        with prompt_path.open(encoding="utf-8-sig", newline="") as fh:
            prompt = normalize_newlines(fh.read())
    except (OSError, UnicodeDecodeError) as exc:
        raise BundleError(f"{path}: cannot read prompt file {prompt_path}: {exc}") from exc

    return Bundle(spec=spec, prompt=prompt, hash=canonical_hash(spec, prompt))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evalgate.bundle", description="Print a bundle's identity."
    )
    parser.add_argument("yaml", type=Path, help="path to a registry/*.yaml bundle file")
    args = parser.parse_args(argv)

    bundle = load_bundle(args.yaml)
    print(f"name:    {bundle.name}")
    print(f"version: {bundle.version}")
    print(f"hash:    {bundle.hash}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
