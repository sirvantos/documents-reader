"""The extracted fields and their kinds and results (feature 05; feature 16).

Research R-6 and R-15 of specs/005-field-extraction: the six fields of the end-to-end
prototype, in catalog order. Feature 16 (specs/022-vat-currency-fields, research R-3) adds
the group «НДС и валюта», extracted by its own request, and the explicit set of extracted
fields: the prototype, then the group. `FIELD_NAMES` stays the six prototype names.

`Result` must equal the CHECK on `field_value.result` in `0005_extraction.sql`; the
extracted names must equal the CHECK on `field` in `0011_vat_currency_fields.sql`
(tests/unit/test_fields.py checks both).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Kind(StrEnum):
    """How a field's value is recognised and normalised (same values as the catalog kinds)."""

    IDENTIFIER = "identifier"
    NAME = "name"
    AMOUNT = "amount"
    DATE = "date"
    PERCENT = "percent"
    CHOICE = "choice"


class Result(StrEnum):
    """Outcome of extracting one field of one document."""

    FOUND = "found"
    NOT_FOUND = "not_found"
    REJECTED = "rejected"
    FAILED = "failed"


@dataclass(frozen=True)
class FieldSpec:
    """One field: its name in the schema, its label in Russian and its kind.

    `required`: «не найдено» needs review (rule `required` of feature 06); `choices`: the
    catalog variants of a `choice` field (equal to `catalog.field(name).choices`, which a
    test checks: the catalog imports this module, so it cannot be read from there).
    """

    name: str
    label: str
    kind: Kind
    required: bool = False
    choices: tuple[str, ...] = ()


PROTOTYPE_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("contract_number", "номер договора", Kind.IDENTIFIER, required=True),
    FieldSpec("customer_name_short", "заказчик", Kind.NAME, required=True),
    FieldSpec("contractor_name_short", "подрядчик", Kind.NAME, required=True),
    FieldSpec("amount_without_vat", "цена без НДС", Kind.AMOUNT, required=True),
    FieldSpec("amount_with_vat", "цена с НДС", Kind.AMOUNT, required=True),
    FieldSpec("contract_end_date", "дата окончания", Kind.DATE),
)

# The group «НДС и валюта» (feature 16): its own request and prompt version.
VAT_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("vat_rate", "ставка НДС", Kind.PERCENT),
    FieldSpec("vat_amount", "сумма НДС", Kind.AMOUNT),
    FieldSpec("currency", "валюта", Kind.CHOICE, required=True, choices=("RUB", "иное")),
)

EXTRACTED_FIELDS: tuple[FieldSpec, ...] = PROTOTYPE_FIELDS + VAT_FIELDS

FIELD_NAMES: tuple[str, ...] = tuple(field.name for field in PROTOTYPE_FIELDS)
VAT_NAMES: tuple[str, ...] = tuple(field.name for field in VAT_FIELDS)
EXTRACTED_NAMES: tuple[str, ...] = tuple(field.name for field in EXTRACTED_FIELDS)

# The order of the catalog (`docs/field-catalog.md`), for showing the fields: the group
# stands next to the price.
DISPLAY_NAMES: tuple[str, ...] = (
    "contract_number", "customer_name_short", "contractor_name_short",
    "amount_without_vat", "vat_rate", "vat_amount", "amount_with_vat", "currency",
    "contract_end_date",
)

_BY_NAME: dict[str, FieldSpec] = {field.name: field for field in EXTRACTED_FIELDS}


def spec(name: str) -> FieldSpec:
    """The extracted field with this name; KeyError for an unknown name."""
    try:
        return _BY_NAME[name]
    except KeyError:
        raise KeyError(f"unknown field: {name}") from None


def display_order(names: list[str]) -> list[str]:
    """`names` of extracted fields in the order of showing; unknown names are dropped."""
    wanted = set(names)
    return [name for name in DISPLAY_NAMES if name in wanted]
