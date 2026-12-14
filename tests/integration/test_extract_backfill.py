"""Backfill of the group «НДС и валюта» for contracts extracted before feature 16 (T024).

A contract extracted before the feature has the six prototype rows and no group rows; the
test makes that state by deleting the group rows after a full extraction. `extract` without
arguments (and `process` without arguments) must then send only the group request: the
prototype rows and the analyst's decisions on them stay byte for byte. Written by the main
session; the implementer must not edit, weaken, skip or delete these tests.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from psycopg import sql

from docreader import decisions, pipeline
from docreader.config import load_settings
from docreader.fields import FIELD_NAMES, VAT_NAMES
from docreader.pipeline import ProcessRequest
from docreader.stages import Stage
from tests.fakes.embedding import HashEmbedder
from tests.fakes.llm import ScriptedModel
from tests.integration.extraction_fixtures import NOT_FOUND
from tests.integration.test_check_vat import ANSWERS, _prototype
from tests.integration.test_extract_vat_group import BASE_GROUP, add_vat, extract, group_rows

# the (required) amount with VAT not found: the field waits for review, so the analyst
# may decide on it
PROTOTYPE = _prototype("В-01/2026", amount_with_vat=NOT_FOUND)


def _rows(db, doc: str, table: str, fields: tuple[str, ...]) -> list[tuple[Any, ...]]:
    query = sql.SQL(
        "SELECT * FROM {} WHERE document_id = %s AND field = ANY(%s) ORDER BY field"
    ).format(sql.Identifier(table))
    return db.execute(query, (doc, list(fields))).fetchall()


def _stage(db, doc: str) -> tuple[str, str | None]:
    return db.execute(
        "SELECT state, reason FROM stage_status WHERE document_id = %s AND stage = 'extraction'",
        (doc,),
    ).fetchone()


def _drop_group(db, doc: str) -> None:
    db.execute(
        "DELETE FROM field_value WHERE document_id = %s AND field = ANY(%s)",
        (doc, list(VAT_NAMES)),
    )


@pytest.fixture
def old(cli, db, use_model, tmp_path: Path) -> str:
    """A contract as extracted before feature 16, checked, with a decision on a prototype field."""
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, BASE_GROUP, prototype=PROTOTYPE)
    _drop_group(db, doc)
    assert cli("check").exit_code == 0
    settings = load_settings()
    shown = decisions.current(db, settings, doc, "amount_with_vat")
    decisions.decide(
        db, settings, shown,
        decisions.typed_decision(db, doc, "amount_with_vat", "1 200 000,00", "2.1"),
    )
    return doc


def _snapshot(db, doc: str) -> tuple[list, list]:
    return (
        _rows(db, doc, "field_value", FIELD_NAMES),
        _rows(db, doc, "field_decision", FIELD_NAMES),
    )


def test_extract_without_arguments_sends_only_the_group_request(cli, db, use_model, old) -> None:
    before = _snapshot(db, old)
    assert before[1], "the fixture must leave a decision on a prototype field"
    model = use_model(ScriptedModel(vat=(BASE_GROUP,), strict_vat=True))
    result = cli("extract", "--json")
    assert result.exit_code == 0, result.stderr
    assert old in json.dumps(json.loads(result.stdout))
    assert model.requests == []
    assert len(model.vat_requests) == 1
    assert _snapshot(db, old) == before
    rows = group_rows(db, old)
    assert {name: rows[name]["result"] for name in VAT_NAMES} == dict.fromkeys(VAT_NAMES, "found")
    assert _stage(db, old)[0] == "done"


def test_nothing_to_backfill_sends_nothing(cli, db, use_model, old) -> None:
    use_model(ScriptedModel(vat=(BASE_GROUP,), strict_vat=True))
    assert cli("extract").exit_code == 0
    model = use_model(ScriptedModel(strict_vat=True))
    result = cli("extract", "--json")
    assert result.exit_code == 0, result.stderr
    assert model.requests == [] and model.vat_requests == []


@pytest.mark.parametrize("how", ["id", "all"])
def test_explicit_selection_sends_both_requests(cli, db, use_model, old, how: str) -> None:
    model = use_model(ScriptedModel(PROTOTYPE, vat=(BASE_GROUP,), strict_vat=True))
    args = (old,) if how == "id" else ("--all",)
    result = cli("extract", *args)
    assert result.exit_code == 0, result.stderr
    assert len(model.requests) == 1
    assert len(model.vat_requests) == 1


def test_failed_group_is_taken_again_with_only_the_group_request(
    cli, db, use_model, old
) -> None:
    before = _snapshot(db, old)
    model = use_model(ScriptedModel(vat=(httpx2.Response(400, json={"error": "bad"}),)))
    assert cli("extract").exit_code == 0
    assert model.requests == []
    rows = group_rows(db, old)
    assert {rows[name]["result"] for name in VAT_NAMES} == {"failed"}
    state, reason = _stage(db, old)
    assert state == "failed"
    assert reason is not None and reason.startswith("НДС и валюта: ")
    assert _snapshot(db, old) == before

    model = use_model(ScriptedModel(vat=(BASE_GROUP,), strict_vat=True))
    assert cli("extract").exit_code == 0
    assert model.requests == []
    assert len(model.vat_requests) == 1
    rows = group_rows(db, old)
    assert {rows[name]["result"] for name in VAT_NAMES} == {"found"}
    assert _stage(db, old) == ("done", None)
    assert _snapshot(db, old) == before


def test_backfill_keeps_the_worse_prototype_state(cli, db, use_model, tmp_path) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-none")
    extract(cli, use_model, doc, prototype=ANSWERS["vat-none"][0])
    _drop_group(db, doc)
    db.execute(
        "UPDATE stage_status SET state = 'needs_review', reason = 'причина прототипа'"
        " WHERE document_id = %s AND stage = 'extraction'", (doc,)
    )
    # nothing found in the price section → one retry over the whole text (two answers)
    model = use_model(ScriptedModel(vat=(ANSWERS["vat-none"][1],) * 2, strict_vat=True))
    assert cli("extract").exit_code == 0
    assert model.requests == []
    assert _stage(db, doc) == ("needs_review", "причина прототипа")


def test_process_counts_the_backfill_as_extraction_work(cli, db, old) -> None:
    assert pipeline._candidates(db, None)[Stage.EXTRACTION] is True
    assert pipeline._candidates(db, {old})[Stage.EXTRACTION] is True


def test_process_without_arguments_checks_the_language_model_first(
    cli, db, use_model, old
) -> None:
    # the fixture's fake model is still installed: make its server unreachable
    use_model(ScriptedModel(models_error=httpx2.ConnectError("down")))
    result = cli("process")
    assert result.exit_code == 2, result.stdout + result.stderr
    assert "языковая модель" in result.stdout + result.stderr
    assert group_rows(db, old) == {}


def test_process_backfills_through_the_same_function(
    db, use_model, use_embedder, old
) -> None:
    before = _snapshot(db, old)
    model = use_model(ScriptedModel(vat=(BASE_GROUP,), strict_vat=True))
    use_embedder(HashEmbedder())
    pipeline.process(db, load_settings(), ProcessRequest())
    assert model.requests == []
    assert len(model.vat_requests) == 1
    assert set(group_rows(db, old)) == set(VAT_NAMES)
    assert _snapshot(db, old) == before


def test_contract_extracted_with_the_group_is_not_due(cli, db, use_model, tmp_path) -> None:
    (doc,) = add_vat(cli, tmp_path / "in", "vat-base")
    extract(cli, use_model, doc, BASE_GROUP, prototype=PROTOTYPE)
    assert pipeline._candidates(db, {doc})[Stage.EXTRACTION] is False
