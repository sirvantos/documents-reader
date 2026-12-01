"""The «Документы» tab of the screen (feature 12d; T011 US1, later T013 US2, T015 US3).

contracts/documents-tab.md; research R-1, R-5; 12a FR-010, FR-011, FR-015; FR-003–FR-007,
FR-009, FR-013; SC-001, SC-002. The handlers of `screen.py` are module functions, called
here directly like those of 12b and 12c. Synthetic contracts; values, statuses and decisions
are inserted by `field_rows.py`. Written by the main session; the implementer must not
edit, weaken, skip or delete these tests (CLAUDE.md «Model routing»).
"""

# ruff: noqa: F811 - tests take imported fixtures as parameters
from __future__ import annotations

import inspect
import logging
from pathlib import Path

import psycopg
import pytest

from docreader import docview, fieldview, screen
from docreader.config import Settings, load_settings
from docreader.errors import DocreaderError
from docreader.fields import FIELD_NAMES
from tests.integration.field_rows import insert_decision, insert_extraction, insert_statuses
from tests.integration.screen_fixtures import table_counts
from tests.synthetic.make_pdfs import make_contract_ru

PORT = 8099
NUMBER, CUSTOMER, CONTRACTOR, NET, GROSS, END = FIELD_NAMES


@pytest.fixture
def settings(cli) -> Settings:  # type: ignore[no-untyped-def]
    return load_settings()


@pytest.fixture
def two(cli, db: psycopg.Connection, settings: Settings, tmp_path: Path) -> tuple[str, str]:  # type: ignore[no-untyped-def]
    """D-0001 extracted, checked and decided; D-0002 only read and parsed."""
    for name, pages in (("a", 2), ("b", 3)):  # different pages: different files
        path = make_contract_ru(tmp_path / f"{name}.pdf", pages=pages)
        assert cli("add", path).exit_code == 0
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    run = insert_extraction(db, "D-0001", variants={END: "not_found", NET: "rejected"})
    insert_statuses(
        db, settings, "D-0001", run,
        statuses={
            GROSS: ("needs_review", ("сумма прописью не совпадает",), ()),
            NET: ("rejected", ("значение отклонено",), ()),
            END: ("not_found", (), ()),
            CONTRACTOR: ("needs_review", (), ("human_corrected", "system_changed")),
        },
    )
    insert_decision(db, "D-0001", CONTRACTOR, "correct", value_text="Исправленное Имя")
    return "D-0001", "D-0002"


def expected_table(db, settings: Settings, doc: str) -> docview.FieldsTable:  # type: ignore[no-untyped-def]
    seq = int(doc.split("-")[1])
    try:
        view: fieldview.FieldsView | DocreaderError = fieldview.load_fields(db, seq)
    except DocreaderError as exc:
        view = exc
    return docview.build_fields_table(doc, view, fieldview.load_statuses(db, settings, doc))


# --- US1: the field table, as `fields` gives it (SC-002) --------------------------------


def test_field_table_is_built_by_the_shared_functions(db, settings, two) -> None:
    area = screen.document_open(settings, PORT, "D-0001", None)
    assert area.fields == expected_table(db, settings, "D-0001")
    assert area.fields.message == ""


def test_field_table_matches_the_fields_command(cli, settings, two) -> None:
    area = screen.document_open(settings, PORT, "D-0001", None)
    out = cli("fields", "D-0001").stdout
    for group in area.fields.groups:
        for row in group.rows:
            assert row.label in out
            if row.quote:
                assert row.quote in out
            words = row.status.removeprefix("⚠ ")
            assert f"статус: {words}" in out
            if row.reasons:
                assert row.reasons in out
            if row.decision:
                assert row.decision in out


def test_opening_a_document_shows_its_first_page(settings, two) -> None:
    area = screen.document_open(settings, PORT, "D-0001", None)
    assert area.page.page == 1
    assert area.page.image is not None
    assert Path(area.page.image).parent == screen.screen_temp_dir(settings, PORT) / "pages"


def test_not_extracted_document_says_so_as_fields(cli, settings, two) -> None:
    area = screen.document_open(settings, PORT, "D-0002", None)
    out = cli("fields", "D-0002")
    assert out.exit_code != 0
    assert area.fields.message and area.fields.message in out.stderr
    assert area.fields.groups == ()
    assert area.page.page == 1


def test_unknown_document_raises_with_the_reason(settings, two) -> None:
    with pytest.raises(DocreaderError, match="не найден"):
        screen.document_open(settings, PORT, "D-9999", None)


# --- US1: one click from a value to its quote (SC-001) -----------------------------------


def test_value_link_opens_its_quote(db, settings, two) -> None:
    area = screen.document_open(settings, PORT, "D-0001", None)
    rows = {r.field: r for g in area.fields.groups for r in g.rows}
    link = rows[NUMBER].link
    assert link is not None
    value = fieldview.load_fields(db, 1).fields[0]
    opened = screen.page_open_link(settings, PORT, link, area.page.state)
    assert opened.page == value.page
    assert opened.state is not None and opened.state.request.quote is not None
    quote = opened.state.request.quote
    assert (quote.start, quote.end) == (value.quote_start, value.quote_end)
    assert quote.text_sha256 == fieldview.load_fields(db, 1).text_sha256
    assert rows[END].link is None and rows[NET].link is None


# --- US1: the question window is not touched (FR-013) -----------------------------------


def test_document_open_does_not_take_or_give_the_question_window() -> None:
    params = list(inspect.signature(screen.document_open).parameters)
    assert params == ["settings", "port", "document_id", "state"]
    assert set(screen.DocumentArea.__dataclass_fields__) <= {"fields", "page", "details"}


# --- US1: nothing written, nothing printed (12a FR-011, FR-015) -------------------------


def test_tab_writes_prints_and_logs_nothing(
    db, database_url, settings, two,
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture,
) -> None:
    before = table_counts(database_url)
    caplog.set_level(logging.DEBUG)
    capsys.readouterr()
    area = screen.document_open(settings, PORT, "D-0001", None)
    rows = [r for g in area.fields.groups for r in g.rows]
    link = next(r.link for r in rows if r.link is not None)
    screen.page_open_link(settings, PORT, link, area.page.state)
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""
    secrets = [r.quote for r in rows if r.quote] + ["a.pdf", "Исправленное Имя"]
    for record in caplog.records:
        if record.levelno > logging.DEBUG:
            message = record.getMessage()
            assert not any(s in message for s in secrets), message
    assert table_counts(database_url) == before


# --- US1: the areas are built -------------------------------------------------------------


def test_documents_areas_are_no_longer_placeholders(settings, two) -> None:
    page = screen.load_page(settings)
    assert page["documents"] == "Выберите договор в списке."
    assert page["fields"] == "Таблица полей выбранного договора."


# --- US2: the list (T013; FR-001, FR-002, FR-007, SC-002, SC-003) ------------------------

import time  # noqa: E402
from collections.abc import Callable  # noqa: E402

from docreader import registry, table_answer  # noqa: E402
from tests.integration.screen_fixtures import get, start_ui, wait_ready  # noqa: E402,F401


@pytest.fixture
def three(cli, db: psycopg.Connection, settings: Settings, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """D-0001 extracted and checked, D-0002 extracted without checks, D-0003 only read."""
    for name, pages in (("a", 1), ("b", 2), ("c", 3)):  # different pages: different files
        assert cli("add", make_contract_ru(tmp_path / f"{name}.pdf", pages=pages)).exit_code == 0
    assert cli("read").exit_code == 0
    assert cli("parse").exit_code == 0
    run = insert_extraction(db, "D-0001")
    insert_statuses(db, settings, "D-0001", run,
                    statuses={NUMBER: ("needs_review", ("номер не по форме",), ())})
    insert_extraction(db, "D-0002")


def test_list_is_built_by_the_shared_functions(db, settings, three) -> None:
    started = time.perf_counter()
    rows = screen.documents_load(settings)
    print(f"documents_load: {time.perf_counter() - started:.3f} s for {len(rows)} documents")
    assert rows == docview.build_rows(
        registry.list_documents(db), table_answer.load_rows(db, settings)
    )
    from gradio import utils

    assert utils.deep_hash(rows)


def test_list_matches_the_list_command_and_the_table_of_feature_10(
    cli, db, settings, three
) -> None:
    rows = screen.documents_load(settings)
    out = cli("list").stdout.splitlines()
    cells = {r.document_id: r.cells for r in table_answer.load_rows(db, settings)}
    for row in rows:
        line = next(ln for ln in out if ln.startswith(row.document_id))
        assert row.name[:20] in line
        for _, word, _ in row.stages:
            assert word in line
        for party, field in ((row.number, NUMBER), (row.customer, CUSTOMER),
                             (row.contractor, CONTRACTOR)):
            cell = cells[row.document_id][field]
            if cell.value is not None:
                assert party.text == cell.value
            else:
                assert party.text == "—"
    marks = {r.document_id: r.number.mark for r in rows}
    assert marks == {
        "D-0001": "требует просмотра",
        "D-0002": "проверки не выполнены или устарели",
        "D-0003": "поля не извлечены",
    }


def test_screen_has_the_list_controls(
    cli_env: Callable[[str], None], database_url: str, start_ui
) -> None:
    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    try:
        status, body = get(run.url + "/config")
    finally:
        assert run.stop() == 0
    assert status == 200
    assert "Обновить" in body
    for header in docview.LIST_HEADERS:
        assert header in body, header


# --- US3: the details (T015; FR-010–FR-012, SC-004) --------------------------------------

from docreader import pageview  # noqa: E402
from tests.integration.test_pageview import original  # noqa: E402


def test_details_are_built_by_the_shared_functions(db, settings, two) -> None:
    area = screen.document_open(settings, PORT, "D-0001", None)
    document = registry.show_document(db, settings, 1)
    row = registry.find_document(db, 1)
    assert area.details == docview.build_details(document, pageview.copy_state(settings, row))
    assert area.details.copy == "на месте"


def test_details_lines_match_the_show_command(cli, settings, two) -> None:
    area = screen.document_open(settings, PORT, "D-0001", None)
    out = cli("show", "D-0001").stdout.splitlines()
    assert list(area.details.lines) == out[: len(area.details.lines)]
    assert len(area.details.pages) == 2


def test_removed_copy_is_said_and_the_rest_is_shown(db, settings, two) -> None:
    original(db, settings, "D-0001").unlink()
    area = screen.document_open(settings, PORT, "D-0001", None)
    assert area.details.copy == "копия не найдена в папке данных"
    assert area.fields.groups  # the field table is still shown


def test_page_row_opens_that_page(settings, two) -> None:
    area = screen.page_open_number(settings, PORT, "D-0001", 2, None)
    assert area.page == 2 and area.image is not None


def test_screen_has_the_details_block(
    cli_env: Callable[[str], None], database_url: str, start_ui
) -> None:
    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    try:
        status, body = get(run.url + "/config")
    finally:
        assert run.stop() == 0
    assert status == 200 and "Сведения о документе" in body
