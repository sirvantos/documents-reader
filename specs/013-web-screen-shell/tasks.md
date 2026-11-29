---
description: "Task list for feature 12a (branch 013): web screen shell, Gradio, local-only rules"
---

# Tasks: Каркас веб-экрана и выбор библиотеки

**Input**: Design documents from `specs/013-web-screen-shell/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/cli.md](contracts/cli.md),
[quickstart.md](quickstart.md)

**Tests**: требуются — plan.md «Testing», SC-003, SC-005; CLAUDE.md (test-first). Тесты
пишутся до кода и должны падать до реализации по ожидаемой причине.

**Organization**: фазы по историям spec.md — US1 (запуск экрана, P1), US2 (только эта
машина и без сети, P1), US3 (состояние служб, P2). Зависимость, настройка `[screen]`
и защиты R-2 — Phase 2: без них нельзя запускать Gradio ни в одной истории. MVP —
US1 + US2 (минимальная версия файла фичи).

## Format: `[ID] [P?] [Story?] [model] Description`

- **[P]**: можно параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: история spec.md (US1…US3)
- **[model]** (CLAUDE.md, «Model routing»; аналитик может поменять до начала implement):
  - `[opus]` — главная сессия сама, тесты и код (plan.md «Распределение по моделям»:
    переменные R-2 до импорта Gradio, адрес `127.0.0.1` константой, `share=False`,
    тишина журнала, временная папка в папке данных — функция `launch_local`; автотест
    «только локально, без внешних адресов»);
  - `[sonnet]` — `implementer` на своей модели; тесты к задаче пишет главная сессия
    заранее отдельной задачей `[opus]`, исполнитель их не меняет;
  - `[haiku]` — `implementer` с `model: "haiku"`, тесты и код (настройка, зависимость);
  - `[analyst]` — аналитик на Mac, без агента.
- Задача, не прошедшая ревью, получает новую метку прямо здесь (CLAUDE.md).

## Общие правила для всех задач

- Решения plan.md, research.md (R-1…R-8), data-model.md, contracts/cli.md обязательны.
- Gradio импортирует только `src/docreader/screen.py`, и только команда `ui` (ленивый
  импорт, R-4); `screenview.py` и остальные модули Gradio не импортируют.
- Только синтетика и вымышленные данные; никакого обращения к реальной папке данных
  (CLAUDE.md, принцип I). Моделей нет: службы проверяются поддельными транспортами
  `tests/fakes/` (`ScriptedModel`, `HashEmbedder`, `DownEmbedder`, `TableReranker`,
  `DownReranker`); `DOCREADER_FORBID_MODELS=1` остаётся в фикстурах.
- Экран ничего не пишет в базу (FR-015): в интеграционных тестах число строк таблиц
  до и после одинаково.
- Сообщения пользователю — на русском, как в contracts/cli.md; код, идентификаторы,
  комментарии — на английском.
- Перед `[X]`: `scripts/check.sh` проходит (тесты, ruff, mypy).

---

## Phase 1: Setup

- [X] T001 [haiku] Add `gradio==6.32.0` to `[project] dependencies` in `pyproject.toml` (research R-1, R-8: exact pin), run `uv lock` and `uv sync`, rebuild the images `docker compose build tests lint`; `uv run python -c "import gradio; print(gradio.__version__)"` prints `6.32.0`; `scripts/check.sh` passes unchanged

---

## Phase 2: Foundational

- [X] T002 [P] [haiku] `ScreenSettings` and the `[screen]` section in `src/docreader/config.py` with tests first in `tests/unit/test_screen_settings.py` (data-model.md): field `port`, int, default `8090`, valid «1024 ≤ port ≤ 65535»; `Settings.screen`; no `host` key: an unknown key in `[screen]` (including `host`) is the same settings error as in other sections; a value out of range — the settings error naming «целое от 1024 до 65535»; `settings_for_run()` unchanged
- [X] T003 [P] [opus] Privacy guards of the screen with tests first in `tests/unit/test_screen_guards.py` (research R-2, R-3; FR-001, FR-003, FR-008, FR-011): `src/docreader/screen.py` sets in `os.environ` before its first `import gradio` (hard set, not `setdefault`) `GRADIO_ANALYTICS_ENABLED=False`, `HF_HUB_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, `GRADIO_TEMP_DIR=<data_dir>/screen/tmp/<port>` through one function `prepare_environment(settings, port)` called before the import (the module imports gradio inside its functions, not at module top); `HOST = "127.0.0.1"` constant; `screen_temp_dir(settings, port)` cleared at start and stop (only its own port's folder); `launch_local(app, port)` — the only place in the project that calls `launch`: `server_name=HOST`, `server_port=port`, `share=False`, `quiet=True`, no `auth`, API page and footer links hidden, uvicorn/gradio loggers above WARNING, no host parameter in its signature (check the `launch` parameter names against Gradio 6.32 docs, context7); tests: `launch_local` with a fake app that records the `launch` arguments — `server_name == "127.0.0.1"`, `share is False`, no `auth`; after `prepare_environment` with outside values `GRADIO_ANALYTICS_ENABLED=True` / `HF_HUB_OFFLINE=0` the values are the safe ones; `import docreader.screen` alone does not import `gradio` (`sys.modules`); `import docreader.cli` does not import `gradio`; the temp dir is inside `data_dir` and differs by port; `port_free(port)` (bind test on `127.0.0.1`) — false on a port held by a test socket, true on a free one

**Checkpoint**: зависимость стоит, настройка читается, защиты R-2 проверены — можно запускать Gradio.

---

## Phase 3: User Story 1 — Запуск экрана (Priority: P1) 🎯 MVP

**Goal**: `docreader ui` печатает адрес, страница с четырьмя областями в раскладке R-5, Ctrl+C останавливает без следов, ошибки окружения — как у остальных команд.

**Independent Test**: quickstart А1, А4, А5, А6.

- [X] T004 [P] [US1] [opus] Failing tests `tests/unit/test_screenview.py`, areas part (data-model.md `AreaView`, `ScreenView`; FR-005): `build_screen_view(documents, statuses)` (a pure function: the caller counts the documents; no database in this unit test) gives four areas in layout order `questions`, `documents`, `fields`, `page` with titles «Вопросы и ответы», «Список документов», «Таблица полей», «Просмотр страницы» and `feature` `12c`, `12d`, `12d`, `12b`; with an empty registry `documents`, `fields`, `page` are `no_data` with the hint `docreader add ПАПКА`; with `documents >= 1` they are `placeholder` naming the feature; `ScreenView.documents` is the given count; no area message holds a document name or contract text; the module does not import `gradio`
- [X] T005 [US1] [sonnet] `AreaView`, `ScreenView`, `build_screen_view` in `src/docreader/screenview.py`. Make T004 pass without editing it
- [X] T006 [P] [US1] [opus] Failing integration tests `tests/integration/test_ui_cli.py` (contracts/cli.md; FR-004, FR-013, FR-014; scenario 1): run `cli.main(["ui", "--port", P])` in a thread on a free port with a test hook that stops the server (raise `KeyboardInterrupt` in the serving call or a `stop` event exposed by `screen.run`): stdout first line «Экран: http://127.0.0.1:P — только на этой машине; остановить — Ctrl+C»; `GET /` → 200 with the four titles of T004 and the tab names «Вопросы», «Документы»; two concurrent `GET /` both 200; after stop — «Экран остановлен», exit 0, the port is free, no thread of the server alive, `screen/tmp/P` empty; port held by a test socket — «Порт P занят — укажите другой: docreader ui --port N или [screen] port в settings.toml», exit 2, Gradio not started; `--port 80` — «Порт должен быть от 1024 до 65535», exit 1; database unreachable / schema not current / no `DOCREADER_DATA_DIR` — the existing messages, exit 2; the page-load handler of `screen.py`, called directly, returns for the four areas the messages of `build_screen_view` (empty registry — the hint `docreader add ПАПКА`; after `docreader add` of synthetic PDFs — the placeholders, with the count of `registry.list_documents`), and with the database gone after start (`db.connect` patched to raise the existing error) — that error's Russian message in the areas, no traceback, the screen keeps serving (FR-012); `--open` calls `webbrowser.open` (patched) with the address once, without `--open` never; row counts of all tables unchanged; stdout and stderr hold no request log lines
- [X] T007 [US1] [sonnet] `screen.run(settings, port, open_browser)` in `src/docreader/screen.py` (layout R-5: `gr.Row` of two columns, left `gr.Tabs` «Вопросы» / «Документы» with areas `documents` and `fields` one under another, right column `page` outside the tabs; areas drawn from `build_screen_view` on page `load`; every page load opens its own connection with `db.connect` and closes it, a `DocreaderError` on load becomes the message of the areas; the server is started only through `launch_local` of T003 — no `launch` call of its own; `prepare_environment` and the temp dir of T003 at start and stop) and the `ui` command (`--port`, `--open`) in `src/docreader/cli.py` with lazy import of `docreader.screen`; Ctrl+C — «Экран остановлен», exit 0. Make T006 pass without editing it

**Checkpoint**: экран запускается и останавливается; quickstart А1, А4–А6 проходят.

---

## Phase 4: User Story 2 — Только эта машина и без сети (Priority: P1)

**Goal**: экран слушает только `127.0.0.1`, страница и её файлы не ссылаются на адреса вне машины, процесс не открывает соединений наружу.

**Independent Test**: `tests/integration/test_screen_local.py`; quickstart А2, А3; на Mac — Б2–Б4.

- [X] T008 [US2] [opus] Tests and any fixes `tests/integration/test_screen_local.py` (research R-7; FR-001–FR-003; SC-002, SC-003): with the screen of T007 running in the test on a free port — the server socket's bound address is `127.0.0.1` (inspect the listening sockets of the test process via `/proc/net/tcp` on Linux or `socket` connect attempts: a connect to `127.0.0.1:P` succeeds, a connect to the machine's non-loopback address on P is refused; skip only the second check when the machine has no non-loopback address); fetch `/` and, recursively, every same-origin resource it references (`<script src>`, `<link href>`, `<img src>`, CSS `@import` and `url(...)`, JS `import`/`fetch` string literals are not followed): no `http://` or `https://` reference to a host other than `127.0.0.1`/`localhost` in any `src`, `href`, `@import` or CSS `url()` (plain strings inside JS bundles are not counted, research R-7); the response headers hold no external `Content-Security-Policy` report URI; `os.environ` inside the server process holds the R-2 values; a negative control in the same file: the checker flags a sample HTML with `<link href="https://fonts.googleapis.com/…">` and a CSS with `@import url(https://cdn…)`. Code changes, if needed, only in `src/docreader/screen.py`

**Checkpoint**: правила локальности проверены автотестом; MVP готов к проверке на Mac (Б1–Б4).

---

## Phase 5: User Story 3 — Состояние служб (Priority: P2)

**Goal**: область вопросов показывает состояние языковой модели, модели поиска и реранкера теми же вызовами, что `ask`; без служб остальные области работают.

**Independent Test**: `tests/unit/test_screenview.py` (часть служб); quickstart А1 (под `DOCREADER_FORBID_MODELS`), Б5.

- [X] T009 [P] [US3] [opus] Failing tests in `tests/unit/test_screenview.py`, services part (data-model.md `ServiceStatus`; research R-6; FR-006; SC-005): `service_statuses(settings)` returns three statuses in order `llm`, `embedding`, `reranker`; with the fakes installed by the fixtures `use_model`, `use_embedder`, `use_reranker` (they replace `load_*`, so the same calls as `ask` are exercised) `ScriptedModel`, `HashEmbedder`, `TableReranker` all `ready`; with `DownEmbedder` — `embedding` `unavailable` with the message of `ModelUnavailable` («…запустите сервер…»), others `ready`; a down model transport — `llm` `unavailable`; `[reranker] enabled = false` — `reranker` `disabled`, `questions_ready` true when the other two are ready; without transports and with `DOCREADER_FORBID_MODELS=1` — all three `forbidden`, and no socket is opened (patch `socket.socket.connect` to fail the test); a base_url not on this machine — `unavailable` with the existing `EnvironmentProblem` message; `build_screen_view` with `questions_ready` false — area `questions` is `services_missing` naming the missing services, the other areas unchanged; called twice, the statuses are computed twice (no cache); messages hold no contract text; and in `tests/integration/test_ui_cli.py`: the page-load handler under `DOCREADER_FORBID_MODELS=1` returns for the questions area the three services as not started on this machine, the other three areas as in T006
- [X] T010 [US3] [sonnet] `ServiceStatus`, `service_statuses`, `questions_ready` in `src/docreader/screenview.py` using `llm.load_client(...).check()`, `embedding.load_embedder(...).check()`, `reranker.load_reranker(...).check()` (no requests of its own); `forbidden` is an `EnvironmentProblem` from `load_*` while `guards.models_forbidden()` is true (decided by the guard, not by the message text; with fakes installed `load_*` does not raise, so the state is the result of `check()`); the questions area in `src/docreader/screen.py` shows the statuses on every page `load`. Make T009 pass without editing it; T004 and T006 still pass

**Checkpoint**: все три истории работают; quickstart А целиком.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T011 [P] [sonnet] Docs: command `docreader ui [--port N] [--open]` in `README.md` (table of commands and «С чего начать»: last step — экран), in `CLAUDE.md` «Commands» (what it needs; on this server it runs with `DOCREADER_FORBID_MODELS`, only synthetic data and `docreader_demo`; its terminal output — the address only — may be sent to the agent, the page with real contracts never), `[screen] port` in the settings description of `docs/tech-context.md`; the README line «Ещё не сделан веб-экран» changed to «веб-экран: каркас (12a), области — 12b–12g»
- [X] T012 [opus] Run quickstart А1–А6 on this server (throwaway data dir, `docreader_demo`, `DOCREADER_FORBID_MODELS=1`), fix what fails test-first; record the results (да/нет per item) in `specs/013-web-screen-shell/quickstart.md`, section «Итоги А»; `scripts/check.sh` and `docker compose run --rm tests` pass
- [ ] T013 [analyst] Quickstart Б1–Б5 on the Mac; the agent records the answers (да/нет, time Б1, column ratio) in `docs/tech-context.md`, row «Экран для аналитика»; if the analyst asks for another column ratio, the `scale` values in `src/docreader/screen.py` are changed (`[sonnet]`) and Б1 is repeated

---

## Dependencies & Execution Order

- T001 → T002, T003 (T002 ∥ T003) → US1 (T004 ∥ T006, then T005, T007) → US2 (T008) and US3 (T009 → T010) → T011 ∥ T012 → T013.
- US2 needs the running screen of T007; US3 needs `screenview.py` of T005 and the questions area of T007.
- Opus test tasks (T004, T006, T009) run before their Sonnet implementation tasks and must fail for the expected reason.

## Parallel Example: User Story 1

```text
T004 [opus] tests/unit/test_screenview.py (areas)   ∥   T006 [opus] tests/integration/test_ui_cli.py
then: T005 [sonnet] screenview.py   →   T007 [sonnet] screen.run + ui command
```

## Implementation Strategy

1. MVP: Phase 1–4 (T001–T008) — экран запускается, только `127.0.0.1`, без внешних адресов; проверка Б1–Б4 на Mac.
2. Затем US3 (T009–T010): состояние служб.
3. Документация и quickstart (T011–T013).
