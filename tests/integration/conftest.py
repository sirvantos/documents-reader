"""Shared fixtures of the integration tests that need a contract with the terms group.

Feature 18, T013: the synthetic contract `vat-base` (ends 2027-12-31) goes through add, read,
parse and `extract` with scripted answers; the three terms rows are then written with prepared
values (the rules run on prepared values; the group request is tested elsewhere).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import psycopg
import pytest

from docreader.fields import TERMS_FIELDS, VAT_NAMES
from tests.fakes.llm import ScriptedModel
from tests.integration.check_fixtures import CONTRACTOR, CUSTOMER, END_2027, WITH_1_2M, WITHOUT_1M
from tests.integration.extraction_fixtures import NOT_FOUND, answer, field
from tests.synthetic import make_vat as mv

_TERMS_NAMES = tuple(f.name for f in TERMS_FIELDS)

# field -> (result, value_normalized): found values that pass every rule
CLEAN_TERMS: dict[str, tuple[str, str | None]] = {
    "work_end_date": ("found", "2027-10-31"),
    "warranty_works_months": ("found", "24"),
    "performance_security_amount": ("found", "4146474.12"),
}


_BASE_VAT = "НДС 20% — 200 000 (двести тысяч) рублей 00 копеек"
_RUB_QUOTE = "1 000 000 (один миллион) рублей 00 копеек без учёта НДС"


def _vat_group() -> str:
    data = dict.fromkeys(VAT_NAMES, NOT_FOUND)
    data.update(
        vat_rate=field("20%", _BASE_VAT, "2.1"),
        vat_amount=field("200 000 (двести тысяч) рублей 00 копеек", _BASE_VAT, "2.1"),
        currency=field("RUB", _RUB_QUOTE, "2.1"),
    )
    return json.dumps(data, ensure_ascii=False)


def _prototype() -> str:
    return answer(
        contract_number=field("№ В-01/2026", "ДОГОВОР ПОДРЯДА № В-01/2026", "преамбула"),
        customer_name_short=CUSTOMER,
        contractor_name_short=CONTRACTOR,
        amount_without_vat=WITHOUT_1M,
        amount_with_vat=WITH_1_2M,
        contract_end_date=END_2027,
    )


@pytest.fixture
def terms_doc(cli, use_model, tmp_path: Path) -> str:
    """The synthetic contract `vat-base` after add, read, parse and extract (scripted)."""
    folder = tmp_path / "in"
    folder.mkdir()
    mv.make_vat_contract(folder / "f0.pdf", variant="vat-base")
    added = cli("add", folder, "--json")
    assert added.exit_code == 0, added.stderr
    (entry,) = json.loads(added.stdout)["files"]
    doc_id = str(entry["document_id"])
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    group = _vat_group()
    use_model(ScriptedModel(_prototype(), vat=(group, group), strict_vat=True))
    result = cli("extract", doc_id, "--json")
    assert result.exit_code == 0, result.stderr
    return doc_id


@pytest.fixture
def set_terms(db: psycopg.Connection) -> Callable[..., None]:
    """`set_terms(doc, name=(result, value), ...)`: replace the three terms rows of `doc`.

    A found row borrows the quote and place of the found `contract_number` row (the table
    requires them for a found value, principle III).
    """

    def _set(doc: str, **rows: tuple[str, str | None]) -> None:
        chosen = {**CLEAN_TERMS, **rows}
        run_id, sha, *place = db.execute(
            "SELECT run_id, source_text_sha256, quote, quote_start, quote_end, clause_key,"
            " page, pages FROM field_value WHERE document_id = %s"
            " AND field = 'contract_number' AND result = 'found'", (doc,)
        ).fetchone()
        with db.transaction():
            db.execute(
                "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
                (doc, list(_TERMS_NAMES)),
            )
            for name in _TERMS_NAMES:
                result, value = chosen[name]
                db.execute(
                    "INSERT INTO field_value (document_id, field, result, value_text,"
                    " value_normalized, quote, quote_start, quote_end, clause_key, page,"
                    " pages, reason, source_text_sha256, run_id)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (doc, name, result, value, value,
                     *(place if result == "found" else (None,) * 6),
                     "тестовое отклонение" if result == "rejected" else None, sha, run_id),
                )

    return _set
