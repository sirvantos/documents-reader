"""Synthetic contracts of feature 16 (T012): VAT rate, VAT amount and currency.

Each contract is a feature 06 layout (`make_pdfs._rules_pages`) with another price section.
With `truth=True` a `<name>.truth.json` file is written next to the PDF with the expected
result of the three fields. Text layer only; all names and numbers are fictional.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.synthetic.make_pdfs import (
    _CHECK_TERM_2027,
    _RULES_LIABILITY_PLAIN,
    _RULES_PARTIES_A,
    _RULES_SECTION_1,
    _RULES_SECTION_4,
    _RULES_SECTION_6,
    _RULES_SECTION_8,
    _extraction_pdf,
    _rules_pages,
    _write,
)

VAT_GENERATOR_VERSION = 1  # bump when a contract's text changes (R-14)

_BASE_BODY = (
    "2.1. Цена Договора составляет 1 000 000 (один миллион) рублей 00 копеек без учёта НДС, "
    "НДС 20% — 200 000 (двести тысяч) рублей 00 копеек, всего с учётом НДС "
    "1 200 000 (один миллион двести тысяч) рублей 00 копеек.",
)
_SPACED_BODY = (
    "2.1. Цена Договора составляет 1 000 000 (один миллион) рублей 00 копеек без учёта НДС, "
    "НДС 20 % — 200 000 (двести тысяч) рублей 00 копеек, всего с учётом НДС "
    "1 200 000 (один миллион двести тысяч) рублей 00 копеек.",
)
_BRACKET_BODY = (
    "2.1. Цена Договора составляет 1 000 000 (один миллион) рублей 00 копеек без учёта НДС, "
    "сумма НДС 200 000 (двести тысяч) рублей 00 копеек, всего с НДС (20%) "
    "1 200 000 (один миллион двести тысяч) рублей 00 копеек.",
)
_WORDS_BODY = (
    "2.1. Цена Договора составляет 1 000 000 (один миллион) рублей 00 копеек без учёта НДС, "
    "НДС по ставке двадцать процентов — 200 000 (двести тысяч) рублей 00 копеек, "
    "всего с учётом НДС 1 200 000 (один миллион двести тысяч) рублей 00 копеек.",
)
_RUB_SHORT_BODY = (
    "2.1. Цена Договора составляет 1 000 000 руб. 00 коп. без учёта НДС, "
    "НДС 20% — 200 000 руб. 00 коп., всего с учётом НДС 1 200 000 руб. 00 коп.",
)
_EXEMPT_BODY = (
    "2.1. Цена Договора составляет 900 000 (девятьсот тысяч) рублей 00 копеек, НДС не облагается.",
)
_USD_BODY = ("2.1. Цена Договора составляет 100 000 (сто тысяч) долларов США, НДС не облагается.",)
_EUR_BODY = ("2.1. Цена Договора составляет 50 000 (пятьдесят тысяч) евро, в том числе НДС 20%.",)
_NONE_BODY = ("2.1. Цена Договора определяется сметой.",)
_YEARS_BODY = (
    "2.1. Цена работ в 2026 году — 400 000 (четыреста тысяч) рублей 00 копеек без учёта НДС.",
    "2.2. Цена работ в 2027 году — 600 000 (шестьсот тысяч) рублей 00 копеек без учёта НДС.",
    "2.3. Общая цена Договора составляет 1 000 000 (один миллион) рублей 00 копеек без учёта "
    "НДС, НДС 20% — 200 000 (двести тысяч) рублей 00 копеек, всего с учётом НДС "
    "1 200 000 (один миллион двести тысяч) рублей 00 копеек.",
)
# The price section of vat-order is section 3; its only line is the base line renumbered 3.1.
_ORDER_BODY = (_BASE_BODY[0].replace("2.1. ", "3.1. ", 1),)
_ORDER_SECTIONS = (
    "2. Предмет Договора",
    "2.1. Подрядчик выполняет работы по ремонту кровли.",
    "3. Стоимость работ",
)
_CONFLICT_APPENDIX = (
    "6. Приложения",
    "6.1. Расчёт стоимости в приложении выполнен с НДС 10%.",
)

_PRICE_TITLE = "2. Цена Договора"
_ORDER_TITLE = "3. Стоимость работ"

# variant -> (vat_rate, vat_amount, currency) truth, each (result, value_normalized)
Field = tuple[str, str | None]
_RATE_20: Field = ("found", "20")
_RATE_0: Field = ("found", "0")
_AMOUNT: Field = ("found", "200000.00")
_RUB: Field = ("found", "RUB")
_OTHER: Field = ("found", "иное")
_NONE: Field = ("not_found", None)
_CONFLICT: Field = ("conflict", None)

_FIELDS: dict[str, tuple[Field, Field, Field]] = {
    "vat-base": (_RATE_20, _AMOUNT, _RUB),
    "vat-spaced": (_RATE_20, _AMOUNT, _RUB),
    "vat-bracket": (_RATE_20, _AMOUNT, _RUB),
    "vat-words": (_RATE_20, _AMOUNT, _RUB),
    "vat-rub-short": (_RATE_20, _AMOUNT, _RUB),
    "vat-exempt": (_RATE_0, _NONE, _RUB),
    "vat-usd": (_RATE_0, _NONE, _OTHER),
    "vat-eur": (_RATE_20, _NONE, _OTHER),
    "vat-none": (_NONE, _NONE, _NONE),
    "vat-conflict": (_CONFLICT, _AMOUNT, _RUB),
    "vat-years": (_RATE_20, _AMOUNT, _RUB),
    "vat-order": (_RATE_20, _AMOUNT, _RUB),
}

_BODIES: dict[str, tuple[str, ...]] = {
    "vat-base": _BASE_BODY,
    "vat-spaced": _SPACED_BODY,
    "vat-bracket": _BRACKET_BODY,
    "vat-words": _WORDS_BODY,
    "vat-rub-short": _RUB_SHORT_BODY,
    "vat-exempt": _EXEMPT_BODY,
    "vat-usd": _USD_BODY,
    "vat-eur": _EUR_BODY,
    "vat-none": _NONE_BODY,
    "vat-conflict": _BASE_BODY,
    "vat-years": _YEARS_BODY,
    "vat-order": _ORDER_BODY,
}

VAT_VARIANTS: tuple[str, ...] = tuple(_FIELDS)


def _field_truth(field: Field) -> dict[str, str | None]:
    result, value = field
    return {"result": result, "value_normalized": value}


def vat_truth(variant: str) -> dict[str, object]:
    """The expected result of vat_rate, vat_amount and currency for one variant."""
    rate, amount, currency = _FIELDS[variant]
    return {
        "generator_version": VAT_GENERATOR_VERSION,
        "variant": variant,
        "price_section": "3" if variant == "vat-order" else "2",
        "fields": {
            "vat_rate": _field_truth(rate),
            "vat_amount": _field_truth(amount),
            "currency": _field_truth(currency),
        },
    }


def price_lines(variant: str) -> tuple[str, ...]:
    """The lines of the price section of a variant (title first), plus the appendix
    section of vat-conflict, which also states a VAT rate."""
    title = _ORDER_TITLE if variant == "vat-order" else _PRICE_TITLE
    lines = (title, *_BODIES[variant])
    if variant == "vat-conflict":
        lines = (*lines, *_CONFLICT_APPENDIX)
    return lines


def _contract_pages(variant: str) -> tuple[tuple[str, ...], ...]:
    number = f"В-{VAT_VARIANTS.index(variant) + 1:02d}/2026"
    head = (f"ДОГОВОР ПОДРЯДА № {number}", "г. Энск")
    if variant == "vat-order":
        page1 = (
            *head,
            _RULES_PARTIES_A,
            *_RULES_SECTION_1,
            *_ORDER_SECTIONS,
            *_ORDER_BODY,
            *_RULES_SECTION_4,
        )
        page2 = (*_CHECK_TERM_2027, *_RULES_SECTION_6, *_RULES_LIABILITY_PLAIN, *_RULES_SECTION_8)
        return (page1, page2)
    pages = _rules_pages(
        head, _RULES_PARTIES_A, _BODIES[variant], _CHECK_TERM_2027, _RULES_LIABILITY_PLAIN
    )
    if variant == "vat-conflict":
        pages = (pages[0], (*pages[1], *_CONFLICT_APPENDIX))
    return pages


def make_vat_contract(path: str | Path, variant: str, *, truth: bool = False) -> Path:
    """Writes one contract (text layer only) to `path`; with `truth=True` also writes
    `<stem>.truth.json` next to it. Returns the PDF path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    pdf = _write(target, _extraction_pdf(_contract_pages(variant)))
    if truth:
        truth_path = target.with_name(f"{target.stem}.truth.json")
        truth_path.write_text(
            json.dumps(vat_truth(variant), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return pdf


def make_vat_contracts(directory: str | Path) -> list[Path]:
    """Writes the twelve synthetic contracts of feature 16 (T012) with their truth files
    into the folder, in the order of `VAT_VARIANTS`. Returns the PDF paths."""
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    return [make_vat_contract(root / f"{v}.pdf", v, truth=True) for v in VAT_VARIANTS]
