# Implementation Plan: Проверка и исправление значений на экране

**Branch**: `018-review-on-screen` | **Date**: 2026-12-07 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/018-review-on-screen/spec.md` (уточнения
2026-12-07); технические заметки — часть B `docs/features/12e-review-on-screen.md`; общие
правила экрана — `specs/013-web-screen-shell/spec.md`; таблица полей — `specs/016-documents-and-fields/`;
решения аналитика — `specs/010-rule-checks/`; конституция 4.4.0 (принцип VIII).

## Summary

Аналитик принимает решения по значениям, которые ждут просмотра, прямо на экране: кнопками
под строкой поля в таблице полей (12d) и в новой вкладке «Очередь», где значения идут
одно за другим в порядке страницы очереди фичи 06, с клавишами 1/3/4/0. Решение пишется
сразу, в одной транзакции под блокировкой этапа проверок, после сверки, что поле не
изменилось с момента показа; затем статусы документа пересчитываются тем же `recheck`.
Запись решения выделяется из `check_queue.load_answers` в новый модуль `decisions.py`
и используется обоими путями — экран и файл ответов дают одинаковые записи. Новое
действие «отменить решение» доступно и на экране, и командой `docreader check undo`.
Замер SC-004 записывается командой `eval review-time`.

## Technical Context

**Language/Version**: Python 3.12, окружение — `uv`

**Primary Dependencies**: новых нет. Gradio 6.32.0 (`gr.render`, `gr.State`, `gr.Tab`,
`launch(head=…)` для скрипта клавиш), `psycopg`.

**Storage**: PostgreSQL 17; миграция `0010_screen_decisions.sql`:
`field_decision.answers_sha256` допускает `NULL` (решение с экрана), этап `review_time`
в `eval_result` (research R-7, R-9). Новых таблиц нет.

**Testing**: `pytest`, уровни tech-context. Модульные — `allowed_actions`, `Shown`,
выбор следующей карточки, разбор времени `MM:SS`, строки вывода `check undo` и
`eval review-time`, скрипт клавиш (содержит нужные `elem_id` и условия). Интеграционные —
`decide`/`undo` на синтетических договорах (`tests/integration/field_rows.py`):
сохранение, отказ по виду поля и пункту, конфликт, недопустимое действие, отмена,
равенство состояний «экран ↔ файл ответов» и «экран ↔ `check undo`» (SC-003), учёт в
`fields`, `list`, `table_answer.load_rows`, `queue_cards` (SC-002, US3), миграция 0010,
обработчики `screen` без браузера. Браузер и клавиши — quickstart А3 и Б.

**Target Platform**: macOS (ноутбук аналитика) и Linux x86_64.

**Project Type**: CLI-приложение с локальным веб-экраном, один пакет.

**Performance Goals**: решение сохраняется и следующее значение открывается без заметной
задержки: одна транзакция и `recheck` одного документа (шесть полей); очередь читается
одним запросом без картинок. SC-004 — замер аналитика.

**Constraints**: принцип VIII 4.4.0 и 12a FR-015 — экран пишет только решения (и их
отмену) той же записью, что файл ответов; значение системы для решения берётся из базы под
блокировкой, не из браузера; ничего о договорах в журнал и терминал (12a FR-011); текст
договоров на экране — через `md_text`; состояние `gr.State` хешируемо.

**Scale/Scope**: новый модуль `decisions.py`; миграция 0010; изменения `check_queue.py`
(`queue_cards`, общие `typed_decision`/`store_decision`), `checks.py` (`run_checks`
блокирует строку этапа до чтения документа, analyze U1), `fieldview.py` (`flags` в `FieldStatusView`), `docview.py` (`actions`, `shown`),
`screen.py` (кнопки, вкладка «Очередь», скрипт клавиш), `screenview.py` (область
«Очередь»), `cli.py` и `render.py` (`check undo`, `eval review-time`), `outcomes.py`
(`REVIEW_TIME`), `evaluation.py` (запись замера); `scripts/demo_review.py`; документация.

Неясностей (NEEDS CLARIFICATION) нет: вопросы закрыты уточнениями 2026-12-07 и research.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип / раздел | Как выполняется в плане | До | После |
|---|---|---|---|
| I. Данные не покидают машину | Решения пишутся в локальную базу; ничего в журнал и терминал; `check undo` и `eval review-time` печатают только ids, поля, статусы, числа | ✅ | ✅ |
| II. Исходный файл — источник истины | Карточка очереди сразу открывает страницу с выделенной цитатой; значение системы хранится рядом с решением | ✅ | ✅ |
| III. Нет значения без цитаты | Исправление человека помечено «исправлено человеком», утверждением системы не становится; предложение модели у `rejected` — «не подтверждено», без перехода | ✅ | ✅ |
| IV. «Не найдено» допустимо | «В договоре нет» — обычное решение | ✅ | ✅ |
| V. Сначала замер | SC-004 — замер аналитика, записан в таблицу результатов командой | ✅ | ✅ |
| VI. Этапы независимы | Экран не запускает этапы; пересчёт статусов одного документа — часть записи решения, как у `check load` | ✅ | ✅ |
| VII. Сомнительное — человеку | Цель фичи: решение по значению за секунды | ✅ | ✅ |
| VIII. Простота (4.4.0) | Экран меняет только решения, той же записью и по тем же правилам, что файл ответов; отмена есть и командой; замер — командой; без новых таблиц и зависимостей | ✅ | ✅ |
| Технический контекст | Решений не меняет; новые команды — в README и CLAUDE.md | ✅ | ✅ |
| Разработка с ИИ-агентом | Моделей нет; критическое — Opus (ниже) | ✅ | ✅ |

**Результат**: нарушений нет.

## Отступления от части B и спецификации, дополнения

| # | Что было | Что в плане | Почему | Где записано |
|---|---|---|---|---|
| 1 | Часть B: «записывать функцией `check load`; выделить запись одного решения» | Новый модуль `decisions.py`: `typed_decision`, `store_decision`, `decide`, `undo`; `check_queue` вызывает их | Запись одна для всех путей; отмена и сверка — тоже здесь | research R-1 |
| 2 | Часть B: «каждое решение — одна транзакция» | + блокировка строки этапа `checks` (`stages.lock`) и `recheck` внутри той же транзакции; `checks.run_checks` берёт ту же блокировку до чтения значений и решений документа, в одной транзакции с записью статусов (analyze U1, решение аналитика 2026-12-07) | Сверка и запись без гонки с `check`/`process` в обе стороны | research R-2 |
| 3 | `field_decision.answers_sha256 NOT NULL` | Миграция 0010: `NULL` — решение с экрана | У решения с экрана нет файла ответов | research R-7 |
| 4 | Уточнение: пункт при исправлении | Пункт проверяется по записям разбора, и для файла ответов тоже (`clause_unknown`) | Одна запись — одни правила (SC-003) | research R-5 |
| 5 | SC-004 «записан в таблицу результатов» | Команда `eval review-time`, этап `review_time` | Замеры — только командами (VIII 4.4.0) | research R-9 |
| 6 | 12a FR-005: две вкладки слева | Три: «Вопросы», «Документы», «Очередь» | Уточнение 2026-12-07 | spec Clarifications; `screenview` |
| 7 | — | `scripts/demo_review.py`: демонстрационный набор без модели для ручной проверки на сервере | Извлечение здесь не работает (`DOCREADER_FORBID_MODELS`) | quickstart А2 |

## Распределение по моделям (CLAUDE.md «Model routing»)

Критические (Opus пишет тесты и код):
- миграция 0010 (схема);
- `decisions.py`: `allowed_actions` (правило, по каким значениям можно решать), `Shown`
  и `current`, `decide`/`undo` (транзакция, блокировка, сверка), `typed_decision`
  (приведение и пункт), `store_decision` и перевод на них `check_queue.load_answers`
  и `parse_answers` — запись решения является правилом решения фичи 06;
- защита демонстрационного скрипта (отказ на базе не `docreader_demo` и на рабочей папке
  данных) — защита приватности.
По умолчанию (Opus — тесты, Sonnet — код): `queue_cards` и `build_queue` на ней;
`fieldview`/`docview` (`flags`, `actions`, `shown`); обработчики экрана (решение в таблице
полей, очередь: выбор следующей карточки, пропуск, «Начать заново») и раскладка;
`check undo` в CLI и выводе; `eval review-time` и запись в таблицу результатов; скрипт
клавиш; `scripts/demo_review.py` (кроме защиты); документация (README, CLAUDE.md,
tech-context «Карта фич», 12a FR-005 в `screenview`).
Механические (Haiku): разбор аргумента `MM:SS`, строки вывода `eval review-time`.

## Project Structure

### Documentation (this feature)

```text
specs/018-review-on-screen/
├── spec.md
├── plan.md               # этот файл
├── research.md           # Phase 0: R-1–R-11
├── data-model.md         # Phase 1
├── quickstart.md         # Phase 1: А — сервер разработки, Б — ноутбук аналитика
├── contracts/review.md   # Phase 1: программный вход, вкладки, check undo, eval review-time
├── checklists/requirements.md
└── tasks.md              # /speckit-tasks
```

### Source Code (repository root)

```text
src/docreader/
├── decisions.py        # новый: Action, Shown, Decision, DecisionRejected, Conflict, UndoResult;
│                       #   allowed_actions, current, typed_decision, store_decision, decide, undo
├── migrations/0010_screen_decisions.sql   # новый
├── check_queue.py      # + queue_cards; parse_answers → typed_decision; load_answers → store_decision
├── fieldview.py        # + FieldStatusView.flags
├── docview.py          # + FieldRow.actions, FieldRow.shown
├── screen.py           # + кнопки решения в таблице полей; вкладка «Очередь»; скрипт клавиш в launch(head=)
├── screenview.py       # + область «Очередь»
├── cli.py, render.py   # + check undo; eval review-time
├── evaluation.py       # + запись замера review_time
└── outcomes.py         # + EvalStage.REVIEW_TIME

scripts/demo_review.py  # новый: демонстрационный набор для ручной проверки на сервере

tests/
├── unit/test_decisions_rules.py          # allowed_actions, Shown
├── unit/test_review_queue_order.py       # выбор следующей карточки, пропуски
├── unit/test_review_keys.py              # скрипт клавиш: elem_id, условия
├── unit/test_render_check_undo.py        # строки check undo
├── unit/test_render_review_time.py       # строки eval review-time, MM:SS
├── integration/test_migration_0010.py
├── integration/test_decisions.py         # decide, undo, конфликт, отказ, пункт
├── integration/test_decisions_paths.py   # SC-003: экран ↔ файл ответов, экран ↔ check undo
├── integration/test_decisions_seen.py    # SC-002/US3: fields, list, load_rows, queue_cards
├── integration/test_check_undo_cli.py
├── integration/test_eval_review_time.py
├── integration/test_screen_review.py     # обработчики таблицы полей и очереди
├── integration/test_demo_review.py       # защита и наполнение демонстрационного набора
├── unit/test_check_queue.py, integration/test_check_queue_cli.py  # 06: parse_answers с соединением, clause_unknown
└── unit/test_screenview.py, integration/test_ui_cli.py            # 12a: пятая область «queue»
```

**Structure Decision**: один пакет `src/docreader`; Gradio только в `screen.py`; правила
и запись решений — в `decisions.py` без Gradio.

## Complexity Tracking

Отступлений от принципов нет.
