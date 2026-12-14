"""Synthetic contracts of feature 024 (T014): work end date, warranty and performance security.

Each contract has the sections «Сроки выполнения Работ», «Гарантии» and «Обеспечение исполнения»
(or the case's own section title), a penalty section, a validity section and requisites. With
`truth=True` a `<name>.truth.json` file is written next to the PDF with the expected result of
the four fields, the section and the quote (the logical line of the text) of each found value.
Text layer only; all names, numbers and clauses are invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

from tests.synthetic.make_pdfs import _RULES_PARTIES_A, _extraction_pdf, _write

TERMS_GENERATOR_VERSION = 2 # bump when a variant's text or truth changes (R-14)

_CONFLICT_REASON = "противоречие: в тексте несколько разных значений"

_H_WORK = "3. Сроки выполнения Работ"
_H_ACCEPT = "3. Приёмка Работ"
_H_WARRANTY = "4. Гарантии"
_H_SECURITY = "5. Обеспечение исполнения"
_H_LIABILITY = "6. Ответственность"
_H_END = "7. Срок действия Договора"
_H_REQUISITES = "8. Адреса и реквизиты сторон"

_SUBJECT = (
    "1.1. Подрядчик выполняет работы по ремонту здания, а Заказчик принимает "
    "и оплачивает результат работ."
)
_PRICE = "2.1. Цена Договора составляет 41 464 741 рубль 21 копейка без учёта НДС."
_PENALTY = (
    "6.1. За просрочку выполнения Работ Подрядчик уплачивает неустойку в размере 0,1% "
    "от цены Договора за каждый день просрочки."
)
_GUARANTEE_SECURITY_6 = "6.2. Обеспечение гарантийных обязательств составляет 5% от цены Договора."
_CUSTOMER = "Заказчик: ООО «Альфа», ИНН 0000000000"
_CONTRACTOR = "Подрядчик: ООО «Бета», ИНН 0000000001"
_NOT_PROVIDED = "5.1. Обеспечение исполнения: обеспечение не предусмотрено."
_ACCEPT_LINE = (
    "3.1. Приёмка Работ производится Заказчиком в течение 10 рабочих дней "
    "с даты уведомления."
)
_APPENDIX_TITLE = "Приложение № 2 к Договору"
_APPENDIX_STAGE = "Этап 1 — до 30 сентября 2025 г."


def _dot(text: str) -> str:
    """The text with one full stop at the end (a date written «г.» has it already)."""
    return text if text.endswith(".") else f"{text}."


def _work(text: str) -> str:
    return _dot(f"3.1. Работы выполняются и передаются Заказчику {text}")


def _warranty(term: str) -> str:
    return f"4.1. Подрядчик гарантирует качество Работ в течение {term} с даты подписания акта."


def _security(text: str) -> str:
    return f"5.1. Обеспечение исполнения Договора предоставляется {text}."


def _end(text: str) -> str:
    return _dot(f"7.1. Договор вступает в силу с даты подписания и действует {text}")


_W_WORDS = _work("по 31 декабря 2025 г.")
_W_DOTS = _work("до 31.12.2025")
_W_YEAR = _work("не позднее 31 декабря 2025 года")
_W_BLANK = _work("не позднее „__“ ______ 2025 г.")
_W_SCHEDULE = (
    "3.1. Срок выполнения Работ определяется графиком, который является "
    "Приложением № 2 к Договору."
)
_W_EVENT = "3.1. Работы выполняются в течение 120 дней с даты подписания Договора."
_W_MONTH = _work("не позднее марта 2026 г.")
_W_QUARTER = _work("в течение IV квартала 2025 года")
_W_YEAR_END = _work("до конца 2025 года")
_W_STAGES = (
    "3.1. Работы выполняются в два этапа; сроки первого этапа указаны в "
    "Приложении № 2 к Договору."
)
_W_FINAL = "3.2. Окончательная передача Работ Заказчику — по 31 декабря 2025 г."
_W_AFTER = _work("по 30 июня 2026 г.")
_SUBJECT_WORK = "1.2. Работы выполняются и передаются Заказчику по 31 декабря 2025 г."

_W60_MONTHS = _warranty("60 месяцев")
_W60_PAREN = _warranty("60 (шестьдесят) месяцев")
_W60_WORDS = _warranty("шестьдесят месяцев")
_W5_YEARS = _warranty("5 (пять) лет")
_W2_5_YEARS = _warranty("2,5 года")
_W2_YEARS_6M = _warranty("2 года и 6 месяцев")
_W2_3_YEARS = _warranty("2,3 года")
_W730_DAYS = _warranty("730 дней")
_W_EVENT_NO_NUMBER = "4.1. Гарантия на результат Работ действует с даты подписания акта приёмки."
_W_EQUIPMENT_36 = (
    "4.2. Гарантия на поставленное оборудование составляет 36 месяцев "
    "с даты подписания акта."
)
_W_SEVERAL_36 = (
    "4.2. Гарантия на результат Работ по отдельным видам Работ составляет 36 месяцев "
    "с даты подписания акта."
)
_W_GUARANTEE_SUM = (
    "4.2. Обеспечение гарантийных обязательств составляет 5% от цены Договора, "
    "что составляет 2 073 237 рублей 06 копеек."
)

_S_SUM = _security("в размере 4 146 474 рубля 12 копеек")
_S_PERCENT_SUM = _security(
    "в размере 10% от цены Договора, что составляет 4 146 474 рубля 12 копеек"
)
_S_PERCENT_ONLY = _security("в размере 10% от цены Договора")
_S_WORDS_RIGHT = _security(
    "в размере 4 146 474 рубля 12 копеек (четыре миллиона сто сорок шесть тысяч "
    "четыреста семьдесят четыре рубля 12 копеек)"
)
_S_WORDS_WRONG = _security(
    "в размере 4 146 474 рубля 12 копеек (четыре миллиона сто сорок шесть тысяч "
    "четыреста семьдесят пять рублей 12 копеек)"
)
_S_FIRST_STAGE = (
    "5.1. Обеспечение исполнения Договора на первом этапе предоставляется в размере "
    "4 146 474 рубля 12 копеек."
)
_S_SECOND_STAGE = (
    "5.2. Обеспечение исполнения Договора на втором этапе предоставляется в размере "
    "2 000 000 рублей 00 копеек."
)

_END_2027 = _end("по 25 марта 2027 г.")
_END_2026 = _end("до 25.03.2026")


class Expect(NamedTuple):
    """The expected result of one field: found value, or rejected with a proposal, or not found."""

    result: str
    value: str | None
    proposed: str | None
    reason: str | None
    section: str | None
    quote: str | None


class Case(NamedTuple):
    """The lines of one contract, by section (headings are the first line of each block)."""

    work: tuple[str, ...]
    warranty: tuple[str, ...]
    security: tuple[str, ...]
    end: str
    subject: tuple[str, ...] = ()
    appendix: tuple[str, ...] = ()


class Expected(NamedTuple):
    """The expected results of the four fields of one variant."""

    work_end_date: Expect
    warranty_works_months: Expect
    performance_security_amount: Expect
    contract_end_date: Expect


_NF = Expect("not_found", None, None, None, None, None)


def _ok(value: str, section: str, quote: str) -> Expect:
    return Expect("found", value, None, None, section, quote)


def _conflict(proposed: str, section: str, quote: str) -> Expect:
    return Expect("rejected", None, proposed, _CONFLICT_REASON, section, quote)


def _work_ok(quote: str, value: str = "2025-12-31") -> Expect:
    return _ok(value, _H_WORK, quote)


def _warranty_ok(quote: str, value: str = "60") -> Expect:
    return _ok(value, _H_WARRANTY, quote)


_BASE_CASE = Case(
    work=(_H_WORK, _W_WORDS),
    warranty=(_W60_MONTHS,),
    security=(_S_SUM,),
    end=_END_2027,
)
_BASE_EXPECTED = Expected(
    work_end_date=_work_ok(_W_WORDS),
    warranty_works_months=_warranty_ok(_W60_MONTHS),
    performance_security_amount=_ok("4146474.12", _H_SECURITY, _S_SUM),
    contract_end_date=_ok("2027-03-25", _H_END, _END_2027),
)


def _variant(
    case: Case | None = None, expected: Expected | None = None
) -> tuple[Case, Expected]:
    return (case or _BASE_CASE, expected or _BASE_EXPECTED)


def _case(**changes: tuple[str, ...] | str) -> Case:
    return _BASE_CASE._replace(**changes)


def _expected(**changes: Expect) -> Expected:
    return _BASE_EXPECTED._replace(**changes)


# variant -> (contract lines by section, expected results of the four fields)
_VARIANTS: dict[str, tuple[Case, Expected]] = {
    # work end date: three forms, then the forms that are not a date
    "date-words": _variant(),
    "date-dots": _variant(
        _case(work=(_H_WORK, _W_DOTS)), _expected(work_end_date=_work_ok(_W_DOTS))
    ),
    "date-year-word": _variant(
        _case(work=(_H_WORK, _W_YEAR)), _expected(work_end_date=_work_ok(_W_YEAR))
    ),
    "date-blank": _variant(
        _case(work=(_H_WORK, _W_BLANK)), _expected(work_end_date=_NF)
    ),
    "term-schedule": _variant(
        _case(work=(_H_WORK, _W_SCHEDULE)), _expected(work_end_date=_NF)
    ),
    "term-from-event": _variant(
        _case(work=(_H_WORK, _W_EVENT)), _expected(work_end_date=_NF)
    ),
    "term-month": _variant(
        _case(work=(_H_WORK, _W_MONTH)), _expected(work_end_date=_NF)
    ),
    "term-quarter": _variant(
        _case(work=(_H_WORK, _W_QUARTER)), _expected(work_end_date=_NF)
    ),
    "term-end-2025": _variant(
        _case(work=(_H_WORK, _W_YEAR_END)), _expected(work_end_date=_NF)
    ),
    "stages-last-main": _variant(
        _case(
            work=(_H_WORK, _W_STAGES, _W_FINAL),
            appendix=(_APPENDIX_TITLE, _APPENDIX_STAGE),
        ),
        _expected(work_end_date=_work_ok(_W_FINAL)),
    ),
    "term-in-subject-only": _variant(
        _case(work=(_H_ACCEPT, _ACCEPT_LINE), subject=(_SUBJECT_WORK,)),
        _expected(work_end_date=_NF),
    ),
    # contract valid until 25.03.2026; works by 31.12.2025 are inside the contract term
    "end-2026-works-2025": _variant(
        _case(end=_END_2026),
        _expected(
            contract_end_date=_ok("2026-03-25", _H_END, _END_2026),
        ),
    ),
    # works by 30.06.2026 are later than the contract end of 25.03.2026
    "works-after-contract-end": _variant(
        _case(work=(_H_WORK, _W_AFTER), end=_END_2026),
        _expected(
            work_end_date=_work_ok(_W_AFTER, value="2026-06-30"),
            contract_end_date=_ok("2026-03-25", _H_END, _END_2026),
        ),
    ),
    # warranty on the results of works, in the forms of the spec
    "warranty-60-months": _variant(),
    "warranty-60-paren": _variant(
        _case(warranty=(_W60_PAREN,)),
        _expected(warranty_works_months=_warranty_ok(_W60_PAREN)),
    ),
    "warranty-60-words": _variant(
        _case(warranty=(_W60_WORDS,)),
        _expected(warranty_works_months=_warranty_ok(_W60_WORDS)),
    ),
    "warranty-5-years": _variant(
        _case(warranty=(_W5_YEARS,)),
        _expected(warranty_works_months=_warranty_ok(_W5_YEARS)),
    ),
    "warranty-2-5-years": _variant(
        _case(warranty=(_W2_5_YEARS,)),
        _expected(warranty_works_months=_warranty_ok(_W2_5_YEARS, value="30")),
    ),
    "warranty-2y-6m": _variant(
        _case(warranty=(_W2_YEARS_6M,)),
        _expected(warranty_works_months=_warranty_ok(_W2_YEARS_6M, value="30")),
    ),
    "warranty-2-3-years": _variant(
        _case(warranty=(_W2_3_YEARS,)),
        _expected(warranty_works_months=_NF),
    ),
    "warranty-730-days": _variant(
        _case(warranty=(_W730_DAYS,)),
        _expected(warranty_works_months=_NF),
    ),
    "warranty-from-event": _variant(
        _case(warranty=(_W_EVENT_NO_NUMBER,)),
        _expected(warranty_works_months=_NF),
    ),
    "warranty-works-60-equipment-36": _variant(
        _case(warranty=(_W60_MONTHS, _W_EQUIPMENT_36)),
    ),
    "warranty-several-terms": _variant(
        _case(warranty=(_W60_MONTHS, _W_SEVERAL_36)),
        _expected(
            warranty_works_months=_conflict("60", _H_WARRANTY, _W60_MONTHS),
        ),
    ),
    # performance security
    "security-percent-sum": _variant(
        _case(security=(_S_PERCENT_SUM,)),
        _expected(
            performance_security_amount=_ok("4146474.12", _H_SECURITY, _S_PERCENT_SUM),
        ),
    ),
    "security-percent-only": _variant(
        _case(security=(_S_PERCENT_ONLY,)),
        _expected(performance_security_amount=_NF),
    ),
    "security-not-provided": _variant(
        _case(security=(_NOT_PROVIDED,)),
        _expected(performance_security_amount=_NF),
    ),
    "security-words-right": _variant(
        _case(security=(_S_WORDS_RIGHT,)),
        _expected(
            performance_security_amount=_ok("4146474.12", _H_SECURITY, _S_WORDS_RIGHT),
        ),
    ),
    "security-words-wrong": _variant(
        _case(security=(_S_WORDS_WRONG,)),
        _expected(
            performance_security_amount=_ok("4146474.12", _H_SECURITY, _S_WORDS_WRONG),
        ),
    ),
    "security-several-sums": _variant(
        _case(security=(_S_FIRST_STAGE, _S_SECOND_STAGE)),
        _expected(
            performance_security_amount=_conflict(
                "4146474.12", _H_SECURITY, _S_FIRST_STAGE
            ),
        ),
    ),
    # warranty obligation security (with a sum) and penalties sit next to the performance security
    "security-near-warranty-and-penalty": _variant(
        _case(warranty=(_W60_MONTHS, _W_GUARANTEE_SUM)),
    ),
}

TERMS_VARIANTS: tuple[str, ...] = tuple(_VARIANTS)


def _contract_pages(variant: str, number: str) -> tuple[tuple[str, ...], ...]:
    case, _ = _VARIANTS[variant]
    page1 = (
        f"ДОГОВОР ПОДРЯДА № {number}",
        "г. Энск",
        _RULES_PARTIES_A,
        "1. Предмет Договора",
        _SUBJECT,
        *case.subject,
        "2. Цена Договора",
        _PRICE,
    )
    page2 = (
        *case.work,
        _H_WARRANTY,
        *case.warranty,
        _H_SECURITY,
        *case.security,
        _H_LIABILITY,
        _PENALTY,
        _GUARANTEE_SECURITY_6,
        _H_END,
        case.end,
        _H_REQUISITES,
        _CUSTOMER,
        _CONTRACTOR,
        *case.appendix,
    )
    return (page1, page2)


def terms_pages(variant: str) -> tuple[tuple[str, ...], ...]:
    """The logical lines of the pages of one variant (headings are lines starting with «N. »)."""
    index = TERMS_VARIANTS.index(variant)
    return _contract_pages(variant, f"ТС-{index + 1:02d}/2026")


def terms_truth(variant: str) -> dict[str, object]:
    """The expected result of the four fields of one variant: result, normalized value,
    proposed value and reason (for «rejected»), section and quote (for found and rejected)."""
    _, expected = _VARIANTS[variant]
    fields = {
        name: {
            "result": expect.result,
            "value_normalized": expect.value,
            "proposed_value": expect.proposed,
            "reason": expect.reason,
            "section": expect.section,
            "quote": expect.quote,
        }
        for name, expect in expected._asdict().items()
    }
    return {
        "generator_version": TERMS_GENERATOR_VERSION,
        "variant": variant,
        "fields": fields,
    }


def make_terms_contract(path: str | Path, variant: str, *, truth: bool = False) -> Path:
    """Writes one contract (text layer only) to `path`; with `truth=True` also writes
    `<stem>.truth.json` next to it. Returns the PDF path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    pdf = _write(target, _extraction_pdf(terms_pages(variant)))
    if truth:
        truth_path = target.with_name(f"{target.stem}.truth.json")
        truth_path.write_text(
            json.dumps(terms_truth(variant), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return pdf


def make_terms_contracts(directory: str | Path) -> list[Path]:
    """Writes the synthetic contracts of feature 024 (T014) with their truth files into the
    folder, in the order of `TERMS_VARIANTS`. Returns the PDF paths."""
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    return [make_terms_contract(root / f"{v}.pdf", v, truth=True) for v in TERMS_VARIANTS]
