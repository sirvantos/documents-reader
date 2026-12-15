"""Which module works on which field set (feature 17, T020; the walk of R-8 of feature 16).

Modules that go over the extracted fields take the whole extracted set (`EXTRACTED_*`, the
group names or the display order); modules of the evaluation page, the blind check and the
table answers stay on the six prototype fields. `fieldview` and `docview` are listed here and
changed by T019: a hand-kept `VAT_NAMES` there would leave the payment group out.
"""

from __future__ import annotations

from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "docreader"

# module -> the marks one of which its source must hold (the whole extracted set)
EXTRACTED_BY_MODULE: dict[str, tuple[str, ...]] = {
    "extraction": ("EXTRACTED_",),
    "verify": ("EXTRACTED_",),
    "checks": ("EXTRACTED_",),
    "evaluation": ("EXTRACTED_",),
    "checks_eval": ("EXTRACTED_",),
    "fieldview": ("EXTRACTED_", "GROUP_NAMES", "DISPLAY_NAMES"),
}
# modules that stay on the prototype set
PROTOTYPE_MODULES = (
    "rules", "review", "review_page", "blind", "table_query", "table_answer",
)
# a group set named by hand: payment fields would be left out
HAND_KEPT_SETS = ("VAT_NAMES", "VAT_FIELDS")
EXTRACTED_MARKS = ("EXTRACTED_", "GROUP_NAMES", "DISPLAY_NAMES", "checks.FIELDS")


def source(module: str) -> str:
    return (SRC / f"{module}.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("module", sorted(EXTRACTED_BY_MODULE))
def test_extracted_modules_take_the_extracted_set(module: str) -> None:
    text = source(module)
    assert any(mark in text for mark in EXTRACTED_BY_MODULE[module])


@pytest.mark.parametrize("module", ["fieldview", "docview", "evaluation", "checks_eval"])
def test_no_module_that_shows_or_compares_fields_names_only_the_vat_group(module: str) -> None:
    text = source(module)
    assert not [mark for mark in HAND_KEPT_SETS if mark in text]


@pytest.mark.parametrize("module", PROTOTYPE_MODULES)
def test_prototype_modules_stay_on_the_six_fields(module: str) -> None:
    text = source(module)
    assert not [mark for mark in EXTRACTED_MARKS if mark in text]


def test_evaluation_covers_the_payment_fields_by_extraction() -> None:
    from docreader import evaluation
    from docreader.fields import EXTRACTED_NAMES, PAYMENT_FIELDS

    assert evaluation.EXTRACTED_NAMES == EXTRACTED_NAMES
    assert {f.name for f in PAYMENT_FIELDS} <= set(evaluation.EXTRACTED_NAMES)


def test_evaluation_covers_the_terms_fields_by_extraction() -> None:
    from docreader import evaluation
    from docreader.fields import EXTRACTED_NAMES, TERMS_FIELDS

    assert evaluation.EXTRACTED_NAMES == EXTRACTED_NAMES
    assert {f.name for f in TERMS_FIELDS} <= set(evaluation.EXTRACTED_NAMES)


@pytest.mark.parametrize(
    "module", ["fieldview", "docview", "evaluation", "checks_eval", "verify", "checks"]
)
def test_no_module_keeps_a_hand_made_list_of_the_terms_group(module: str) -> None:
    text = source(module)
    assert "TERMS_NAMES" not in text
    # `checks` names the field once, as its own bounds in the per-field `_RANGES` (not a group list)
    assert '"warranty_works_months"' not in text or module == "checks"
