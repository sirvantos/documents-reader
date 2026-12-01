---
description: "Task list for feature 12d (branch 016): document list and field table"
---

# Tasks: Список документов и таблица полей

**Input**: Design documents from `specs/016-documents-and-fields/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/documents-tab.md](contracts/documents-tab.md),
[quickstart.md](quickstart.md)

**Tests**: требуются — plan.md «Testing», SC-002, SC-004; CLAUDE.md (test-first). Тесты
пишутся до кода и должны падать до реализации по ожидаемой причине.

**Organization**: фазы по историям spec.md — US1 (таблица полей, P1), US2 (список, P1),
US3 (сведения, P2), US4 (отбор, P3). Расширения общих функций, на которых стоят истории
(`load_statuses`, запуск этапа, `extraction_runs`, `copy_state`), — Phase 2. MVP — US1 + US2.

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US4)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  `[opus]` — главная сессия сама, тесты и код; `[sonnet]` — `implementer`, тесты к задаче
  пишет главная сессия заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  `[haiku]` — `implementer` с `model: "haiku"`, тесты и код; `[analyst]` — аналитик на Mac.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).

## Общие правила для всех задач

- Решения plan.md, research.md (R-1…R-13), data-model.md, contracts/ обязательны.
- Gradio импортирует только `src/docreader/screen.py`; `docview.py` не импортирует ни
  Gradio, ни `psycopg`, ни `docreader.db` напрямую (как `questionview`, проверка по AST).
- Своих запросов, дублирующих общие функции, нет (часть B «Общий код»); данных не хватает —
  расширяется общая функция.
- Только синтетика; моделей нет: значения полей, статусы и решения вставляет тест
  (помощник T001), документы добавляются и читаются `docreader add`/`read`/`parse`
  на генераторах `tests/synthetic/`; `DOCREADER_FORBID_MODELS=1` остаётся в фикстурах.
- Вкладка ничего не пишет в базу (12a FR-015): счётчики таблиц
  (`screen_fixtures.table_counts`) до и после равны; обработчики ничего не печатают
  и не пишут в журнал выше DEBUG (12a FR-011); текст договора в Markdown — только через
  `questionview.md_text`.
- Состояние вкладки в `gr.State` хешируется `gradio.utils.deep_hash` (R-10, урок 12c Б1).
- Сообщения — на русском, как в contracts/documents-tab.md; код, идентификаторы,
  комментарии — на английском.
- Перед `[X]`: `scripts/check.sh` проходит (тесты, ruff, mypy).

---

## Phase 1: Setup

- [ ] T001 [haiku] Test helper `tests/integration/field_rows.py`: functions that insert, for a document already added and read in the test database, the six `field_value` rows of a synthetic extraction (a `run` row of stage `extraction`; found values with `quote_start`/`quote_end` from real `text_span` ranges of the document and `source_text_sha256` equal to `document_text.text_sha256`; `not_found` and `rejected` variants), the six `field_status` rows (status, reasons, flags, `extraction_run_id` = that run, `checks_version` = `checks.CHECKS_VERSION`, `settings_sha256` = `checks.settings_fingerprint(settings.checks)`, a `run` row of stage `checks`) and `field_decision` rows (`confirm`, `correct` with a value, `absent`; with or without the `system_changed` flag on the status). Follow the columns of `src/docreader/migrations/0005_extraction.sql` and `0008_checks.sql` and the insertion in `tests/integration/test_highlight_eval.py`. A test in `tests/integration/test_field_rows.py` inserts each variant and reads it back with `fieldview.load_fields` and `checks.stored_status` (fresh). No real text, names or numbers

---

## Phase 2: Foundational

- [ ] T002 [P] [opus] Failing tests `tests/integration/test_field_statuses.py` (research R-2; data-model.md «`fieldview.FieldStatusView`»): on a document with T001 rows — `fieldview.load_statuses(conn, settings, "D-0001")` returns a `FieldStatusView` for each of the six fields with `status`, `reasons` (tuple, as stored), `decision`/`decision_value`/`decision_holds` (`correct` with `system_changed` flag → `decision_holds is False`); without `field_status` rows, with rows of another extraction run, another `checks_version` or other `[checks]` settings → `None`; `load_fields(...).text_sha256` equals `document_text.text_sha256`; `docreader fields D-0001` prints under each field «статус: принято» / «статус: требует просмотра — <причины через «; »>» / «статус: отклонено — …» / «статус: не найдено», and for a decision «решение аналитика: подтверждено» / «решение аналитика: исправлено на «<value>»» / «решение аналитика: в договоре нет», with « — принято на прежнем значении системы и не действует» appended when it does not hold; without statuses one line «Статусы: проверки не выполнены или устарели — docreader check D-0001» after the header and no status lines; `--json` has per field `status` (object with the five keys, or `null`) and top-level `text_sha256`; unit tests `tests/unit/test_render_fields_status.py` (plan.md): `render_fields_text` on a `FieldsView` and statuses built in the test prints the same status and decision lines, and the «Статусы: …» line when the statuses are `None`; existing `fields` tests still pass
- [ ] T003 [sonnet] `FieldsView.text_sha256`, `FieldStatusView` and `load_statuses` in `src/docreader/fieldview.py` (reads `field_status` and `field_decision`, freshness by `checks.stored_status` + `checks.is_stale` with the extraction run of `field_value`), the status and decision lines in `render_fields_text`/`_field_block` and the JSON keys in `src/docreader/render.py`/`fieldview.py`; `cli._cmd_fields` passes the statuses. Make T002 pass without editing it
- [ ] T004 [P] [opus] Failing tests `tests/integration/test_show_runs.py` (research R-3): after `add`, `read` (and T001 rows with their runs and `stage_status.run_id` set as the stages set it) — `registry.show_document(...)["stages"]["reading"]["run"]` is `{"id", "started_at" (ISO), "code_version", "label"}` of the run that read it; a `pending` stage or one without `run_id` → `run` is `None`; `list_documents` rows carry the same `run`; `docreader show D-0001` prints «  Чтение: готово (запуск N, YYYY-MM-DD HH:MM, версия V)» and « , метка L» inside the brackets when the run has a label (`docreader read --label`, if the option exists, else set by SQL in the test); a stage without a run — no brackets; `--json` has `run` per stage; unit tests `tests/unit/test_render_show_runs.py` (plan.md): `render_show_text` on a dict built in the test — the brackets with and without a label, no brackets without a run; existing `show`/`list` tests still pass
- [ ] T005 [sonnet] Stage runs in `registry._stages_by_document` (one join of `stage_status` and `run`) and in `render_show_text` (`src/docreader/render.py`). Make T004 pass without editing it
- [ ] T006 [P] [opus] Failing tests `tests/integration/test_checks_fresh.py` (research R-11): `checks.extraction_runs(conn, ["D-0001","D-0002","D-0003"])` returns `max(run_id)` of `field_value` per document that has values (absent key otherwise), in one query; `checks.split_fresh` returns the same split as before on fresh, stale (other run, other version, other settings) and not extracted documents, and never calls `checks.load_document` (patch-spy); new case (clarification 2026-12-01, H1): a document whose `document_text.text_sha256` changed after extraction (`UPDATE` in the test, as a re-read with changed text leaves it) is stale; `table_answer.load_rows` gives all six of its cells `CHECKS_STALE`, the other documents' cells unchanged (compare with expected cells built in the test); `docreader ask-table` (with `ScriptedModel` and a recorded or scripted count query, as `tests/integration/test_ask_table_cli.py`) does not count it and lists it among the contracts not counted with the reason «проверки не выполнены или устарели»
- [ ] T007 [sonnet] `extraction_runs` and `split_fresh` on it in `src/docreader/checks.py`. Make T006 pass without editing it; all feature 06 and 10 tests still pass (a feature 06/10 test that relied on old-text values counting as fresh is a finding: report it, do not edit it)
- [ ] T008 [P] [opus] Failing tests `tests/integration/test_copy_state.py` (research R-8): `pageview.copy_state(settings, document_row)` — `"ok"` for an untouched copy, `"missing"` after deleting the copy under `originals/`, `"changed"` after appending a byte; the hash is computed once for repeated calls on an unchanged file and again after its mtime changes (patch-spy of the module's hash helper); `open_view` notes `file_missing`/`file_changed` unchanged (existing `test_pageview.py` passes)
- [ ] T009 [sonnet] `copy_state` in `src/docreader/pageview.py`, used by `open_view`. Make T008 pass without editing it

**Checkpoint**: общие функции отдают статусы, решения, запуски и состояние копии; `fields` и `show` их показывают.

---

## Phase 3: User Story 1 — Таблица полей договора (Priority: P1) 🎯 MVP

**Goal**: таблица полей выбранного договора по группам каталога со статусами, причинами, решениями и цитатами; щелчок по значению открывает цитату справа.

**Independent Test**: `tests/unit/test_docview.py` (часть US1), `tests/integration/test_screen_documents.py` (часть US1); quickstart Б1.

- [ ] T010 [US1] [opus] `docview.build_fields_table` with tests first in `tests/unit/test_docview.py` (data-model.md «`FieldRow`», «`FieldsTable`»; research R-5, R-7, R-9; FR-003, FR-005, FR-006; critical: what the analyst sees as checked): on `FieldsView`/`FieldStatusView` built in the test — groups are the catalog groups (`catalog.field(name).group`) of the six prototype fields, in catalog order, no group without fields and no other catalog field (clarification 2026-12-01); found → value «<normalized> (как в тексте: «…»)», `where` = «<clause_id>, стр. N» or «пункт не найден в разборе», `quote` one line, `link = questionview.Link(document, quote_start, quote_end, text_sha256, where)`; `not_found` → «не найдено», no quote, no link; `rejected`/`failed` → the reason, no link; status words «принято», «требует просмотра», «отклонено», «не найдено», `attention` only for `needs_review`/`rejected` and then `status` starts with «⚠ » (plan.md: the sign is part of the critical rule), reasons joined with «; »; decision lines exactly as T002 prints them (shared helper in `render.py`, not a copy); `statuses is None` → every `status` «проверки не выполнены или устарели» and `statuses_note` as in T002; a `UserError` of `load_fields` → `message` = its text, no groups; the module imports neither `gradio` nor the database (AST, as `test_questionview.py`); every type passes `gradio.utils.deep_hash`. Code in `src/docreader/docview.py`
- [ ] T011 [US1] [opus] Failing integration tests `tests/integration/test_screen_documents.py`, part US1 (contracts/documents-tab.md; research R-1, R-5; FR-003–FR-007, FR-009, FR-013; SC-001, SC-002): two synthetic documents added and read (`make_contract_ru`), D-0001 with T001 rows and decisions, D-0002 without extraction — `screen.document_open(settings, PORT, "D-0001", None)` returns `fields` equal to `docview.build_fields_table` of `load_fields` + `load_statuses`, and for every field its value, status and reasons appear in `docreader fields D-0001` output (SC-002); `page` filled, `page.page == 1` (`details` comes with US3, T015); for D-0002 — `fields.message` is the `fields` error text; a found value's link opened with `screen.page_open_link` → its start page, its range lit (`state.request.quote` has start, end, text_sha256); unknown `D-9999` → `DocreaderError` with «не найден»; the question window state is not an input or output (signature); no table counts change; nothing on stdout/stderr and no log record above DEBUG holds a value, quote or file name (`capsys`, `caplog`); `screen.load_page(settings)` areas «documents» and «fields» are no longer «Появится в фиче 12d»
- [ ] T012 [US1] [sonnet] `DocumentArea(fields, page)`, `document_open` in `src/docreader/screen.py` (on its own `db.connect`; `fieldview.load_fields` or its `UserError`, `load_statuses`, `page_show` with an empty quote; `details` is added in T016); `screenview`: «documents» and «fields» areas `READY` with hints «Выберите договор в списке.» / «Таблица полей выбранного договора.» when there are documents (no-data text of 12a unchanged); in `run`: the «Документы» tab gets a `selected` `gr.State` (document id or `None`) and the fields block — a `@gr.render(inputs=[selected])` drawing the `FieldsTable` of `document_open` (header, `statuses_note`, `message`, per group a heading and per field a Markdown line through `md_text` with `status` as built by `docview`, «⚠» included, and a `gr.Button(f"Открыть: {link.label}", size="sm")` calling `page_open_link` and filling the page view as in 12c). Make T011 pass without editing it; 12a–12c tests still pass

**Checkpoint**: таблица полей с переходом к цитате; quickstart Б1 (часть таблицы).

---

## Phase 4: User Story 2 — Список документов (Priority: P1)

**Goal**: список документов с ID, именем, номером, сторонами и этапами; причины «требует просмотра»; выбор документа открывает таблицу полей и первую страницу.

**Independent Test**: `tests/unit/test_docview.py` (часть US2), `tests/integration/test_screen_documents.py` (часть US2); quickstart Б1.

- [ ] T013 [US2] [opus] Failing tests (data-model.md «`PartyCell`», «`DocListRow`»; research R-1, R-9; FR-001, FR-002, FR-007; SC-002): in `tests/unit/test_docview.py` — `build_rows` on `list_documents`-shaped dicts and `table_query.DocRow`s built in the test: order as given, `number`/`customer`/`contractor` per the `CellState` table of data-model.md (a corrected value shown as the analyst's value), stage words «готово», «требует просмотра», «ожидает», «ошибка» and «—» for a missing stage, with the reason kept; `table_cells` — one list per row, a party cell «<value>» or «<value> ⚠ требует просмотра» or «— (<mark>)»; `review_line(row)` — «Требует просмотра: <этап> — <причина>; …» for the stages in `needs_review` (stage names as `show` prints them), «» without them; in `tests/integration/test_screen_documents.py` — `screen.documents_load(settings)` on three documents (one extracted and checked, one extracted without checks, one only read) equals `docview.build_rows(list_documents, load_rows)`; ids, names and stage words match `docreader list` output; party values match the cells of `table_answer.load_rows` for the same documents; the tuple passes `deep_hash`; the test reports the time of `documents_load` in its output, no threshold (R-11); `GET /config` of a started screen (as `test_screen_questions.py`) has the «Обновить» button and the list headers of contracts/documents-tab.md
- [ ] T014 [US2] [sonnet] `docview.build_rows`, `table_cells`, `review_line` and `screen.documents_load`; in `run`: the «Документы» tab gets a «Обновить» button and a read-only `gr.Dataframe` (headers of contracts/documents-tab.md) filled on page load and on «Обновить», `rows` in `gr.State` next to `selected` (T012); its `select` event sets `selected` (the render block of T012 redraws the fields) and fills a Markdown with `review_line` of the row and, from `document_open`, the page view: the first page, «Документ» of the page view = the id, «Цитата» empty (12b FR-011); a `DocreaderError` of `document_open` (the document was removed) is shown as its text, `selected` is cleared and the list is read again (spec Edge Cases); the question window fields are untouched. Make T013 pass without editing it

**Checkpoint**: MVP готов (US1 + US2); quickstart Б1.

---

## Phase 5: User Story 3 — Сведения о документе (Priority: P2)

**Goal**: сведения как у `show` (файл, страницы по видам, этапы с запусками, копия), свёрнутый список страниц, щелчок по странице открывает её.

**Independent Test**: `tests/unit/test_docview.py` (часть US3), `tests/integration/test_screen_documents.py` (часть US3); quickstart Б2.

- [ ] T015 [US3] [opus] Failing tests (data-model.md «`PageLine`», «`DetailsView`»; FR-010–FR-012; SC-004): in `tests/unit/test_docview.py` — `build_details(show_dict, copy)` gives `lines` equal to the lines of `render_show_text` for the same dict up to and including the stages block (one source of text: shared helpers in `render.py`), `copy` texts of contracts/documents-tab.md for `ok`/`missing`/`changed`, `pages` one `PageLine` per page with `recognition` equal to what `show` prints for that page (the shared helper of `render.py`) or «»; in `tests/integration/test_screen_documents.py` — on a scan document recognised from the recordings (`use_engine`, as `test_pageview.py`) `screen.document_open(...).details` equals `docview.build_details(show_document, copy_state)` and its lines equal `docreader show D-…` output lines (SC-004); `screen.page_open_number(settings, PORT, "D-0001", 2, None)` shows page 2; a removed copy → `copy` says so and the rest is shown; `GET /config` has «Сведения о документе»
- [ ] T016 [US3] [sonnet] `docview.PageLine`, `DetailsView`, `build_details` (lines from helpers extracted from `render_show_text`, which keeps its output), `DocumentArea.details` filled by `document_open` from `registry.show_document` and `pageview.copy_state`, `screen.page_open_number`; in `run`: `gr.Accordion("Сведения о документе", open=False)` with the lines and the copy state, an inner `gr.Accordion(f"Страницы ({n})", open=False)` with a read-only `gr.Dataframe` of `PageLine`s whose `select` opens that page in the page view («Документ» = the id, «Цитата» empty). Make T015 pass without editing it

**Checkpoint**: сведения о документе; quickstart Б2.

---

## Phase 6: User Story 4 — Отбор в списке (Priority: P3)

**Goal**: часть ID, имени файла, номера или стороны сужает список.

**Independent Test**: `tests/unit/test_docview.py` (часть US4); quickstart Б3.

- [ ] T017 [US4] [opus] Failing tests in `tests/unit/test_docview.py` (research R-6; FR-008): `filter_rows(rows, text)` — case-insensitive substring in the whole row text as `table_cells` shows it (clarification 2026-12-01, U1): id, name, number, customer, contractor with their status marks, and the stage words; «требует просмотра» keeps exactly the rows with such a mark or stage, «ошибка» the rows with a failed stage; «» and spaces → all rows; nothing found → empty tuple; order kept
- [ ] T018 [US4] [sonnet] `docview.filter_rows`; in `run`: «Отбор» `gr.Textbox` above the list, `.change` filters the `rows` state into the `gr.Dataframe` without reading the database; «Ничего не найдено по «…».» when empty. Make T017 pass without editing it

**Checkpoint**: все истории работают.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [ ] T019 [P] [sonnet] Docs: `README.md` — the «Документы» tab of `docreader ui` (12d) and the new lines of `fields` (statuses, decisions) and `show` (runs); screen line «…, вопросы и ответы (12c), документы и поля (12d), области — 12e–12g»; `CLAUDE.md` «Commands» — the `ui` paragraph: the «Документы» tab shows file names, values and quotes of contracts, so with real contracts it is never sent or screenshotted to the agent; the `fields` paragraph: output now has statuses and decisions (still contract text, never sent for real contracts); `docs/tech-context.md` row «Экран для аналитика» — 12d done
- [ ] T020 [opus] Run quickstart А1–А2 on this server (throwaway data dir, `docreader_demo`, `DOCREADER_FORBID_MODELS=1`), fix what fails test-first; record the results in `specs/016-documents-and-fields/quickstart.md` «Итоги А»; `scripts/check.sh` and `docker compose run --rm tests` pass
- [ ] T021 [analyst] Quickstart Б1–Б4 on the Mac (commands with the env inline, not `drb`, for Б1–Б3); the agent records the answers in `quickstart.md` «Итоги Б» and in `docs/tech-context.md`

---

## Dependencies & Execution Order

- T001 → Phase 2 (T002 ∥ T004 ∥ T006 ∥ T008; T003 after T002; T005 after T004; T007 after T006; T009 after T008) → US1 (T010 after T003; T011 after T003, T005, T009, T010; T012 after T010, T011) → US2 (T013 → T014) → US3 (T015 → T016) → US4 (T017 → T018) → T019 ∥ T020 → T021.
- T003 and T005 both edit `render.py`; T012, T014, T016, T018 all edit `screen.py`; T010, T013, T015, T017 all edit `tests/unit/test_docview.py` and `docview.py`: no `[P]` among them.
- Opus test tasks (T002, T004, T006, T008, T011, T013, T015, T017) run before their Sonnet tasks and must fail for the expected reason.

## Parallel Example: Phase 2

```text
T002 [opus] statuses ∥ T004 [opus] show runs ∥ T006 [opus] fresh checks ∥ T008 [opus] copy state
then: T003 [sonnet] → T005 [sonnet] (render.py in order) ∥ T007 [sonnet] ∥ T009 [sonnet]
```

## Implementation Strategy

1. MVP: Phase 1–4 (T001–T014) — таблица полей с переходом к цитате и список; Б1 на Mac.
2. Затем US3 (T015–T016) и US4 (T017–T018).
3. Документация и quickstart (T019–T021).
