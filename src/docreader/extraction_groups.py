"""Field groups extracted by separate model requests (feature 17, research R-1).

A group is data only: its key, the title that prefixes its part of the stage reason, its
fields, its prompt module and the pattern of the section title its first request reads. The
request itself stays in ``extraction``. ``GROUPS`` lists the groups in the order of the
requests on a document, after the prototype request.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

from docreader import extraction_payment_prompt, extraction_terms_prompt, extraction_vat_prompt
from docreader.extraction_payment_prompt import PaymentAnswer
from docreader.extraction_terms_prompt import TermsAnswer
from docreader.extraction_vat_prompt import VatAnswer
from docreader.fields import PAYMENT_FIELDS, TERMS_FIELDS, VAT_FIELDS, FieldSpec


class GroupPrompt(Protocol):
    """What ``extraction`` uses of a group's prompt module."""

    PROMPT_VERSION: str

    def build_messages(self, text: str) -> list[dict[str, str]]: ...

    def prompt_sha256(self) -> str: ...


@dataclass(frozen=True)
class ExtractionGroup:
    """One field group: what its request asks and which section it reads first."""

    key: str
    title: str
    prompt_label: str  # the name of the group's prompt in the output header («подсказка НДС 16.1»)
    fields: tuple[FieldSpec, ...]
    prompt: GroupPrompt
    answer: type[BaseModel]  # the answer schema of `prompt`
    section_title: re.Pattern[str]
    max_sections: int | None  # sections the first request reads (None = all; feature 18, R-2)


VAT = ExtractionGroup(
    key="vat",
    title="НДС и валюта",
    prompt_label="НДС",
    fields=VAT_FIELDS,
    prompt=extraction_vat_prompt,
    answer=VatAnswer,
    # the price section `extraction.price_section` reads (feature 16, research R-2)
    section_title=re.compile(r"(?<![а-яё])(?:цен|стоимост|расч[её]т)", re.IGNORECASE),
    max_sections=1,
)

PAYMENT = ExtractionGroup(
    key="payment",
    title="Оплата",
    prompt_label="оплаты",
    fields=PAYMENT_FIELDS,
    prompt=extraction_payment_prompt,
    answer=PaymentAnswer,
    # the payment section (feature 17, research R-2); «платёж» with ё too
    section_title=re.compile(r"(?<![а-яё])(?:оплат|плат[её]ж|расч[её]т)", re.IGNORECASE),
    max_sections=1,
)

TERMS = ExtractionGroup(
    key="terms",
    title="Сроки и гарантия",
    prompt_label="сроков и гарантии",
    fields=TERMS_FIELDS,
    prompt=extraction_terms_prompt,
    answer=TermsAnswer,
    # the work term, the warranty and the performance security sections (feature 18, R-2);
    # all of them are read, not only the first
    section_title=re.compile(r"(?<![а-яё])(?:срок|гарант|обеспечени)", re.IGNORECASE),
    max_sections=None,
)

GROUPS: tuple[ExtractionGroup, ...] = (VAT, PAYMENT, TERMS)
