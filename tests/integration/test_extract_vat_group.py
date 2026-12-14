"""The request of the group «НДС и валюта» and its rows (feature 16, T015; research R-1, R-2, R-8).

Synthetic contracts of `tests/synthetic/make_vat.py` go through add, read, parse and extract
with a `ScriptedModel`: the prototype request gets «nothing found» for its six fields, the
group request the answers written here (value as printed, quote copied from the generated
text). Written by the main session; the implementer must not edit, weaken, skip or delete
these tests (CLAUDE.md «Model routing»).
"""

from __future__ import annotations

import json
from functools import partial
from pathlib import Path
from typing import Any

import httpx2

from docreader import extraction_vat_prompt
from docreader.fields import FIELD_NAMES, VAT_NAMES
from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import NOT_FOUND, answer, field, field_rows
from tests.integration.test_read import add_files, stage
from tests.synthetic import make_vat as mv

NOTHING = answer(**dict.fromkeys(FIELD_NAMES, NOT_FOUND))
BASE_PRICE = (
    "Цена Договора составляет 1 000 000 (один миллион) рублей 00 копеек без учёта НДС"
)
BASE_VAT = "НДС 20% — 200 000 (двести тысяч) рублей 00 копеек"


def vat(**fields: dict[str, Any]) -> str:
    data: dict[str, Any] = dict.fromkeys(VAT_NAMES, NOT_FOUND)
    data.update(fields)
    return json.dumps(data, ensure_ascii=False)


BASE_GROUP = vat(
    vat_rate=field("20%", BASE_VAT, "2.1"),
    vat_amount=field("200 000 (двести тысяч) рублей 00 копеек", BASE_VAT, "2.1"),
    currency=field("RUB", BASE_PRICE, "2.1"),
)


def add_vat(cli, folder: Path, *variants: str) -> list[str]:
    makers = [partial(mv.make_vat_contract, variant=v) for v in variants]
    ids = add_files(cli, folder, makers)
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    return ids


def extract(cli, use_model, doc: str, *group: Any, prototype: str = NOTHING) -> ScriptedModel:
    model = use_model(ScriptedModel(prototype, vat=group, strict_vat=True))
    result = cli("extract", doc, "--json")
    assert result.exit_code == 0, result.stderr
    return model


def group_rows(db, doc: str) -> dict[str, dict[str, Any]]:
    return field_rows(db, doc, VAT_NAMES)


def doc_text(db, doc: str) -> str:
    return db.execute("SELECT text FROM document_text WHERE document_id = %s", (doc,)).fetchone()[0]


# --- found, not found, the quote ----------------------------------------------------------


def test_three_found_fields_with_quote_clause_and_pages(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, BASE_GROUP)
    rows = group_rows(db, doc)
    assert {n: (r["result"], r["value_normalized"]) for n, r in rows.items()} == {
        "vat_rate": ("found", "20"),
        "vat_amount": ("found", "200000.00"),
        "currency": ("found", "RUB"),
    }
    text = doc_text(db, doc)
    for name, row in rows.items():
        assert row["quote"] == text[row["quote_start"] : row["quote_end"]], name
        assert row["clause_key"] == "2.1", name
        assert row["pages"] and row["page"] == row["pages"][0], name
    assert rows["vat_rate"]["value_text"] == "20%"
    assert rows["currency"]["value_text"].startswith("руб")


def test_six_prototype_rows_and_three_group_rows(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, BASE_GROUP)
    assert len(field_rows(db, doc)) == 6
    assert len(group_rows(db, doc)) == 3
    assert stage(db, doc, "extraction")[:2] == ("done", None)


def test_the_group_reads_the_price_section(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-order")
    model = extract(cli, use_model, doc, BASE_GROUP.replace('"2.1"', '"3.1"'))
    (request,) = model.vat_requests
    assert request["messages"][0]["content"].startswith(extraction_vat_prompt.SYSTEM_PROMPT)
    user = request["messages"][1]["content"]
    assert "Стоимость работ" in user
    assert "Подрядчик выполняет работы по ремонту кровли" not in user
    assert "ДОГОВОР ПОДРЯДА" not in user
    assert group_rows(db, doc)["vat_rate"]["clause_key"] == "3.1"


def test_not_found_has_no_value_and_no_quote(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-none")
    extract(cli, use_model, doc, vat(), vat())
    for name, row in group_rows(db, doc).items():
        assert row["result"] == "not_found", name
        assert (row["value_text"], row["value_normalized"], row["quote"]) == (None, None, None)


def test_nothing_found_in_the_section_asks_once_more_over_the_whole_text(
    cli, db, tmp_path, use_model
) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    model = extract(cli, use_model, doc, vat(), BASE_GROUP)
    first, second = model.vat_requests
    assert "ДОГОВОР ПОДРЯДА" not in first["messages"][1]["content"]
    assert "ДОГОВОР ПОДРЯДА" in second["messages"][1]["content"]
    assert group_rows(db, doc)["vat_rate"]["result"] == "found"


def test_one_field_found_in_the_section_is_enough(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    model = extract(cli, use_model, doc, vat(currency=field("RUB", BASE_PRICE, "2.1")))
    assert len(model.vat_requests) == 1


def test_quote_is_checked_against_the_whole_text(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, vat(vat_rate=field("20%", "НДС 20% от цены аванса", "2.1")))
    row = group_rows(db, doc)["vat_rate"]
    assert (row["result"], row["reason"]) == ("rejected", "цитата не найдена")
    assert "отклонено: ставка НДС — цитата не найдена" in stage(db, doc, "extraction")[1]


# --- kinds of values ----------------------------------------------------------------------


def test_spelled_rate_is_twenty(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-words")
    quote = "НДС по ставке двадцать процентов — 200 000 (двести тысяч) рублей 00 копеек"
    extract(cli, use_model, doc, vat(vat_rate=field("двадцать процентов", quote, "2.1")))
    assert group_rows(db, doc)["vat_rate"]["value_normalized"] == "20"


def test_bracket_rate_between_with_vat_and_the_sum(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-bracket")
    quote = "всего с НДС (20%) 1 200 000 (один миллион двести тысяч) рублей 00 копеек"
    extract(cli, use_model, doc, vat(vat_rate=field("(20%)", quote, "2.1")))
    row = group_rows(db, doc)["vat_rate"]
    assert (row["result"], row["value_normalized"], row["value_text"]) == ("found", "20", "20%")


def test_exempt_contract_rate_zero_amount_not_found(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-exempt")
    extract(cli, use_model, doc, vat(
        vat_rate=field("0", "НДС не облагается", "2.1"),
        currency=field("RUB", "900 000 (девятьсот тысяч) рублей 00 копеек", "2.1"),
    ))
    rows = group_rows(db, doc)
    assert (rows["vat_rate"]["result"], rows["vat_rate"]["value_normalized"]) == ("found", "0")
    assert rows["vat_rate"]["value_text"] == "не облагается"
    assert rows["vat_amount"]["result"] == "not_found"


def test_currency_outside_the_variants_is_rejected(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-usd")
    quote = "100 000 (сто тысяч) долларов США"
    extract(cli, use_model, doc, vat(currency=field("USD", quote, "2.1")))
    row = group_rows(db, doc)["currency"]
    assert row["result"] == "rejected"
    assert row["reason"].startswith("значение не из вариантов")


def test_other_currency_is_found(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-eur")
    quote = "Цена Договора составляет 50 000 (пятьдесят тысяч) евро"
    extract(cli, use_model, doc, vat(currency=field("иное", quote, "2.1")))
    row = group_rows(db, doc)["currency"]
    assert (row["result"], row["value_normalized"], row["value_text"]) == ("found", "иное", "евро")


def test_currency_without_its_mark_is_rejected(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, vat(currency=field("RUB", "Цена Договора составляет", "2.1")))
    row = group_rows(db, doc)["currency"]
    assert (row["result"], row["reason"]) == ("rejected", "в цитате нет признака валюты")


def test_two_different_rates_are_a_contradiction(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-conflict")
    extract(cli, use_model, doc, BASE_GROUP)
    row = group_rows(db, doc)["vat_rate"]
    assert row["result"] == "rejected"
    assert row["reason"].startswith("противоречие")
    assert row["value_normalized"] is None and row["proposed_value"] == "20%"


def test_no_default_values(cli, db, tmp_path, use_model) -> None:
    # nothing written: no rate from the setting, no roubles by default
    (doc,) = add_vat(cli, tmp_path / "in", "vat-none")
    extract(cli, use_model, doc, vat(), vat())
    assert {r["result"] for r in group_rows(db, doc).values()} == {"not_found"}


# --- failures, repeats, the run -----------------------------------------------------------


def test_refused_group_request_fails_the_three_rows_only(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, BASE_GROUP)
    before = field_rows(db, doc)
    model = use_model(ScriptedModel(
        NOTHING, vat=(httpx2.Response(400, json={"error": "bad"}),), strict_vat=True,
    ))
    result = cli("extract", doc, "--json")
    assert result.exit_code == 0, result.stderr
    assert len(model.vat_requests) == 1
    rows = group_rows(db, doc)
    assert {r["result"] for r in rows.values()} == {"failed"}
    assert all(r["reason"] for r in rows.values())
    after = field_rows(db, doc)
    assert {n: r["result"] for n, r in after.items()} == {n: r["result"] for n, r in before.items()}
    state, reason = stage(db, doc, "extraction")[:2]
    assert state == "failed" and reason
    (report,) = json.loads(result.stdout)["documents"]
    assert report["state"] == "failed"


def test_repeated_extraction_replaces_the_group_rows(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, BASE_GROUP)
    first_run = group_rows(db, doc)["vat_rate"]["run_id"]
    extract(cli, use_model, doc, BASE_GROUP)
    count = db.execute(
        "SELECT count(*) FROM field_value WHERE document_id = %s", (doc,)
    ).fetchone()[0]
    assert count == 16  # feature 17: plus the four payment fields; feature 18: plus three
    assert group_rows(db, doc)["vat_rate"]["run_id"] > first_run


def test_the_run_records_the_group_prompt(cli, db, tmp_path, use_model) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, BASE_GROUP)
    (settings,) = db.execute(
        "SELECT settings FROM run WHERE stage = 'extraction' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert settings["vat_prompt_version"] == "16.1"
    assert settings["vat_prompt_sha256"] == extraction_vat_prompt.prompt_sha256()
