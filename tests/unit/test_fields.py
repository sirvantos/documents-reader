"""The field sets equal the CHECKs of the migrations (feature 05, T006; feature 16, T003).

`PROTOTYPE_FIELDS` (the six fields of feature 05) is unchanged; feature 16 adds the group
`VAT_FIELDS` and the explicit set of extracted fields `EXTRACTED_FIELDS` (research R-3).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from docreader import catalog
from docreader.db import MIGRATIONS_DIR
from docreader.fields import (
    DISPLAY_NAMES,
    EXTRACTED_FIELDS,
    EXTRACTED_NAMES,
    FIELD_NAMES,
    GROUP_FIELDS,
    GROUP_NAMES,
    PAYMENT_FIELDS,
    PROTOTYPE_FIELDS,
    TERMS_FIELDS,
    VAT_FIELDS,
    Kind,
    Result,
    spec,
)
from docreader.stages import RunStage

SRC = Path(__file__).resolve().parents[2] / "src" / "docreader"
PROTOTYPE_NAMES = [
    "contract_number", "customer_name_short", "contractor_name_short",
    "amount_without_vat", "amount_with_vat", "contract_end_date",
]
VAT_NAMES = ["vat_rate", "vat_amount", "currency"]
PAYMENT_NAMES = ["payment_days", "payment_day_kind", "advance_share", "retention_share"]
TERMS_NAMES = ["work_end_date", "warranty_works_months", "performance_security_amount"]


def _check_values(migration: str, column: str, table: str | None = None) -> list[str]:
    """Values of `CHECK (column IN (...))` in a migration (of `table` when given), in order."""
    sql = (MIGRATIONS_DIR / migration).read_text(encoding="utf-8")
    if table is not None:
        start = sql.index(table)
        sql = sql[start:]
    match = re.search(rf"CHECK \({column} IN \(([^)]*)\)\)", sql)
    assert match, f"no CHECK on {column} in {migration}"
    return re.findall(r"'([a-z_]+)'", match.group(1))


# --- the prototype (feature 05) ------------------------------------------------------------


def test_field_names_equal_the_schema_check_in_order():
    assert list(FIELD_NAMES) == _check_values("0005_extraction.sql", "field")


def test_field_names_equal_the_schema_check_as_sets_and_counts():
    checked = _check_values("0005_extraction.sql", "field")
    assert len(FIELD_NAMES) == len(checked) == 6
    assert set(FIELD_NAMES) == set(checked)


def test_results_equal_the_schema_check():
    assert [r.value for r in Result] == _check_values("0005_extraction.sql", "result")


def test_prototype_fields_in_catalog_order_with_labels_and_kinds():
    assert [(f.name, f.label, f.kind) for f in PROTOTYPE_FIELDS] == [
        ("contract_number", "номер договора", Kind.IDENTIFIER),
        ("customer_name_short", "заказчик", Kind.NAME),
        ("contractor_name_short", "подрядчик", Kind.NAME),
        ("amount_without_vat", "цена без НДС", Kind.AMOUNT),
        ("amount_with_vat", "цена с НДС", Kind.AMOUNT),
        ("contract_end_date", "дата окончания", Kind.DATE),
    ]


def test_prototype_is_unchanged():
    assert list(FIELD_NAMES) == PROTOTYPE_NAMES
    assert [f.name for f in catalog.PROTOTYPE] == PROTOTYPE_NAMES


def test_spec_returns_the_field_by_name():
    assert spec("amount_with_vat").label == "цена с НДС"
    assert spec("contract_end_date").kind is Kind.DATE


def test_spec_raises_key_error_for_an_unknown_name():
    with pytest.raises(KeyError):
        spec("unknown_field")


def test_kind_values():
    assert [k.value for k in Kind] == [
        "identifier", "name", "amount", "date", "percent", "choice", "number",
    ]


def test_kinds_share_values_with_the_catalog():
    assert {k.value for k in Kind} <= {k.value for k in catalog.CatalogKind}


def test_extraction_run_stage():
    assert RunStage.EXTRACTION == "extraction"


# --- the group «НДС и валюта» (feature 16) --------------------------------------------------


def test_vat_fields_names_labels_and_kinds():
    assert [(f.name, f.label, f.kind) for f in VAT_FIELDS] == [
        ("vat_rate", "ставка НДС", Kind.PERCENT),
        ("vat_amount", "сумма НДС", Kind.AMOUNT),
        ("currency", "валюта", Kind.CHOICE),
    ]


def test_vat_fields_match_the_catalog():
    for f in VAT_FIELDS:
        entry = catalog.field(f.name)
        assert (f.label, f.kind.value, f.choices) == (entry.label, entry.kind.value, entry.choices)


def test_currency_choices():
    assert spec("currency").choices == ("RUB", "иное")
    assert spec("vat_rate").choices == ()


def test_extracted_fields_are_the_prototype_then_the_groups():
    assert EXTRACTED_FIELDS == PROTOTYPE_FIELDS + VAT_FIELDS + PAYMENT_FIELDS + TERMS_FIELDS
    assert len(EXTRACTED_FIELDS) == 16
    assert list(EXTRACTED_NAMES) == PROTOTYPE_NAMES + VAT_NAMES + PAYMENT_NAMES + TERMS_NAMES


def test_spec_finds_the_group_fields():
    assert spec("vat_rate").kind is Kind.PERCENT
    assert spec("currency").kind is Kind.CHOICE


def test_required_fields():
    # the five required prototype fields of feature 06 and, of the groups, only currency
    assert [f.name for f in EXTRACTED_FIELDS if f.required] == [
        "contract_number", "customer_name_short", "contractor_name_short",
        "amount_without_vat", "amount_with_vat", "currency",
    ]


def test_display_order_follows_the_catalog():
    assert list(DISPLAY_NAMES) == [
        "contract_number", "customer_name_short", "contractor_name_short",
        "amount_without_vat", "vat_rate", "vat_amount", "amount_with_vat", "currency",
        "payment_days", "payment_day_kind", "advance_share", "retention_share",
        "contract_end_date", "work_end_date", "warranty_works_months",
        "performance_security_amount",
    ]
    order = [f.name for f in catalog.CATALOG]
    assert sorted(DISPLAY_NAMES, key=order.index) == list(DISPLAY_NAMES)
    assert set(DISPLAY_NAMES) == set(EXTRACTED_NAMES)


@pytest.mark.parametrize(
    ("migration", "table"),
    [
        ("0011_vat_currency_fields.sql", "field_value"),
        ("0011_vat_currency_fields.sql", "field_check"),
        ("0011_vat_currency_fields.sql", "field_status"),
        ("0011_vat_currency_fields.sql", "field_decision"),
    ],
)
def test_0011_checks_hold_the_prototype_and_the_vat_group(migration: str, table: str):
    # migration 0011 (feature 16) holds the nine names of its time; 0012 adds the payment group
    assert _check_values(migration, "field", f"ALTER TABLE {table} ") == (
        PROTOTYPE_NAMES + VAT_NAMES
    )


# --- the group «Оплата» (feature 17) ---------------------------------------------------------


def test_payment_fields_names_labels_and_kinds():
    assert [(f.name, f.label, f.kind) for f in PAYMENT_FIELDS] == [
        ("payment_days", "срок оплаты, дней", Kind.NUMBER),
        ("payment_day_kind", "вид дней оплаты", Kind.CHOICE),
        ("advance_share", "доля аванса", Kind.PERCENT),
        ("retention_share", "гарантийное удержание", Kind.PERCENT),
    ]


def test_payment_fields_match_the_catalog():
    for f in PAYMENT_FIELDS:
        entry = catalog.field(f.name)
        assert (f.label, f.kind.value, f.choices) == (entry.label, entry.kind.value, entry.choices)


def test_payment_fields_are_optional():
    assert [f.required for f in PAYMENT_FIELDS] == [False, False, False, False]


def test_payment_day_kind_choices():
    assert spec("payment_day_kind").choices == ("рабочих", "календарных")
    assert spec("payment_days").choices == ()


def test_number_kind():
    assert Kind.NUMBER == "number"
    assert Kind.NUMBER.value == catalog.CatalogKind.NUMBER.value


def test_spec_finds_the_payment_fields():
    assert spec("payment_days").kind is Kind.NUMBER
    assert spec("payment_day_kind").kind is Kind.CHOICE
    assert spec("advance_share").label == "доля аванса"
    assert spec("retention_share").kind is Kind.PERCENT


def test_field_names_stay_the_prototype():
    assert list(FIELD_NAMES) == PROTOTYPE_NAMES
    assert not set(FIELD_NAMES) & set(PAYMENT_NAMES)


def test_group_names_are_the_vat_payment_and_terms_fields():
    assert GROUP_FIELDS == VAT_FIELDS + PAYMENT_FIELDS + TERMS_FIELDS
    assert list(GROUP_NAMES) == VAT_NAMES + PAYMENT_NAMES + TERMS_NAMES
    assert not set(GROUP_NAMES) & set(FIELD_NAMES)
    assert set(GROUP_NAMES) | set(FIELD_NAMES) == set(EXTRACTED_NAMES)


@pytest.mark.parametrize("table", ["field_value", "field_check", "field_status", "field_decision"])
def test_0012_checks_hold_the_extracted_names(table: str):
    # migration 0012 (feature 17): the thirteen names of its time (0013 adds the terms group)
    assert _check_values(
        "0012_payment_terms_fields.sql", "field", f"ADD CONSTRAINT {table}_field_check "
    ) == PROTOTYPE_NAMES + VAT_NAMES + PAYMENT_NAMES


def test_0008_checks_hold_the_prototype():
    for table in ("field_check", "field_status", "field_decision"):
        assert _check_values("0008_checks.sql", "field", f"CREATE TABLE {table} ") == list(
            FIELD_NAMES
        )


# --- the group «Сроки и гарантия» (feature 18, specs/024-work-term-warranty) ------------------


def test_terms_fields_names_labels_and_kinds():
    assert [(f.name, f.label, f.kind) for f in TERMS_FIELDS] == [
        ("work_end_date", "срок окончания работ", Kind.DATE),
        ("warranty_works_months", "гарантия на работы, месяцев", Kind.NUMBER),
        ("performance_security_amount", "обеспечение исполнения", Kind.AMOUNT),
    ]


def test_terms_fields_match_the_catalog_kinds_and_order():
    for f in TERMS_FIELDS:
        entry = catalog.field(f.name)
        assert (f.kind.value, f.choices) == (entry.kind.value, entry.choices)
    order = [f.name for f in catalog.CATALOG]
    assert sorted(TERMS_NAMES, key=order.index) == TERMS_NAMES


def test_terms_fields_are_optional():
    assert [f.required for f in TERMS_FIELDS] == [False, False, False]


def test_terms_names_are_in_the_extracted_and_group_sets_not_the_prototype():
    assert set(TERMS_NAMES) <= set(EXTRACTED_NAMES)
    assert set(TERMS_NAMES) <= set(GROUP_NAMES)
    assert not set(TERMS_NAMES) & set(FIELD_NAMES)
    assert list(FIELD_NAMES) == PROTOTYPE_NAMES


def test_spec_finds_the_terms_fields():
    assert spec("work_end_date").kind is Kind.DATE
    assert spec("warranty_works_months").kind is Kind.NUMBER
    assert spec("performance_security_amount").label == "обеспечение исполнения"
    assert spec("performance_security_amount").kind is Kind.AMOUNT


@pytest.mark.parametrize("table", ["field_value", "field_check", "field_status", "field_decision"])
def test_0013_checks_hold_the_extracted_names(table: str):
    # migration 0013 (feature 18): the sixteen extracted names, in order
    assert _check_values(
        "0013_work_term_warranty_fields.sql", "field", f"ADD CONSTRAINT {table}_field_check "
    ) == list(EXTRACTED_NAMES)
    assert len(EXTRACTED_NAMES) == 16


def test_display_order_puts_the_terms_after_the_payment_group():
    names = list(DISPLAY_NAMES)
    assert names[names.index("retention_share") + 1:] == [
        "contract_end_date", "work_end_date", "warranty_works_months",
        "performance_security_amount",
    ]


# --- which module uses which set (research R-3) --------------------------------------------

# Modules that go over every extracted field, by name in their source. `docview` has no
# set of its own: it shows the fields of the `fieldview` view (test_fieldview_vat.py).
EXTRACTED_MODULES = [
    "extraction", "verify", "checks", "evaluation", "checks_eval", "fieldview",
]
# Modules that take the extracted set from `checks.FIELDS`.
VIA_CHECKS_MODULES = ["check_queue", "decisions"]
# Modules that stay on the six prototype fields.
PROTOTYPE_MODULES = [
    "rules", "review", "review_page", "blind", "table_query", "table_answer", "table_prompt",
]
_EXTRACTED_MARKS = ("EXTRACTED_", "VAT_FIELDS", "DISPLAY_NAMES", "checks.FIELDS")
# The task of tasks.md that moves the module to its set; strict: a passing test fails
# until its mark is removed.
_PENDING: dict[str, str] = {}


def _pending(modules: list[str]) -> list[object]:
    return [
        pytest.param(m, marks=pytest.mark.xfail(strict=True, reason=_PENDING[m]))
        if m in _PENDING else m
        for m in modules
    ]


def _source(module: str) -> str:
    return (SRC / f"{module}.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("module", _pending(EXTRACTED_MODULES))
def test_extracted_modules_use_the_extracted_set(module: str):
    assert "EXTRACTED_" in _source(module) or "DISPLAY_NAMES" in _source(module)


@pytest.mark.parametrize("module", VIA_CHECKS_MODULES)
def test_queue_and_decisions_use_the_checks_set(module: str):
    source = _source(module)
    imported = re.search(r"from docreader\.checks import \([^)]*\bFIELDS,", source)
    assert "checks.FIELDS" in source or imported
    assert "FIELD_NAMES" not in source and "PROTOTYPE_FIELDS" not in source


@pytest.mark.parametrize("module", _pending(PROTOTYPE_MODULES))
def test_prototype_modules_do_not_use_the_extracted_set(module: str):
    source = _source(module)
    assert not [mark for mark in _EXTRACTED_MARKS if mark in source]


def test_checks_fields_are_the_extracted_fields():
    from docreader import checks

    assert set(checks.FIELDS) == set(EXTRACTED_NAMES)


def test_table_answer_keeps_the_prototype():
    from docreader import table_answer

    assert list(table_answer.FIELDS) == list(FIELD_NAMES)
