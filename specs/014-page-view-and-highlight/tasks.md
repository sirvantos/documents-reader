---
description: "Task list for feature 12b (branch 014): page view with the quote highlighted"
---

# Tasks: Просмотр страницы договора с подсветкой цитаты

**Input**: Design documents from `specs/014-page-view-and-highlight/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/page-view.md](contracts/page-view.md),
[contracts/cli.md](contracts/cli.md), [quickstart.md](quickstart.md)

**Tests**: требуются — plan.md «Testing», SC-002; CLAUDE.md (test-first). Тесты пишутся
до кода и должны падать до реализации по ожидаемой причине.

**Organization**: фазы по историям spec.md — US1 (страница с выделенной цитатой, P1),
US2 (честное сообщение, когда места нет, P1), US3 (листание, P2). Типы `pageview`
и правило `place_quote` — Phase 2: на них стоят все три истории. Запись итога SC-003
(FR-013) — отдельная фаза после историй: она не нужна для работы экрана. MVP — US1 + US2
(минимальная версия файла фичи).

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US3)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  - `[opus]` — главная сессия сама, тесты и код (plan.md «Распределение по моделям»:
    миграция 0009 и `EvalStage.HIGHLIGHT`, правило `place_quote`, защиты приватности
    области — изображения только во временной папке экрана, ничего в журнал, оригинал
    только на чтение);
  - `[sonnet]` — `implementer` на своей модели; тесты к задаче пишет главная сессия
    заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  - `[haiku]` — `implementer` с `model: "haiku"`, тесты и код (перенос константы,
    синтетический генератор, разбор аргументов CLI);
  - `[analyst]` — аналитик на Mac, без агента.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).

## Общие правила для всех задач

- Решения plan.md, research.md (R-1…R-11), data-model.md, contracts/ обязательны.
- Gradio импортирует только `src/docreader/screen.py`; `pageview.py` и
  `highlight_eval.py` Gradio не импортируют (12a, R-10).
- Выделение рисует только `pageimage.render_page` (R-1); второй отрисовки нет.
- Только синтетика (`tests/synthetic/`) и вымышленные образцы; никакого обращения
  к реальной папке данных (CLAUDE.md, принцип I). Моделей нет; распознавание сканов —
  записи `tests/recordings/13-scan-recognition/tesseract/` через фикстуру `use_engine`
  (`tests/conftest.py`, подделки — `tests/fakes/ocr.py`; как в `tests/integration/test_recognize_recorded.py`);
  `DOCREADER_FORBID_MODELS=1` остаётся в фикстурах.
- Просмотр ничего не пишет в базу (12a FR-015): в интеграционных тестах `open_view`
  число строк таблиц до и после одинаково; исходный файл не меняется (FR-009: SHA-256
  и время изменения до и после равны).
- Сообщения — на русском, как в contracts/page-view.md и contracts/cli.md; код,
  идентификаторы, комментарии — на английском.
- Перед `[X]`: `scripts/check.sh` проходит (тесты, ruff, mypy).

---

## Phase 1: Setup

- [X] T001 [haiku] Move `DPI = 110` from `src/docreader/review.py` to `src/docreader/pageimage.py` (research R-1) and import it in `review.py`; no other change; `scripts/check.sh` passes unchanged (the review page tests are the check that the images did not change)

---

## Phase 2: Foundational

- [X] T002 [P] [opus] Failing tests `tests/unit/test_pageview_input.py` (data-model.md `QuoteInput`, `PageRequest`; research R-2; FR-011, FR-012): `parse_quote_input("")` and whitespace → `None`; `"#1234-1302"`, `"# 1234 – 1302"`, `"#1234—1302"` → range `start=1234, end=1302`, `text_sha256=None`, `phrase=None`; `"10-15"` (no `#`) → phrase `"10-15"`; any other text → phrase, stripped at the edges; `"#1302-1234"` and `"#5-5"` → `UserError` «диапазон: начало должно быть меньше конца»; `QuoteInput` with both a range and a phrase, with only one of `start`/`end`, or with `text_sha256` without a range → `ValueError`; a phrase that `textnorm.is_empty_phrase` calls empty → `None`; `PageRequest` strips `document_id`, `page` (the page asked for) and `open_page` (the page shown now) default to `None` and must be ≥ 1 when given, `place` and `part` default to 1 and must be ≥ 1; the module does not import `gradio`
- [X] T003 [sonnet] `QuoteInput`, `PageRequest`, `Note`, `Placement`, `PageView` (frozen dataclasses, fields as in data-model.md) and `parse_quote_input` in `src/docreader/pageview.py`. Make T002 pass without editing it
- [X] T004 [opus] Rule `place_quote` with tests first in `tests/unit/test_pageview_place.py` (research R-3, R-4; FR-002, FR-004, FR-005; a decision rule — critical): a pure function over the places of the quote (list of `[start, end)`), the `text_span` rows of the document as `(start, end_, page, line_index)`, the line numbers present in `page_text.lines` per page (`dict[int, set[int]]`; a page missing from the dict has no `page_text`), the clean text, the chosen `place`, the page asked for explicitly (`page`, or `None`) and the page shown now (`open_page`, or `None`); returns `Placement` with `page` — the page to show: the explicit `page` when given, else the start page of the chosen part, else (no lines at all) `open_page` or 1. The lines of a place follow the overlap rule of `pageimage.quote_lines` (`start < end AND end_ > start`). Cases, each a test on hand-built spans: one place on one page → `parts == (p,)`, `lines[p]` exactly the spanned lines, no notes; a range across two pages → `parts == (p, p+1)`, lines of both; lines of the place interrupted by a line not in the quote → only the quote's lines (the interrupting index absent); (а) no places → `places == 0`, no lines, note `not_found`, `page` = `open_page` or 1; (б) three places, `place=2` → lines of the second place only, `places == 3`, note `several_places` «Цитата найдена в 3 местах; показано место 2.»; `place` > `places` → `UserError`; (в) a non-space character of the range covered by no span → lines that exist are kept, note `partly_unmarked`; a span whose `line_index` is absent from that page's `page_text` lines → that line dropped, note `partly_unmarked`; whitespace not covered by spans does not count; a range covering no span at all → no lines, note `partly_unmarked`, `page` = `open_page` or 1; (г) the page to show (the explicit `page` when paging, with or without a quote, or the page of (а)) has no `page_text` or an empty line set → no lines on it, note `no_lines` with «страница не прочитана» or «на странице нет распознанного текста» respectively; a range beyond the text (`end > len(text)`) → `UserError`. Message texts exactly as contracts/page-view.md. Code in `src/docreader/pageview.py`
- [X] T005 [P] [haiku] Synthetic generator case in `tests/synthetic/make_pdfs.py` with its test in `tests/unit/test_make_pdfs.py` (new file; research R-4): `make_contract_interrupted_ru(path)` — a one-page Russian contract whose clause text runs over three lines with a short line of another column (abstract text, e.g. «Стр. 1») placed between the first and second line in reading order; it returns the path and the test reads it with the existing reading code and checks that the interrupting line sits between the clause lines in `page_text.lines`. No real text, names or numbers

**Checkpoint**: вход области разбирается, правило «что выделять и что сказать» проверено на чистых данных.

---

## Phase 3: User Story 1 — Страница с выделенной цитатой (Priority: P1) 🎯 MVP

**Goal**: по документу и цитате (диапазоном или текстом) показана страница начала цитаты, выделены ровно её строки — на текстовых страницах, на сканах, на двух страницах и при несмежных строках.

**Independent Test**: `tests/integration/test_pageview.py` (часть US1); quickstart Б1.

- [X] T006 [P] [US1] [opus] Failing tests `tests/unit/test_pageimage_turn.py` (research R-6): `render_page(pdf, page, rotation, boxes, path, dpi=DPI, turn=t)` on a one-page synthetic PDF with one known box: `turn=0` gives the same PNG bytes and returned boxes as before the change; `turn=90` — the image width and height swap and the returned pixel box is the `turn=0` box turned 90° clockwise about the image (exact formula in the test); `turn=180` — size unchanged, box mirrored in both axes; `turn=270`; an unknown `turn` → `ValueError`
- [X] T007 [US1] [sonnet] Parameter `turn: int = 0` of `render_page` in `src/docreader/pageimage.py`: after drawing, the image and the returned boxes are turned clockwise by `turn`; the review pages (`review.py`) keep calling it without `turn`. Make T006 pass without editing it
- [X] T008 [P] [US1] [opus] Failing integration tests `tests/integration/test_pageview.py`, part US1 (contracts/page-view.md; data-model.md `PageView`; research R-1, R-2, R-4, R-5; FR-001–FR-003, FR-005, FR-007, FR-009, FR-010, FR-012; SC-002): synthetic documents added with `docreader add` and read (`make_contract_ru(pages=3)`; `make_contract_interrupted_ru` of T005; scans `rotated_90`, `rotated_180`, `page_rotate_90` of `tests/synthetic/make_scans.py`, recognised with `use_engine` from the recordings, then read). `open_view(conn, settings, PageRequest(...), image_dir=tmp)`: a range taken from `text_span` of a known clause → `page` is its start page, `highlighted` equals the `line_index` values of `text_span` rows overlapping the range on that page, `image` is a PNG inside `image_dir`; the same quote given as text (taken from `document_text.text[start:end]`) → the same page and lines; a range across pages 1–2 → `parts == 2`, `part == 1`; `part=2` → page 2 with its lines; the interrupted clause → the interrupting line not highlighted; on each scan the highlighted pixel boxes (from `render_page`'s return, exposed by the view for tests) cover the truth boxes of the quoted lines from `tests/synthetic/out/scan_*.truth.json` after turning (IoU ≥ 0.5 per line), and the PNG is upright (its width < height for these portrait pages); `pageimage.quote_lines` and `line_boxes` are the functions called (patch-spy), not a copy, and for every whole quote of this part `highlighted` equals `quote_lines(conn, doc, start, end)[page]` (one overlap rule, FR-010); exactly one `render_page` call per `open_view`; a repeated identical request reuses the PNG (no second call); no rows changed in any table; the original's SHA-256 and mtime unchanged
- [X] T009 [US1] [sonnet] `open_view` in `src/docreader/pageview.py`, path of US1 (research R-1, R-2, R-4, R-5, R-6): reads `document`, `document_text`, `text_span`, `page_text`, `page_recognition.turn`; a phrase goes through `textnorm.locate`; calls `place_quote` of T004; renders only the shown page with `quote_lines`/`line_boxes`/`render_page(..., dpi=DPI, turn=turn)` into `image_dir`, file name `<doc>-p<page>-<sha256 of (text_sha256, lines, turn)[:12]>.png`, reused when present; the PDF is opened with `pdfpages.open_pdf` for one render and closed; every pdfium call under one module-level `threading.Lock`. Make T008 pass without editing it
- [X] T022 [US1] [opus] Found by T008 (analyst's decision 2026-11-29: fix here): reading ignored `page_recognition.turn`, so the recognised lines of a scan turned by 90° were grouped side by side into one `page_text` line (synthetic `rotated_90`: 8 recognised lines → 1). Failing tests first: `tests/unit/test_recognized_layout.py` (boxes stored as recognition stores them via `ocr.image_box_to_pdf` for turns 90 and 270 → three lines in order, PDF boxes unchanged; `turn=0` equals the old layout) and `tests/integration/test_recognize_recorded.py::test_page_turned_90_is_read_line_by_line` (the `rotated_90` recording read back line by line, character accuracy ≥ 0.9)
- [X] T023 [US1] [opus] Fix: `pagetext.lines_from_recognized(..., turn=0)` groups and orders lines on the upright page (`(rotation + turn) % 360`), `reading` passes `page_recognition.turn` (`StoredRecognition.turn`). On the Mac: documents with pages turned by 90° or 270° need `docreader read ID…` (their ids) and then `extract`/`parse`/`index` again (their stored text changes)
- Known defect, deferred by the analyst (2026-11-29), not a task of this feature: the recording of the synthetic scan `page_rotate_90` (page with /Rotate 90) gives no recognised lines; `test_pageview.py::test_scan_lines_are_highlighted_upright[page_rotate_90]` is a strict xfail with that reason and flips when the defect is fixed
- [X] T024 [US2] [opus] Found in quickstart Б1 (analyst's decision 2026-11-30): a phrase typed in another case was not found. Tests first in `tests/integration/test_pageview.py` (upper/lower-case phrase → same page and lines, first note `case_ignored` «Цитата найдена без учёта регистра.»; the exact form wins when it is found), then `_locate_ignoring_case` in `src/docreader/pageview.py` as a fallback after `textnorm.locate` finds nothing; offsets are used only when lower case keeps the text length. The quote check of features 05 and 09 is unchanged
- [X] T010 [P] [US1] [opus] Privacy guards and the screen area with tests first in `tests/integration/test_screen_page_view.py` (contracts/page-view.md «Область на экране»; 12a FR-011, FR-015; plan.md «Распределение по моделям»): the area handler of `screen.py`, called directly like the page-load handler in `tests/integration/test_ui_cli.py`, with document and quote of T008 returns an image path inside `screen_temp_dir(settings, port) / "pages"` and the notes text; the «Показать» handler with a quote sends `page=None` and the page shown now as `open_page` (a phrase absent from the text typed while page 2 is shown keeps page 2, FR-004 а); the «Следующая часть» handler on the two-page quote of T008 shows part 2 and returns to part 1 after the last (FR-005); nothing is written to stdout or stderr and no log record above DEBUG holds a document id or contract text (capture `caplog` and `capsys`); the image folder is emptied by the existing start/stop clearing of 12a; `GET /` of a running screen (as in `test_ui_cli.py`) holds the labels «Документ», «Цитата», «Страница», «Показать»; `pageview` and `highlight_eval` do not import `gradio` (`sys.modules`). Code in `src/docreader/screen.py`: the right column gets `gr.Textbox` «Документ», `gr.Textbox` «Цитата», `gr.Number` «Страница», buttons «Показать», «◀», «▶», «Следующая часть» (visible only when `parts > 1`), `gr.Image` (type `filepath`), `gr.Markdown` for notes and «страница N из M», the last request in `gr.State`; Enter in the three fields does the same as «Показать» (contracts/page-view.md); handlers only call `pageview.open_view` and draw its result; a `DocreaderError` becomes a note, no traceback (12a FR-012)

**Checkpoint**: MVP-часть 1 — цитата открывается на странице с выделением; quickstart Б1.

---

## Phase 4: User Story 2 — Честное сообщение, когда места цитаты нет (Priority: P1)

**Goal**: четыре правила FR-004 и особые случаи документа, файла и устаревшей цитаты дают страницу без догадок и сообщение с причиной.

**Independent Test**: `tests/integration/test_pageview.py` (часть US2); quickstart Б2.

- [X] T011 [US2] [opus] Failing integration tests in `tests/integration/test_pageview.py`, part US2 (contracts/page-view.md «Тексты сообщений»; research R-3, R-7, R-8; FR-004, FR-008; spec Edge Cases): on the read synthetic documents of T008 — a phrase absent from the text → `not_found`, no lines, `page` equals `PageRequest.open_page` (1 when it is `None`); a phrase that occurs in at least two places (chosen in the test by counting `textnorm.locate` results over the document text) → `several_places`, `places ≥ 2`, `place=2` highlights the second place; a `text_span` row of the quoted range deleted in the test database → `partly_unmarked`, the remaining lines highlighted; a mixed document (`make_mixed`) read without recognition, a phrase from its text page and `PageRequest(page=<its image page>)` → that page shown, no lines, note `no_lines` «на странице нет распознанного текста»; a document added and not read → page 1 shown, `not_read`, no lines; the same document with a phrase or a range → still only `not_read` (no `not_found`, no `no_lines`, no `UserError`: spec Edge Cases «документ не прочитан»); a range with `text_sha256` of a different text → `stale`, highlight by the current lines; such a range ending beyond the current text → `stale`, no lines, `page` = `open_page` or 1, not a `UserError` (spec Edge Cases: the page is shown); unknown `D-9999` → `document_missing`, `image is None`; original removed from `originals/` → `file_missing`, `image is None`; original with one byte appended → `file_changed`, `image is None`; the hash of the original is computed once for repeated requests on an unchanged file (patch-spy `hashlib.sha256` or the module's hash helper) and again after its mtime changes; `page=0` and `page=page_count+1` → `page_out_of_range`, `page` equals `open_page` (1 when it is `None`, as in rule (а)); in `tests/integration/test_screen_page_view.py` — the «Следующее место» handler on the phrase with several places shows place 2 with `part` back to 1 and returns to place 1 after the last (FR-004 б); no rows changed in any table
- [X] T012 [US2] [sonnet] Notes of US2 in `open_view` (`src/docreader/pageview.py`): checks in the order of research R-7 (document → file present → SHA-256 with an in-process cache keyed by path, size and mtime), `not_read`, `stale` (R-8), `page_out_of_range`; in `src/docreader/screen.py` the button «Следующее место» (visible only when `places > 1`) sends `place + 1` (back to 1 after the last) with `part = 1`; an unread document gives only `not_read`; a stale range beyond the current text gives `stale` without lines. Make T011 pass without editing it; T008 and T010 still pass

**Checkpoint**: MVP готов (минимальная версия и все особые случаи); quickstart Б1–Б2.

---

## Phase 5: User Story 3 — Листание договора (Priority: P2)

**Goal**: документ без цитаты открывается на первой странице с общим числом страниц; следующая, предыдущая, по номеру; готовится только открываемая страница.

**Independent Test**: `tests/integration/test_pageview.py` (часть US3); quickstart Б3.

- [X] T013 [US3] [opus] Failing tests (FR-006, FR-007; spec US3): in `tests/integration/test_pageview.py` — `PageRequest(document_id=…)` without quote and page → `page == 1`, `page_count` equals `document.page_count`, no lines, no notes; without a quote on the image page of a `make_mixed` document read without recognition → no lines, note `no_lines` «на странице нет распознанного текста» (spec clarification U1); `page=3` → page 3; with a quote and `page` set to a page that holds lines of the quote → those lines highlighted; set to a page without them → no lines and no note; a 12-page synthetic document (`make_digital(pages=12)`: `make_contract_ru` has only 3 pages) paged 1 → 12 → exactly 12 `render_page` calls, one per page, never a call for a page not requested; the same test prints the total `open_view` time, no threshold (research R-11); in `tests/integration/test_screen_page_view.py` — the «▶» and «◀» handlers move by one page and stop at 1 and `page_count` with the `page_out_of_range` note; the «Страница» field jumps to the entered number; the notes line shows «страница N из M»
- [X] T014 [US3] [sonnet] Paging in `open_view` (`src/docreader/pageview.py`: a quote and an explicit `page` keep the quote's lines for that page) and the «◀», «▶», «Страница» handlers in `src/docreader/screen.py`. Make T013 pass without editing it; T008, T010, T011 still pass

**Checkpoint**: все три истории работают; quickstart Б1–Б3.

---

## Phase 6: Запись итога SC-003 (FR-013)

**Goal**: аналитик выбирает 30 цитат значений полей, отмечает их на экране и записывает долю верных в таблицу результатов этапом `highlight`.

**Independent Test**: `tests/integration/test_migration_0009.py`, `tests/integration/test_highlight_eval.py`; quickstart А1, А2, Б4.

- [X] T015 [opus] Migration `src/docreader/migrations/0009_highlight.sql` and `EvalStage.HIGHLIGHT = "highlight"` in `src/docreader/outcomes.py` with tests first in `tests/integration/test_migration_0009.py` (data-model.md «Миграция»; research R-9; critical): after migrating, `eval_result.stage` accepts `'highlight'` and still accepts all of `'fields', 'rules', 'search_plain', 'search_rerank', 'gold_blind', 'checks'`; an unknown stage is still rejected; records written before the migration are intact; `eval_case.outcome` constraint unchanged; `docreader migrate` twice — the second run applies nothing; follow the layout of `tests/integration/test_migration_0008.py`
- [X] T016 [P] [opus] Failing integration tests `tests/integration/test_highlight_eval.py` (contracts/cli.md; data-model.md «Файл отметок»; research R-9): with `field_value` rows inserted by the test on read synthetic documents (found values with `quote_start`/`quote_end` from real `text_span` ranges and `source_text_sha256` equal to the current text; some not-found rows; some with a different `source_text_sha256`) — `pick(conn, settings, count=N, seed=S)` writes `eval/highlight-<YYYYMMDD-HHMMSS>.csv` inside the data dir, UTF-8 with BOM, `;`, columns `n;document;field;quote;text_sha256;mark`, `quote` is `#start-end`, `text_sha256` its first 16 characters, `mark` empty; only found values with the current text; at most one row per (document, field); the same seed gives the same rows; fewer candidates than N → all of them and a «Выбрано цитат: K из K» line; no candidates → `UserError` «Нет найденных значений полей: сначала `docreader extract`»; the file holds no contract text (no substring of `document_text.text` longer than 20 characters). `load(conn, settings, path, label)` with marks `верно`/`неверно`/empty → one `eval_result` row of stage `highlight`, `eval_case` rows with outcomes `correct`/`wrong`/`unlabeled`, `case_key` `<document>/<field>`, `gold_sha` the first 16 characters of the SHA-256 of the CSV row, `metrics.overall.counts` equal to the recount (as `evaluation._check_sums`), the share of correct among marked; printed line exactly as contracts/cli.md; fewer than 30 marked → the «Замечание: для SC-003…» line and the record still written; errors with no record written: missing file, missing column, unknown mark (with row number), repeated (document, field), a row whose `text_sha256` no longer matches the current text (with row number), a row whose document is not in the registry (with row number); `docreader eval results` shows the record with the stage word «выделение» and the headline «верно 28/30 (93%)» (correct among marked), `docreader eval show N` lists its cases, `docreader eval compare` of two `highlight` records works
- [X] T017 [sonnet] `pick` and `load` in `src/docreader/highlight_eval.py` using `evaluation.write_record` (no SQL of its own for `eval_result`/`eval_case`) and `EvalStage.HIGHLIGHT`; the stage word and the headline of a `highlight` record in `src/docreader/render.py` (`_STAGE_WORDS`, `_headline`). Make T016 pass without editing it
- [X] T018 [haiku] Subcommands `eval highlight pick [--count N] [--seed S]` and `eval highlight load FILE [--label L]` in `src/docreader/cli.py` (contracts/cli.md: `--count` default 30, must be ≥ 1; seed printed when not given; exit codes 0/1/2) calling `highlight_eval.pick`/`load`, with argument tests in `tests/integration/test_highlight_eval.py` (new test functions only; T016's tests are not edited)

**Checkpoint**: запись этапа `highlight` работает; quickstart А1–А2.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T019 [P] [sonnet] Docs: in `README.md` — the page view area of `docreader ui` and the commands `eval highlight pick|load`; in `CLAUDE.md` «Commands» — `eval highlight pick|load` (terminal output — numbers, ids, field names, paths — may be sent to the agent; the marks file never), and in the `docreader ui` paragraph that the page view shows contract pages, so with real contracts it is never sent or screenshotted; in `docs/tech-context.md` — the results table stage `highlight` where the stages are listed, and the screen row «Экран для аналитика»: area 12b done; the README line about the screen changed to «веб-экран: каркас (12a), просмотр страницы (12b), области — 12c–12g»
- [X] T020 [opus] Run quickstart А1–А3 on this server (throwaway data dir, `docreader_demo`, `DOCREADER_FORBID_MODELS=1`), fix what fails test-first; record the results (да/нет per item) in `specs/014-page-view-and-highlight/quickstart.md`, section «Итоги А»; `scripts/check.sh` and `docker compose run --rm tests` pass
- [ ] T021 [analyst] Quickstart Б1–Б4 on the Mac; the agent records the answers (да/нет, time Б1, share and record number of Б4 from the `eval highlight load` line) in `specs/014-page-view-and-highlight/quickstart.md` «Итоги Б» and in `docs/tech-context.md`, row «Экран для аналитика»

---

## Dependencies & Execution Order

- T001 → Phase 2 (T002 ∥ T005; T003 after T002; T004 after T003 — it returns the `Placement` of T003 and writes the same `pageview.py`) → US1 (T006 ∥ T008 ∥ T010-tests; T007 after T006; T009 after T003, T004, T007, T008; T010 code after T009) → US2 (T011 → T012) → US3 (T013 → T014) → Phase 6 (T015 → T016 → T017 → T018; may start after Phase 2, in parallel with US1–US3) → T019 ∥ T020 → T021.
- `place_quote` (T004) and the types (T003) block every story; the screen area (T010) blocks the screen parts of T012 and T014.
- T008, T011 and T013 write the same `tests/integration/test_pageview.py` (T010, T011, T013 — `test_screen_page_view.py`): `[P]` here means parallel with Phase 6, not with each other.
- Opus test tasks (T002, T006, T008, T011, T013, T016) run before their Sonnet implementation tasks and must fail for the expected reason.

## Parallel Example: User Story 1

```text
T006 [opus] tests/unit/test_pageimage_turn.py   ∥   T008 [opus] tests/integration/test_pageview.py (US1)
then: T007 [sonnet] render_page(turn)   →   T009 [sonnet] open_view   →   T010 [opus] screen area
```

## Parallel Example: Phase 6 alongside the stories

```text
after Phase 2:   US1 … US3 (T006–T014)   ∥   T015 [opus] migration 0009 → T016 [opus] tests → T017 [sonnet] → T018 [haiku]
```

## Implementation Strategy

1. MVP: Phase 1–4 (T001–T012) — цитата на странице с выделением и честные сообщения; проверка Б1–Б2 на Mac.
2. Затем US3 (T013–T014): листание.
3. Запись итога SC-003 (T015–T018), документация и quickstart (T019–T021); Б4 на реальных договорах.
