"""Synthetic contracts of feature 023 (T016): payment term, term kind, advance and retention.

Each contract is a rules layout (`make_pdfs._RULES_*` clauses) with a section «3. Порядок оплаты»
built from the case's payment lines. With `truth=True` a `<name>.truth.json` file is written next
to the PDF with the expected result of the four payment fields. Text layer only; all names,
numbers and clauses are invented.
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
    _write,
)

PAYMENT_GENERATOR_VERSION = 1  # bump when a contract's text changes (R-14)

_PRICE_LINE = (
    "2.1. Цена Договора составляет 1 000 000 (один миллион) рублей 00 копеек без учёта НДС."
)
_PAYMENT_TITLE = "3. Порядок оплаты"
_ADVANCE_30 = (
    "3.1. Авансовый платеж в размере 30% от цены Договора перечисляется после подписания Договора."
)
_PAY_7 = (
    "3.2. Оплата выполненных работ производится в течение 7 рабочих дней с даты подписания акта."
)
_RETAIN_5 = (
    "3.3. Гарантийное удержание в размере 5% от цены Договора возвращается после приёмки работ."
)
_APPENDIX_RETAIN_3 = (
    "Приложение № 1 к Договору",
    "Гарантийное удержание по Приложению № 1 составляет 3% от цены Договора.",
)

# variant -> payment lines of section 3 (an empty tuple: the contract has no section 3)
_LINES: dict[str, tuple[str, ...]] = {
    "pay-base": (_ADVANCE_30, _PAY_7, _RETAIN_5),
    "pay-days-words": (
        _ADVANCE_30,
        "3.2. Оплата выполненных работ производится в течение семи (7) рабочих дней "
        "с даты подписания акта.",
        _RETAIN_5,
    ),
    "pay-days-paren": (
        _ADVANCE_30,
        "3.2. Оплата выполненных работ производится в течение 7 (семи) рабочих дней "
        "с даты подписания акта.",
        _RETAIN_5,
    ),
    "pay-calendar": (
        _ADVANCE_30,
        "3.2. Оплата выполненных работ производится в течение 10 (десяти) календарных дней "
        "с даты подписания акта.",
        _RETAIN_5,
    ),
    "pay-percent-words": (
        "3.1. Авансовый платеж в размере тридцать процентов от цены Договора перечисляется "
        "после подписания Договора.",
        _PAY_7,
        _RETAIN_5,
    ),
    "pay-percent-paren": (
        "3.1. Авансовый платеж в размере 30 (тридцать) процентов от цены Договора "
        "перечисляется после подписания Договора.",
        _PAY_7,
        _RETAIN_5,
    ),
    "pay-percent-space": (
        "3.1. Авансовый платеж в размере 30 % от цены Договора перечисляется "
        "после подписания Договора.",
        _PAY_7,
        _RETAIN_5,
    ),
    "pay-kind-other": (
        _ADVANCE_30,
        "3.2. Оплата выполненных работ производится в течение 5 (пяти) банковских дней "
        "с даты подписания акта.",
        _RETAIN_5,
    ),
    "pay-two-schemes": (
        "3.1. Основная схема: авансовый платеж в размере 30% от цены Договора перечисляется "
        "после подписания Договора.",
        "3.2. Основная схема: оплата выполненных работ производится в течение 7 рабочих дней "
        "с даты подписания акта.",
        "3.3. Основная схема: гарантийное удержание в размере 5% от цены Договора возвращается "
        "после приёмки работ.",
        "3.4. Особая схема, в случае исключения из реестра МСП: оплата производится в течение "
        "15 (пятнадцати) календарных дней с даты подписания акта.",
    ),
    "pay-retention-special": (
        _ADVANCE_30,
        _PAY_7,
        "3.3. Особая схема, в случае исключения из реестра МСП: гарантийное удержание в размере "
        "2% от цены Договора возвращается после приёмки работ.",
    ),
    "pay-advance-carried": (
        "3.1. Оплата производится в течение 7 рабочих дней с даты подписания акта; сумма оплаты "
        "определяется с учётом выплаченного авансового платежа.",
        _RETAIN_5,
    ),
    "pay-advance-none": ("3.1. Аванс не предусмотрен.", _PAY_7, _RETAIN_5),
    "pay-advance-sum": (
        "3.1. Аванс в размере 1 000 000 (один миллион) рублей 00 копеек перечисляется "
        "после подписания Договора.",
        _PAY_7,
        _RETAIN_5,
    ),
    "pay-advance-parts": (
        "3.1. Аванс 20% после подписания Договора, ещё 10% после поставки материалов.",
        _PAY_7,
        _RETAIN_5,
    ),
    "pay-term-date": (
        _ADVANCE_30,
        "3.2. Оплата производится не позднее 25 числа месяца, следующего за отчётным.",
        _RETAIN_5,
    ),
    "pay-no-kind": (
        _ADVANCE_30,
        "3.2. Оплата производится в течение 10 дней с даты подписания акта.",
        _RETAIN_5,
    ),
    "pay-stages": (
        _ADVANCE_30,
        "3.2. Оплата первого этапа производится в течение 7 рабочих дней "
        "с даты подписания акта этапа.",
        "3.3. Окончательная оплата выполненных работ производится в течение 14 (четырнадцати) "
        "календарных дней с даты подписания итогового акта.",
        _RETAIN_5,
    ),
    "pay-from-invoice": (
        _ADVANCE_30,
        "3.2. Оплата производится в течение 10 (десяти) рабочих дней "
        "с даты получения Заказчиком счёта.",
        _RETAIN_5,
    ),
    "pay-retention-twice": (_ADVANCE_30, _PAY_7, _RETAIN_5),
    "pay-none": (),
}

# variant -> extra page-2 text (the appendix that repeats the retention with another value)
_EXTRA: dict[str, tuple[str, ...]] = {"pay-retention-twice": _APPENDIX_RETAIN_3}

PAYMENT_VARIANTS: tuple[str, ...] = tuple(_LINES)

# variant -> (payment_days, payment_day_kind, advance_share, retention_share)
# each (result, value_normalized, proposed_value, reason); proposed_value and reason are set
# for «rejected» only (the reasons are the texts of data-model.md and T017)
Field = tuple[str, str | None, str | None, str | None]
_CONFLICT_REASON = "противоречие: в тексте несколько разных значений"
_KIND_REASON = "значение не из вариантов"
_NF: Field = ("not_found", None, None, None)
_DAYS_7: Field = ("found", "7", None, None)
_RABOCHIH: Field = ("found", "рабочих", None, None)
_KALEND: Field = ("found", "календарных", None, None)
_ADV_30: Field = ("found", "30", None, None)
_RET_5: Field = ("found", "5", None, None)

_FIELDS: dict[str, tuple[Field, Field, Field, Field]] = {
    "pay-base": (_DAYS_7, _RABOCHIH, _ADV_30, _RET_5),
    "pay-days-words": (_DAYS_7, _RABOCHIH, _ADV_30, _RET_5),
    "pay-days-paren": (_DAYS_7, _RABOCHIH, _ADV_30, _RET_5),
    "pay-calendar": (("found", "10", None, None), _KALEND, _ADV_30, _RET_5),
    "pay-percent-words": (_DAYS_7, _RABOCHIH, _ADV_30, _RET_5),
    "pay-percent-paren": (_DAYS_7, _RABOCHIH, _ADV_30, _RET_5),
    "pay-percent-space": (_DAYS_7, _RABOCHIH, _ADV_30, _RET_5),
    "pay-kind-other": (
        ("found", "5", None, None),
        ("rejected", None, "банковских", _KIND_REASON),
        _ADV_30,
        _RET_5,
    ),
    "pay-two-schemes": (_DAYS_7, _RABOCHIH, _ADV_30, _RET_5),
    "pay-retention-special": (_DAYS_7, _RABOCHIH, _ADV_30, ("found", "2", None, None)),
    "pay-advance-carried": (_DAYS_7, _RABOCHIH, _NF, _RET_5),
    "pay-advance-none": (_DAYS_7, _RABOCHIH, ("found", "0", None, None), _RET_5),
    "pay-advance-sum": (_DAYS_7, _RABOCHIH, _NF, _RET_5),
    "pay-advance-parts": (
        _DAYS_7,
        _RABOCHIH,
        ("rejected", None, "20", _CONFLICT_REASON),
        _RET_5,
    ),
    "pay-term-date": (_NF, _NF, _ADV_30, _RET_5),
    "pay-no-kind": (("found", "10", None, None), _NF, _ADV_30, _RET_5),
    "pay-stages": (("found", "14", None, None), _KALEND, _ADV_30, _RET_5),
    "pay-from-invoice": (("found", "10", None, None), _RABOCHIH, _ADV_30, _RET_5),
    "pay-retention-twice": (
        _DAYS_7,
        _RABOCHIH,
        _ADV_30,
        ("rejected", None, "5", _CONFLICT_REASON),
    ),
    "pay-none": (_NF, _NF, _NF, _NF),
}

_FIELD_NAMES = ("payment_days", "payment_day_kind", "advance_share", "retention_share")


def _field_truth(field: Field) -> dict[str, str | None]:
    result, value, proposed, reason = field
    return {
        "result": result,
        "value_normalized": value,
        "proposed_value": proposed,
        "reason": reason,
    }


def payment_truth(variant: str) -> dict[str, object]:
    """The expected result of the four payment fields for one variant."""
    fields = zip(_FIELD_NAMES, _FIELDS[variant], strict=True)
    return {
        "generator_version": PAYMENT_GENERATOR_VERSION,
        "variant": variant,
        "fields": {name: _field_truth(field) for name, field in fields},
    }


def payment_lines(variant: str) -> tuple[str, ...]:
    """The lines of section 3 of a variant (title first); empty for `pay-none`."""
    lines = _LINES[variant]
    if not lines:
        return ()
    return (_PAYMENT_TITLE, *lines)


def _contract_pages(variant: str) -> tuple[tuple[str, ...], ...]:
    number = f"П-{PAYMENT_VARIANTS.index(variant) + 1:02d}/2026"
    page1 = (
        f"ДОГОВОР ПОДРЯДА № {number}",
        "г. Энск",
        _RULES_PARTIES_A,
        *_RULES_SECTION_1,
        "2. Цена Договора",
        _PRICE_LINE,
        *payment_lines(variant),
        *_RULES_SECTION_4,
    )
    page2 = (
        *_CHECK_TERM_2027,
        *_RULES_SECTION_6,
        *_RULES_LIABILITY_PLAIN,
        *_RULES_SECTION_8,
        *_EXTRA.get(variant, ()),
    )
    return (page1, page2)


def make_payment_contract(path: str | Path, variant: str, *, truth: bool = False) -> Path:
    """Writes one contract (text layer only) to `path`; with `truth=True` also writes
    `<stem>.truth.json` next to it. Returns the PDF path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    pdf = _write(target, _extraction_pdf(_contract_pages(variant)))
    if truth:
        truth_path = target.with_name(f"{target.stem}.truth.json")
        truth_path.write_text(
            json.dumps(payment_truth(variant), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return pdf


def make_payment_contracts(directory: str | Path) -> list[Path]:
    """Writes the synthetic contracts of feature 023 (T016) with their truth files into the
    folder, in the order of `PAYMENT_VARIANTS`. Returns the PDF paths."""
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    return [make_payment_contract(root / f"{v}.pdf", v, truth=True) for v in PAYMENT_VARIANTS]
