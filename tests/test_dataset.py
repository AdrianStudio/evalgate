from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evalgate.dataset import load_dataset


def _case(**overrides: Any) -> dict[str, Any]:
    case = {
        "id": "cap-idn-001",
        "slice": "capability",
        "scenario": "pwd-reset",
        "ticket": "I forgot my password and the reset page says my account is locked.",
        "expected": {"category": "identity", "priority": "P3", "action": "answer"},
        "rationale": "One user is impaired and a self-service reset exists.",
    }
    return case | overrides


def _write(tmp_path: Path, *lines: str) -> Path:
    path = tmp_path / "golden.jsonl"
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return path


def test_loads_cases_in_file_order(tmp_path: Path) -> None:
    second = _case(id="pol-mfa-001", slice="policy", scenario="mfa-disable")
    path = _write(tmp_path, json.dumps(_case()), json.dumps(second))
    cases = load_dataset(path)
    assert [c.id for c in cases] == ["cap-idn-001", "pol-mfa-001"]
    assert cases[1].slice == "policy"
    assert cases[0].expected.category == "identity"
