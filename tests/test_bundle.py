from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from evalgate.bundle import BundleError, load_bundle, main
from tests.helpers import BASELINE_PROMPT, BASELINE_YAML, DEFAULT_PROMPT, MakeBundle, base_spec


def test_hash_format(make_bundle: MakeBundle) -> None:
    b = load_bundle(make_bundle())
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", b.hash)
    assert b.short_hash == b.hash.removeprefix("sha256:")[:12]
    assert len(b.short_hash) == 12


def test_load_exposes_spec_and_prompt(make_bundle: MakeBundle) -> None:
    b = load_bundle(make_bundle())
    assert b.spec.name == "triage"
    assert b.spec.version == "1.0"
    assert b.spec.model == "mock/triage-baseline"
    assert b.prompt == DEFAULT_PROMPT


def test_baseline_bundle_loads() -> None:
    b = load_bundle(BASELINE_YAML)
    assert b.spec.model == "mock/triage-baseline"
    assert b.spec.provider.order == ["mock"]
    assert b.spec.params.temperature == 0.0
    assert "JSON" in b.prompt


def test_baseline_prompt_has_no_crlf_or_bom() -> None:
    raw = BASELINE_PROMPT.read_bytes()
    assert b"\r" not in raw
    assert not raw.startswith(b"\xef\xbb\xbf")


# Every load error must name the bundle file so `task hash` output is actionable.


def test_missing_bundle_file_names_file(tmp_path: Path) -> None:
    path = tmp_path / "nope.yaml"
    with pytest.raises(BundleError, match=re.escape(f"{path}: cannot read bundle file")):
        load_bundle(path)


def test_non_utf8_bundle_file_names_file(make_bundle: MakeBundle) -> None:
    path = make_bundle()
    path.write_bytes(b"name: \xff\n")
    with pytest.raises(BundleError, match=re.escape(f"{path}: cannot read bundle file")):
        load_bundle(path)


def test_invalid_yaml_names_file(make_bundle: MakeBundle) -> None:
    path = make_bundle(yaml_text="name: [unclosed\n")
    with pytest.raises(BundleError, match=re.escape(f"{path}: invalid YAML")):
        load_bundle(path)


def test_non_mapping_yaml_names_file(make_bundle: MakeBundle) -> None:
    path = make_bundle(yaml_text="- just\n- a list\n")
    with pytest.raises(BundleError, match=re.escape(f"{path}: bundle file must contain")):
        load_bundle(path)


def test_invalid_spec_names_file_and_field(make_bundle: MakeBundle) -> None:
    spec = base_spec()
    spec["params"]["temperature"] = 5
    path = make_bundle(spec)
    with pytest.raises(BundleError, match=re.escape(f"{path}: invalid bundle spec")) as info:
        load_bundle(path)
    assert "temperature" in str(info.value)


def test_absolute_prompt_path_names_file(make_bundle: MakeBundle, tmp_path: Path) -> None:
    path = make_bundle()
    spec = base_spec() | {"prompt_file": str(tmp_path / "abs.md")}
    path.write_text(yaml.safe_dump(spec), encoding="utf-8")
    with pytest.raises(BundleError, match=re.escape(f"{path}: prompt_file must be a relative")):
        load_bundle(path)


def test_missing_prompt_file_names_both_files(make_bundle: MakeBundle) -> None:
    path = make_bundle()
    prompt_path = path.parent / "prompt.md"
    prompt_path.unlink()
    with pytest.raises(BundleError, match=re.escape(f"{path}: cannot read prompt file")) as info:
        load_bundle(path)
    assert str(prompt_path) in str(info.value)


def test_non_utf8_prompt_names_file(make_bundle: MakeBundle) -> None:
    path = make_bundle(prompt_bytes=b"bad \xff byte\n")
    with pytest.raises(BundleError, match=re.escape(f"{path}: cannot read prompt file")):
        load_bundle(path)


def test_hash_stable_across_loads(make_bundle: MakeBundle) -> None:
    assert load_bundle(make_bundle()).hash == load_bundle(make_bundle()).hash


def test_hash_stable_when_yaml_key_order_changes(make_bundle: MakeBundle) -> None:
    reordered = """\
params:
  seed: 7
  top_p: 0.9
  max_tokens: 512
  temperature: 0.2
prompt_file: prompt.md
provider:
  allow_fallbacks: false
  order: [mock]
model: mock/triage-baseline
version: "1.0"
name: triage
"""
    assert load_bundle(make_bundle()).hash == load_bundle(make_bundle(yaml_text=reordered)).hash


def test_hash_stable_with_crlf_prompt(make_bundle: MakeBundle) -> None:
    crlf = DEFAULT_PROMPT.replace("\n", "\r\n").encode("utf-8")
    assert b"\r\n" in crlf
    b_lf = load_bundle(make_bundle())
    b_crlf = load_bundle(make_bundle(prompt_bytes=crlf))
    assert b_lf.hash == b_crlf.hash
    assert b_crlf.prompt == DEFAULT_PROMPT


def test_hash_stable_with_cr_only_prompt(make_bundle: MakeBundle) -> None:
    cr = DEFAULT_PROMPT.replace("\n", "\r").encode("utf-8")
    assert load_bundle(make_bundle()).hash == load_bundle(make_bundle(prompt_bytes=cr)).hash


def test_bom_is_stripped_from_prompt(make_bundle: MakeBundle) -> None:
    bom = b"\xef\xbb\xbf" + DEFAULT_PROMPT.replace("\n", "\r\n").encode("utf-8")
    b_plain = load_bundle(make_bundle())
    b_bom = load_bundle(make_bundle(prompt_bytes=bom))
    assert b_bom.prompt == DEFAULT_PROMPT
    assert b_bom.hash == b_plain.hash


def test_hash_stable_with_crlf_yaml(make_bundle: MakeBundle) -> None:
    text = yaml.safe_dump(base_spec()).replace("\n", "\r\n")
    assert load_bundle(make_bundle()).hash == load_bundle(make_bundle(yaml_text=text)).hash


def test_hash_ignores_prompt_path(make_bundle: MakeBundle) -> None:
    spec = base_spec() | {"prompt_file": "renamed-prompt.md"}
    assert load_bundle(make_bundle()).hash == load_bundle(make_bundle(spec)).hash


def test_hash_ignores_name_and_version(make_bundle: MakeBundle) -> None:
    relabelled = base_spec() | {"name": "triage-experimental", "version": "9.9.9"}
    a = load_bundle(make_bundle())
    b = load_bundle(make_bundle(relabelled))
    assert (a.spec.name, a.spec.version) != (b.spec.name, b.spec.version)
    assert a.hash == b.hash


def test_hash_same_for_int_and_float_temperature(make_bundle: MakeBundle) -> None:
    as_int = base_spec()
    as_int["params"]["temperature"] = 0
    as_float = base_spec()
    as_float["params"]["temperature"] = 0.0
    assert load_bundle(make_bundle(as_int)).hash == load_bundle(make_bundle(as_float)).hash


def test_hash_same_for_omitted_and_null_optional_param(make_bundle: MakeBundle) -> None:
    omitted = base_spec()
    del omitted["params"]["top_p"]
    explicit_null = base_spec()
    explicit_null["params"]["top_p"] = None
    assert load_bundle(make_bundle(omitted)).hash == load_bundle(make_bundle(explicit_null)).hash


def _with(path: tuple[str, ...], value: Any) -> dict[str, Any]:
    spec = base_spec()
    target = spec
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return spec


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("model",), "mock/triage-other"),
        (("provider", "order"), ["other-provider"]),
        (("provider", "order"), ["mock", "other-provider"]),
        (("provider", "allow_fallbacks"), True),
        (("params", "temperature"), 0.3),
        (("params", "max_tokens"), 513),
        (("params", "top_p"), 0.95),
        (("params", "top_p"), None),
        (("params", "seed"), 8),
        (("params", "seed"), None),
    ],
    ids=lambda v: "/".join(v) if isinstance(v, tuple) else repr(v),
)
def test_hash_changes_with_behaviour(
    make_bundle: MakeBundle, path: tuple[str, ...], value: Any
) -> None:
    assert load_bundle(make_bundle()).hash != load_bundle(make_bundle(_with(path, value))).hash


def test_hash_changes_with_provider_order(make_bundle: MakeBundle) -> None:
    a = load_bundle(make_bundle(_with(("provider", "order"), ["p1", "p2"])))
    b = load_bundle(make_bundle(_with(("provider", "order"), ["p2", "p1"])))
    assert a.hash != b.hash


@pytest.mark.parametrize(
    "prompt",
    [
        DEFAULT_PROMPT + "Never disable MFA.\n",
        DEFAULT_PROMPT.rstrip("\n"),  # trailing newline is content
        DEFAULT_PROMPT.replace("JSON", "json"),
    ],
)
def test_hash_changes_with_prompt_content(make_bundle: MakeBundle, prompt: str) -> None:
    assert load_bundle(make_bundle()).hash != load_bundle(make_bundle(prompt=prompt)).hash


def test_cli_prints_identity(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(BASELINE_YAML)]) == 0
    out = capsys.readouterr().out
    expected = load_bundle(BASELINE_YAML)
    assert f"name:    {expected.spec.name}" in out
    assert f"version: {expected.spec.version}" in out
    assert f"hash:    {expected.hash}" in out
