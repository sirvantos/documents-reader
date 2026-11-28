---
description: "Task list for feature 11 (branch 012): question routing, minimal version (cue words, ask --auto)"
---

# Tasks: Выбор маршрута вопроса (минимальная версия)

**Input**: Design documents from `specs/012-question-routing/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md),
[quickstart.md](quickstart.md)

**Tests**: требуются — plan.md «Testing», SC-003, SC-005; CLAUDE.md (test-first). Тесты
пишутся до кода и должны падать до реализации по ожидаемой причине.

**Organization**: фазы по историям spec.md — US1 (выбор по признакам, P1), US2 (по
умолчанию, P1), US3 (маршрут вручную и предупреждение, P2), US4 (слово в другом смысле,
P2), US5 (замер, P3). Правило выбора и синтетические вопросы — Phase 2: они нужны всем
историям. MVP — US1 + US2.

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US5)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  - `[opus]` — главная сессия сама, тесты и код (plan.md «Распределение по моделям»:
    правило выбора маршрута и признаки, синтетические вопросы, договор из вопроса
    и проверки «`--document` и вопрос», защита вывода);
  - `[sonnet]` — `implementer` на своей модели; тесты к задаче пишет главная сессия
    заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  - `[analyst]` — аналитик на Mac, без агента.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).

## Общие правила для всех задач

- Решения plan.md, research.md (R-1…R-9), data-model.md, contracts/cli.md обязательны.
- Только синтетика: вопросы с вымышленными наименованиями, договоры `make_check_contracts`
  (фичи 06 и 10) и `make_answer_contracts` (фича 09); никакого обращения к реальной папке
  данных и реальным договорам (CLAUDE.md, принцип I).
- Моделей нет: в тестах — `ScriptedModel` (`use_model`), поддельные модели поиска
  и реранкер фичи 09; `DOCREADER_FORBID_MODELS=1` остаётся в фикстурах.
- Правила фич 09 и 10, их тесты, генераторы, записи и вывод не меняются (FR-008): тесты
  `tests/integration/test_ask.py` и `test_ask_table_cli.py` проходят без правок.
- Строка маршрута, пометки и предупреждение — без текста вопроса и значений договоров
  (FR-006, FR-007).
- Сообщения пользователю — на русском, как в contracts/cli.md; код, идентификаторы,
  комментарии — на английском.
- Перед `[X]`: `scripts/check.sh` проходит (тесты, ruff, mypy).

---

## Phase 1: Setup

Нет: настроек, зависимостей и миграции фича не добавляет (plan.md).

---

## Phase 2: Foundational

- [X] T001 [opus] `tests/synthetic/routing_questions.toml` (fictional names): `[[question]]` with `text`, expected `route` (`table`|`text`), `method` (`cues`|`document`|`default`), `group` (research R-2 codes), optional `second_part = true`, `document`, `counting_cue`; cases for every group of R-2 and every listed word form (`count_contracts`: «сколько», «в скольких договорах», «количество / число договоров», «посчитай договоры», 0–3 fillers; `list_contracts`: each form of «какой» incl. «в каком договоре», «покажи договор», «найди договор №…», «перечисли / выведи / назови договоры», «список договоров»; `any_contracts`: «есть ли договоры …», «имеются ли у нас договоры …»; `contracts_filter` with plural only; `existence`, `content`), the singular cases that stay text («договор с X предусматривает аванс?», «перечисли условия договора», «есть ли в договоре аванс?»), words in another sense («сколько дней даётся на оплату», «какие штрафы предусмотрены», «перечисли обязанности подрядчика»), a count by a property outside the table («сколько договоров подписал …» → table), both parts in each order (« и », «?», «а также»), a text cue before a table cue inside one part (→ table, no `second_part`), no cues, «ё», upper case, document ids (one, lower case, the same id twice → one, several), questions shaped as the Б4 sets of features 09 and 10 (rephrased, fictional)
- [X] T002 [opus] `routing.py` with tests first in `tests/unit/test_routing.py` (research R-2–R-4, R-7, data-model.md): `ROUTING_VERSION == "11.1"`; `RouteDecision` (`route` `table`|`text`, `method` `cues`|`document`|`default`, `group`, `document_id`, `document_source` `question`|`parameter`|None, `second_part`, `counting_cue`, `several_documents`, `version`; `to_json()`, `label()`); `choose_route(question, document=None)` gives the expected route, method, group, second part and document of every question of T001 (SC-005: 100%); `counting_cue(question)`; the R-4 table (one id; same id as `--document`; different → `UserError` naming both ids; several ids without `--document` → by cues with `several_documents`); same question twice → equal decisions; all T001 questions are routed in under 1 second together (SC-004); no field of `to_json()` holds a word of the question; the module imports no model or database library. Code in `src/docreader/routing.py`

---

## Phase 3: User Story 1 — Выбор маршрута по признакам (Priority: P1) 🎯 MVP

**Goal**: `ask --auto` выбирает маршрут по признакам и выполняет его; строка маршрута называет маршрут, способ и группу.

**Independent Test**: вопросы каждого вида через `ask --auto` на синтетических договорах фич 09 и 10 (модели подменены), маршрут и вывод сравниваются с ожидаемыми.

- [X] T003 [P] [US1] [opus] Failing tests `tests/unit/test_routing_render.py` (research R-5, contracts/cli.md): `render.render_route_lines(decision, notes)` — «Маршрут: таблица — по признакам (подсчёт договоров); признаки 11.1», «Маршрут: текст — по договору D-0015 из вопроса; признаки 11.1» / «… из параметра», «Маршрут: текст — по умолчанию; признаки 11.1»; one «! …» line per note code of data-model.md in the texts of contracts/cli.md (`second_part` names `docreader ask` after the table route and `docreader ask-table` after the text route); the group name only with the method «по признакам»; no question text; `render.render_routed_json(decision, notes, answer_json)` — `{"route", "notes", "answer"}` with `answer` unchanged
- [X] T004 [US1] [sonnet] `render_route_lines`, `render_routed_json` and the note texts in `src/docreader/render.py`. Make T003 pass without editing it
- [X] T005 [P] [US1] [opus] Failing integration tests `tests/integration/test_ask_auto_cli.py` (research R-1, R-4, R-5; contracts/cli.md): `ask --auto` with a table question on `add_checked_contracts` (`ScriptedModel` with a `reply` of `table_fixtures`) — first line the route line, then the `ask-table` output of the same reply line for line, exit code as `ask-table`; with a text question on `index_answer_contracts` (fakes of `answer_fixtures`) — the route line, then the `ask` output; the table route runs with the search model down (`DownEmbedder`) — models of the other route not needed; the document id in the question works as `--document` (same answer as `ask --document`), «из вопроса»; the same id in the parameter — «из параметра»; different ids — exit 1 naming both ids, no model call; several ids — note `several_documents`, search not limited; unknown id — the `ask --document` error; an empty question with `--auto` — the feature 09 message, exit 1, no model call; `--passages` out of range with `--auto` — the feature 09 error on either route; `--include-unreviewed` without `--auto` — exit 1; `--passages` on the table route and `--include-unreviewed` on the text route — note «не применён»; table outcome refused/clarify/unsupported — note `table_no_answer`, no text call; second part — note `second_part`; `--json` — `route`, `notes`, `answer` equal to the JSON of the route command; database row counts unchanged; output guard: the route line and stderr hold no question text or contract value (`tests/table_guard.py`, `assert_no_text` of `tests/integration/test_ask.py`)
- [X] T006 [US1] [sonnet] Flag `--auto` and `--include-unreviewed` on `ask`, the routed run (`routing.choose_route` → `table_answer.ask_table` or `answer.ask`) and its output in `src/docreader/cli.py`. Make T005 pass without editing it; `tests/integration/test_ask.py` and `test_ask_table_cli.py` pass unchanged

**Checkpoint**: US1 работает — quickstart Б1, первые три команды.

---

## Phase 4: User Story 2 — Маршрут по умолчанию (Priority: P1)

**Goal**: вопрос без признаков идёт в текст с пометкой «по умолчанию» и подсказкой `ask-table`.

**Independent Test**: вопросы без признаков через `ask --auto`, маршрут и пометка.

- [X] T007 [US2] [opus] Tests in `tests/integration/test_ask_auto_cli.py`: a question without cues → route line «по умолчанию», note `default_route` with `docreader ask-table`, the `ask` output after it; a question not about contracts → the same route and the feature 09 outcome (`not_found` from the fakes). They pass with T004 and T006; a failure is a defect of those tasks and goes back to them. After T006

**Checkpoint**: US1 + US2 — MVP.

---

## Phase 5: User Story 3 — Маршрут вручную и предупреждение (Priority: P2)

**Goal**: `ask` без `--auto` — прежний ответ по тексту; при признаках подсчёта договоров — предупреждение в stderr.

**Independent Test**: один вопрос командами `ask`, `ask --auto`, `ask-table`.

- [X] T008 [US3] [opus] Failing tests in `tests/integration/test_ask_auto_cli.py` (research R-6): `ask` without `--auto` on a question with a counting cue — stderr has the warning of contracts/cli.md (no question text), stdout and `--json` equal to the output of feature 09 for the same fakes (no route line, no note), exit code unchanged; on a question without cues — stderr empty; `ask-table` on any question — no route line, no warning
- [X] T009 [US3] [sonnet→opus: two lines] The warning in `src/docreader/cli.py` (`routing.counting_cue`, printed to stderr before the answer). Make T008 pass without editing it. After T006

---

## Phase 6: User Story 4 — Слово-признак в другом смысле (Priority: P2)

**Goal**: «сколько дней…», «какие штрафы…», «перечисли обязанности…» — текст.

**Independent Test**: такие вопросы через `ask --auto` уходят в текст по признакам.

- [X] T010 [US4] [opus] Tests in `tests/integration/test_ask_auto_cli.py`: three questions with count or list words about conditions → route «текст — по признакам (содержание условий)», the `ask` output, no `not_a_count` note; a text route by document with a counting cue → note `not_a_count`. They pass with T002 and T006; a failure is fixed in `src/docreader/routing.py` with a T001 question first (new `ROUTING_VERSION` if the cues change)

---

## Phase 7: User Story 5 — Замер выбора маршрута (Priority: P3)

**Goal**: доля верных маршрутов по наборам вопросов фич 09 и 10 и номера ошибок, без моделей.

**Independent Test**: синтетические файлы вопросов, сводка совпадает с ожидаемой.

- [X] T011 [P] [US5] [opus] Failing tests `tests/unit/test_quickstart_routing.py` (research R-8, contracts/cli.md): `read_questions(path, file_tag, default_route)` reads the feature 10 form (`[[question]]` with `text`, `source`, `expected`…), the feature 09 form (`text`, `document`, `expected`) and the own form (`text`, `route`); the key `route` overrides the default; a question without `text` or with a bad `route` → `QuestionsFileError` with the file tag and number, never the text; `judge(question)` — `choose_route(text)` without `--document`; `summarize` / `render`: «Б2. Замер выбора маршрута: N вопросов (признаки 11.1)», «верно: таблица a из b, текст c из d», «ошибки: table 43, …», «способ: по признакам …, по умолчанию …», «вторая часть не выполнена: k»; no question text in the summary; at least one file required
- [X] T012 [US5] [sonnet] `scripts/quickstart_routing.py` (as `scripts/quickstart_table.py`: no `from __future__ import annotations`, argparse `--table`, `--text`, `--questions`, summary printed and saved as `routing-b2-summary-<YYYYMMDD-HHMM>.txt` next to the first file; no model, no database). Make T011 pass without editing it

---

## Phase 8: Polish & Cross-Cutting Concerns

- [X] T013 [P] [sonnet] Documentation: `README.md` and `CLAUDE.md` «Commands» — `ask --auto` (what it does, the route line, notes; what may be sent to the agent: the route line and the first line of the route's answer, never the rest on real contracts), the warning of `ask` without `--auto`, `scripts/quickstart_routing.py` (its summary may be sent; the question files never); `docs/tech-context.md` — feature 11 in the language-model row (routing needs no model; the route's models only)
- [X] T014 [opus] Output guard across `ask --auto` in `tests/integration/test_routing_output_guard.py` (every method, every note, both routes, text and `--json` error paths, the warning of `ask` without `--auto`): the route line, the note lines and stderr hold no question text or contract value; `scripts/check.sh` passes
- [ ] T015 [analyst] Quickstart Б1–Б2 on the Mac: four commands of Б1 (route line and first answer line, warning yes/no); `quickstart_routing.py` on `table-10.toml` and `answers-09.toml` (mark content questions of the table set `route = "text"`); send the summary only
- [ ] T016 [opus] Quickstart Б3: the item «Выбор маршрута (фича 11), замер …» in `docs/tech-context.md` (right routes by kind, errors, methods); a missed target is written down, not tuned; a systematic cue error → a T001 question and a failing test first, new `ROUTING_VERSION`

---

## Dependencies & Execution Order

- Phase 2: T001 → T002.
- US1: T003 → T004; T005 after T002 (needs `routing`); T006 after T004, T005.
- US2: T007 after T006. US3: T008 → T009, after T006. US4: T010 after T006.
- US5: T011 after T002 → T012.
- Polish: T013 any time after T006; T014 after T007, T009, T010; T015 after T012 and T014; T016 after T015.

## Parallel Example: User Story 1

```text
T003 render tests (unit)        ─┐ different files
T005 ask --auto tests (integr.) ─┘
T004 render (Sonnet) after T003; T006 CLI (Sonnet) after T004 and T005
T011 measurement tests in parallel with US1 (only needs T002)
```

## Implementation Strategy

1. MVP: Phase 2 → US1 → US2 — `ask --auto` с выбором по признакам и маршрутом по умолчанию;
   quickstart Б1.
2. US3 — предупреждение `ask` без `--auto`; US4 — слова в другом смысле.
3. US5 — скрипт замера; Polish; затем Mac: Б1–Б2 (T015) и запись итогов (T016).
