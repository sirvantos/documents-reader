---
description: "Task list for feature 12e (branch 018): analyst decisions on the screen"
---

# Tasks: Проверка и исправление значений на экране

**Input**: Design documents from `specs/018-review-on-screen/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/review.md](contracts/review.md),
[quickstart.md](quickstart.md)

**Tests**: требуются — plan.md «Testing», SC-002, SC-003; CLAUDE.md (test-first). Тесты
пишутся до кода и должны падать до реализации по ожидаемой причине.

**Organization**: фазы по историям spec.md — US1 (решение в таблице полей, P1), US2
(очередь, P2), US3 (решение видно везде, P2). Миграция и общая запись решений
(`decisions.py`, `check undo`), на которых стоят все истории, — Phase 1–2. Замер SC-004
и демонстрационный набор — Phase 6. MVP — Phase 1–3.

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US3)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  `[opus]` — главная сессия сама, тесты и код; `[sonnet]` — `implementer`, тесты к задаче
  пишет главная сессия заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  `[haiku]` — `implementer` с `model: "haiku"`, тесты и код; `[analyst]` — аналитик на Mac.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).

## Общие правила для всех задач

- Решения plan.md, research.md (R-1…R-11), data-model.md, contracts/review.md обязательны.
- Одна запись решений: `INSERT`/`DELETE` в `field_decision` есть только в
  `src/docreader/decisions.py` (проверка `grep` в тесте T003); экран и `check_queue`
  зовут её функции (часть B «Общий код», принцип VIII 4.4.0).
- Gradio импортирует только `src/docreader/screen.py`; `decisions.py` и `docview.py`
  Gradio не импортируют (проверка по AST, как `test_questionview.py`).
- Только синтетика; моделей нет: значения, статусы и решения вставляет помощник
  `tests/integration/field_rows.py` или `checks.run_checks` на синтетических договорах
  (`tests/synthetic/make_pdfs.py`, `make_check_contracts`); `DOCREADER_FORBID_MODELS=1`
  остаётся в фикстурах.
- Экран пишет только `field_decision` и пересчёт статусов (`field_check`, `field_status`,
  `stage_status` проверок, строка `run` этапа `checks`) — счётчики остальных таблиц
  (`screen_fixtures.table_counts`) до и после равны (FR-012); обработчики ничего не
  печатают и не пишут в журнал выше DEBUG (12a FR-011); текст договора в Markdown — только
  через `questionview.md_text`; состояние в `gr.State` проходит `gradio.utils.deep_hash`.
- Вывод `check undo` и `eval review-time` — без значений полей (ids, поля, статусы,
  числа).
- Сообщения — на русском, как в contracts/review.md; код, идентификаторы, комментарии —
  на английском.
- Перед `[X]`: `scripts/check.sh` проходит (тесты, ruff, mypy).

---

## Phase 1: Setup

- [X] T001 [opus] Migration `src/docreader/migrations/0010_screen_decisions.sql` with tests first in `tests/integration/test_migration_0010.py` (research R-7; data-model.md «`field_decision`», «`eval_result.stage`»): `field_decision.answers_sha256` becomes nullable — a row with `answers_sha256 NULL` is accepted, a non-null value still must match `^[0-9a-f]{64}$` (a bad hash is refused), the other `0008` checks still hold (a `correct` without value refused); `eval_result.stage` accepts `review_time` and still the seven earlier stages, refuses an unknown one; `outcomes.EvalStage.REVIEW_TIME = "review_time"` in `src/docreader/outcomes.py` and the set of `EvalStage` values equals the CHECK list (as the `0009` tests do); the migration applies on a database migrated to `0009` with existing decisions kept

---

## Phase 2: Foundational (общая запись решений)

**⚠️ CRITICAL**: истории US1–US3 начинаются после этой фазы.

- [X] T002 [P] [opus] `Action`, `Shown`, `allowed_actions` in new `src/docreader/decisions.py` with tests first in `tests/unit/test_decisions_rules.py` (research R-4, R-6; data-model.md «`Action`», «`Shown`»; FR-001, FR-005, FR-013; critical: the rule which values a human may decide): `allowed_actions(status, system_result, has_decision, stale)` — `stale` → empty; with a decision → `{correct, absent, undo}` plus `confirm` only when `system_result == "found"`; without a decision and status `needs_review`/`rejected` → `{correct, absent}` plus `confirm` only when found; `accepted`/`not_found` without a decision → empty; every combination of the four statuses × four results × decision × stale is enumerated in the test; `Shown` is frozen, hashable (`deep_hash`), equal when all of `document_id, field, system_result, system_normalized, status, flags (tuple), decision_kind, decision_normalized` are equal; `Decision` (moved from `check_queue`, same fields) is importable from `decisions` and `check_queue.Decision` still works; the module does not import `gradio` (AST)
- [X] T003 [opus] `typed_decision`, `store_decision`, `DecisionRejected` in `src/docreader/decisions.py`; `check_queue.parse_answers` uses `typed_decision`, `check_queue.load_answers` uses `store_decision` (research R-1, R-5; contracts/review.md §1). Tests first: `tests/integration/test_decisions.py` part «typed» — `typed_decision(conn, "D-0001", field, text, clause)` gives `Decision(correct, text.strip(), normalized, clause_key)` with the same normalisation as `values.normalize_field(catalog.field(field), …)`; empty or spaces → `DecisionRejected("empty")`; a date field with «32.13.2025» → `kind_invalid` with a Russian message naming the kind; clause «5.2» or «D-0001/5.2» existing in table `clause` of the document → `clause_key == "5.2"`; a clause not in the document → `clause_unknown`; `store_decision` inserts and replaces one row (`ON CONFLICT`), keeps `answers_sha256` as given (`None` allowed) and does not run `recheck`; `tests/integration/test_check_decisions.py` and `test_check_queue_cli.py` (feature 06) pass unchanged; a new case there: an answers file `typed` with a clause not in the document → error `clause_unknown` for that card, the others accepted, and `check load` prints the reason in words (a `clause_unknown` entry in `render._LOAD_ERRORS`); `parse_answers` now needs the connection for the clause check, so its signature changes and this task updates its cases in `tests/unit/test_check_queue.py` (no database there: the cases that call it move to the integration file, the `sort_cards` cases stay); a test greps `src/docreader` and finds `INSERT INTO field_decision` and `DELETE FROM field_decision` only in `decisions.py` — Как сделано: `parse_answers` осталась чистой функцией без базы (unit-тесты фичи 06 не меняются): приведение — чистая `normalize_correction`, её коды `empty` и `kind_invalid` в файле ответов дают прежний `kind_invalid`; пункт проверяет `check_clause` в `load_answers` (`clause_unknown`); `typed_decision` = обе вместе.
- [X] T004 [opus] `current`, `decide`, `undo`, `Conflict`, `UndoResult` in `src/docreader/decisions.py`, and in `src/docreader/checks.py` `run_checks` takes `stages.lock(doc, CHECKS)` before `load_document`/`load_decisions`, in one transaction per document with `_store` (research R-2 «Обратный порядок», analyze U1) with tests first in `tests/integration/test_decisions.py` part «decide/undo» (research R-2–R-4; contracts/review.md §1; FR-003, FR-005–FR-007, FR-013; spec Edge Cases): on synthetic documents added, read and parsed, with `field_rows` values and statuses from `checks.run_checks` — `current` equals the stored row (`Shown`); `decide` confirm on a `needs_review` found value → status `accepted`, flag `human_confirmed`, `field_decision.system_normalized` = the value in `field_value` (not anything passed by the caller), `answers_sha256 IS NULL`; correct → `accepted` + `human_corrected`, the system value unchanged in `field_value`; absent → `not_found` + `human_absent`; confirm on a not-found value in the queue → `DecisionRejected("not_allowed")`; any decision on an `accepted` field without decision → `not_allowed`; a changed decision replaces the old one; `shown` ≠ current (another decision stored first, or `field_value.value_normalized` updated) → `Conflict`, nothing written (row counts equal); `recheck` patched to raise → no `field_decision` change (one transaction); the stage lock: a second connection holding `stages.lock(doc, CHECKS)` in an open transaction makes `decide` wait (thread, released after 0.5 s, `decide` returns after release); the reverse order: `checks.run_checks` on D-0001 started while a second connection holds the lock and has stored a decision (commit after 0.5 s) evaluates with that decision — the field ends `accepted` with the human flag (with `load_decisions` patch-spied to prove it ran after the lock was released); existing feature 06 tests pass; stale checks (`document_text.text_sha256` changed) → `UserError` «устарели», nothing written; document deleted → `DocreaderError` «не найден»; `undo` with a decision → row deleted, status back to the rules' status (`needs_review` with its reasons), `UndoResult(had_decision=True, status="needs_review")`; without a decision → `had_decision=False`, nothing changes; `undo` with a stale `shown` → `Conflict`; `undo` with `shown=None` does not compare
- [X] T005 [opus] SC-003 tests `tests/integration/test_decisions_paths.py` (spec SC-003; research R-1): documents D-0001 and D-0002 built the same way (equal values and statuses) — for confirm, correct (with and without a clause) and absent: the decision taken with `decisions.decide` on D-0001 and loaded with `check_queue.load_answers` (a queue built by `build_queue`, an answers file written by the test) on D-0002 give equal `field_status` rows (status, reasons, flags) and equal `field_decision` rows except `document_id`, `answers_sha256`, `decided_at`; `decisions.undo(..., shown)` and `docreader check undo D-0002 FIELD` give equal states. Expected to pass after T004 and T007; a failure is a finding, not a test to change — Как сделано: один и тот же документ проходит оба пути по очереди (между ними `undo`), так данные заведомо равны; сравниваются статусы документа и строки решений без `answers_sha256` и `decided_at`.
- [X] T006 [P] [opus] Failing tests for `docreader check undo` (research R-3; contracts/review.md §4): `tests/integration/test_check_undo_cli.py` — after a decision, `docreader check undo D-0001 amount_with_vat` prints `D-0001 amount_with_vat: решение отменено; статус: требует просмотра`, exit 0, the decision gone; again → `D-0001 amount_with_vat: решения не было, ничего не изменено`, exit 0; `--json` → `{"document_id","field","had_decision","status"}`; unknown document `D-9999`, unknown field `price`, a document without extraction → exit 1 with the reason as `check` gives it; stale checks → exit 1 «Проверки D-0001 устарели — docreader check D-0001»; the output holds no field value (the test's values are absent from stdout/stderr); `docreader check --help` mentions `undo`; `tests/unit/test_render_check_undo.py` — the two text lines from an `UndoResult` built in the test, status words as `render.status_word`
- [X] T007 [sonnet] `check undo ID FIELD [--json]` in `src/docreader/cli.py` (`_cmd_check`, next to `queue` and `load`) and its text/JSON lines in `src/docreader/render.py`, calling `decisions.undo(conn, settings, doc, field, None)`. Make T006 pass without editing it

**Checkpoint**: решения пишутся одной функцией; экран может их вызывать.

---

## Phase 3: User Story 1 — Решение в таблице полей (Priority: P1) 🎯 MVP

**Goal**: подтвердить, исправить, «в договоре нет», изменить и отменить решение кнопками под строкой поля.

**Independent Test**: три решения в таблице полей синтетического договора совпадают с `docreader fields` и с теми же решениями из файла ответов (spec US1).

- [X] T008 [US1] [opus] Failing tests (data-model.md «Таблица полей»; research R-10): `tests/integration/test_field_statuses.py` — `fieldview.FieldStatusView.flags` is the tuple stored in `field_status.flags` and appears in `--json` of `fields`; `tests/unit/test_docview.py` — `build_fields_table` sets `FieldRow.actions` to the sorted names of `decisions.allowed_actions(status, result, has_decision, stale)` (stale = `statuses is None`) and `FieldRow.shown` to the `Shown` of the row when `actions` is not empty, else `None`; existing 12d tests pass
- [X] T009 [US1] [sonnet] `FieldStatusView.flags` in `src/docreader/fieldview.py`; `FieldRow.actions`, `FieldRow.shown` in `src/docreader/docview.py`. Make T008 pass without editing it
- [X] T010 [US1] [opus] Failing tests `tests/integration/test_screen_review.py` part US1 (contracts/review.md §2; FR-001–FR-007; spec Edge Cases): `screen.field_decide(settings, port, shown, action, text, clause) -> FieldDecision(message, error, table)` — `confirm`/`absent`/`correct`/`undo` on D-0001 store through `decisions` and return the table of `document_open` read again and the message «Сохранено: ‹label› — ‹вид решения словами›» / «Решение отменено: ‹label›»; a bad date → `error` with the reason, nothing written, `table` unchanged; empty correction → `error`; unknown clause → `error`; a stale `shown` (a decision stored by the test first) → message «Значение уже изменилось…» and the current table; document deleted → its reason; `decisions.decide` patched to raise `psycopg.OperationalError` → a Russian error message without a traceback, nothing written (12a FR-012); table counts change only in `field_decision`, `field_check`, `field_status`, `stage_status`, `run`; nothing printed, no log above DEBUG with a value; `screen.decision_buttons(row)` (pure) gives the labels «Подтвердить», «Исправить», «В договоре нет», «Отменить решение» for exactly the row's `actions`, in that order
- [X] T011 [US1] [sonnet] `FieldDecision`, `field_decide`, `decision_buttons` in `src/docreader/screen.py`; in `run`, `draw_table`: under each row with `actions` the buttons, «Исправить» reveals «Значение, как в договоре», «Пункт (необязательно)» and «Сохранить» (Enter in the value field saves); after an action the fields block redraws (a counter in `gr.State` bumped together with `selected`), the message above the table, an `error` next to the input with the typed text kept. Make T010 pass without editing it; 12a–12d tests pass

**Checkpoint**: US1 работает отдельно — MVP.

---

## Phase 4: User Story 2 — Очередь просмотра (Priority: P2)

**Goal**: вкладка «Очередь»: значения по одному, в порядке страницы очереди, кнопки и клавиши, счётчик.

**Independent Test**: пройти три значения подряд с тремя видами решений (spec US2).

- [X] T012 [P] [US2] [opus] Failing tests for `check_queue.queue_cards(conn, settings)` (research R-8; data-model.md «Очередь на экране»): new cases in `tests/integration/test_check_queue_cli.py` — on fresh and stale documents `queue_cards` returns the cards of `build_queue`'s `cards.json` (same keys, order and fields of each card) plus `quote_start`, `quote_end`, `text_sha256` for found values, writes no file and makes no image; `build_queue` output unchanged (existing tests pass); decided fields (status `accepted` with a human flag) are not in it, a `system_changed` field is
- [X] T013 [US2] [sonnet] `queue_cards` in `src/docreader/check_queue.py`, `build_queue` built on it. Make T012 pass without editing it
- [X] T014 [US2] [opus] Failing tests (contracts/review.md §3; FR-008–FR-010, FR-014; SC-001): `tests/unit/test_review_queue_order.py` — `screen.next_card(keys, current, skipped)` (pure): first after `current` not skipped, wraps to the start, `None` when all remaining are skipped or none are left; `tests/unit/test_review_keys.py` — `screen.REVIEW_KEYS_JS` maps `Digit1/Numpad1`→`review-confirm`, `Digit3/Numpad3`→`review-correct`, `Digit4/Numpad4`→`review-absent`, `Digit0/Numpad0`→`review-skip`, returns early for `input`/`textarea`/`select` targets, Ctrl/Alt/Meta and `offsetParent === null`, has no `http` and no `src=` (no external link); `tests/integration/test_screen_review.py` part US2 — `screen.queue_view(settings, port, state)` on three cards: remaining 3, the first card's id, label, value words, reasons, quote, `page` opened on its quote (range lit) for a found value, no page link and «не подтверждено» for a `rejected` card, no «1 · верно» when not found; `screen.queue_decide(settings, port, state, action, text, clause)` stores and moves to the next card, remaining 2; skip moves on without writing, the skipped card comes back after `queue_restart`; the last decision → «Значений для просмотра нет»; only skipped left → «Остались только пропущенные: 1»; a `Conflict` → its message and the current card; the document of the open card removed (`docreader remove`) → its reason is shown and the next card opens (spec Edge Cases); a `system_changed` card shows «Значение системы изменилось после решения» with the former decision in words; the state passes `deep_hash`; `GET /config` of a started screen has a tab «Очередь» and buttons with `elem_id` `review-confirm`, `review-correct`, `review-absent`, `review-skip`; `screen.load_page(settings)` has an area «queue» (12a FR-005 with a third tab): this task updates the 12a tests that list exactly four areas — `ORDER`, the titles and features in `tests/unit/test_screenview.py`, the two `set(page) == {…}` in `tests/integration/test_ui_cli.py` — to five, with «queue» after «fields»
- [X] T015 [US2] [sonnet] Queue tab in `src/docreader/screen.py` (`QueueState`, `QueueView`, `next_card`, `queue_view`, `queue_decide`, `queue_restart`, `REVIEW_KEYS_JS` passed as `head` through `launch_local`; third `gr.Tab("Очередь")` with «Обновить», the counter, the card, the four buttons with their `elem_id` and labels «1 · верно», «3 · другое значение», «4 · в договоре нет», «0 · пропустить», the correction inputs and «Сохранить», «Начать заново»); area «queue» in `src/docreader/screenview.py`. Make T014 pass without editing it; 12a–12d tests pass (the area tests as T014 updated them) — Как сделано: у `launch_local` параметры зафиксированы тестом 12a (`app`, `port`, `theme`), поэтому скрипт клавиш передаётся в `launch(head=…)` внутри неё, без нового параметра.

**Checkpoint**: US1 и US2 работают.

---

## Phase 5: User Story 3 — Решение видно везде (Priority: P2)

**Goal**: решения с экрана учитываются в `fields`, `list`, таблице 12d, ответах по таблице и странице очереди.

**Independent Test**: решение на экране → те же значения в командах (spec US3).

- [X] T016 [US3] [opus] Tests `tests/integration/test_decisions_seen.py` (FR-011; SC-002): after `decisions.decide` correct on D-0001 `amount_with_vat` — `docreader fields D-0001 --json` has the decision and status `accepted`; `table_answer.load_rows` gives the cell `EFFECTIVE` with the analyst's value; after a correct on `customer_name_short` the party cell of the screen list (`screen.documents_load`, 12d; `docreader list` has no party column) shows the decided value; `queue_cards` and a new `check queue` build do not contain the decided fields; after `decisions.undo` all of them are back to the earlier state; `docreader ask-table` with `ScriptedModel` and a scripted count query (as `test_ask_table_cli.py`) counts the decided value. Expected to pass after T004 and T013 (no new code); a failure is a finding: report it, fix the shared function test-first

**Checkpoint**: все истории работают.

---

## Phase 6: Замер SC-004 и демонстрационный набор

- [X] T017 [P] [haiku] `parse_duration("MM:SS" | "H:MM:SS") -> int` (seconds) and the text lines of `eval review-time` in `src/docreader/render.py` with tests in new `tests/unit/test_render_review_time.py`: «4:30» → 270, «1:02:03» → 3723; «0:00», «4:60», «abc», «-1:00» → `ValueError`; the lines of contracts/review.md §5 from a dict built in the test (record id, values, seconds, per value with one decimal, ratio with two decimals)
- [X] T018 [opus] Failing tests `tests/integration/test_eval_review_time.py` (research R-9; contracts/review.md §5; SC-004): `docreader eval review-time --values 30 --screen 4:30 --page 9:00 --label 12e` writes one `eval_result` row of stage `review_time` with metrics `values=30`, `screen_seconds=270`, `page_seconds=540`, `screen_per_value=9.0`, `page_per_value=18.0`, `ratio=0.5`, label «12e», provenance with the code version; prints the lines of T017 and the record id; `--json` has the same keys; `--values 0`, `--screen 0:00`, a bad time → exit 1 with the reason, nothing written; `eval results` lists the record; `eval show N` shows its metrics
- [X] T019 [sonnet] `eval review-time` in `src/docreader/cli.py` and `src/docreader/evaluation.py` (a record as the other stages write it, no cases). Make T018 pass without editing it
- [X] T020 [opus] Guard of `scripts/demo_review.py` with tests first in `tests/integration/test_demo_review.py` (quickstart А2; critical: privacy guard): the script refuses (exit 2, nothing written) when the database name in `DOCREADER_DATABASE_URL` is not `docreader_demo`, when `DOCREADER_DATA_DIR` is unset, is `~/docreader-data` or inside it, or is inside the repository; the guard runs before any connection (patch-spy on `db.connect`); in the same file the failing test of the script body for T021, on the test database (the guard's database-name check patched by the test): the queue has at least three cards, at least one `rejected` and one not-found value in review, and the script prints only counts
- [X] T021 [sonnet] `scripts/demo_review.py` body (after the T020 guard): generates the feature 06 check contracts (`make_check_contracts`) into its own folder of the data dir, adds, reads and parses them with the CLI functions, inserts synthetic values with `tests/integration/field_rows.py` (no model), runs `checks.run_checks`, prints only counts (documents, values in the queue). Make the body test of T020 pass without editing it

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T022 [P] [sonnet] Docs: `README.md` — decisions on the screen (12e): buttons in the field table, the «Очередь» tab with keys 1/3/4/0, `docreader check undo`, `docreader eval review-time`; `CLAUDE.md` «Commands» — the `check` paragraph: `check undo ID FIELD` (output ids, field and status only, may be sent to the agent); the `eval` paragraph: `eval review-time` (output may be sent); the `ui` paragraph: the «Очередь» tab shows values, quotes and pages of contracts, so with real contracts it is never sent or screenshotted to the agent, and the screen now writes analyst decisions (12e); `docs/tech-context.md` — «Карта фич» row 12e done; the «Экран для аналитика» row (12e: decisions through `decisions.py`, the same record as `check load`; the quickstart Б result filled in by T024); the data-model rows `field_decision` (`answers_sha256` empty for a screen decision, `check undo`) and `eval_result` (stage `review_time`)
- [X] T023 [opus] Run quickstart А1–А3 on this server (throwaway data dir, `docreader_demo`, `DOCREADER_FORBID_MODELS=1`; the screen through an SSH tunnel, or `GET /config` and handler calls when no browser is available), fix what fails test-first; record the results in `specs/018-review-on-screen/quickstart.md` «Итоги А»; `scripts/check.sh` and `docker compose run --rm tests` pass
- [ ] T024 [analyst] Quickstart Б1–Б3 on the Mac (Б1–Б2 with the env inline, not `drb`); the agent records the answers and the `eval review-time` output in `quickstart.md` «Итоги Б» and in `docs/tech-context.md` — 2026-12-08: Б1, Б2 done and recorded; Б3 (SC-004) deferred: no values waiting for review in the working set (all 330 accepted), measure with new contracts

---

## Dependencies & Execution Order

- T001 → Phase 2: T002 ∥ T006; T003 after T002; T004 after T003; T007 after T004 and T006; T005 after T004 and T007.
- US1: T008 after T002 → T009 → T010 after T004 and T009 → T011.
- US2: T012 after T003 (same test file) → T013 → T014 after T011 and T013 → T015.
- US3: T016 after T004 and T013.
- Phase 6: T017 ∥ anything but T007 (`render.py`); T018 after T001 and T017 → T019; T020 → T021 after T013.
- Phase 7: T022 ∥ T023 after all code tasks → T024.
- Same files: `decisions.py` — T002, T003, T004 in order; `screen.py` — T011, T015 in order; `cli.py` — T007, T019; `render.py` — T003, T007, T017; `tests/unit/test_check_queue.py` — T003; `tests/unit/test_screenview.py`, `tests/integration/test_ui_cli.py` — T014; `tests/integration/test_decisions.py` — T003, T004; `tests/integration/test_screen_review.py` — T010, T014; `tests/integration/test_check_queue_cli.py` — T003, T012; `tests/integration/test_demo_review.py` — T020. A `[P]` task still waits for the earlier tasks of a file it shares (T012 for T003, T017 and T007 one after the other).
- Opus test tasks before their Sonnet tasks (T006→T007, T008→T009, T010→T011, T012→T013, T014→T015, T018→T019, the body test of T020→T021) must fail for the expected reason first.

## Parallel Example: Phase 2

```text
T002 [opus] rules ∥ T006 [opus] check undo tests
then: T003 [opus] → T004 [opus] → T007 [sonnet] → T005 [opus]
```

## Parallel Example: after Phase 2

```text
T008 [opus] → T009 [sonnet] (US1)  ∥  T012 [opus] → T013 [sonnet] (US2 data)  ∥  T017 [haiku] (not with T007)
```

## Implementation Strategy

1. MVP: Phase 1–3 (T001–T011) — решения в таблице полей, `check undo`; quickstart А3, часть US1.
2. Затем US2 (T012–T015) — очередь с клавишами.
3. US3 (T016) — проверка, что решения видны везде.
4. Замер и демонстрационный набор (T017–T021), документация и quickstart (T022–T024).
