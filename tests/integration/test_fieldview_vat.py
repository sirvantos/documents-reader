"""Showing the group «НДС и валюта» (feature 16, T026): `fields`, the screen's table, export.

Written by the main session; the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).
"""

from __future__ import annotations

import pytest

from docreader import docview
from docreader.config import load_settings
from docreader.fields import DISPLAY_NAMES, FIELD_NAMES, VAT_NAMES
from docreader.fieldview import load_fields, load_statuses
from tests.integration.test_check_vat import ANSWERS
from tests.integration.test_extract_vat_group import add_vat, extract


@pytest.fixture
def doc(cli, use_model, tmp_path) -> str:
    (d,) = add_vat(cli, tmp_path / "in", "vat-base")
    prototype, group = ANSWERS["vat-base"]
    extract(cli, use_model, d, group, prototype=prototype)
    return d


def test_fields_view_has_nine_fields_next_to_the_price(db, doc) -> None:
    view = load_fields(db, 1)
    names = [f.field for f in view.fields]
    assert names == list(DISPLAY_NAMES)
    assert names.index("vat_rate") == names.index("amount_without_vat") + 1
    assert names.index("currency") == names.index("amount_with_vat") + 1
    by_name = {f.field: f for f in view.fields}
    assert by_name["vat_rate"].label == "ставка НДС"
    assert by_name["vat_rate"].value_normalized == "20"
    assert by_name["currency"].value_normalized == "RUB"
    assert by_name["vat_amount"].clause_id == f"{doc}/2.1"


def test_contract_without_group_rows_shows_six_fields(db, doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(VAT_NAMES)),
    )
    view = load_fields(db, 1)
    # the group «Оплата» (feature 17) keeps its rows: only the deleted group is left out
    assert [f.field for f in view.fields] == [n for n in DISPLAY_NAMES if n not in VAT_NAMES]


def test_fields_command_prints_nine_rows_with_statuses(cli, doc) -> None:
    assert cli("check").exit_code == 0
    result = cli("fields", doc)
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    for label in ("ставка НДС", "сумма НДС", "валюта"):
        assert label in out
    assert out.count("статус: принято") == 9
    assert out.index("цена без НДС") < out.index("ставка НДС") < out.index("сумма НДС")


def test_screen_table_has_the_new_fields_with_statuses(db, cli, doc) -> None:
    assert cli("check").exit_code == 0
    view = load_fields(db, 1)
    statuses = load_statuses(db, load_settings(), doc)
    assert statuses is not None
    assert {statuses[n].status for n in VAT_NAMES} == {"accepted"}
    table = docview.build_fields_table(doc, view, statuses)
    rows = [row for group in table.groups for row in group.rows]
    assert [r.field for r in rows if r.field in VAT_NAMES] == list(VAT_NAMES)
    assert len(rows) == 16  # sixteen fields since feature 18 (rule «Тесты прошлых фич», а)


def test_document_list_still_takes_number_and_parties(db, doc) -> None:
    assert (docview._NUMBER, docview._CUSTOMER, docview._CONTRACTOR) == FIELD_NAMES[:3]
