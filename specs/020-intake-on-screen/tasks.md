---
description: "Task list for feature 12g (branch 020): intake and processing on the screen"
---

# Tasks: Приём и обработка договоров с экрана

**Input**: Design documents from `specs/020-intake-on-screen/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/intake-window.md](contracts/intake-window.md),
[quickstart.md](quickstart.md)

**Tests**: требуются — plan.md «Testing», SC-002, SC-003; CLAUDE.md (test-first). Тесты
пишутся до кода и должны падать до реализации по ожидаемой причине.

**Organization**: фазы по историям spec.md — US1 (принять и обработать папку, P1), US2
(остановка и продолжение, P1), US3 (нет нужной службы, P1), US4 (отдельные файлы и
дообработка, P2). Остановка в функции обработки и задание в потоке, на которых стоят все
истории, — Phase 2. MVP — Phase 1–3.

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US4)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  `[opus]` — главная сессия сама, тесты и код; `[sonnet]` — `implementer`, тесты к задаче
  пишет главная сессия заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  `[analyst]` — аналитик на Mac.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).

## Phase 1: Setup

- [X] T001 [opus] Confirm the Gradio 6.32.0 behaviour the plan relies on, in a throwaway script under the scratchpad (not in the repo): `gr.File(file_count="directory")` returns the paths of the uploaded copies under `GRADIO_TEMP_DIR` with the original base names (nested folders included); `gr.Timer` ticks with `active=True`; whether files of dot-folders and hidden files of the chosen folder are uploaded (`add` skips dot-folders); what Gradio shows when an upload fails (an interrupted transfer, no space) and whether its text is Russian — if not, add a task (12a FR-012); record the findings in `specs/020-intake-on-screen/research.md` R-3/R-6 if they differ from the plan

---

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T002 [opus] Tests first in `tests/integration/test_process_stop.py` (synthetic folder and fakes of `tests/integration/process_fixtures.py`): `process(..., should_stop=…)` returning True before the N-th document stops after the (N−1)-th — the document N's stage state is unchanged, the stage run is closed (`finished_at` set), the lock is free, `result.outcome is Outcome.INTERRUPTED` and `result.stop_requested`, and `render_process_summary` names the stage where it stopped (US2 scenario 1); True right after intake stops before the first stage; a second `process` without `should_stop` finishes with no new runs of stages already done (SC-003); without `should_stop` events and result are unchanged (existing tests of feature 14 pass)
- [X] T003 [opus] `pipeline.process(..., should_stop: Callable[[], bool] | None = None)`, `StopRequested(KeyboardInterrupt)`, `ProcessResult.stop_requested: bool = False` in `src/docreader/pipeline.py` (research R-2): the check in the `on_document` wrapper before each document and once after intake; `render_process_summary` prints «Остановлено по запросу на этапе «…»» (right after intake — «Остановлено по запросу после приёма») for `stop_requested` in `src/docreader/render.py` (CLI output unchanged otherwise)
- [X] T004 [opus] Tests first in `tests/unit/test_screenjob.py` with a fake process function: `start` runs it in a thread with the request, `snapshot()` shows `running` then `finished` with the result; a second `start` while running is refused with «Обработка уже идёт — дождитесь её окончания или остановите» and changes nothing; `request_stop` sets `stopping` and makes `should_stop()` True; a `UserError` in the thread → `refused` with its text; any other exception → `failed` with the fixed text, without the exception message; the upload copies are deleted after the `IntakeDone` event and in every outcome (also refusal and exception); `stage_version` grows on `IntakeDone`, on `StageFinished` and at the end; on `IntakeDone` the job reads the intake report and keeps `rejected_files` as (file name, reason) pairs — base names only, no temp paths; the connection is closed when the thread ends
- [X] T005 [opus] `src/docreader/screenjob.py`: `JobState`, `JobSnapshot`, `ProcessJob(settings, process_fn=pipeline.process, connect=db.connect)` with `start(request, uploads)`, `request_stop()`, `snapshot()`, `join(timeout)` (data-model.md; research R-1, R-3, R-4); `run_intake` note «загружен с экрана» through `ProcessRequest` (add `note: str | None = None` to `ProcessRequest` and pass it to `intake.run_intake` in `src/docreader/pipeline.py`)

**Checkpoint**: обработка с остановкой и задание в потоке готовы; экран ещё не тронут.

---

## Phase 3: User Story 1 — принять и обработать папку (Priority: P1) 🎯 MVP

**Goal**: вкладка «Приём»: папка → обработка той же функцией, ход и итог на экране, новые договоры доступны.

**Independent Test**: задание на синтетической папке с фейками фичи 14 доводит три документа до конца; результат совпадает с `process`.

- [X] T006 [P] [US1] [opus] Tests first in `tests/unit/test_processview.py`: `build_job_view` for each `JobState` — status line words of data-model.md «JobView»; `progress` = the last ≤ 20 lines of `render.render_process_progress` over the events (the same words); `summary` = `render.render_process_summary(result)`; `running` True only for `running`/`stopping`; `rejected` = one line «имя файла — причина» per rejected file; no temp-copy path and no name of an accepted file in any field
- [X] T007 [P] [US1] [opus] Tests first in `tests/integration/test_screenjob.py` (synthetic folder and fakes of `process_fixtures.py`): `ProcessJob` on the folder's files copied into the screen temp folder → `finished`, three documents with the same stage states, reasons and field values as `process` on the same files in another fresh database (SC-002; `source_path` and the intake note excluded); no copies left in the temp folder; the registry names are the original file names; the intake note is «загружен с экрана». Fix in `src/docreader/screenjob.py` what fails
- [X] T008 [US1] [sonnet] `src/docreader/processview.py`: `JobView`, `build_job_view(snapshot)` (data-model.md) — make T006 pass
- [X] T009 [US1] [opus] Tests first in `tests/integration/test_screen_intake.py`, handlers without a browser: the «Приём» tab exists with `id="intake"`; «Принять и обработать» with folder copies starts the job and returns the running view; with nothing chosen — «Выберите папку или PDF-файлы», nothing started; a folder without PDFs → the intake run and report are written, every file rejected with its name and reason under the summary, no stage run (as `add`); the timer handler returns the job view and a new documents list when `stage_version` changed (the taken-in documents are in the 12d list right after intake, before the first stage ends — US1 scenario 1); «Обработать незаконченные» with every stage done → the «Делать нечего…» summary of `process`, no new run records; after the end the new documents are in the 12d list and in `question_ask` scope without a screen restart (FR-012)
- [X] T010 [US1] [sonnet] `src/docreader/screen.py`: the «Приём» tab (`id="intake"`) — «Папка» `gr.File(file_count="directory")`, «Файлы» `gr.File(file_count="multiple", file_types=[".pdf"])`, «Принять и обработать», status/progress/summary, `gr.Timer(2.0)` refreshing the job view and, on a new `stage_version`, the 12d documents list; one `ProcessJob` per screen process; the file inputs cleared after start (contracts/intake-window.md) — make T009 pass

**Checkpoint**: путь «папка → обработка → вопрос» на экране работает (MVP).

---

## Phase 4: User Story 2 — остановка и продолжение (Priority: P1)

**Goal**: «Остановить» после текущего документа, продолжение, вкладка не влияет, вопросы закрыты на время обработки, Ctrl+C.

**Independent Test**: остановить задание посреди извлечения на синтетике и довести до конца повторным запуском без повторной работы.

- [X] T011 [US2] [opus] Tests first, added to `tests/integration/test_screen_intake.py`: «Остановить» while running → view «Останавливается после текущего документа…», then «Остановлено» with the summary; a new start of «Обработать незаконченные» finishes with no new runs of the stages already done (SC-003); while the job runs `question_ask` refuses with «Идёт обработка — вопросы будут доступны после её окончания или остановки» and the questions area is inactive, after the end it is active again (FR-014); a fresh page load during the job shows the same view (FR-009)
- [X] T012 [US2] [opus] The rule «questions closed while processing» in `src/docreader/screenview.py` and `question_ask` in `src/docreader/screen.py` (research R-7); the «Остановить» button and «Обработать незаконченные» in the «Приём» tab; Ctrl+C of `docreader ui` with a running job → `request_stop()`, one terminal line «Обработка останавливается после текущего документа — подождите; повторный Ctrl+C — выйти сразу», wait for the thread (research R-8) — make T011 pass; a unit test of the Ctrl+C path with a fake job in `tests/unit/test_screenjob.py`

---

## Phase 5: User Story 3 — нет нужной службы (Priority: P1)

**Goal**: без нужной службы обработка не начинается; сообщение то же, что у `process`; на сервере разработки — та же остановка.

**Independent Test**: задание при недоступной языковой модели (фейк, бросающий `ModelUnavailable`) и при `DOCREADER_FORBID_MODELS`.

- [X] T013 [US3] [opus] Tests in `tests/integration/test_screenjob.py`: the language model unavailable → `finished` with `Outcome.SERVICES_UNAVAILABLE`, no stage run started, the summary text equals `render_process_summary` of `process` in the same state; with `DOCREADER_FORBID_MODELS=1`, no fakes and a folder without scans (`make_folder(scans=0)`) → intake, reading and parsing done, stopped at extraction with the same text as `docreader process`; the lock held by another connection (a terminal command) → `refused` with `pipeline.BUSY`, copies deleted; while the job runs, `pipeline.process` on another connection raises `UserError(BUSY)` (FR-007, the command during screen processing). Fix in `src/docreader/screenjob.py` what fails

---

## Phase 6: User Story 4 — отдельные файлы и дообработка (Priority: P2)

**Goal**: «Файлы» принимают только выбранные PDF; «ID документов» + «Дообработать».

**Independent Test**: два выбранных PDF из папки из трёх — принимаются только они; ID с невыполненными этапами — дообрабатывается только он.

- [X] T014 [US4] [opus] Tests first, added to `tests/integration/test_screen_intake.py`: two files in «Файлы» → only they are taken in and processed; «ID документов» `D-0002` with pending stages + «Дообработать» → only its stages run; the field is prefilled with the document chosen in «Документы»; an unknown ID → the summary line of `process` for unknown ids; several ids separated by spaces or commas
- [X] T015 [US4] [sonnet] `src/docreader/screen.py`: «ID документов» (prefilled from the 12d selection) and «Дообработать» (`ProcessRequest(ids=…)`), the «Файлы» input wired to the same start — make T014 pass

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T016 [P] [sonnet] Docs: `README.md` — the «Приём» tab (folder or files, processing as `process`, stop after the current document, questions closed while processing); `CLAUDE.md` «Commands» — the `ui` paragraph: since feature 12g the screen takes in and processes contracts through `pipeline.process`, on this server only with a throwaway data dir and `docreader_demo` (stops at the first model stage); the «Приём» tab shows ids, stages, states and reasons and the names of rejected files, so with real contracts it is never sent or screenshotted to the agent (the address line still may be); `docs/tech-context.md` — «Карта фич» row 12g done (plan of feature 12g) and the «Экран для аналитика» row: 12g — the only part of the screen that runs stages
- [X] T017 [opus] Quickstart А1–А2 on this server (throwaway data dir, `docreader_demo`, `DOCREADER_FORBID_MODELS=1`, synthetic contracts without scans from `tests/synthetic/make_pdfs.py`; `/config` and handler calls without a browser), fix what fails test-first; record «Итоги А» in `specs/020-intake-on-screen/quickstart.md`; `scripts/check.sh` and `docker compose run --rm tests` pass
- [ ] T018 [analyst] Quickstart Б1–Б3 on the Mac (with `dm`, not `drb`); the agent records the answers in `quickstart.md` «Итоги Б» and in `docs/tech-context.md`

---

## Dependencies & Execution Order

- T001 → Phase 2 and T010. T002 → T003; T004 → T005; T005 after T003 (`ProcessRequest.note`).
- US1: T006 ∥ T007 after Phase 2; T008 after T006; T009 after T008; T010 after T007, T009.
- US2: T011 after T010; T012 after T011.
- US3: T013 after T007 (the same test file; may run ∥ US2: different files, `screenjob.py` only).
- US4: T014 after T012 (the same test file); T015 after T014.
- Polish: T016 after T015; T017 after T016 and T013; T018 after T017.

## Parallel Example

```text
Phase 2:  T002 → T003   ∥   T004 (unit tests with a fake process function)
US1:      T006 [opus] processview tests  ∥  T007 [opus] screenjob parity tests
US3:      T013 alongside Phase 4 (screenjob.py vs screen.py/screenview.py)
```

## Implementation Strategy

1. Phase 1–2: остановка в функции обработки и задание в потоке; `process` в терминале не меняется.
2. Phase 3 (MVP): вкладка «Приём» с папкой — проверить по quickstart А.
3. Phase 4–6: остановка и вопросы, службы, отдельные файлы и дообработка.
4. Phase 7: документация, quickstart А на сервере, Б — аналитик на Mac.
