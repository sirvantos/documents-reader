---
description: "Task list for feature 12f (branch 019): the route and the table answer in the question window"
---

# Tasks: Маршрут и условия в ответе на экране

**Input**: Design documents from `specs/019-route-on-screen/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/route-window.md](contracts/route-window.md),
[quickstart.md](quickstart.md)

**Tests**: требуются — plan.md «Testing», SC-001; CLAUDE.md (test-first). Тесты пишутся
до кода и должны падать до реализации по ожидаемой причине.

**Organization**: фазы по историям spec.md — US1 (маршрут и ответ по таблице, P1), US2
(выбор и смена маршрута, P2), US3 (переходы из ответа по таблице, P2). Общий порядок
«маршрут → ответ» (`asking.ask_routed`), ручной маршрут и выделенные функции `render.py`,
на которых стоят все истории, — Phase 2. MVP — Phase 1–3.

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US3)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  `[opus]` — главная сессия сама, тесты и код; `[sonnet]` — `implementer`, тесты к задаче
  пишет главная сессия заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  `[haiku]` — `implementer` с `model: "haiku"`, тесты и код; `[analyst]` — аналитик на Mac.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).

## Общие правила для всех задач

- Решения plan.md, research.md (R-1…R-9), data-model.md, contracts/route-window.md
  обязательны.
- Один порядок «маршрут → ответ»: `routing.choose_route`, `table_answer.ask_table` и
  `answer.ask` для вопросов окна и `ask --auto` вызывает только `asking.ask_routed`
  (`screen.py` и `cli._cmd_ask_auto` их напрямую не вызывают — проверка `grep` в тестах
  T006 для `cli.py` и T010 для `screen.py`).
- Gradio импортирует только `src/docreader/screen.py`; `asking.py`, `routeview.py`,
  `routing.py` Gradio не импортируют (проверка по AST, как `test_questionview.py`).
- Только синтетика; модели подставные: языковая модель — `tests/fakes/llm.py`
  (`ScriptedModel`, `RecordedModel` с `tests/recordings/10-table-answers/` для таблицы и
  `09-text-answers/` для текста), поиск — `TopicEmbedder`, `TableReranker`; договоры и
  значения — `tests/integration/table_fixtures.py`, `screen_fixtures.py`;
  `DOCREADER_FORBID_MODELS=1` остаётся в фикстурах. Записи ответов не правятся руками.
- Фича ничего не пишет в базу: счётчики таблиц (`screen_fixtures.table_counts`) до и
  после вопросов окна, смены маршрута и переходов равны (FR-011); обработчики ничего не
  печатают и не пишут в журнал выше DEBUG (12a FR-011, FR-012 спецификации); текст и
  значения договоров в Markdown — только через `questionview.md_text`; состояние в
  `gr.State` проходит `gradio.utils.deep_hash`.
- Вывод `ask --auto` (текст, `--json`, коды выхода) не меняется: существующие тесты
  `tests/integration/test_ask_auto_cli.py`, `test_routing_output_guard.py` проходят без
  правок; в `tests/unit/test_routing_render.py` прежние случаи не меняются (T003 только
  добавляет новые).
- Сообщения — на русском, как в contracts/route-window.md и research R-3; код,
  идентификаторы, комментарии — на английском.
- Перед `[X]`: `scripts/check.sh` проходит (тесты, ruff, mypy).

---

## Phase 1: Setup

- [X] T001 [haiku] Tab ids in `src/docreader/screen.py` (research R-7): the left `gr.Tabs` gets `elem_id`-independent `id`s — «Вопросы» `id="questions"`, «Документы» `id="documents"`, «Очередь» `id="queue"`; the tabs object is kept in a variable `left_tabs` for later outputs; test in `tests/integration/test_screen_route.py` (new file): the `/config` of a launched demo screen (as `test_screen_review.py` does) has three tab items with these ids; existing screen tests pass

---

## Phase 2: Foundational (общий порядок «маршрут → ответ»)

**⚠️ CRITICAL**: истории US1–US3 начинаются после этой фазы.

- [X] T002 [P] [opus] `routing.manual_route` with tests first in `tests/unit/test_manual_route.py` (research R-2; data-model.md «`RouteDecision` — дополнение»; FR-002, FR-004; critical: route rule): `manual_route(route, question, document) -> RouteDecision` — `route` must be `"table"` or `"text"` (else `ValueError`); `method="manual"`, `group=None`, `document_id` = normalized id of `document` only when `route == "text"` and `document` is not blank (else `None`), `document_source="parameter"` with a document else `None`, `second_part=False`, `several_documents=False`, `counting_cue=routing.counting_cue(question)`, `version=ROUTING_VERSION`; `choose_route` never returns `method="manual"` on the feature-11 question set (`tests/unit/test_routing.py` cases); `render.route_notes` for a manual decision gives no route notes except `table_no_answer` (table route with outcome refused/clarify/unsupported); `RouteDecision.to_json` of a manual decision has `"method": "manual"`
- [X] T003 [P] [opus] Failing tests for T004 in `tests/unit/test_routing_render.py` (extend) and `tests/unit/test_render_table_parts.py` (new): `route_line` equals the first line of `render_route_lines` for every method of the feature-11 cases and gives «Маршрут: таблица — выбран вручную; признаки 11.1» / «Маршрут: текст — выбран вручную; признаки 11.1» for a decision with `method="manual"`; `table_head`, `table_cell_text`, `excluded_line` are public and `render_table_text` on the recorded table answers (`tests/recordings/10-table-answers/`, through `tests/integration/table_fixtures.py` or the unit fixtures of `test_table_output_guard.py`) is byte-equal to its output before the change (golden strings captured in the test from the current code before T004)
- [X] T004 [sonnet] Extract from `src/docreader/render.py` without changing any output (research R-3, R-4; contracts/route-window.md §1): `route_line(decision) -> str` (the first line of `render_route_lines`, which now calls it; a manual decision gives «Маршрут: таблица — выбран вручную; признаки 11.1»), `table_head(answer) -> str` (was `_table_head`), `table_cell_text(cell, shown) -> str` (was `_table_cell`), `excluded_line(result) -> str | None` (was `_excluded_line`); tests written first by T003
- [X] T005 [opus] `asking.py` with tests first in `tests/integration/test_asking.py` (research R-1, R-2, R-6; data-model.md «`Routed`»; contracts/route-window.md §1; FR-001, FR-005, FR-011, FR-013, SC-001; critical: the order «route → answer»): `Routed(decision, notes, table, text)` frozen, exactly one of `table`/`text` set by `decision.route`; `ask_routed(conn, settings, question, document, *, route=None, passages=None, include_unreviewed=False)` — blank question → `UserError` «Пустой вопрос — введите вопрос о договорах»; then `passages` out of range → the `--passages` `UserError` of `cli._check_passages`, before the route is chosen and on either route (contracts/route-window.md §1); `route=None` → `choose_route(question, document)`, else `manual_route(route, question, document)`; table → `table_answer.ask_table(conn, settings, question, include_unreviewed=…)`; text → `answer.ask(conn, settings, question, document_id=decision.document_id, passages=passages)`; `notes = render.route_notes(decision, passages=…, include_unreviewed=…, table_outcome=…)`; `manual_refusal(route, document) -> str | None` — `"table"` with a non-blank document gives «По таблице ответ идёт по всему набору — очистите поле «Договор» или выберите маршрут «текст»», anything else `None`; `table_fingerprint(conn, settings) -> str`, tests in `tests/integration/test_table_fingerprint.py` — sha256 hex of `table_answer.load_rows(conn, settings)` in document order (state, value, clause id, flags of the six cells), equal on two calls without changes, different after a decision (`decisions.decide`), after `check --again` changes a status, after `remove` of a document, and after a new extraction value. Tests: on synthetic contracts with `RecordedModel` (table) and the search fakes plus `RecordedModel` (text), `ask_routed(route=None)` gives the same decision, notes and answer JSON as `docreader ask --auto --json` on the same questions (feature-10 and feature-11 question sets); `route="table"` equals `ask-table --json`, `route="text"` equals `ask --json` (FR-005); no database writes (`table_counts`)
- [X] T006 [opus] `cli._cmd_ask_auto` through `asking.ask_routed` in `src/docreader/cli.py` (research R-1; plan «Отступления» 1): same printing, `--json`, exit codes; `tests/integration/test_ask_auto_cli.py` passes unchanged; a source check in `tests/integration/test_asking.py` that `_cmd_ask_auto` no longer calls `routing.choose_route`, `table_answer.ask_table` or `answer.ask` (the plain `ask` and `ask-table` commands still do)

**Checkpoint**: `ask --auto` работает через общий порядок; экран ещё не менялся.

---

## Phase 3: User Story 1 - Маршрут и условия видны, ответ по таблице на экране (Priority: P1) 🎯 MVP

**Goal**: окно отвечает по маршруту `ask --auto`; над ответом строка маршрута и пометки;
ответ по таблице — как `ask-table`; окно доступно при одной языковой модели.

**Independent Test**: на синтетике с записанными ответами задать вопрос на подсчёт и
вопрос о содержании через обработчики окна; маршрут, пометки, число, условие, список и
«не учтено» совпадают с `ask --auto` (spec US1).

- [X] T007 [P] [US1] [opus] Failing tests for T009 in `tests/unit/test_routeview.py` (research R-3, R-4; data-model.md «Данные для показа»; FR-002, FR-003, FR-008): `build_route_view(decision, notes, warnings)` — `line == render.route_line(decision)`, `notes` are `SCREEN_NOTES[code]` in the order of the codes (for `not_a_count` with `decision.document_source == "parameter"` the second text of research R-3: clear the «Договор» field and ask with the route «таблица»), `warnings` are kept as given, `other_route` is the other route; every code `render.route_notes` can give on the screen (`default_route`, `not_a_count`, `several_documents`, `second_part`, `table_no_answer`) has a screen text and none of them contains «docreader», «--»; `build_table_view(answer, list_rows, *, removed=frozenset(), stale=None)` on the recorded table answers — `head == render.table_head(answer)`, condition «Условие: …» `== tq.describe`, matched names and «выполнен первый запрос» lines as in `render_table_text`, `heading` «Договоры (N)» for `list` / «Из каких договоров (N)» otherwise / «Таких договоров нет.» for zero, `rows` = all result rows with cell texts from `render.table_cell_text` (corrected value «… (исправлено аналитиком)», unreviewed «…, требует просмотра»), `shown == list_rows`, `excluded == render.excluded_line`, `reason` for refused, clarify, unsupported, rejected and failed, `refused_note` «Поиск по тексту не подставляется» (without the «(docreader ask)» of the command line) only for refused, `provenance` the «Получено: …» line of `render_table_text`; every text of `build_table_view` except `stale` and the row cells is a substring of `render_table_text` of the same answer (`heading` has no final colon; the row cells are checked against `render.table_cell_text`); `removed` ids marked «…, удалён из реестра» in the id column; the module does not import `gradio`
- [X] T008 [P] [US1] [opus] `questions_ready` by route services with tests first in `tests/unit/test_screenview.py` (extend) (research R-8; contracts/route-window.md §3; FR-010; critical: when the window may call the models): ready iff the `llm` status is `READY`; `embedding`/`reranker` missing → still ready and the «questions» area message is «Ответы по тексту недоступны: модель поиска — …» (reranker likewise); `llm` missing → not ready, the 12c message; `DOCREADER_FORBID_MODELS=1` → not ready (existing guard test passes); the existing `test_search_model_down` changes its last expectation to ready (the 12c rule «all three services» is replaced, plan «Отступления» 3), no other existing expectation changes
- [X] T009 [US1] [sonnet] `src/docreader/routeview.py` (research R-3, R-4; data-model.md): `RouteLineView`, `TableView`, `TableRowView`, `SCREEN_NOTES`, `SCREEN_COUNTING`, `COLUMN_FIELDS` (column order «ID», «Номер», «Заказчик», «Подрядчик», «Без НДС», «С НДС», «Окончание», «Пункт» → `None`, `contract_number`, `customer_name_short`, `contractor_name_short`, `amount_without_vat`, `amount_with_vat`, `contract_end_date`, `None`), `build_route_view`, `build_table_view`; make T007 pass
- [X] T010 [US1] [opus] Failing tests for T011 in `tests/integration/test_screen_route.py` (contracts/route-window.md §2; FR-001–FR-003, FR-009, FR-011, FR-012, FR-014; SC-001): on synthetic contracts with `RecordedModel`/fakes — `question_ask(settings, question, document, route, history)` (new signature: `route` ∈ `auto`/`table`/`text`) puts first a `QuestionEntry` with `route`, `notes`, `table` or `answer`, `fingerprint` for a table answer; its route and answer equal `asking.ask_routed` on the same question; a table answer counts only reviewed values (`result.include_unreviewed is False`, FR-014); `question_views` gives for a table entry a `routeview.TableView` and for a text entry the 12c `AnswerView`, each with its `RouteLineView`; after a decision (`decisions.decide`) on a value of the table the next `question_views` marks the table entry stale with «Ответ получен по прежним данным (значения, решения или проверки изменились) — выполните вопрос заново», a text entry keeps the 12c mark; a document removed after the answer appears in `TableView.rows` with `removed=True`; a service error of the text route keeps the history and gives the reason as status (12c); no table count changes; nothing printed (capsys) and no log record above DEBUG; a source check that `screen.py` does not call `routing.choose_route`, `table_answer.ask_table` or `answer.ask` (only `asking`). In the same task the main session adjusts `tests/integration/test_screen_questions.py` to the new signature (the 12c cases pass `route="auto"`, or `"text"` where the question would go to the table) and rewrites `test_counting_question_gets_the_warning_of_ask`: an `auto` question with a counting cue and the «Договор» field has the note `not_a_count` and no warning (plan «Отступления» 4); no other 12c expectation changes
- [X] T011 [US1] [sonnet] Question window in `src/docreader/screen.py` (contracts/route-window.md §2; research R-4, R-6, R-8, R-9): `QuestionEntry` fields of data-model.md (still `eq=False`); `question_ask` through `asking.ask_routed` under `_MODEL_LOCK` with the fingerprint for table answers; `question_views` builds `RouteLineView` and, for table entries, `TableView` with `removed` (ids not in the registry now) and `stale` (fingerprint differs); `draw_answer` shows «Вопрос», the route line and `! …` notes, warnings, the stale mark, then the 12c body or the table answer: head, condition, matched names, other, heading, a `gr.Dataframe` (non-interactive) with the first `shown` rows and, when there are more, `gr.Accordion("Все договоры (N)", open=False)` with all rows, the excluded line, reason, refused note, provenance; the «questions» area uses `questions_ready` of T008; make T010 pass; `tests/integration/test_screen_questions.py` as adjusted by T010 passes (the implementer does not edit it)

**Checkpoint**: MVP — ответы по таблице и строка маршрута на экране.

---

## Phase 4: User Story 2 - Выбор и смена маршрута (Priority: P2)

**Goal**: «авто / таблица / текст» до вопроса на один вопрос; кнопка другого маршрута под
ответом; отказ «Договор» + «таблица».

**Independent Test**: вопрос с «авто», затем «Выполнить по …»: два ответа, первый не
изменился; «Договор» + «таблица» — отказ без вызова модели (spec US2).

- [X] T012 [US2] [opus] Failing tests for T013 in `tests/integration/test_screen_route.py` (research R-2, R-3, R-9; FR-004, FR-005, FR-013; SC-002): `question_ask(..., route="table", document="D-0001")` returns the history unchanged, `ok=False`, status = `asking.manual_refusal` text, and the model fake records no call; `route="table"`/`"text"` entries have `route.method == "manual"` and answers equal `ask-table --json` / `ask --json`; a manual `text` route on a question with a counting cue has `warnings == [routeview.SCREEN_COUNTING]` and an `auto` text answer to such a question keeps the route notes instead; `question_rerun(settings, entry, history)` asks the same question and document with the other route, puts the new entry first and leaves the old entry object identical (`is`); rerun by table of a text answer whose «Договор» field was filled gives the refusal (history unchanged, no model call); rerun by table of a text answer whose contract came from the question text (empty field) runs the table route
- [X] T013 [US2] [sonnet] Route choice and rerun in `src/docreader/screen.py` (contracts/route-window.md §2): `gr.Radio(["авто", "таблица", "текст"], value="авто", label="Маршрут")` next to the question field, passed to `on_ask`; after an answer (or refusal) the radio returns to «авто» only after an answer (a refusal FR-013 or a service error keeps it); rerun buttons stay clickable while another answer runs and wait in the `model` queue; `question_rerun` and a button «Выполнить по таблице» / «Выполнить по тексту» under each answer in `draw_answer`, wired as `on_busy` → rerun with `concurrency_limit=1, concurrency_id="model"`, outputs `history`, status, inputs on; make T012 pass

---

## Phase 5: User Story 3 - Переход от ответа по таблице к договору и значению (Priority: P2)

**Goal**: щелчок по ID или пункту — договор во вкладке «Документы»; по значению с
цитатой — страница с выделением; удалённый договор — сообщение.

**Independent Test**: щелчок по договору и по значению в ответе по таблице открывает то
же, что выбор строки в списке 12d и кнопка «Открыть» таблицы полей (spec US3).

- [X] T014 [US3] [opus] Failing tests for T015 in `tests/unit/test_routeview.py` and `tests/integration/test_screen_route.py` (research R-5, R-7; FR-006, FR-007; SC-003): `routeview.cell_target(row_value, column)` — document from `row_value[0]` with a «, удалён из реестра» suffix stripped, field from `COLUMN_FIELDS[column]`, `None` for id and clause; `screen.field_link(settings, doc, field)` equals the `link` of that field's row in `document_open(...).fields` (12d «Открыть») for a found value, `None` for not found, rejected and a correction without quote; `screen.answer_cell_open(settings, port, row_value, column, state) -> CellOpen(kind, document_id, area, page, note)` (a result object instead of the Gradio outputs, so that the rule is tested without the browser; T015 turns it into the outputs) — id and clause columns → `kind="document"`, `area` = `document_open` of that document (the 12d selection; T015 adds `gr.Tabs(selected="documents")`); a value with a link → `kind="page"`, `page` = `page_open_link` with the quote lit, tab unchanged; a value without a link → as the id column; a removed document → `kind="removed"`, note «Договор D-… удалён из реестра»; no row → `kind="none"`
- [X] T015 [US3] [sonnet] Transitions in `src/docreader/screen.py`: `field_link`; `open_document(document_id, text, state)` extracted from `on_select` (the 12d select now calls it; its tests pass unchanged); `answer_cell_open`; the table answer `gr.Dataframe`s get a `select` handler with `select_outputs` + `area_outputs` + `left_tabs` outputs (`gr.SelectData` annotation as `on_select`); make T014 pass

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T016 [P] [sonnet] Docs: `README.md` — the question window answers by the table too: route line, route choice «авто / таблица / текст», «Выполнить по …», clicks in the list; `CLAUDE.md` «Commands» — the `ui` paragraph: the «Вопросы» tab answers as `ask --auto` (12f), needs the language model for table questions and the three servers for text questions; with real contracts the page is never sent or screenshotted to the agent (the address line still may be); `docs/tech-context.md` — «Карта фич» row 12f done (plan of feature 12f) and the «Экран для аналитика» row: 12f — routes through `asking.ask_routed`, the same as `ask --auto`
- [X] T017 [opus] Quickstart А1–А2 on this server (throwaway data dir, `docreader_demo`, `DOCREADER_FORBID_MODELS=1`, `scripts/demo_review.py`; `/config` and handler calls without a browser), fix what fails test-first; record «Итоги А» in `specs/019-route-on-screen/quickstart.md`; `scripts/check.sh` and `docker compose run --rm tests` pass
- [X] T018 [analyst] Quickstart Б1–Б3 on the Mac (Б1–Б2 with `dm`, not `drb`); the agent records the answers in `quickstart.md` «Итоги Б» and in `docs/tech-context.md`

---

## Dependencies & Execution Order

- T001 → Phase 2. T002 ∥ T003; T004 after T003; T005 after T002 and T004; T006 after T005.
- US1: T007 ∥ T008 after Phase 2; T009 after T007; T010 after T006; T011 after T008, T009, T010.
- US2: T012 after T011; T013 after T012.
- US3: T014 after T012 (the same test file `test_screen_route.py`); T015 after T014, T013 (the same file `screen.py`) and T001.
- Polish: T016 after T015; T017 after T016; T018 after T017.

## Parallel Example

```text
Phase 2:  T002 [opus] manual_route  ∥  T003 [opus] render tests
US1:      T007 [opus] routeview tests  ∥  T008 [opus] questions_ready
```

## Implementation Strategy

1. Phase 1–2: общий порядок и выделенные функции; `ask --auto` не меняется.
2. Phase 3 (MVP): ответ по таблице и строка маршрута в окне — проверить по quickstart А.
3. Phase 4–5: смена маршрута, затем переходы (общие файлы `screen.py` и
   `test_screen_route.py`, поэтому по очереди).
4. Phase 6: документация, quickstart А на сервере, Б — аналитик на Mac.
