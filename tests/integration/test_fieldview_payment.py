"""Showing the group «Оплата» (feature 17, T019): `fields` and the fields view.

The synthetic contract `vat-base` goes through `extract` with scripted answers (the payment
group answers «не найдено»); found payment rows are then written with prepared values.
"""

from __future__ import annotations

import pytest

from docreader.errors import UserError
from docreader.fields import DISPLAY_NAMES, FIELD_NAMES, GROUP_NAMES, PAYMENT_FIELDS
from docreader.fieldview import load_fields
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


def test_fields_view_has_thirteen_fields_payment_after_the_price(db, doc) -> None:
    view = load_fields(db, 1)
    names = [f.field for f in view.fields]
    assert names == list(DISPLAY_NAMES)
    assert len(names) == 16  # 13 -> 16 since feature 18 (rule «Тесты прошлых фич», а)
    assert names[-8:-3] == [*PAYMENT_NAMES, "contract_end_date"]  # the terms fields follow
    assert names.index("payment_days") == names.index("currency") + 1


def test_found_payment_values_are_shown_like_the_prototype(db, doc) -> None:
    _add_payment(db, doc)
    by_name = {f.field: f for f in load_fields(db, 1).fields}
    days = by_name["payment_days"]
    assert days.label == "срок оплаты, дней"
    assert (days.result, days.value_normalized) == ("found", "10")
    assert days.quote is not None
    assert days.clause_id is not None and days.clause_id.startswith(f"{doc}/")
    assert by_name["payment_day_kind"].value_normalized == "рабочих"
    assert by_name["advance_share"].value_normalized == "30"
    assert by_name["retention_share"].value_normalized == "5"


def test_not_found_payment_rows_are_shown_without_value_and_place(db, doc) -> None:
    by_name = {f.field: f for f in load_fields(db, 1).fields}
    for name in PAYMENT_NAMES:
        row = by_name[name]
        assert row.result == "not_found"
        assert row.value_normalized is None and row.quote is None and row.clause_id is None


def test_contract_without_payment_rows_shows_nine_fields(db, doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(PAYMENT_NAMES)),
    )
    view = load_fields(db, 1)
    assert [f.field for f in view.fields] == [n for n in DISPLAY_NAMES if n not in PAYMENT_NAMES]


def test_contract_without_vat_rows_but_with_payment_rows_shows_ten_fields(db, doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, ["vat_rate", "vat_amount", "currency"]),
    )
    view = load_fields(db, 1)
    assert [f.field for f in view.fields] == [
        n for n in DISPLAY_NAMES if n not in ("vat_rate", "vat_amount", "currency")
    ]
    assert len(view.fields) == 13  # 10 -> 13 since feature 18 (rule «Тесты прошлых фич», а)


def test_contract_without_any_group_rows_shows_six_fields(db, doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(GROUP_NAMES)),
    )
    view = load_fields(db, 1)
    assert [f.field for f in view.fields] == [n for n in DISPLAY_NAMES if n in FIELD_NAMES]


def test_a_missing_prototype_row_is_still_an_error(db, doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = 'contract_end_date'", (doc,)
    )
    with pytest.raises(UserError, match="неполные"):
        load_fields(db, 1)


def test_fields_command_prints_thirteen_rows_with_statuses(cli, db, doc) -> None:
    _add_payment(db, doc)
    assert cli("check").exit_code == 0
    result = cli("fields", doc)
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    for label in ("срок оплаты, дней", "вид дней оплаты", "доля аванса", "гарантийное удержание"):
        assert label in out
    assert out.count("статус: принято") == 13
    assert out.index("валюта") < out.index("срок оплаты, дней") < out.index("дата окончания")
    assert out.index("гарантийное удержание") < out.index("дата окончания")


def test_fields_command_on_a_contract_without_payment_rows_still_works(cli, db, doc) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(PAYMENT_NAMES)),
    )
    result = cli("fields", doc)
    assert result.exit_code == 0, result.stderr
    assert "срок оплаты" not in result.stdout
    assert all(label in result.stdout for label in ("ставка НДС", "валюта"))
