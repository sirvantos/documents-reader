"""The key script of the queue tab (feature 12e, T014; contracts/review.md §3 «Клавиши»)."""

from __future__ import annotations

import re

from docreader.screen import REVIEW_KEYS_JS

PAIRS = {
    "Digit1": "review-confirm", "Numpad1": "review-confirm",
    "Digit3": "review-correct", "Numpad3": "review-correct",
    "Digit4": "review-absent", "Numpad4": "review-absent",
    "Digit0": "review-skip", "Numpad0": "review-skip",
}


def test_is_a_script_element() -> None:
    text = REVIEW_KEYS_JS.strip()
    assert text.startswith("<script>") and text.endswith("</script>")


def test_every_key_maps_to_its_button() -> None:
    for code, elem in PAIRS.items():
        assert re.search(rf"""['"]{code}['"]\s*:\s*['"]{elem}['"]""", REVIEW_KEYS_JS), code


def test_no_other_digit_is_mapped() -> None:
    codes = set(re.findall(r"""['"]((?:Digit|Numpad)\d)['"]""", REVIEW_KEYS_JS))
    assert codes == set(PAIRS)


def test_the_conditions_that_stop_a_key() -> None:
    js = REVIEW_KEYS_JS
    for tag in ("INPUT", "TEXTAREA", "SELECT"):
        assert tag in js.upper()
    for modifier in ("ctrlKey", "altKey", "metaKey"):
        assert modifier in js
    assert "offsetParent === null" in js
    assert "keydown" in js
    assert ".code" in js


def test_no_external_reference() -> None:
    assert "http" not in REVIEW_KEYS_JS
    assert "src=" not in REVIEW_KEYS_JS
