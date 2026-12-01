---
description: "Task list for feature 12c (branch 015): the question and answer window"
---

# Tasks: Окно вопросов и ответов

**Input**: Design documents from `specs/015-question-window/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/question-window.md](contracts/question-window.md),
[quickstart.md](quickstart.md)

**Tests**: требуются — plan.md «Testing», SC-002; CLAUDE.md (test-first). Тесты пишутся
до кода и должны падать до реализации по ожидаемой причине.

**Organization**: фазы по историям spec.md — US1 (вопрос и переход к источнику, P1),
US2 (ожидание ответа, P1), US3 (вопрос по одному договору, P2). Открытые помощники
`render.py` и сборка данных окна `questionview` — Phase 2: на них стоят все истории.
MVP — US1 + US2 (минимальная версия файла фичи).

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US3)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  - `[opus]` — главная сессия сама, тесты и код (plan.md «Распределение по моделям»:
    экранирование `md_text`, ничего в журнал, терминал и базу, замок одного вопроса);
  - `[sonnet]` — `implementer` на своей модели; тесты к задаче пишет главная сессия
    заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  - `[haiku]` — `implementer` с `model: "haiku"`, тесты и код;
  - `[analyst]` — аналитик на Mac, без агента.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).

## Общие правила для всех задач

- Решения plan.md, research.md (R-1…R-10), data-model.md, contracts/ обязательны.
- Gradio импортирует только `src/docreader/screen.py`; `questionview.py` не импортирует
  ни Gradio, ни `psycopg`, ни `db` (R-2).
- Своей логики ответа нет: только `answer.ask` (12a FR-010, R-1); тексты — функции
  `render.py` (R-2); вывод `docreader ask` не меняется (`tests/unit/test_render_answer.py`
  проходит без правок).
- Только синтетика (`tests/synthetic/`); моделей нет: записанные ответы
  `tests/recordings/09-text-answers/` (`RecordedModel`, как в
  `tests/integration/test_ask_recorded.py`) и `ScriptedModel`; поиск —
  `TopicEmbedder(ANSWER_TOPICS)`, реранкер — `TableReranker(ANSWER_SCORES)`
  (`tests/integration/answer_fixtures.py`); `DOCREADER_FORBID_MODELS=1` остаётся в фикстурах.
- Окно ничего не пишет в базу (12a FR-015): в интеграционных тестах счётчики таблиц
  (`screen_fixtures.table_counts`) до и после равны; обработчики ничего не печатают
  и не пишут в журнал выше DEBUG (12a FR-011).
- Сообщения — на русском, как в contracts/question-window.md; код, идентификаторы,
  комментарии — на английском.
- Перед `[X]`: `scripts/check.sh` проходит (тесты, ruff, mypy).

---

## Phase 1: Setup

- [X] T001 [haiku] Move `_COUNTING_WARNING` from `src/docreader/cli.py` to `src/docreader/render.py` as the public `COUNTING_WARNING` (same text) and import it in `cli.py`; no other change; `scripts/check.sh` passes unchanged (research R-1)

---

## Phase 2: Foundational

- [X] T002 [opus] Failing tests `tests/unit/test_render_answer_parts.py` (research R-2): on `Answer` objects built in the test (the builders of `tests/unit/test_render_answer.py` may be imported) — `answer_head(a)` equals the first line of `render_answer_text(a)` for all four outcomes; `page_list_text((2,))` «2», `((2, 3))` «2–3», `((1, 3))` «1, 3»; `pages_text(first, last)` and `place_text(None)` «—» as in the «Просмотрено» lines; `passage_tail(p)` «(слова 1, смысл 3)» and «(добавлена правилом)»; `retry_line(a)` equals the «Повтор запроса: …» line when `retried`, else `None`; `provenance_line(a)` equals the «Получено: …» line; `tests/unit/test_render_answer.py` is not edited
- [X] T003 [sonnet] Public helpers in `src/docreader/render.py`: rename `_answer_head`, `_page_list_text`, `_pages_text`, `_place_text` to `answer_head`, `page_list_text`, `pages_text`, `place_text` (update every caller), add `passage_tail`, `retry_line`, `provenance_line`, and make `render_answer_text` use them, so its output is byte-for-byte unchanged. Make T002 pass without editing it
- [X] T004 [opus] `md_text` with tests first in `tests/unit/test_questionview.py` (research R-8; privacy guard — critical): new module `src/docreader/questionview.py` (no `gradio`, `psycopg` or `docreader.db` import — checked via `sys.modules` in a subprocess); `md_text` escapes HTML (`<script>` → `&lt;script&gt;`, `&` → `&amp;`) and the Markdown characters `\`, `` ` ``, `*`, `_`, `[`, `]`, `#`, `|`, `~`, `!` with a backslash; a line starting with `-`, `+`, `>` or `1.` does not become a list or quote; line breaks are kept; plain Russian text with digits, commas and «» is unchanged
- [X] T005 [opus] Failing tests for `build_answer_view` and `mark_entry` in `tests/unit/test_questionview.py` (data-model.md «Типы `questionview`»; research R-2, R-4, R-7; FR-002, FR-004, FR-005, FR-009, FR-010; uses `Answer`, `CheckedClaim`, `ShownPassage`, `Provenance` built in the test): `head` equals `render.answer_head`; confirmed and `confirmed_elsewhere` claims → `ClaimView` numbered from 1 in answer order, `quote` = `quote_text`, `reference` «D-0001/2.2, стр. 2» and for `confirmed_elsewhere` with « (ссылка исправлена: модель указала 2.1)», `link` with the `document_id` of the shown passage with the same `clause_id`, `start`/`end` of the claim, `text_sha256` from `shas` (or `None` when missing), `label` «D-0001/2.2, стр. 2»; `quote_not_found` and `no_quote` → `UnconfirmedView` with reason «цитата не найдена» / «нет цитаты» and no link; `retry` = `render.retry_line`; `shown` → `PassageView` in order with `marker` «1.», … or «—» for `added_by_rule`, `pages`, `label`, `tail` = `render.passage_tail`, `link` covering the passage `[start, end)`; `shown_open` true only for `not_found`; `provenance` = `render.provenance_line`; `warnings` = the answer's warnings preceded by the given ones; nothing of the answer is changed (claim texts and quotes equal the input). `mark_entry(view, recorded, current)`: equal sums → no marks, links kept; a different sum for D-0001 → mark «Ответ устарел: договор D-0001 прочитан заново после ответа; выделение может не совпадать.», links kept; D-0002 missing from `current` → mark «Договор D-0002 удалён из реестра; его ссылки недоступны.» and every link of D-0002 (claims and passages) becomes `None`
- [X] T006 [sonnet] `Link`, `ClaimView`, `UnconfirmedView`, `PassageView`, `AnswerView` (frozen dataclasses, fields as in data-model.md; `Link` requires `0 <= start < end`), `build_answer_view(answer, shas, warnings=())` and `mark_entry(view, recorded, current)` in `src/docreader/questionview.py`, texts only from the `render.py` helpers of T003. Make T005 pass without editing it

**Checkpoint**: данные окна собираются из `Answer` тем же кодом, что текст `ask`.

---

## Phase 3: User Story 1 — Вопрос и переход к источнику (Priority: P1) 🎯 MVP

**Goal**: вопрос → ответ с утверждениями, цитатами, пунктами, страницами и исходами; кнопка у цитаты и у просмотренного пункта открывает справа страницу с выделением; история сеанса; пометки устаревшего ответа и удалённого договора.

**Independent Test**: `tests/integration/test_screen_questions.py` (часть US1); quickstart Б1, Б4.

- [X] T007 [opus] Failing integration tests `tests/integration/test_screen_questions.py`, part US1 (contracts/question-window.md; research R-1, R-3, R-4, R-7; FR-001–FR-005, FR-007, FR-009–FR-011; SC-001, SC-002): contracts of `index_answer_contracts` with `use_reranker(TableReranker(ANSWER_SCORES))`; for each of `payment`, `parties`, `absent` with `use_model(recorded(variant))` (re-created per call) — `screen.question_ask(settings, v.question, v.document, None)` returns `ok=True`, one `QuestionEntry` whose `answer` equals (claims, outcome, shown) what `answer.ask` returns on the same question and whose `build_answer_view` lines carry the same claims, quotes, references and outcome as `render_answer_text` (SC-002); `shas` holds the current `document_text.text_sha256` of every document of `shown`; a second question puts its entry first and keeps the first; `question_views(settings, history)` gives one `AnswerView` per entry with no marks; after `UPDATE document_text SET text_sha256 = 'x'` for D-0001 — the «Ответ устарел» mark; after `docreader remove` of D-0002 in a history that references it — the «удалён» mark and no links of D-0002; `screen.page_open_link(settings, PORT, link, None)` for the payment claim's link → an image inside `screen_temp_dir(settings, PORT) / "pages"`, the shown page equals the claim's first page, the state's request has the range and `text_sha256` of the link; for the preamble passage link → its first page; with a stale link (sum differs) → the 12b note «Текст документа изменился…»; no table row counts change; nothing on stdout/stderr and no log record above DEBUG holds the question or contract text (`capsys`, `caplog`); `screen.load_page(settings)["questions"]` with the services ready (fakes installed) is the hint of contracts/question-window.md «Тексты»; `GET /` of a running screen (`start_ui` of `screen_fixtures.py`) holds «Вопрос», «Договор», «Спросить»
- [X] T008 [sonnet] US1 in `src/docreader/screen.py` and `src/docreader/screenview.py`: `QuestionEntry`, `QuestionArea` (data-model.md), `question_ask` (calls `answer.ask(conn, settings, question, document_id=None)` on its own `db.connect`, reads the sums of the documents of `answer.shown` right after, adds `render.COUNTING_WARNING` when `routing.counting_cue(question)` is not `None`, new entry first), `question_views` (current sums in one query, `mark_entry(build_answer_view(…))`), `page_open_link` (`PageRequest(document_id, quote=QuoteInput(start, end, text_sha256))` through the existing `_open_area`, also returning `link.document_id` and `#start-end` for the «Документ» and «Цитата» fields); `screenview`: the questions area is `READY` with the hint when the services are ready (the 12a `SERVICES_MISSING` text unchanged); in `run`: the right-column components are created with `render=False` and placed with `.render()`, the «Вопросы» tab gets the area message, `gr.Textbox` «Вопрос» (lines=2), `gr.Textbox` «Договор» (placeholder `D-0001`), `gr.Button` «Спросить», a status `gr.Markdown`, the history in `gr.State`, and a `@gr.render(inputs=[history])` block drawing every `AnswerView` (texts through `questionview.md_text`; unconfirmed claims in a separate block with their reason; «Просмотрено (N)» and «Получено» in `gr.Accordion`, open only when `shown_open`; one `gr.Button` per link, `size="sm"`, whose click fills the page view through `page_open_link`). Make T007 pass without editing it; the 12a and 12b tests still pass

**Checkpoint**: MVP-часть 1 — вопрос на экране и проверка цитаты одним щелчком; quickstart Б1.

---

## Phase 4: User Story 2 — Ожидание ответа (Priority: P1)

**Goal**: вопросы по одному; пока ответ формируется, ввод недоступен и это видно; ошибка — причина на русском, ввод снова доступен; без служб ввод недоступен, прежние ответы видны.

**Independent Test**: `tests/integration/test_screen_questions.py` (часть US2); quickstart Б2, Б3.

- [X] T009 [opus] One question at a time and errors, tests first in `tests/integration/test_screen_questions.py` (research R-5, R-6; FR-006; SC-003; critical): two threads call `question_ask` at once with a `ScriptedModel` whose transport sleeps 0.5 s per answer — the second `answer.ask` starts only after the first returns (record start/end times by wrapping `answer.ask`); the module lock `_MODEL_LOCK` is released after an exception inside `answer.ask`; an empty or whitespace question → «Пустой вопрос — введите вопрос о договорах», `ok=False`, history unchanged, no model request; the model server down (`ScriptedModel(models_error=httpx2.ConnectError(...))`) → the `ModelUnavailable` reason, `ok=False`, history unchanged; without `use_model` (so `DOCREADER_FORBID_MODELS=1` applies) → the forbidden-models reason, `ok=False`; a reply the model cannot be parsed from (`ScriptedModel("not json")`, as in `tests/integration/test_ask.py`) → `ok=True`, the entry's outcome `failed`, status with the failure text as `ask`; no traceback text in any status. Code in `src/docreader/screen.py`: `_MODEL_LOCK = threading.Lock()` held around `answer.ask`; `DocreaderError` → `QuestionArea(history, str(exc), ok=False)`
- [X] T010 [sonnet] The event chain and the disabled input in `src/docreader/screen.py` `run` (research R-5, R-6; contracts/question-window.md): «Спросить» and Enter in «Вопрос» run (1) with `queue=False`: question field and button `interactive=False`, status «Ответ формируется…»; (2) `question_ask` with `concurrency_limit=1, concurrency_id="model"`; (3) field and button `interactive=True`, status = the result's status; the page load (`app.load`) also sets the field and the button `interactive` to `screenview.questions_ready(statuses)`, so with the services missing they are inactive under the 12a message and the history stays. Test (new function in `tests/integration/test_screen_questions.py`, written with the task): `GET /config` of a running screen lists the dependency of `question_ask`'s wrapper with `concurrency_limit` 1 and `concurrency_id` «model»

**Checkpoint**: MVP готов (минимальная версия); quickstart Б1–Б3.

---

## Phase 5: User Story 3 — Вопрос по одному договору (Priority: P2)

**Goal**: поле «Договор» ограничивает вопрос договором, как `ask --document`; ошибка — причина.

**Independent Test**: `tests/integration/test_screen_questions.py` (часть US3); quickstart Б1.

- [X] T011 [opus] Failing tests in `tests/integration/test_screen_questions.py`, part US3 (FR-008; contracts/question-window.md): `question_ask(settings, v.question, " D-0001 ", None)` → `answer.document_id == "D-0001"`, the head «Вопрос в D-0001 — …», the preamble passage «добавлена правилом» in `shown` for `parties` (as `ask --document`); `""` and `"  "` → `document_id is None`, head «Вопрос по всем договорам — …»; `D-9999` → the reason of `ask --document D-9999`, `ok=False`; the page view state (an open document in `PageAreaState`) is not an input of `question_ask` (signature check)
- [X] T012 [sonnet] `document` in `question_ask` (`src/docreader/screen.py`): stripped, empty → `None`, passed as `document_id`. Make T011 pass without editing it

**Checkpoint**: все три истории работают.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T013 [P] [sonnet] Docs: `README.md` — the questions window of `docreader ui` (screen line «веб-экран: каркас (12a), просмотр страницы (12b), вопросы и ответы (12c), области — 12d–12g»); `CLAUDE.md` «Commands», `docreader ui` paragraph — the «Вопросы» tab answers as `ask` (feature 12c) with the three model servers, on this server the questions are unavailable (`DOCREADER_FORBID_MODELS`); its answers are contract text, so with real contracts the page is never sent or screenshotted; `docs/tech-context.md`, row «Экран для аналитика» — area 12c done
- [X] T014 [opus] Run quickstart А1–А2 on this server (throwaway data dir, `docreader_demo`, `DOCREADER_FORBID_MODELS=1`), fix what fails test-first; record the results (да/нет per item) in `specs/015-question-window/quickstart.md`, section «Итоги А»; `scripts/check.sh` and `docker compose run --rm tests` pass
- [X] T015 [analyst] Quickstart Б1–Б5 on the Mac; the agent records the answers (да/нет, times of Б5) in `specs/015-question-window/quickstart.md` «Итоги Б» and in `docs/tech-context.md`, row «Экран для аналитика»

---

## Dependencies & Execution Order

- T001 → Phase 2 (T002 → T003; T004 → T005 → T006, T006 after T003) → US1 (T007 → T008) → US2 (T009 → T010) → US3 (T011 → T012) → T013 ∥ T014 → T015.
- T002 ∥ T004 (different files); T013 may start after T008.
- T007, T009, T010, T011 write the same `tests/integration/test_screen_questions.py`; T008, T009, T010, T012 the same `screen.py`: no `[P]` among them.
- Opus test tasks (T002, T005, T007, T011) run before their Sonnet implementation tasks and must fail for the expected reason.

## Parallel Example: Phase 2

```text
T002 [opus] tests/unit/test_render_answer_parts.py   ∥   T004 [opus] md_text + tests/unit/test_questionview.py
then: T003 [sonnet] render helpers   →   T005 [opus] tests   →   T006 [sonnet] build_answer_view, mark_entry
```

## Implementation Strategy

1. MVP: Phase 1–4 (T001–T010) — вопрос, ответ, переход по цитате, ожидание и ошибки; Б1–Б3 на Mac.
2. Затем US3 (T011–T012): вопрос по одному договору.
3. Документация и quickstart (T013–T015).
