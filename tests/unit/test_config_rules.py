"""F-023 (feature 15, T064): the rules of settings.toml written once.

- `config._range(key, kind, lo, hi)`: a range rule whose text is made from its bounds, so the
  check and the message cannot disagree;
- `config._MODEL_SERVER_RULES`: `base_url` (only this machine, principle I) and `model` of the
  three model servers — `[extraction]`, `[embedding]`, `[reranker]` — are the same rules.

The messages stay letter for letter (existing `test_config*`). Written by the main session
before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

import pytest

from docreader import config


@pytest.mark.parametrize(
    ("kind", "lo", "hi", "text"),
    [
        (int, 1, 200, "целое от 1 до 200"),
        (int, 1, 1_000_000, "целое от 1 до 1000000"),
        (float, 0, 2, "число от 0 до 2"),
    ],
)
def test_range_rule_text_from_its_bounds(kind: type, lo: int, hi: int, text: str) -> None:
    field, rule_kind, check, message = config._range("x", kind, lo, hi)
    assert (field, rule_kind, message) == ("x", kind, text)
    assert check(kind(lo)) and check(kind(hi))
    assert not check(kind(lo) - 1) and not check(kind(hi) + 1)


@pytest.mark.parametrize("key", ["base_url", "model"])
def test_model_servers_share_their_rules(key: str) -> None:
    rule = config._MODEL_SERVER_RULES[key]
    for section in ("extraction", "embedding", "reranker"):
        assert config._SCHEMA[section][key] is rule, section


def test_model_server_address_only_on_this_machine() -> None:
    _, _, check, _ = config._MODEL_SERVER_RULES["base_url"]
    assert check("http://127.0.0.1:8080/v1")
    assert not check("http://10.0.0.5:8080/v1")  # noqa: DR101 — чужой адрес, который защита должна отклонить
