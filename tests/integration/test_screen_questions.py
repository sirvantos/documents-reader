"""The question window of the screen (feature 12c; T007 US1, T009 US2, T010, T011 US3).

contracts/question-window.md; research R-1, R-3–R-7; 12a FR-010, FR-011, FR-015. The
handlers of `screen.py` are module functions, called here directly like the page view
handlers in `test_screen_page_view.py`. The model answers are the recordings of feature 09
(`tests/recordings/09-text-answers/`) or `ScriptedModel`; search and reranker are the
fakes of `answer_fixtures.py`. Written by the main session; the implementer must not edit,
weaken, skip or delete these tests (CLAUDE.md «Model routing»).
"""

# ruff: noqa: F811 - tests take imported fixtures as parameters
from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable
from pathlib import Path

import pytest

from docreader import answer, questionview, render, screen
from docreader.answer_check import AnswerOutcome
from docreader.config import Settings, load_settings
from tests.fakes.reranker import TableReranker
from tests.integration.answer_fixtures import (
    ANSWER_SCORES,
    ANSWER_VARIANTS,
    index_answer_contracts,
)
from tests.integration.screen_fixtures import (  # noqa: F401
    get,
    start_ui,
    table_counts,
    wait_ready,
)
from tests.integration.test_ask_recorded import recorded

PORT = 8098
HINT = (
    "Введите вопрос о договорах. Договор — необязательно: номер вида D-0001,"
    " пусто — все договоры."
)


@pytest.fixture
def indexed(cli, tmp_path, use_embedder, use_reranker) -> None:
    index_answer_contracts(cli, tmp_path, use_embedder)
    use_reranker(TableReranker(ANSWER_SCORES))


@pytest.fixture
def settings(cli) -> Settings:
    return load_settings()


def ask_variant(
    settings: Settings,
    use_model,
    variant: str,
    history: list[screen.QuestionEntry] | None = None,
) -> screen.QuestionArea:
    use_model(recorded(variant))
    v = ANSWER_VARIANTS[variant]
    return screen.question_ask(settings, v.question, v.document, "auto", history)


def cli_answer(db, use_model, variant: str) -> answer.Answer:
    use_model(recorded(variant))
    v = ANSWER_VARIANTS[variant]
    return answer.ask(db, load_settings(), v.question, document_id=v.document)


def text_sha(db, document_id: str) -> str:
    return db.execute(
        "SELECT text_sha256 FROM document_text WHERE document_id = %s", (document_id,)
    ).fetchone()[0]


# --- US1: the answer, as `ask` gives it (SC-002) --------------------------------------


@pytest.mark.parametrize("variant", ["payment", "parties", "absent"])
def test_window_answer_is_the_answer_of_ask(db, indexed, settings, use_model,
                                            variant: str) -> None:
    area = ask_variant(settings, use_model, variant)
    assert area.ok is True
    assert len(area.history) == 1
    entry = area.history[0]
    assert entry.question == ANSWER_VARIANTS[variant].question
    expected = cli_answer(db, use_model, variant)
    got = entry.answer
    assert got.outcome == expected.outcome
    assert got.claims == expected.claims
    assert got.shown == expected.shown
    view = questionview.build_answer_view(got, entry.shas)
    text = render.render_answer_text(got)
    assert view.head == text.splitlines()[0]
    for claim in view.confirmed:
        assert f"{claim.number}. {claim.text}" in text
        assert f"«{claim.quote}»" in text
        assert claim.reference in text
    for passage in view.shown:
        assert passage.clause_id in text and passage.tail in text
    assert view.provenance in text
    assert area.status == view.head


def test_entry_keeps_the_text_sums_of_the_answer_documents(db, indexed, settings,
                                                           use_model) -> None:
    entry = ask_variant(settings, use_model, "payment").history[0]
    documents = {p.document_id for p in entry.answer.shown}
    assert set(entry.shas) == documents
    for document_id in documents:
        assert entry.shas[document_id] == text_sha(db, document_id)


def test_a_new_answer_goes_first_and_the_old_one_stays(indexed, settings,
                                                       use_model) -> None:
    first = ask_variant(settings, use_model, "payment")
    second = ask_variant(settings, use_model, "absent", first.history)
    assert [e.question for e in second.history] == [
        ANSWER_VARIANTS["absent"].question,
        ANSWER_VARIANTS["payment"].question,
    ]
    assert second.history[1] == first.history[0]
    views = [body for _, body in screen.question_views(settings, second.history)]
    assert len(views) == 2
    assert all(v.marks == [] for v in views)
    assert views[0].outcome == AnswerOutcome.NOT_FOUND and views[0].shown_open is True
    assert views[1].shown_open is False


def test_counting_question_with_the_document_gets_the_route_note(
    indexed, settings, use_model, monkeypatch: pytest.MonkeyPatch
) -> None:
    # feature 12f (plan «Отступления» 4): the window routes as `ask --auto`; a counting
    # question with the «Договор» field goes to the text route with the note `not_a_count`
    # instead of the 12c warning. The recording answers one exact question: the cue is
    # checked on the question the analyst typed, the model gets the recorded one.
    from docreader import routeview

    v = ANSWER_VARIANTS["payment"]
    real_ask = answer.ask
    monkeypatch.setattr(
        answer, "ask",
        lambda conn, s, question, **kw: real_ask(conn, s, v.question, **kw),
    )
    use_model(recorded("payment"))
    area = screen.question_ask(settings, "Сколько договоров с оплатой?", v.document, "auto",
                               None)
    assert area.ok is True
    route, _ = screen.question_views(settings, area.history)[0]
    assert route.notes == (routeview.SCREEN_NOT_A_COUNT_FIELD,)
    assert route.warnings == ()


def test_reread_document_marks_the_answer_stale(db, indexed, settings, use_model) -> None:
    history = ask_variant(settings, use_model, "payment").history
    db.execute(
        "UPDATE document_text SET text_sha256 = %s WHERE document_id = 'D-0001'", ("c" * 64,)
    )
    db.commit()
    view = screen.question_views(settings, history)[0][1]
    assert view.marks == [
        "Ответ устарел: договор D-0001 прочитан заново после ответа;"
        " выделение может не совпадать."
    ]
    assert all(c.link is not None for c in view.confirmed)


def test_removed_document_marks_the_answer_and_drops_its_links(
    db, cli, indexed, settings, use_model
) -> None:
    entry = ask_variant(settings, use_model, "payment").history[0]
    entry = dataclasses.replace(entry, shas={**entry.shas, "D-0002": text_sha(db, "D-0002")})
    assert cli("remove", "D-0002", "--yes").exit_code == 0
    view = screen.question_views(settings, [entry])[0][1]
    assert "Договор D-0002 удалён из реестра; его ссылки недоступны." in view.marks
    assert all(p.link is not None for p in view.shown if not p.clause_id.startswith("D-0002"))


# --- US1: one click to the quote (SC-001) ---------------------------------------------


def test_claim_link_opens_its_page_with_the_quote(indexed, settings, use_model) -> None:
    entry = ask_variant(settings, use_model, "payment").history[0]
    view = questionview.build_answer_view(entry.answer, entry.shas)
    claim = next(c for c in view.confirmed if c.reference.startswith("D-0001/2.2"))
    assert claim.link is not None
    source = next(c for c in entry.answer.claims if c.clause_id == "D-0001/2.2")
    area = screen.page_open_link(settings, PORT, claim.link, None)
    assert area.image is not None
    assert Path(area.image).parent == screen.screen_temp_dir(settings, PORT) / "pages"
    assert area.page == source.pages[0]
    assert area.state is not None
    quote = area.state.request.quote
    assert quote is not None
    assert (quote.start, quote.end, quote.text_sha256) == (
        claim.link.start, claim.link.end, claim.link.text_sha256,
    )
    assert screen.link_fields(claim.link) == (
        "D-0001", f"#{claim.link.start}-{claim.link.end}",
    )


def test_passage_link_opens_the_clause_page(indexed, settings, use_model) -> None:
    entry = ask_variant(settings, use_model, "parties").history[0]
    view = questionview.build_answer_view(entry.answer, entry.shas)
    preamble = next(p for p in view.shown if p.clause_id == "D-0001/преамбула")
    assert preamble.link is not None
    source = next(p for p in entry.answer.shown if p.clause_id == "D-0001/преамбула")
    area = screen.page_open_link(settings, PORT, preamble.link, None)
    assert area.image is not None
    assert area.page == source.first_page


def test_stale_link_opens_with_the_note_of_the_page_view(indexed, settings,
                                                         use_model) -> None:
    entry = ask_variant(settings, use_model, "payment").history[0]
    view = questionview.build_answer_view(entry.answer, entry.shas)
    link = view.confirmed[0].link
    assert link is not None
    area = screen.page_open_link(
        settings, PORT, dataclasses.replace(link, text_sha256="0" * 64), None
    )
    assert "Текст документа изменился" in area.notes


# --- US1: nothing written, nothing printed (12a FR-011, FR-015) -----------------------


def test_window_writes_prints_and_logs_nothing(
    db, database_url, indexed, settings, use_model,
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture,
) -> None:
    before = table_counts(database_url)
    caplog.set_level(logging.DEBUG)
    capsys.readouterr()
    area = ask_variant(settings, use_model, "payment")
    views = [body for _, body in screen.question_views(settings, area.history)]
    link = views[0].confirmed[0].link
    assert link is not None
    screen.page_open_link(settings, PORT, link, None)
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""
    question = ANSWER_VARIANTS["payment"].question
    quote = views[0].confirmed[0].quote
    for record in caplog.records:
        if record.levelno > logging.DEBUG:
            message = record.getMessage()
            assert question not in message and quote not in message
    assert table_counts(database_url) == before


# --- US1: the area and the page --------------------------------------------------------


def test_questions_area_shows_the_hint_when_the_services_are_ready(
    indexed, settings, use_model
) -> None:
    use_model(recorded("payment"))
    assert screen.load_page(settings)["questions"] == HINT


def test_screen_page_has_the_window_fields(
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
    for label in ("Вопрос", "Договор", "Спросить"):
        assert label in body, label


# --- US2: one question at a time, errors (T009; research R-5, R-6; SC-003) -------------


def test_two_questions_at_once_run_one_after_the_other(
    indexed, settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading
    import time

    from tests.unit.test_render_answer import _answer

    spans: list[tuple[float, float]] = []

    def slow_ask(conn, s, question, **kwargs):
        start = time.monotonic()
        time.sleep(0.4)
        spans.append((start, time.monotonic()))
        return _answer(claims=[], shown=[])

    monkeypatch.setattr(answer, "ask", slow_ask)
    results: list[screen.QuestionArea] = []
    threads = [
        threading.Thread(
            target=lambda: results.append(
                screen.question_ask(settings, "Вопрос?", "", "auto", None))
        )
        for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(results) == 2 and all(r.ok for r in results)
    (_, a_end), (b_start, _) = sorted(spans)
    assert b_start >= a_end


def test_the_lock_is_released_after_an_error(
    indexed, settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(conn, s, question, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(answer, "ask", broken)
    with pytest.raises(RuntimeError):
        screen.question_ask(settings, "Вопрос?", "", "auto", None)
    assert screen._MODEL_LOCK.acquire(timeout=1)
    screen._MODEL_LOCK.release()


@pytest.mark.parametrize("question", ["", "   \n "])
def test_empty_question_is_not_sent(indexed, settings, use_model, question: str) -> None:
    from tests.fakes.llm import ScriptedModel

    history = ask_variant(settings, use_model, "payment").history
    model = use_model(ScriptedModel())
    area = screen.question_ask(settings, question, "", "auto", history)
    assert area.ok is False
    assert area.status == "Пустой вопрос — введите вопрос о договорах"
    assert area.history == history
    assert model.requests == []


def test_model_server_down_gives_the_reason_and_keeps_history(
    indexed, settings, use_model
) -> None:
    import httpx2

    from tests.fakes.llm import ScriptedModel

    history = ask_variant(settings, use_model, "payment").history
    use_model(ScriptedModel(models_error=httpx2.ConnectError("refused")))
    area = screen.question_ask(settings, "Какой срок оплаты?", "D-0001", "auto", history)
    assert area.ok is False
    assert "Модель недоступна по адресу" in area.status
    assert "Traceback" not in area.status
    assert area.history == history


def test_forbidden_models_give_the_reason(indexed, settings) -> None:
    area = screen.question_ask(settings, "Какой срок оплаты?", "D-0001", "auto", None)
    assert area.ok is False
    assert "языковая модель не запускается (DOCREADER_FORBID_MODELS)" in area.status
    assert area.history == []


def test_unparsed_model_answer_is_a_failed_answer(indexed, settings, use_model) -> None:
    from tests.fakes.llm import ScriptedModel

    use_model(ScriptedModel("не JSON", "не JSON", "не JSON"))
    area = screen.question_ask(settings, "Какой срок оплаты?", "D-0001", "auto", None)
    assert area.ok is True
    assert area.history[0].answer.outcome == AnswerOutcome.FAILED
    assert "ошибка ответа модели: ответ модели не по форме после 3 попыток" in area.status
    assert "Traceback" not in area.status


# --- US3: one contract (T011; FR-008) --------------------------------------------------


def test_document_field_limits_the_question(indexed, settings, use_model) -> None:
    use_model(recorded("parties"))
    v = ANSWER_VARIANTS["parties"]
    area = screen.question_ask(settings, v.question, f" {v.document} ", "auto", None)
    assert area.ok is True
    got = area.history[0].answer
    assert got.document_id == "D-0001"
    assert area.status.startswith("Вопрос в D-0001 — ")
    # as `ask --document`: the contract's preamble is always among the shown passages
    # (found by the search or added by the rule, depending on the passage count)
    assert any(p.clause_id == "D-0001/преамбула" for p in got.shown)
    assert {p.document_id for p in got.shown} == {"D-0001"}


@pytest.mark.parametrize("document", ["", "   "])
def test_empty_document_field_asks_all_contracts(
    indexed, settings, monkeypatch: pytest.MonkeyPatch, document: str
) -> None:
    from tests.unit.test_render_answer import _answer

    seen: list[str | None] = []

    def fake_ask(conn, s, question, *, document_id=None, **kwargs):
        seen.append(document_id)
        return _answer(document_id=document_id, claims=[], shown=[])

    monkeypatch.setattr(answer, "ask", fake_ask)
    area = screen.question_ask(settings, "Вопрос?", document, "auto", None)
    assert seen == [None]
    assert area.status.startswith("Вопрос по всем договорам — ")


def test_unknown_document_gives_the_reason_of_ask(cli, indexed, settings, use_model) -> None:
    from tests.fakes.llm import ScriptedModel

    use_model(ScriptedModel())
    expected = cli("ask", "Какой срок оплаты?", "--document", "D-9999")
    assert expected.exit_code != 0
    use_model(ScriptedModel())
    area = screen.question_ask(settings, "Какой срок оплаты?", "D-9999", "auto", None)
    assert area.ok is False
    assert area.status and area.status in expected.stderr


def test_the_open_page_is_not_an_input_of_the_question() -> None:
    import inspect

    assert list(inspect.signature(screen.question_ask).parameters) == [
        "settings", "question", "document", "route", "history",  # route: feature 12f
    ]


# --- T010: the event chain (research R-5, R-6) ------------------------------------------


def test_screen_config_has_the_ask_chain_of_two_steps(
    cli_env: Callable[[str], None], database_url: str, start_ui
) -> None:
    """An unqueued `on_busy` turns the input off; the queued `on_ask` itself turns it on
    again with the answer or the reason (spec 2.2). A third step after `on_ask` did not
    turn the input on in the browser (quickstart Б3 on the Mac, 2026-12-01), so nothing
    may depend on a step after it. Gradio 6.32.0 does not put `concurrency_limit` /
    `concurrency_id` into /config; the queue is covered by the module lock tests."""
    import json

    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    try:
        status, body = get(run.url + "/config")
    finally:
        assert run.stop() == 0
    assert status == 200
    config = json.loads(body)
    ids = {
        (c["type"], c.get("props", {}).get("label") or c.get("props", {}).get("value")):
        c["id"]
        for c in config["components"]
    }
    question, button = ids[("textbox", "Вопрос")], ids[("button", "Спросить")]
    deps = {d["id"]: d for d in config["dependencies"]}
    chains = 0
    for dep in deps.values():
        if not dep["api_name"].startswith("on_ask"):
            continue
        assert dep["queue"] is True
        assert {question, button} <= set(dep["outputs"])
        first = deps[dep["trigger_after"]]
        assert first["api_name"].startswith("on_busy") and first["queue"] is False
        assert {question, button} <= set(first["outputs"])
        assert [d for d in deps.values() if d["trigger_after"] == dep["id"]] == []
        chains += 1
    assert chains == 2  # «Спросить» and Enter in «Вопрос»


def test_questions_available_is_false_when_models_are_forbidden(
    settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOCREADER_FORBID_MODELS", "1")
    assert screen.questions_available(settings) is False


# --- found in quickstart Б1 on the Mac (2026-12-01): Gradio hashes gr.State -----------


def test_history_can_be_hashed_by_gradio_state(indexed, settings, use_model) -> None:
    """Gradio compares `gr.State` by `utils.deep_hash` after every event; a frozen
    dataclass with list fields claims to be hashable and then fails in `hash()`."""
    from gradio import utils

    first = ask_variant(settings, use_model, "payment")
    before = utils.deep_hash(first.history)
    second = ask_variant(settings, use_model, "absent", first.history)
    assert utils.deep_hash(second.history) != before
    assert utils.deep_hash(first.history) == before  # the old history is unchanged
