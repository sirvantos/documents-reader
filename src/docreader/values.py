"""Normalizing field values and finding a value inside its quote (feature 05, R-6, R-7).

Pure functions; the language model takes no part (FR-004, FR-005). Kinds follow the
field catalog («Виды значений»):

- amount — a number with two decimals: digit groups separated by single spaces, kopecks
  after a comma or point or as «NN коп…» after the word «руб…»; inside a quote only a
  number followed (after an optional parenthesised spelling) by «руб…» is an amount;
- date — `YYYY-MM-DD` from «25 марта 2026 г.», «"25" марта 2026», `25.03.2026`,
  `2026-03-25`;
- identifier — without «№»/«N»/«Nº»/«N°» and outer spaces, in the comparison form of `textnorm`
  (dashes, quotes, Latin look-alikes inside Cyrillic words), inner spaces kept;
- name — the comparison form (quotes `"`, «ё» → «е», spaces), case kept; inside a quote
  the words must follow one another and match by dictionary forms (`pymorphy3`).

Matching runs on `textnorm.compare_form` of the quote, so line breaks, «ё», dashes and
quote marks do not matter, and spans are mapped back to the quote as written.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cache
from typing import TYPE_CHECKING, Any

from docreader import numwords, wordforms
from docreader.fields import Kind
from docreader.textnorm import compare_form

if TYPE_CHECKING:
    from docreader.catalog import CatalogField

_KIND_WORD = {
    Kind.AMOUNT: "сумме",
    Kind.DATE: "дате",
    Kind.IDENTIFIER: "номеру",
    Kind.NAME: "наименованию",
    Kind.PERCENT: "проценту",
    Kind.NUMBER: "целому числу",
}


class ValueNotNormalized(ValueError):
    """The value cannot be brought to its kind; the reason names the kind.

    A `choice` value outside its variants lists them instead («значение не из вариантов: …»).
    """

    def __init__(self, kind: Kind, choices: tuple[str, ...] = ()) -> None:
        if kind is Kind.CHOICE:
            super().__init__("значение не из вариантов: " + ", ".join(choices))
        else:
            super().__init__(f"значение не приводится к {_KIND_WORD[kind]}")
        self.kind = kind


def _folded(text: str) -> tuple[str, list[int]]:
    return compare_form(unicodedata.normalize("NFC", text))


def _span(offsets: list[int], start: int, end: int) -> tuple[int, int]:
    """`[start, end)` in the folded text → the same range in the original text."""
    return offsets[start], offsets[end - 1] + 1


# --- amounts -----------------------------------------------------------------------------

# The first group may have four digits: a text that lost the space after it («4560 789»).
_INTEGER = r"(?P<int>\d{1,4}(?: \d{3})+|\d+)"
_FRACTION = r"(?:[.,](?P<frac>\d{2}))?"
_SPELLED = r"(?: ?\([^)]{0,400}\))?"
_KOPECKS = r"(?: ?(?P<kop>\d{2}) ?коп\w*)?"
# In a quote: a number, its spelling, the word «руб…» and the kopecks (the span ends
# before a trailing point of an abbreviation).
_AMOUNT_IN_TEXT = re.compile(
    rf"(?<![\d.,]){_INTEGER}{_FRACTION} ?{_SPELLED} ?руб\w*(?:\.(?= ?\d{{2}} ?коп))?{_KOPECKS}",
    re.IGNORECASE,
)
_PLAIN_NUMBER = re.compile(rf"{_INTEGER}{_FRACTION}")


def _amount(match: re.Match[str]) -> Decimal | None:
    frac, kop = match.groupdict().get("frac"), match.groupdict().get("kop")
    if frac and kop:
        return None  # «12,50 рублей 50 копеек» — two kopeck parts
    cents = frac or kop or "00"
    return Decimal(f"{match['int'].replace(' ', '')}.{cents}")


def _normalize_amount(value: str) -> str:
    folded, _ = _folded(value)
    plain = _PLAIN_NUMBER.fullmatch(folded)
    match = plain or _AMOUNT_IN_TEXT.fullmatch(folded.rstrip("."))
    amount = _amount(match) if match else None
    if amount is None:
        raise ValueNotNormalized(Kind.AMOUNT)
    return f"{amount:.2f}"


def _amounts_in(quote: str) -> list[tuple[str, tuple[int, int]]]:
    folded, offsets = _folded(quote)
    found = []
    for match in _AMOUNT_IN_TEXT.finditer(folded):
        amount = _amount(match)
        if amount is not None:
            found.append((f"{amount:.2f}", _span(offsets, match.start(), match.end())))
    return found


# --- dates -------------------------------------------------------------------------------

_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7,
    "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
_WORD_DATE = re.compile(
    r'(?<!\d)(?:" ?)?(?P<day>\d{1,2})(?: ?")? '
    r"(?P<month>" + "|".join(_MONTHS) + r") (?P<year>\d{4})(?!\d)",
    re.IGNORECASE,
)
_DOT_DATE = re.compile(r"(?<![\d.])(?P<day>\d{2})\.(?P<month>\d{2})\.(?P<year>\d{4})(?![\d])")
_ISO_DATE = re.compile(r"(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})")


def _date(match: re.Match[str]) -> str | None:
    month: Any = match["month"]
    number = _MONTHS[month.lower()] if not month.isdigit() else int(month)
    try:
        return date(int(match["year"]), number, int(match["day"])).isoformat()
    except ValueError:  # noqa: DR302 — no such calendar day: not a date, like a text without one
        return None


def _dates_in(quote: str) -> list[tuple[str, tuple[int, int]]]:
    folded, offsets = _folded(quote)
    found = []
    for pattern in (_WORD_DATE, _DOT_DATE):
        for match in pattern.finditer(folded):
            value = _date(match)
            if value is not None:
                found.append((value, _span(offsets, match.start(), match.end())))
    return sorted(found, key=lambda item: item[1])


def _normalize_date(value: str) -> str:
    folded, _ = _folded(value)
    iso = _ISO_DATE.fullmatch(folded.strip())
    candidates = [_date(iso)] if iso else [v for v, _ in _dates_in(value)]
    if len(candidates) != 1 or candidates[0] is None:
        raise ValueNotNormalized(Kind.DATE)
    return candidates[0]


# --- identifiers -------------------------------------------------------------------------

_NUMBER_SIGN = re.compile(r"^(?:№|N[º°]|N(?= )) ?")
_ID_CHARS = re.compile(r"[\w\-/.]")


_ALNUM_RUN = re.compile(r"[^\W_]+")
_CYRILLIC_LETTER = re.compile(r"[А-Яа-яЁё]")


def _letter_zeros(text: str) -> str:
    """A zero inside a run of letters with a Cyrillic one is the letter О («0КЭ» → «ОКЭ»).

    Analyst's measurement, record 19 (2026-11-27): the contract text had a zero for the
    letter. A run with any other digit is left as it is. Keeps the length of `text`.
    """
    def fix(match: re.Match[str]) -> str:
        run = match[0]
        if "0" not in run or not _CYRILLIC_LETTER.search(run):
            return run
        if any(ch.isdigit() and ch != "0" for ch in run):
            return run
        return run.replace("0", "О")

    return _ALNUM_RUN.sub(fix, text)


def _normalize_identifier(value: str) -> str:
    folded, _ = _folded(value)
    result = _letter_zeros(_NUMBER_SIGN.sub("", folded).strip())
    if not result:
        raise ValueNotNormalized(Kind.IDENTIFIER)
    return result


_LETTER_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


def contract_number_core(normalized: str) -> str:
    """The contract number without letter codes after a space (analyst's rule, 2026-11-26).

    Trailing space-separated words of letters and hyphens only are not part of the
    number; a word with a digit stays, and the first word always stays.
    """
    words = normalized.split(" ")
    while len(words) > 1 and _LETTER_WORD.fullmatch(words[-1]):
        words.pop()
    return " ".join(words)


def _find_identifier(normalized: str, quote: str) -> tuple[int, int] | None:
    folded, offsets = _folded(quote)
    folded = _letter_zeros(folded)  # the same length: offsets still hold
    start = folded.find(normalized)
    while start != -1:
        end = start + len(normalized)
        before = folded[start - 1] if start > 0 else ""
        after = folded[end] if end < len(folded) else ""
        if not (before and _ID_CHARS.match(before)) and not (after and _ID_CHARS.match(after)):
            return _span(offsets, start, end)
        start = folded.find(normalized, start + 1)
    return None


# --- names -------------------------------------------------------------------------------

_WORD = re.compile(r"[^\W_]+")
_CYRILLIC = re.compile(r"[а-яё]", re.IGNORECASE)
_QUOTE_MARKS = '"\''


def _normalize_name(value: str) -> str:
    folded, _ = _folded(value)
    result = folded.strip()
    if not _WORD.search(result):
        raise ValueNotNormalized(Kind.NAME)
    return result


# Legal forms written out in full, as they open a full name, and their abbreviations
# (lower case keys; longer forms first so that «открытое акционерное общество» wins).
_SPELLED_FORMS: dict[str, str] = {
    "открытое акционерное общество": "ОАО",
    "закрытое акционерное общество": "ЗАО",
    "публичное акционерное общество": "ПАО",
    "непубличное акционерное общество": "НАО",
    "акционерное общество": "АО",
    "общество с ограниченной ответственностью": "ООО",
    "общество с дополнительной ответственностью": "ОДО",
    "федеральное государственное унитарное предприятие": "ФГУП",
    "государственное унитарное предприятие": "ГУП",
    "муниципальное унитарное предприятие": "МУП",
}
SPELLED_FORMS: tuple[str, ...] = tuple(_SPELLED_FORMS)  # longer forms first
_SPACES_IN_QUOTES = re.compile(r'"\s*([^"]*?)\s*"')
# Abbreviated legal forms that open a short name.
_SHORT_FORMS = (
    "ОАО", "ЗАО", "ПАО", "НАО", "АО", "ООО", "ОДО", "ФГУП", "ГУП", "МУП",
)
_BRACKETS_AFTER = re.compile(r"\s*\(([^()]{1,300})\)")
_SHORT_IN_BRACKETS = re.compile(
    r"(?<![^\W_])(?:" + "|".join(_SHORT_FORMS) + r")\s+[\"'«„“]"
)


def _spelled_form(normalized: str) -> str | None:
    lower = " ".join(normalized.lower().split())
    return next((form for form in _SPELLED_FORMS if lower.startswith(form + " ")), None)


def spelled_legal_form(normalized: str) -> bool:
    """Whether a normalized name opens with a legal form written out in full."""
    return _spelled_form(normalized) is not None


def canonical_short_name(normalized: str) -> str:
    """A normalized short name with its legal form abbreviated, spaces inside quotes dropped.

    «акционерное общество "Бета"» → `АО "Бета"` (analyst, 2026-11-26): the form is the same
    either way, the name in quotes stays as written. Only a form that opens the name.
    """
    text = " ".join(normalized.split())
    form = _spelled_form(text)
    if form is not None:
        text = _SPELLED_FORMS[form] + text[len(form):]
    return _SPACES_IN_QUOTES.sub(r'"\1"', text)


def short_name_after(text: str, end: int) -> tuple[int, int] | None:
    """`[start, end)` in `text` of a short name in brackets right after position `end`.

    «… «Альфа» (ООО «Альфа»)», «… (далее — ООО «Альфа»)»: the brackets follow the full
    name with only spaces between, and hold an abbreviated legal form and a name in quotes.
    """
    brackets = _BRACKETS_AFTER.match(text, end)
    if brackets is None:
        return None
    inside = brackets.group(1)
    form = _SHORT_IN_BRACKETS.search(inside)
    if form is None:
        return None
    start = brackets.start(1) + form.start()
    return start, brackets.start(1) + len(inside.rstrip())


def _analyzer() -> Any:
    return wordforms.analyzer()  # one analyzer per process, shared with the word index


@cache
def _forms(word: str) -> frozenset[str]:
    """The dictionary forms of `word` (lower case); the word itself for non-Russian words."""
    lower = word.lower()
    if not _CYRILLIC.search(lower):
        return frozenset({lower})
    return frozenset({lower} | {p.normal_form for p in _analyzer().parse(lower)})


def _find_name(normalized: str, quote: str) -> tuple[int, int] | None:
    wanted = [m.group() for m in _WORD.finditer(normalized)]
    folded, offsets = _folded(quote)
    words = list(_WORD.finditer(folded))
    for i in range(len(words) - len(wanted) + 1):
        window = words[i : i + len(wanted)]
        if all(_forms(w.group()) & _forms(v) for w, v in zip(window, wanted, strict=True)):
            start, end = window[0].start(), window[-1].end()
            # keep the quote marks around the last word: «ООО «Альфа»» as written
            if normalized[:1] in _QUOTE_MARKS and start > 0 and folded[start - 1] in _QUOTE_MARKS:
                start -= 1
            closing = folded[end : end + 1]
            if normalized[-1:] in _QUOTE_MARKS and closing and closing in _QUOTE_MARKS:
                end += 1
            return _span(offsets, start, end)
    return None


# --- percents and currencies (feature 16, research R-4, R-5) -------------------------------

# Phrases saying that the contract has no VAT (research R-5). The one list: the quote of
# `vat_rate = 0` is checked with it, and the fallback amount check of feature 06 uses it
# when `vat_rate` was not extracted (checks.py).
NO_VAT = re.compile(
    r"не\s+облага\w*"
    r"|освобожд\w*\s+от\s+(?:уплаты\s+)?НДС"
    r"|не\s+является\s+плательщик\w*\s+НДС"
    r"|упрощ\w*\s+систем\w*\s+налогообложени\w*",
    re.IGNORECASE,
)
# A rate written with figures: «20%», «20 %», «(20%)», «20 (двадцать) процентов».
_PERCENT_IN_TEXT = re.compile(
    r"(?<![\d.,])(?P<num>\d{1,3}(?:[.,]\d+)?) ?(?:\([^()]{0,80}\) ?)?(?:%|процент\w*)",
    re.IGNORECASE,
)
# A VAT rate stated in a text: «НДС 20%», «НДС (20%)», «НДС по ставке 20 %». The one pattern
# for the rate in the quotes of the amounts (checks.py) and for a second rate in a contract.
VAT_RATE_IN_TEXT = re.compile(
    r"НДС(?:\W{0,3}|\s+по\s+ставке\s+)(?P<num>\d{1,2}(?:[.,]\d+)?)\s*%", re.IGNORECASE
)
_PERCENT_WORD = re.compile(r"процент\w*", re.IGNORECASE)
_SPELLED_PERCENT = re.compile(r"(?P<words>[^\W\d_]+(?: [^\W\d_]+)*) ?процент\w*", re.IGNORECASE)
_RU_WORD = re.compile(r"[а-яё]+", re.IGNORECASE)
_MAX_NUMBER_WORDS = 5
_LETTER = r"[^\W\d_]"
# The marks in a quote of a `choice` value (research R-4): the variants of `currency` and of
# `payment_day_kind`; refilled by the analyst's measurement. A word mark must not stand inside
# another word.
CHOICE_MARKS: dict[str, re.Pattern[str]] = {
    "RUB": re.compile(rf"(?<!{_LETTER})(?:руб\w*|rub(?!{_LETTER}))|₽", re.IGNORECASE),
    "иное": re.compile(
        rf"(?<!{_LETTER})(?:доллар\w*|евро(?!{_LETTER})|юан\w*|фунт\w* стерлинг\w*"
        rf"|(?:usd|eur|cny|gbp|chf|jpy)(?!{_LETTER}))|[$€¥£]",
        re.IGNORECASE,
    ),
    "рабочих": re.compile(rf"(?<!{_LETTER})рабоч\w*", re.IGNORECASE),
    "календарных": re.compile(rf"(?<!{_LETTER})календарн\w*", re.IGNORECASE),
}


def _zero_mark(noun: str) -> re.Pattern[str]:
    """A phrase that the contract has no such payment: «аванс … не предусмотрен» (within one
    sentence) or «без аванса» (research R-5)."""
    return re.compile(
        rf"{noun}\w*[^.;!?\n]*?(?:\bне\s+(?:предусмотр|выплачива|производ)\w*|отсутству\w*)"
        rf"|без\s+{noun}\w*",
        re.IGNORECASE,
    )


# The phrases that confirm `0` of a percent field; other fields keep `NO_VAT`.
ZERO_MARKS: dict[str, re.Pattern[str]] = {
    "advance_share": _zero_mark("аванс"),
    "retention_share": _zero_mark("удержани"),
}


def _percent_text(number: str) -> str:
    return format(Decimal(number.replace(",", ".")).normalize(), "f")


def _normalize_percent_kind(value: str) -> str:
    """«20%», «(20%)», «20 (двадцать) процентов», «двадцать процентов», «НДС не облагается»."""
    text = " ".join(unicodedata.normalize("NFC", value).split())
    if not re.search(r"\d", text):
        if NO_VAT.search(text):
            return "0"
        spelled = _SPELLED_PERCENT.fullmatch(text)
        number = numwords.words_to_int(spelled["words"]) if spelled else None
        if number is None:
            raise ValueNotNormalized(Kind.PERCENT)
        return str(number)
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    text = re.sub(r" ?процент\w*$", "", text, flags=re.IGNORECASE)
    try:
        return _normalize_percent(text)
    except ValueError:
        raise ValueNotNormalized(Kind.PERCENT) from None


def _spelled_before(folded: str, end: int) -> tuple[int, int] | None:
    """The number spelled in the words right before `end`: (start, number), or None."""
    words = list(_RU_WORD.finditer(folded, max(0, end - 200), end))
    found = None
    for i in range(len(words) - 1, max(-1, len(words) - 1 - _MAX_NUMBER_WORDS), -1):
        following = words[i + 1].start() if i + 1 < len(words) else end
        if folded[words[i].end() : following].strip():
            break  # not one word after another
        number = numwords.words_to_int(" ".join(w.group() for w in words[i:]))
        if number is None:
            break
        found = (words[i].start(), number)
    return found


def _find_percent(normalized: str, quote: str, field: str | None) -> tuple[int, int] | None:
    folded, offsets = _folded(quote)
    for match in _PERCENT_IN_TEXT.finditer(folded):
        if _percent_text(match["num"]) == normalized:
            return _span(offsets, match.start(), match.end())
    for match in _PERCENT_WORD.finditer(folded):
        spelled = _spelled_before(folded, match.start())
        if spelled is not None and str(spelled[1]) == normalized:
            return _span(offsets, spelled[0], match.end())
    if normalized == "0":
        exempt = ZERO_MARKS.get(field or "", NO_VAT).search(folded)
        if exempt is not None:
            return _span(offsets, exempt.start(), exempt.end())
    return None


def vat_rates_in(text: str) -> list[str]:
    """Every VAT rate stated in `text` with figures (`VAT_RATE_IN_TEXT`), normalized, in order."""
    return [_percent_text(m["num"]) for m in VAT_RATE_IN_TEXT.finditer(text)]


def _find_days(normalized: str, quote: str) -> tuple[int, int] | None:
    """A count of days: figures (with a bracketed spelling) or number words, then a word about
    days. «25 числа месяца» has no word about days after it, so it is not confirmed."""
    folded, offsets = _folded(quote)
    for match in _DIGITS_THEN_DAYS.finditer(folded):
        if str(int(match["num"])) == normalized:
            return _span(offsets, match.start(), match.end())
    for match in _DAY_WORD.finditer(folded):
        bracket = _BRACKET_NUMBER_END.search(folded, 0, match.start())
        spelled = _spelled_before(folded, bracket.start() if bracket else match.start())
        if spelled is not None and str(spelled[1]) == normalized:
            return _span(offsets, spelled[0], match.end())
    return None


# --- months of a warranty (feature 024, research R-4) ---------------------------------------

# A term of months: «месяц…», «мес», «мес.» count as months, «год…»/«лет» as twelve months each.
_MONTH_UNIT = (
    r"(?:(?P<month>мес(?:яц[^\W\d_]*|\.)?)|(?P<year>год[^\W\d_]*|лет))(?![^\W\d_])"
)
_UNIT_WORD = re.compile(rf"(?<![^\W\d_]){_MONTH_UNIT}", re.IGNORECASE)
_TERM_FIGURES = re.compile(r"(?P<num>\d+(?:[.,]\d+)?)(?: ?\((?P<spelled>[^()]*)\))?")
_TERM_WORDS = re.compile(r"(?P<words>[^\d()]+?)(?: ?\( ?(?P<num>\d+) ?\))?")
# In a quote: figures (with a bracketed spelling) right before the unit word.
_FIGURES_THEN_UNIT = re.compile(
    rf"(?<![\d.,])(?P<num>\d+(?:[.,]\d+)?)(?: ?\((?P<spelled>[^()]{{1,80}})\))? ?{_MONTH_UNIT}",
    re.IGNORECASE,
)
# Between the years and the months of one value: «2 года и 6 месяцев», «2 года, 6 месяцев».
_TERM_JOINT = re.compile(r"[ ,]*(?:и )?")
# In a quote «и» or a space binds them into one record that counts only as a whole; after a
# comma the pair is a record and so is each term, since «5 лет, 36 месяцев на оборудование»
# may be two terms (FR-007).
_QUOTE_TERM_BOUND = re.compile(r"\s*(?:и\s+)?")
_QUOTE_TERM_COMMA = re.compile(r"\s*,\s*")


def _months(count: Decimal, years: bool) -> int | None:
    """`count` of the unit in whole months, or None when the months are not whole."""
    months = count * 12 if years else count
    return int(months) if months == months.to_integral_value() else None


def _spelling_agrees(num: str, spelled: str | None) -> bool:
    """The bracketed spelling after figures («5 (пять)») gives the same number, or is absent."""
    if spelled is None:
        return True
    number = numwords.words_to_int(spelled)
    return number is not None and Decimal(number) == Decimal(num.replace(",", "."))


def _term_months(amount: str, years: bool) -> int | None:
    """The months of «60», «5 (пять)», «шестьдесят», «шестьдесят (60)» before a unit word."""
    figures = _TERM_FIGURES.fullmatch(amount)
    if figures is not None:
        if not _spelling_agrees(figures["num"], figures["spelled"]):
            return None
        return _months(Decimal(figures["num"].replace(",", ".")), years)
    spelled = _TERM_WORDS.fullmatch(amount)
    number = numwords.words_to_int(spelled["words"]) if spelled else None
    if number is None or (spelled and spelled["num"] and int(spelled["num"]) != number):
        return None
    return _months(Decimal(number), years)


def _normalize_months(value: str) -> str:
    """«60 (шестьдесят) месяцев», «5 лет», «2,5 года», «2 года и 6 месяцев», «60» → months.

    Days, weeks, fractions in words and fractional years without whole months do not fit; so do
    more terms than one of years followed by one of months («1 год 1 год», «6 месяцев 2 года»).
    """
    text = " ".join(unicodedata.normalize("NFC", value).lower().replace("ё", "е").split())
    text = text.removesuffix(".").strip()
    if re.fullmatch(r"\d+", text):
        return str(int(text))
    total, start, terms, after_years = 0, 0, 0, False
    for unit in _UNIT_WORD.finditer(text):
        years = unit["year"] is not None
        amount = text[start : unit.start()].strip()
        if terms:
            if not after_years or years:
                raise ValueNotNormalized(Kind.NUMBER)
            amount = _TERM_JOINT.sub("", amount, count=1)
        months = _term_months(amount, years)
        if months is None:
            raise ValueNotNormalized(Kind.NUMBER)
        total, start, terms, after_years = total + months, unit.end(), terms + 1, years
    if not terms or text[start:].strip():
        raise ValueNotNormalized(Kind.NUMBER)
    return str(total)


def _month_terms(folded: str) -> list[tuple[int, int, int, bool]]:
    """Every term of months in a folded quote: (start, end, months, in years), in text order."""
    terms: dict[int, tuple[int, int, int, bool]] = {}
    for match in _FIGURES_THEN_UNIT.finditer(folded):
        if not _spelling_agrees(match["num"], match["spelled"]):
            continue
        years = match["year"] is not None
        months = _months(Decimal(match["num"].replace(",", ".")), years)
        if months is not None:
            terms[match.end()] = (match.start(), match.end(), months, years)
    for unit in _UNIT_WORD.finditer(folded):
        if unit.end() in terms:
            continue
        bracket = _BRACKET_NUMBER_END.search(folded, 0, unit.start())
        spelled = _spelled_before(folded, bracket.start() if bracket else unit.start())
        if spelled is None:
            continue
        start = spelled[0] + 2 if folded.startswith("и ", spelled[0]) else spelled[0]
        years = unit["year"] is not None
        terms[unit.end()] = (start, unit.end(), spelled[1] * (12 if years else 1), years)
    return sorted(terms.values())


def _find_months(normalized: str, quote: str) -> tuple[int, int] | None:
    """A record of months in the quote that comes to `normalized`; a years term followed by a
    months term joined by «и» («2 года и 6 месяцев») is one record and counts only as a whole;
    joined by a comma («2 года, 6 месяцев», «5 лет, 36 месяцев на оборудование») the pair and
    each term are records."""
    folded, offsets = _folded(quote)
    terms = _month_terms(folded)
    records: list[tuple[int, int, int]] = []
    i = 0
    while i < len(terms):
        start, end, months, years = terms[i]
        if i + 1 < len(terms) and years and not terms[i + 1][3]:
            nxt = terms[i + 1]
            joint = folded[end : nxt[0]]
            bound = _QUOTE_TERM_BOUND.fullmatch(joint) is not None
            if bound or _QUOTE_TERM_COMMA.fullmatch(joint):
                records.append((start, nxt[1], months + nxt[2]))
                if not bound:
                    records += [(start, end, months), (nxt[0], nxt[1], nxt[2])]
                i += 2
                continue
        records.append((start, end, months))
        i += 1
    for start, end, months in records:
        if str(months) == normalized:
            return _span(offsets, start, end)
    return None


def _find_choice(normalized: str, quote: str) -> tuple[int, int] | None:
    pattern = CHOICE_MARKS.get(normalized)
    if pattern is None:
        return None
    folded, offsets = _folded(quote)
    match = pattern.search(folded)
    return None if match is None else _span(offsets, match.start(), match.end())


# --- the two entry points ------------------------------------------------------------------


def normalize(
    kind: Kind, value: str, choices: tuple[str, ...] = (), field: str | None = None
) -> str:
    """The normalized value of `kind`, or ValueNotNormalized; `choices` of a `choice` field,
    `field` picks the unit of a `number` (`NUMBER_UNITS`, days by default)."""
    if kind is Kind.AMOUNT:
        return _normalize_amount(value)
    if kind is Kind.DATE:
        return _normalize_date(value)
    if kind is Kind.IDENTIFIER:
        return _normalize_identifier(value)
    if kind is Kind.PERCENT:
        return _normalize_percent_kind(value)
    if kind is Kind.CHOICE:
        return _normalize_choice(choices, value)
    if kind is Kind.NUMBER:
        return _number_unit(field).normalize(value)
    return _normalize_name(value)


def find_in_quote(
    kind: Kind, normalized: str, quote: str, field: str | None = None
) -> tuple[int, int] | None:
    """`[start, end)` in `quote` of the value whose normalized form is `normalized`.

    A percent: its figures with «%» or «процент…», its spelling before «процент…», and for
    `0` a phrase of `ZERO_MARKS[field]` (`NO_VAT` without a field or for `vat_rate`); a choice:
    a mark of `CHOICE_MARKS` for its variant; a number: a count in the unit of the field
    (`NUMBER_UNITS`; days by default, `_find_days`).
    """
    if kind is Kind.AMOUNT:
        return next((span for value, span in _amounts_in(quote) if value == normalized), None)
    if kind is Kind.DATE:
        return next((span for value, span in _dates_in(quote) if value == normalized), None)
    if kind is Kind.IDENTIFIER:
        return _find_identifier(normalized, quote)
    if kind is Kind.PERCENT:
        return _find_percent(normalized, quote, field)
    if kind is Kind.CHOICE:
        return _find_choice(normalized, quote)
    if kind is Kind.NUMBER:
        return _number_unit(field).find(normalized, quote)
    return _find_name(normalized, quote)


# --- every kind of the field catalog (feature 02, research R-4) -----------------------------

_REQUISITE_WORDS = (
    ("_inn", "ИНН"),
    ("_kpp", "КПП"),
    ("_ogrn", "ОГРН"),
    ("_bik", "БИК"),
    ("account", "счёту"),
)
_REQUISITE_LABEL = re.compile(r"^[A-Za-zА-Яа-яЁё :/]+")
_PERCENT = re.compile(r"(?P<num>\d+(?:[.,]\d+)?) ?%?(?: ?\([^)]*\))?")
_WHOLE_NUMBER = re.compile(r"(?P<num>\d+)(?: ?\([^)]*\))?(?: +[^\W\d_]+)*")


def _requisite_word(name: str) -> str:
    for marker, word in _REQUISITE_WORDS:
        if name.endswith(marker) or (marker == "account" and "account" in name):
            return word
    return "реквизиту"


def _normalize_requisite(field: CatalogField, value: str) -> str:
    text = _REQUISITE_LABEL.sub("", value.strip(), count=1).replace(" ", "")
    length = field.requisite_length
    if length is None or not re.fullmatch(rf"\d{{{length}}}", text):
        raise ValueError(f"значение не приводится к {_requisite_word(field.name)} ({length} цифр)")
    return text


def _normalize_percent(value: str) -> str:
    match = _PERCENT.fullmatch(value.strip())
    if match is None:
        raise ValueError("значение не приводится к проценту")
    return format(Decimal(match["num"].replace(",", ".")).normalize(), "f")


# Number words of a count of days, as they stand before the word about days (research R-3):
# «семи рабочих дней», «тридцати календарных дней». A bare word («семь») does not qualify.
_DAYS_WORD = r"(?:рабоч|календарн|дн|сут)[^\W\d_]*"
# One adjective from a closed list (banking, operations, finance, settlement stems) may stand
# between the count and the word about days, only when that word is «дн…»/«сут…»
# («5 банковских дней»). Any other word («10 последних дней») does not qualify, and a days
# word («5 рабочих дней») is never taken as the adjective. The lookahead does not consume it.
_EXTRA_ADJECTIVE = (
    r"(?:(?:банковск|операционн|финансов|расчётн|расчетн)[^\W\d_]*(?:ых|их) (?=(?:дн|сут)))?"
)
_SPELLED_DAYS = re.compile(
    rf"(?P<words>[^\W\d_]+(?: [^\W\d_]+)*?)\s*(?:\(\s*\d+\s*\)\s*)?{_DAYS_WORD}(?: [^\W\d_]+)*",
    re.IGNORECASE,
)
# A count of days in a quote: figures then the word about days; the same after a spelling.
_DIGITS_THEN_DAYS = re.compile(
    rf"(?<![\d.,])(?P<num>\d+)(?: ?\([^()]{{1,80}}\))? ?{_EXTRA_ADJECTIVE}{_DAYS_WORD}",
    re.IGNORECASE,
)
_DAY_WORD = re.compile(rf"(?<![^\W\d_]){_EXTRA_ADJECTIVE}{_DAYS_WORD}", re.IGNORECASE)
_BRACKET_NUMBER_END = re.compile(r"\(\s*\d+\s*\)\s*$")


def _normalize_number(value: str) -> str:
    text = value.strip()
    match = _WHOLE_NUMBER.fullmatch(text)
    if match is not None:
        return str(int(match["num"]))
    spelled = _SPELLED_DAYS.fullmatch(" ".join(text.split()))
    number = numwords.words_to_int(spelled["words"]) if spelled else None
    if number is None:
        raise ValueNotNormalized(Kind.NUMBER)
    return str(number)


@dataclass(frozen=True)
class NumberUnit:
    """How a `number` field is normalized and found in its quote."""

    normalize: Callable[[str], str]
    find: Callable[[str, str], tuple[int, int] | None]


_DAYS = NumberUnit(_normalize_number, _find_days)
# The unit of a `number` field (research R-4): the one place of the choice; a field without an
# entry counts days (feature 023).
NUMBER_UNITS: dict[str, NumberUnit] = {
    "warranty_works_months": NumberUnit(_normalize_months, _find_months),
}


def _number_unit(field: str | None) -> NumberUnit:
    return NUMBER_UNITS.get(field or "", _DAYS)


def _choice_key(text: str) -> str:
    return text.strip().casefold().replace("ё", "е")


def _normalize_choice(choices: tuple[str, ...], value: str) -> str:
    wanted = _choice_key(value)
    for variant in choices:
        if _choice_key(variant) == wanted:
            return variant
    raise ValueNotNormalized(Kind.CHOICE, choices)


def normalize_field(field: CatalogField, value: str) -> str:
    """The normalized value of a catalog field of any kind; ValueError when it does not fit."""
    kind = field.kind.value
    if kind in {k.value for k in Kind}:
        return normalize(Kind(kind), value, field.choices, field=field.name)
    if kind == "requisite":
        return _normalize_requisite(field, value)
    return value.strip()  # free_text, list, records: assessed by hand


_FORM_AND_QUOTES = re.compile(r'^(' + "|".join(_SHORT_FORMS) + r') "([^"]+)"$')
_INITIALS_ONLY = re.compile(r"[^\W\d_]{2,}")


def _initials_match(a: str, b: str) -> bool:
    """Whether one canonical short name is the other with the name in quotes as initials.

    `ОАО "АДС"` and `ОАО "Альфа Дельта Строй"` (analyst, 2026-11-26): the same legal form, one
    word in quotes on one side and the first letters of two or more words on the other;
    words split at spaces, or at spaces and hyphens. Case is ignored.
    """
    ma, mb = _FORM_AND_QUOTES.match(a), _FORM_AND_QUOTES.match(b)
    if ma is None or mb is None or ma[1] != mb[1]:
        return False
    for short, full in ((ma[2], mb[2]), (mb[2], ma[2])):
        if not _INITIALS_ONLY.fullmatch(short):
            continue
        for words in (full.split(), re.split(r"[\s-]+", full)):
            words = [w for w in words if w]
            if len(words) >= 2 and "".join(w[0] for w in words).casefold() == short.casefold():
                return True
    return False


def same_value(field: CatalogField, a: str, b: str) -> bool:
    """Whether two normalized values are the same: names ignore case, the rest are equal.

    Short names (`*_name_short`) are compared with the legal form abbreviated, and a name in
    quotes written as the initials of the other's words counts as the same.
    """
    if field.kind.value == Kind.NAME.value:
        if field.name.endswith("_name_short"):
            a, b = canonical_short_name(a), canonical_short_name(b)
            if _initials_match(a, b):
                return True
        return a.casefold() == b.casefold()
    return a == b


# --- values inside a text (feature 02, rules extraction) -------------------------------------


def amounts_in(text: str) -> list[tuple[str, tuple[int, int]]]:
    """Every amount («… руб…») in `text`: normalized value and `[start, end)` in `text`."""
    return _amounts_in(text)


def dates_in(text: str) -> list[tuple[str, tuple[int, int]]]:
    """Every date in `text`: `YYYY-MM-DD` and `[start, end)` in `text`, in text order."""
    return _dates_in(text)
