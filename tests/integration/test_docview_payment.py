"""The group «Оплата» on the screen «Документы и поля» (feature 17, T019)."""

from __future__ import annotations

import pytest

from docreader import docview
from docreader.config import load_settings
from docreader.fields import FIELD_NAMES, PAYMENT_FIELDS
from docreader.fieldview import load_fields, load_statuses
from docreader.render import status_word
from tests.integration.test_check_payment import _add_payment
from tests.integration.test_check_vat import ANSWERS
from tests.integration.test_extract_vat_group import add_vat, extract

PAYMENT_NAMES = tuple(f.name for f in PAYMENT_FIELDS)


@pytest.fixture
def doc(cli, use_model, tmp_path) -> str:
    (d,) = add_vat(cli, tmp_path / "in", "vat-base")
    prototype, group = ANSWERS["vat-base"]
    extract(cli, use_model, d, group, group, prototype=prototype)
    return str(d)


def _table(db, cli, doc: str) -> docview.FieldsTable:
    assert cli("check").exit_code == 0
    statuses = load_statuses(db, load_settings(), doc)
    assert statuses is not None
    return docview.build_fields_table(doc, load_fields(db, 1), statuses)


def test_payment_group_stands_after_the_price_before_the_dates(db, cli, doc) -> None:
    _add_payment(db, doc)
    table = _table(db, cli, doc)
    titles = [g.title for g in table.groups]
    assert "Оплата" in titles
    assert titles.index("Цена") < titles.index("Оплата") < titles.index("Сроки")


def test_payment_group_rows_are_the_four_fields_in_order(db, cli, doc) -> None:
    _add_payment(db, doc)
    table = _table(db, cli, doc)
    (group,) = [g for g in table.groups if g.title == "Оплата"]
    assert [r.field for r in group.rows] == list(PAYMENT_NAMES)
    assert sum(len(g.rows) for g in table.groups) == 16  # 13 -> 16 since feature 18 (а)


def test_payment_rows_carry_status_like_the_prototype_rows(db, cli, doc) -> None:
    _add_payment(db, doc)
    table = _table(db, cli, doc)
    (group,) = [g for g in table.groups if g.title == "Оплата"]
    rows = {r.field: r for g in table.groups for r in g.rows}
    assert rows["contract_number"].status
    stored = load_statuses(db, load_settings(), doc)
    assert stored is not None
    for row in group.rows:
        assert row.status == status_word(stored[row.field].status)
    assert all(not r.attention for r in group.rows)


def test_not_found_payment_rows_are_listed(db, cli, doc) -> None:
    table = _table(db, cli, doc)
    (group,) = [g for g in table.groups if g.title == "Оплата"]
    assert [r.field for r in group.rows] == list(PAYMENT_NAMES)


def test_contract_without_payment_rows_has_no_payment_group(db, cli, doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(PAYMENT_NAMES)),
    )
    table = _table(db, cli, doc)
    assert "Оплата" not in [g.title for g in table.groups]
    assert sum(len(g.rows) for g in table.groups) == 12  # 9 -> 12 since feature 18 (а)


def test_document_list_still_takes_number_and_parties() -> None:
    assert (docview._NUMBER, docview._CUSTOMER, docview._CONTRACTOR) == FIELD_NAMES[:3]
