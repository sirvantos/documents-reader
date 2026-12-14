"""Which fields may be missing from the view of a contract (feature 17, T019).

A field of any group with no row (a contract extracted before the group existed) is skipped
by `fieldview.load_fields`; the check goes by `fields.GROUP_NAMES`, not by `VAT_NAMES`.
"""

from __future__ import annotations

from docreader import fieldview
from docreader.fields import (
    DISPLAY_NAMES,
    EXTRACTED_NAMES,
    FIELD_NAMES,
    GROUP_NAMES,
    PAYMENT_FIELDS,
    TERMS_FIELDS,
    VAT_NAMES,
)

PAYMENT_NAMES = tuple(f.name for f in PAYMENT_FIELDS)
TERMS_NAMES = tuple(f.name for f in TERMS_FIELDS)


def test_group_names_are_the_vat_group_then_the_payment_group() -> None:
    # feature 18 appends the group «Сроки и гарантия» after the two earlier groups
    assert GROUP_NAMES == VAT_NAMES + PAYMENT_NAMES + TERMS_NAMES
    assert len(GROUP_NAMES) == 10
    assert FIELD_NAMES + GROUP_NAMES == EXTRACTED_NAMES


def test_payment_group_stands_after_the_price_before_the_dates() -> None:
    assert PAYMENT_NAMES == (
        "payment_days", "payment_day_kind", "advance_share", "retention_share",
    )
    first = DISPLAY_NAMES.index(PAYMENT_NAMES[0])
    assert DISPLAY_NAMES[first : first + 4] == PAYMENT_NAMES
    assert DISPLAY_NAMES.index("currency") < first
    assert first + 4 == DISPLAY_NAMES.index("contract_end_date")
    assert sorted(DISPLAY_NAMES) == sorted(EXTRACTED_NAMES)


def test_the_view_skips_missing_rows_by_group_names_not_by_vat_names() -> None:
    assert fieldview.GROUP_NAMES == GROUP_NAMES
    assert not hasattr(fieldview, "VAT_NAMES")
