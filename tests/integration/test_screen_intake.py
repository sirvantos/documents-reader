"""The «Приём» tab of the screen (feature 12g): T009 (US1), later T011 (US2), T014 (US4).

contracts/intake-window.md; research R-3–R-7; FR-001–FR-005, FR-007, FR-009, FR-012, FR-014.
The handlers of `screen.py` are module functions, called here directly like those of
12b–12f. Synthetic contracts and the fakes of feature 14. Written by the main session; the
implementer must not edit, weaken, skip or delete these tests (CLAUDE.md «Model routing»).
"""

# ruff: noqa: F811 - tests take imported fixtures as parameters
from __future__ import annotations

import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from docreader import reading, screen
from docreader.config import Settings, load_settings
from docreader.screenjob import JobState
from tests.integration.process_fixtures import install_fakes, make_folder
from tests.integration.screen_fixtures import get, start_ui, wait_ready  # noqa: F401
from tests.integration.test_screenjob import upload

WAIT = 120


@pytest.fixture
def settings(cli) -> Settings:  # type: ignore[no-untyped-def]
    return load_settings()


@pytest.fixture
def folder(cli, tmp_path, use_engine, use_model, use_embedder) -> Path:  # type: ignore[no-untyped-def]
    """Two digital contracts and one scan, the fakes of feature 14 installed."""
    made = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    return made


def wait_end(settings: Settings) -> None:
    assert screen.process_job(settings).join(WAIT)


def as_folder_input(paths: list[Path]) -> list[str]:
    """What `gr.File(file_count="directory")` hands the handler: the paths of the copies."""
    return [str(p) for p in paths]


def upload_files(settings: Settings, paths: list[Path], port: int = 8090) -> list[Path]:
    """Copy single files as the browser upload does: `<temp>/<hash>/<name>`."""
    import shutil

    temp = screen.screen_temp_dir(settings, port)
    copies = []
    for n, path in enumerate(paths):
        target = temp / f"file{n}" / path.name
        target.parent.mkdir(parents=True)
        shutil.copy2(path, target)
        copies.append(target)
    return copies


def doc_ids(settings: Settings) -> list[str]:
    return [row.document_id for row in screen.documents_load(settings)]


# --- T009 (US1) --------------------------------------------------------------------------


def test_left_column_tabs_include_intake(
    cli_env: Callable[[str], None], database_url: str, start_ui: Callable[..., Any]
) -> None:
    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    try:
        status, body = get(run.url + "/config")
    finally:
        assert run.stop() == 0
    assert status == 200
    tabs = [c for c in json.loads(body)["components"] if c["type"] == "tabitem"]
    assert [t["props"]["id"] for t in tabs] == ["questions", "documents", "queue", "intake"]
    assert tabs[-1]["props"]["label"] == "Приём"


def test_one_job_per_data_set(settings) -> None:  # type: ignore[no-untyped-def]
    assert screen.process_job(settings) is screen.process_job(settings)


def test_start_with_a_folder_runs_the_processing(settings, folder) -> None:  # type: ignore[no-untyped-def]
    step = screen.intake_start(settings, as_folder_input(upload(folder)), None)

    assert step.message == ""
    assert step.view.running
    wait_end(settings)
    tick = screen.intake_tick(settings, 0)
    assert tick.view.status == "Обработка закончена"
    assert "Обработка:" in tick.view.summary
    assert tick.refresh is True and tick.version > 0
    assert doc_ids(settings) == ["D-0001", "D-0002", "D-0003"]  # FR-012, no restart


def test_nothing_chosen(settings) -> None:  # type: ignore[no-untyped-def]
    step = screen.intake_start(settings, None, [])

    assert step.message == "Выберите папку или PDF-файлы"
    assert screen.process_job(settings).snapshot().state is JobState.IDLE


def test_tick_refreshes_the_list_only_on_a_new_version(settings, folder) -> None:  # type: ignore[no-untyped-def]
    screen.intake_start(settings, as_folder_input(upload(folder)), None)
    wait_end(settings)
    first = screen.intake_tick(settings, 0)

    again = screen.intake_tick(settings, first.version)

    assert first.refresh is True
    assert again.refresh is False and again.version == first.version


def test_documents_are_in_the_list_right_after_intake(  # type: ignore[no-untyped-def]
    settings, tmp_path, monkeypatch, use_engine, use_model, use_embedder
) -> None:
    """US1 scenario 1: the list shows the new documents before the first stage ends."""
    gate, inside = threading.Event(), threading.Event()
    real = reading.read_documents

    def held(*args, **kwargs):  # type: ignore[no-untyped-def]
        inside.set()
        assert gate.wait(WAIT)
        return real(*args, **kwargs)

    monkeypatch.setattr(reading, "read_documents", held)
    folder_no_scan = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)
    screen.intake_start(settings, as_folder_input(upload(folder_no_scan)), None)
    try:
        assert inside.wait(WAIT)
        tick = screen.intake_tick(settings, 0)
        assert tick.refresh is True
        assert tick.view.running
        assert doc_ids(settings) == ["D-0001", "D-0002"]
    finally:
        gate.set()
        wait_end(settings)


def test_nothing_to_do_says_so_and_writes_no_runs(settings, folder, db) -> None:  # type: ignore[no-untyped-def]
    screen.intake_start(settings, as_folder_input(upload(folder)), None)
    wait_end(settings)
    runs = db.execute("SELECT count(*) FROM run").fetchone()[0]

    step = screen.intake_unfinished(settings)
    assert step.message == ""
    wait_end(settings)

    tick = screen.intake_tick(settings, 0)
    assert "Делать нечего" in tick.view.summary
    assert db.execute("SELECT count(*) FROM run").fetchone()[0] == runs


def test_folder_without_pdfs_lists_the_rejected_files(settings, tmp_path) -> None:  # type: ignore[no-untyped-def]
    empty = tmp_path / "no-pdf"
    empty.mkdir()
    (empty / "a.txt").write_text("один", encoding="utf-8")

    screen.intake_start(settings, as_folder_input(upload(empty)), None)
    wait_end(settings)

    view = screen.intake_tick(settings, 0).view
    assert len(view.rejected) == 1 and view.rejected[0].startswith("a.txt — ")
    assert doc_ids(settings) == []


def test_the_intake_view_has_no_contract_text_or_temp_paths(settings, folder) -> None:  # type: ignore[no-untyped-def]
    screen.intake_start(settings, as_folder_input(upload(folder)), None)
    wait_end(settings)

    view = screen.intake_tick(settings, 0).view
    text = "\n".join([view.status, *view.progress, view.summary, *view.rejected])
    assert str(screen.screen_temp_dir(settings, 8090)) not in text
    assert "screen/tmp" not in text


# --- T011 (US2): stop, continue, questions closed while processing ---------------------
# contracts/intake-window.md «Сообщения»; research R-2, R-7; FR-006, FR-009, FR-014; SC-003.

from docreader import screenview  # noqa: E402

PROCESSING = "Идёт обработка — вопросы будут доступны после её окончания или остановки"


@pytest.fixture
def held(monkeypatch):  # type: ignore[no-untyped-def]
    """Reading waits on a gate: the job stays running until the test opens it."""
    gate, inside = threading.Event(), threading.Event()
    real = reading.read_documents

    def wait(*args, **kwargs):  # type: ignore[no-untyped-def]
        inside.set()
        assert gate.wait(WAIT)
        return real(*args, **kwargs)

    monkeypatch.setattr(reading, "read_documents", wait)
    yield inside, gate
    gate.set()


@pytest.fixture
def plain(cli, tmp_path, use_engine, use_model, use_embedder) -> Path:  # type: ignore[no-untyped-def]
    made = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)
    return made


def test_stop_then_continue(settings, plain, held, db) -> None:  # type: ignore[no-untyped-def]
    inside, gate = held
    screen.intake_start(settings, as_folder_input(upload(plain)), None)
    assert inside.wait(WAIT)

    stopping = screen.intake_stop(settings)

    assert stopping.message == ""
    assert stopping.view.status == "Останавливается после текущего документа…"
    assert stopping.view.running
    gate.set()
    wait_end(settings)
    view = screen.intake_tick(settings, 0).view
    assert view.status == "Остановлено"
    assert "Остановлено по запросу на этапе «Чтение»" in view.summary
    reading_runs = db.execute("SELECT count(*) FROM run WHERE stage = 'reading'").fetchone()[0]
    assert reading_runs == 1

    screen.intake_unfinished(settings)
    wait_end(settings)

    assert screen.intake_tick(settings, 0).view.status == "Обработка закончена"
    reading_runs_after = db.execute(
        "SELECT count(*) FROM run WHERE stage = 'reading'"
    ).fetchone()[0]
    assert reading_runs_after == 2  # D-0002 only: the first document is not read again
    done = db.execute(
        "SELECT count(*) FROM stage_status WHERE stage = 'reading' AND state = 'done'"
    ).fetchone()[0]
    assert done == 2


def test_stop_with_nothing_running(settings) -> None:  # type: ignore[no-untyped-def]
    step = screen.intake_stop(settings)
    assert step.view.status == "Обработки нет"
    assert not step.view.running


def test_questions_closed_while_processing(settings, plain, held, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    inside, gate = held
    monkeypatch.setattr(screenview, "service_statuses", lambda settings: [])  # models answer
    assert screen.questions_available(settings) is True

    screen.intake_start(settings, as_folder_input(upload(plain)), None)
    assert inside.wait(WAIT)

    area = screen.question_ask(settings, "Сколько договоров?", None, "auto", [])
    assert area.ok is False and area.status == PROCESSING
    assert screen.question_ask(settings, "Сколько договоров?", None, "auto", None).history == []
    assert screen.questions_available(settings) is False
    assert screen.load_page_state(settings)[1] is False

    gate.set()
    wait_end(settings)
    assert screen.questions_available(settings) is True


def test_a_new_page_shows_the_running_job(settings, plain, held) -> None:  # type: ignore[no-untyped-def]
    inside, gate = held
    screen.intake_start(settings, as_folder_input(upload(plain)), None)
    assert inside.wait(WAIT)

    fresh = screen.intake_tick(settings, 0)  # a new tab starts with version 0

    assert fresh.view.running
    assert fresh.view.status.startswith("Идёт обработка")
    assert any(line.startswith("Приём:") for line in fresh.view.progress)
    gate.set()
    wait_end(settings)


# --- T014 (US4): chosen files, continue by ids -------------------------------------------
# contracts/intake-window.md; FR-004; US4 scenarios 1–3.


def test_two_chosen_files_only(settings, tmp_path, use_engine, use_model, use_embedder) -> None:  # type: ignore[no-untyped-def]
    folder = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)
    pdfs = sorted(folder.rglob("*.pdf"))[:2]
    copies = upload_files(settings, pdfs)

    step = screen.intake_start(settings, None, [str(p) for p in copies])

    assert step.message == ""
    wait_end(settings)
    assert doc_ids(settings) == ["D-0001", "D-0002"]
    assert screen.intake_tick(settings, 0).view.status == "Обработка закончена"


def test_continue_by_id_runs_only_its_stages(settings, plain, cli, db) -> None:  # type: ignore[no-untyped-def]
    assert cli("add", plain).exit_code == 0

    step = screen.intake_ids(settings, "D-0002")

    assert step.message == ""
    wait_end(settings)
    states = dict(
        db.execute(
            "SELECT document_id, state FROM stage_status WHERE stage = 'indexing'"
        ).fetchall()
    )
    assert states == {"D-0001": "pending", "D-0002": "done"}


def test_unknown_id_is_the_line_of_process(settings, plain, cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("add", plain).exit_code == 0

    screen.intake_ids(settings, "D-0002, D-0042")
    wait_end(settings)

    summary = screen.intake_tick(settings, 0).view.summary
    assert "D-0042: не найден — список документов: docreader list" in summary


def test_ids_are_split_by_spaces_and_commas() -> None:
    assert screen.parse_ids(" D-0001, D-0002  D-0003,,") == ("D-0001", "D-0002", "D-0003")
    assert screen.parse_ids("") == ()


def test_no_id_given(settings) -> None:  # type: ignore[no-untyped-def]
    step = screen.intake_ids(settings, "  ")
    assert step.message == "Укажите ID документов, например D-0002"
    assert screen.process_job(settings).snapshot().state is JobState.IDLE


def test_ids_field_follows_the_chosen_document() -> None:
    """The field is prefilled with the document chosen in «Документы» (contract)."""
    assert screen.ids_for_document("D-0003") == "D-0003"
    assert screen.ids_for_document(None) == ""


# --- found on the Mac (T018): the timer must not wait on the services ------------------
# A model server alive but not answering held each tick for its timeout, and the page
# stopped updating. The timer decides the question inputs from the page-load check.


def test_the_timer_never_asks_the_services(settings, plain, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def no_probe(settings):  # type: ignore[no-untyped-def]
        raise AssertionError("the timer must not check the services")

    screen.intake_start(settings, as_folder_input(upload(plain)), None)
    monkeypatch.setattr(screenview, "service_statuses", no_probe)
    wait_end(settings)

    tick = screen.intake_tick(settings, 0)
    assert tick.refresh and not tick.view.running
    assert screen.tick_questions(tick, services_ok=True) is True
    assert screen.tick_questions(tick, services_ok=False) is False


def test_tick_questions_while_running_and_unchanged() -> None:
    from docreader.processview import JobView

    running = screen.IntakeTick(JobView("Идёт обработка", (), "", (), True), 1, False)
    idle = screen.IntakeTick(JobView("Обработка закончена", (), "", (), False), 3, False)
    assert screen.tick_questions(running, services_ok=True) is False
    assert screen.tick_questions(idle, services_ok=True) is None  # nothing changed


def test_page_load_keeps_the_services_apart_from_processing(  # type: ignore[no-untyped-def]
    settings, plain, held, monkeypatch
) -> None:
    inside, gate = held
    monkeypatch.setattr(screenview, "service_statuses", lambda settings: [])
    screen.intake_start(settings, as_folder_input(upload(plain)), None)
    assert inside.wait(WAIT)

    _areas, services_ok = screen.page_state(settings)

    assert services_ok is True  # the services answer; only the processing closes questions
    assert screen.load_page_state(settings)[1] is False
    gate.set()
    wait_end(settings)
