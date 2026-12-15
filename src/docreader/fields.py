"""The extracted fields and their kinds and results (feature 05; feature 16).

Research R-6 and R-15 of specs/005-field-extraction: the six fields of the end-to-end
prototype, in catalog order. Feature 16 (specs/022-vat-currency-fields, research R-3) adds
the group «НДС и валюта», extracted by its own request, and the explicit set of extracted
fields: the prototype, then the group. `FIELD_NAMES` stays the six prototype names.
Feature 17 (specs/023-payment-terms-fields) adds the group «Оплата» and the kind `number`.
Feature 18 (specs/024-work-term-warranty) adds the group «Сроки и гарантия».

`Result` must equal the CHECK on `field_value.result` in `0005_extraction.sql`; the
extracted names must equal the CHECK on `field` of the latest field migration
(tests/unit/test_fields.py, tests/integration/test_migration_0012.py).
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
    NUMBER = "number"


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

# The group «Оплата» (feature 17): its own request and prompt version; all optional.
PAYMENT_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("payment_days", "срок оплаты, дней", Kind.NUMBER),
    FieldSpec(
        "payment_day_kind", "вид дней оплаты", Kind.CHOICE, choices=("рабочих", "календарных")
    ),
    FieldSpec("advance_share", "доля аванса", Kind.PERCENT),
    FieldSpec("retention_share", "гарантийное удержание", Kind.PERCENT),
)

# The group «Сроки и гарантия» (feature 18, specs/024-work-term-warranty): all optional.
TERMS_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("work_end_date", "срок окончания работ", Kind.DATE),
    FieldSpec("warranty_works_months", "гарантия на работы, месяцев", Kind.NUMBER),
    FieldSpec("performance_security_amount", "обеспечение исполнения", Kind.AMOUNT),
)

# The fields of every group (extracted by a request of their own, after the prototype).
GROUP_FIELDS: tuple[FieldSpec, ...] = VAT_FIELDS + PAYMENT_FIELDS + TERMS_FIELDS
EXTRACTED_FIELDS: tuple[FieldSpec, ...] = PROTOTYPE_FIELDS + GROUP_FIELDS

FIELD_NAMES: tuple[str, ...] = tuple(field.name for field in PROTOTYPE_FIELDS)
VAT_NAMES: tuple[str, ...] = tuple(field.name for field in VAT_FIELDS)
GROUP_NAMES: tuple[str, ...] = tuple(field.name for field in GROUP_FIELDS)
EXTRACTED_NAMES: tuple[str, ...] = tuple(field.name for field in EXTRACTED_FIELDS)

# The order of the catalog (`docs/field-catalog.md`), for showing the fields: the VAT group
# stands next to the price, the payment group after it, before the dates; the terms group
# follows the end date.
DISPLAY_NAMES: tuple[str, ...] = (
    "contract_number", "customer_name_short", "contractor_name_short",
    "amount_without_vat", "vat_rate", "vat_amount", "amount_with_vat", "currency",
    "payment_days", "payment_day_kind", "advance_share", "retention_share",
    "contract_end_date", "work_end_date", "warranty_works_months",
    "performance_security_amount",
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
