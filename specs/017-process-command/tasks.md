---
description: "Task list for feature 14 (branch 017): one processing command"
---

# Tasks: Одна команда обработки

**Input**: Design documents from `specs/017-process-command/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/process-cli.md](contracts/process-cli.md),
[quickstart.md](quickstart.md)

**Tests**: требуются — plan.md «Testing», SC-002, SC-003; CLAUDE.md (test-first). Тесты
пишутся до кода и должны падать до реализации по ожидаемой причине.

**Organization**: фазы по историям spec.md — US1 (новая папка, P1), US2 (продолжение
после остановки, P1), US3 (нет нужной службы, P1), US4 (выбранные документы, P2).
Параметры функций этапов, `ModelsForbidden` и чистые правила `pipeline` — Phase 2.
MVP — US1 + US2 + US3 (минимальная версия исходного описания).

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US4)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  `[opus]` — главная сессия сама, тесты и код; `[sonnet]` — `implementer`, тесты к задаче
  пишет главная сессия заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  `[haiku]` — `implementer` с `model: "haiku"`, тесты и код; `[analyst]` — аналитик на Mac.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).

## Общие правила для всех задач

- Решения plan.md, research.md (R-1…R-14), data-model.md, contracts/ обязательны.
- Своей логики этапов у `pipeline.py` нет: только вызовы `intake.run_intake`,
  `recognition.recognize_documents`, `reading.read_documents`, `parsing.parse_documents`,
  `extraction.extract_documents`, `checks.run_checks`, `indexing.index_documents` с `only`
  и `on_document` (R-1, R-2); `seqs`/`all_documents` она не передаёт. Состояния и этапы —
  из `docreader.stages`, строк `'pending'` и т. п. нет.
- Поведение отдельных команд не меняется: все существующие тесты проходят без правок.
- Только синтетика; моделей нет: движок — `use_engine` (`tests/fakes/ocr.py`), языковая
  модель — `use_model(ScriptedModel(...))`, модель поиска — `use_embedder(HashEmbedder()
  | DownEmbedder() | FailingEmbedder(...))`; `DOCREADER_FORBID_MODELS=1` остаётся
  в фикстурах.
- Вывод `process` (текст и `--json`) — без имён файлов и текста договоров (R-11).
- События и итог — `dataclass` (tech-context «Результаты между модулями»); `except
  Exception` в `pipeline.py` нет.
- Сообщения — на русском, как в contracts/process-cli.md; код, идентификаторы,
  комментарии — на английском.
- Перед `[X]`: `scripts/check.sh` проходит (тесты, ruff, mypy).

---

## Phase 1: Setup

- [ ] T001 [haiku] Test helper `tests/integration/process_fixtures.py`: `make_folder(tmp_path, scans=1, digital=2, names=None) -> Path` writes synthetic contracts from the generators of `tests/synthetic/` (Russian text contracts of `make_pdfs.py` as used by the feature 05 tests in `tests/integration/extraction_fixtures.py`; a scan from `make_scans.py` as in `tests/integration/test_recognize.py`) into one folder, optional file names given by the test; `install_fakes(use_engine, use_model, use_embedder, documents: int) -> Fakes` installs a recorded or scripted engine for the scan pages (as `test_recognize.py`), a `ScriptedModel` with one valid extraction answer per document (`extraction_fixtures.answer()`), and a `HashEmbedder`; returns the fakes so a test can append failures. A test in `tests/integration/test_process_fixtures.py` builds the folder, runs `docreader add`, `recognize`, `read`, `parse`, `extract`, `check`, `index` with the fakes and asserts every stage of every document is `done` or `needs_review`. No real text, names or numbers

---

## Phase 2: Foundational

- [ ] T002 [P] [opus] `guards.ModelsForbidden(EnvironmentProblem)` in `src/docreader/guards.py` (data-model.md: «текст и код 2 прежние»), raised instead of the plain `EnvironmentProblem` by the forbid checks of `ocr_engines.load_engine`, `llm.load_client`, `embedding.load_embedder`; tests first: extend `tests/unit/test_llm_guard.py`, `tests/unit/test_embedding_guard.py`, `tests/unit/test_ocr_engines_guard.py` — with the variable set each loader raises `ModelsForbidden` (an `EnvironmentProblem`, exit code 2, same message); other `EnvironmentProblem`s (non-local address, no engine chosen) are not `ModelsForbidden`. Critical: the guard that keeps models off this server
- [ ] T003 [P] [opus] Failing tests `tests/integration/test_stage_only.py` (research R-2, R-10, R-12; data-model.md «Изменения функций этапов»): for each of the six stage functions — on three synthetic documents (T001) where the stage has work for all three, `only={"D-0001","D-0003"}` processes exactly those two (stage rows, results, `run` count +1), the third is untouched; `only` never adds a document the default selection would not take (a document whose stage is `done` stays without a new result; for `run_checks` a fresh check stays; for `index_documents` a document whose passages come from another parse run is taken, as by default); `only=set()` → no run, empty result; `only` together with `seqs`/`ids` or `all_documents` → `ValueError`; `on_document` is called once per chosen document, in order, with `(id, number from 1, total)`, before the document is written; `run_checks(..., label="x")` writes the label to its `run` row and `docreader check` output is unchanged
- [ ] T004 [sonnet] `only` and `on_document` in `recognition.recognize_documents`, `reading.read_documents`, `parsing.parse_documents`, `extraction.extract_documents`, `checks.run_checks`, `indexing.index_documents` (filter the default selection by `only`, call `on_document` in the document loop), `label` in `run_checks`; files `src/docreader/recognition.py`, `reading.py`, `parsing.py`, `extraction.py`, `checks.py`, `indexing.py`. Make T003 pass without editing it; all existing tests still pass
- [ ] T005 [P] [opus] Pure rules of `src/docreader/pipeline.py` with tests first in `tests/unit/test_pipeline_rules.py` (research R-3, R-4, R-6, R-9; data-model.md «Правило допуска», `exit_code`; critical: decision rules): `admitted(stage, states)` — documents whose every earlier stage is `done`/`needs_review` (first stage: all); `blocked_reason(stage, states)` — «не выполнен этап «<имя>»» naming the first earlier stage not done (stage names as `show` prints them: `render.stage_name`, i.e. «Структура», «Индексация» — no second name table); `split_arguments(items, exists)` — an existing path is a path, else `D-0001` form is an id, else `UserError` «Путь не найден: <аргумент> — укажите файл, папку или идентификатор вида D-0001»; `scope(request, intake_ids, known_ids)` — `None` (whole registry) only when the request has no paths and no ids; arguments that give no documents (empty folder, all files rejected, only unknown ids) → an empty set, never `None` (research R-6); `needed_services(candidates)` — recognition → «движок распознавания» only with a scan page without result, extraction → «языковая модель», indexing → «модель поиска», reading/structure/checks → none; `exit_code(result)` — `interrupted` 130 > `services_unavailable`/`stopped` 2 > unknown ids 1 > 0; `ProcessRequest`, `ServiceProblem`, the event dataclasses and `ProcessResult` exactly as data-model.md

**Checkpoint**: этапы умеют сужать свой выбор; правила `pipeline` проверены отдельно.

---

## Phase 3: User Story 1 — Обработка новой папки (Priority: P1) 🎯 MVP

**Goal**: одна команда принимает папку и проводит документы через все этапы этап за этапом, показывая ход и печатая сводку.

**Independent Test**: `tests/integration/test_process.py` (часть US1), `tests/integration/test_process_parity.py`; quickstart Б1–Б2.

- [ ] T006 [P] [US1] [opus] Failing unit tests `tests/unit/test_render_process.py` (contracts/process-cli.md «Текстовый вывод», «`--json`»; FR-007–FR-009): on `ProcessResult`s and events built in the test — `render_process_progress(event)` lines «Приём: добавлено N, уже было N, отклонено N», «Службы: … — доступны», «[k/6] <Этап>: N документов», «[k/6] <Этап>: D-0002 (2 из 5)»; `render_process_summary(result)` — header with runs, document count and time, one row per document with the six stage words (header as the `list` columns: «Распозн.», «Чтение», «Структура», «Извлеч.», «Проверки», «Индекс.»; «готово», «просм.», «ошибка», «ожидает» — the state after the command; «—» for a `pending` cell with `blocked` set — the document was not admitted; «ожидает» for a `pending` cell the command did not reach), «Причины:» with one line per reason, «Отклонено при приёме: <причина> — N (отчёт: <путь>)», the special lines of the contract (nothing to do, services unavailable, stopped, unknown id); `process_event_json(event)` — one JSON object per line with key `event` (`intake_done`, `services_checked`, `stage_started`, `document_started`, `stage_finished`, `summary`), states and stages as `State`/`Stage` values; a result whose intake report lists files named «Договор_Ромашка_2024.pdf» → neither text nor JSON contains any file name; a result whose `(reading, failed)`, `(recognition, failed)` and `(recognition, needs_review)` cells carry a stored reason with a recognisable string → text and JSON show the fixed texts of research R-11 («ошибка чтения — подробности: docreader show D-…» etc.) and not that string, while the reasons of other stages are printed as stored
- [ ] T007 [US1] [opus] `pipeline.process(conn, settings, request, on_event=None) -> ProcessResult` in `src/docreader/pipeline.py` with failing tests first in `tests/integration/test_process.py`, part US1 (research R-2–R-7, R-10; FR-001–FR-003, FR-007, FR-009, FR-011; critical: the order and admission rules): folder of T001 (one scan) with fakes → intake, then stages in `STAGES` order, each called once with `only` = admitted documents (spy on the six functions: call order, `only` arguments, never `seqs`/`all_documents`); every stage of the three documents `done`/`needs_review`; exactly one `run` per stage with work plus one intake run; events in order `intake_done`, `services_checked`, per stage `stage_started`, `document_started` × N, `stage_finished`; `ProcessResult.documents` per document with the six stage cells; second call on the same folder → `outcome = nothing_to_do`, no new `run` rows except the intake run (FR-011); no arguments on an empty registry → `nothing_to_do`; `--label` lands on every run. The flow already has the service-check step between intake and the first stage: `check_services` returns an empty problem list in this task and gets its rules in T014; the lock step comes in T013
- [ ] T008 [US1] [sonnet] `render_process_progress`, `render_process_summary`, `process_event_json` in `src/docreader/render.py` (stage names from the existing stage-name table of `render.py`). Make T006 pass without editing it
- [ ] T009 [US1] [haiku] Subcommand `process` in `src/docreader/cli.py` (contracts/process-cli.md «Аргументы»): `nargs="*"` items, `--label`, `--json`; `_cmd_process` builds `ProcessRequest` with `pipeline.split_arguments`, calls `pipeline.process` with an `on_event` that writes `render_process_progress` lines to stderr (text) or `process_event_json` lines to stdout (`--json`, flushed), prints `render_process_summary` to stdout in text mode, returns `pipeline.exit_code(result)`; a `KeyboardInterrupt` that escapes `pipeline.process` → «Прервано» and 130, as other commands. Tests in `tests/integration/test_process_cli.py`: `docreader process FOLDER` exit 0 and the summary rows; `--json` — every stdout line is a JSON object, the last one `summary`; `docreader process --help` lists the arguments
- [ ] T010 [US1] [opus] Privacy test `tests/integration/test_process_output_guard.py` (research R-11; FR-008; critical: privacy guard): synthetic files named with recognisable fictional words (e.g. «Договор_Ромашка_Лютик.pdf») and a rejected non-PDF «Смета_Василёк.txt» in the folder; `docreader process FOLDER` in text and `--json` → stdout and stderr contain no file name or stem, no line of the synthetic contract text (compare against the generator's text) — only ids, stages, states, reasons, counts, time and the intake report path; the rejected file is counted under its reason; a second case (research R-11, analyze C1): the reading of one document (patched page reader) and the engine on one scan page (fake engine) raise exceptions whose messages hold a recognisable fictional string — that string appears in neither stdout nor stderr nor `--json`, while `stage_status.reason` still stores it (the stage behaviour is unchanged)
- [ ] T011 [US1] [opus] Parity test `tests/integration/test_process_parity.py` (SC-002, research R-13): the same T001 folder in two fresh databases (two `cli` runners or a second throwaway database via the `database_url` fixture machinery of `tests/conftest.py`) — the seven separate commands in one, `docreader process FOLDER` in the other, same fakes; equal: `stage_status` state and reason per document and stage, number of `run` rows per `run.stage`, `field_value` values and quotes per field, passages (labels and texts) per document; run ids and times ignored. Fix any difference in `pipeline.py` test-first

**Checkpoint**: папка обрабатывается одной командой; результаты как у семи команд.

---

## Phase 4: User Story 2 — Продолжение после остановки (Priority: P1)

**Goal**: прерванная обработка продолжается с первого невыполненного этапа; ошибка одного документа не останавливает остальные; одна обработка одновременно.

**Independent Test**: `tests/integration/test_process.py` (часть US2), `tests/integration/test_process_lock.py`; quickstart А4, Б3.

- [ ] T012 [US2] [opus] Tests in `tests/integration/test_process.py`, part US2, and fixes in `src/docreader/pipeline.py` (research R-3, R-9; FR-002, FR-005, FR-006, FR-010; SC-003; critical: stop and admission rules): (a) `KeyboardInterrupt` raised by the fake model on the 2nd document of extraction → `outcome = interrupted`, `docreader process` exit 130 and «Прервано» in stderr, the extraction `run` is finished (`finished_at` set), the 1st document's extraction stored, the 2nd untouched (`pending`), no checks/indexing runs; the same command again → no new runs of recognition, reading, structure; extraction runs for the remaining documents only; all stages done (SC-003); (b) `KeyboardInterrupt` during checks (patched `checks.evaluate_document` on the 2nd document) → 130, finished checks run, rerun completes; (c) structure fails for one document (generator case or patched `structure` function raising) → other documents go through all stages, the failed one has no extraction/checks/indexing run and its summary cells say «не выполнен этап «Структура»», exit 0; the next run retries its parse; (d) `docreader read --all` after a full run with changed text of one document (patched reading or regenerated copy as in `test_read_reset.py`) → `process` without arguments redoes only that document's later stages; (e) `KeyboardInterrupt` during intake (as `tests/integration/test_interrupted_add.py`) → `outcome = interrupted`, exit 130, the files accepted so far are in the registry, no stage run; the same command again accepts the rest and completes (spec Edge Cases «Прерывание во время приёма»); (f) a scan page the engine fails on (`FailingEngine`) → recognition `needs_review`, the document still goes through the later stages; the next `process` tries the page again exactly as `docreader recognize` without arguments does in that state (one new recognition run, outcome not `nothing_to_do`; spec Edge Cases, research R-7)
- [ ] T013 [US2] [opus] Lock: tests first `tests/integration/test_process_lock.py` and code in `src/docreader/pipeline.py` (research R-8; FR-012; critical): a second connection holding `pg_try_advisory_lock(pipeline.PROCESS_LOCK_KEY)` → `pipeline.process` raises `UserError` «Обработка уже идёт в другой команде — дождитесь её окончания» before intake (no `run` rows, no documents added), `docreader process` exit 1; after the holder closes its connection without unlocking (simulated crash) → `process` runs; `process` releases the lock when it ends, also on `KeyboardInterrupt` and on an exception; separate stage commands (`docreader read`) still run while the lock is held

**Checkpoint**: остановка и повтор безопасны; минимальная версия почти готова.

---

## Phase 5: User Story 3 — Нет нужной службы (Priority: P1)

**Goal**: недоступные службы видны до начала работы; служба, отключившаяся посреди обработки, останавливает команду без порчи данных.

**Independent Test**: `tests/integration/test_process.py` (часть US3); quickstart А2–А3, Б3.

- [ ] T014 [US3] [opus] `pipeline.check_services` with tests first in `tests/integration/test_process.py`, part US3 (research R-4, R-5; FR-004, FR-010; SC-005; critical: service check and the forbid guard): (a) `ScriptedModel(models_error=httpx2.ConnectError(...))` and `DownEmbedder()` on a new folder → intake done, `outcome = services_unavailable`, both services listed with their hints, no stage `run` rows, exit 2, stdout «Нельзя начать: недоступны службы»; (b) only the indexing stage has work (all else done) and the language model is down → no problem reported, indexing runs; (c) a folder without scans and an engine factory that raises → engine not checked, processing goes on (with scans the check calls `ocr_engines.load_engine` once before the stage calls it again: `EngineFactorySpy` hands out one engine per call, so the fixtures of T001 give the same engine for both calls); (d) with `DOCREADER_FORBID_MODELS` and the real loaders (fakes removed): a folder without scans → recognition done without engine, reading and structure done, extraction stops with `ModelsForbidden` → `outcome = stopped`, exit 2, reason in the summary; a folder with a scan and `[recognition] engine` set in the test `settings.toml` → stops at recognition, no reading run (with no engine chosen the loader raises the plain `EnvironmentProblem` «Не выбран движок…» before the forbid check: then `services_unavailable`, exit 2 — assert this case too); (e) `FailingEmbedder` that stops answering on the 2nd document → `stopped`, exit 2, summary line «Остановлено на этапе «Индексация», D-0002: …», the 1st document indexed; rerun with `HashEmbedder` completes indexing only

**Checkpoint**: минимальная версия (сценарии 1, 2, 4 исходного описания) готова.

---

## Phase 6: User Story 4 — Обработка выбранных документов (Priority: P2)

**Goal**: идентификаторы и папки с уже принятыми файлами — обрабатываются только указанные документы, без дублей.

**Independent Test**: `tests/integration/test_process.py` (часть US4); quickstart Б1.

- [ ] T015 [US4] [opus] Tests in `tests/integration/test_process.py`, part US4, and fixes in `src/docreader/pipeline.py` (research R-6; FR-001; critical: scope rule): three documents added and read; `docreader process D-0002` → only D-0002 goes through the later stages, the other two keep their states and get no results; a folder with one already added file and one new → no duplicate document, both brought to the end, the intake summary says «добавлено 1, уже было 1»; `docreader process D-0002 D-0042` → D-0002 processed, summary line «D-0042: не найден — список документов: docreader list», exit 1; `docreader process missing/path` → «Путь не найден: missing/path», exit 1, no `run` rows; a mixed call `docreader process FOLDER D-0001` covers both; arguments that give no documents — an empty folder, a folder with only a rejected file, `docreader process D-0042` alone — with other unfinished documents in the registry: none of them is touched (no stage `run` rows), the «Делать нечего…» line (plus «Отклонено при приёме…» / «не найден»), exit 0 / 0 / 1

**Checkpoint**: все истории работают.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [ ] T016 [P] [sonnet] Docs: `README.md` — `docreader process` (arguments, order, resume, service check, exit codes, one run at a time); `CLAUDE.md` «Commands» — a `process` paragraph: what it runs, that it needs the model servers for extraction and indexing and the engine for scans (Mac), stops with exit 2 here at the first model stage with work, and that its whole output (text and `--json`: ids, stages, states, reasons, counts, time, the intake report path) may be sent to the agent, the intake report file never; `docs/tech-context.md` «Договорённости между этапами» — the line of research R-14, «Карта фич» row 14 — done
- [ ] T017 [opus] Run quickstart А1–А4 on this server (throwaway data dir, `docreader_demo`, `DOCREADER_FORBID_MODELS=1`), fix what fails test-first; record the results in `specs/017-process-command/quickstart.md` «Итоги А»; `scripts/check.sh` and `docker compose run --rm tests` pass
- [ ] T018 [analyst] Quickstart Б1–Б4 on the Mac (commands with the env inline, not `drb`, for Б1–Б3); the agent records the answers in `quickstart.md` «Итоги Б» and SC-004 in `docs/tech-context.md`

---

## Dependencies & Execution Order

- T001 → Phase 2 (T002 ∥ T003 ∥ T005; T004 after T003) → US1 (T006 ∥ T007 after T002, T004, T005; T008 after T006; T009 after T007, T008; T010 after T009; T011 after T009) → US2 (T012 after T009; T013 after T012) → US3 (T014 after T012, T013) → US4 (T015 after T014) → T016 ∥ T017 → T018.
- T007, T012, T013, T014, T015 all edit `src/docreader/pipeline.py` and `tests/integration/test_process.py`: no `[P]` among them.
- Opus test tasks for Sonnet work (T003 → T004, T006 → T008) run first and must fail for the expected reason.

## Parallel Example: Phase 2

```text
T002 [opus] ModelsForbidden ∥ T003 [opus] tests of only/on_document ∥ T005 [opus] pipeline rules
then: T004 [sonnet] only/on_document in six stage modules
```

## Implementation Strategy

1. MVP: Phase 1–5 (T001–T014) — папка, продолжение, проверка служб (сценарии 1, 2, 4 исходного описания); Б1–Б3 на Mac.
2. Затем US4 (T015).
3. Документация и quickstart (T016–T018).
