# Implementation Plan: Список документов и таблица полей

**Branch**: `016-documents-and-fields` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/016-documents-and-fields/spec.md` (уточнения
2026-12-01); технические заметки — часть B `docs/features/12d-documents-and-fields.md`; общие
правила экрана — `specs/013-web-screen-shell/spec.md`; просмотр — `specs/014-page-view-and-highlight/`;
окно вопросов — `specs/015-question-window/`.

## Summary

Вкладка «Документы» экрана получает список документов с этапами, номером и сторонами
(те же `registry.list_documents` и `table_answer.load_rows`, что `list` и таблица фичи 10),
отбор по подстроке в памяти, таблицу полей выбранного договора по группам каталога
со статусами, причинами и решениями аналитика (`fieldview.load_fields` и новая
`fieldview.load_statuses`) и сведения о документе (`registry.show_document`, расширенная
запуском текущего результата этапа, и проверка копии `pageview.copy_state`). Щелчок
по значению открывает цитату справа тем же путём, что цитаты 12c (`page_open_link`).
Команды `fields` и `show` начинают показывать статусы и запуски — чтобы экран было
с чем сравнить (FR-009). Данные вкладки собирает новый модуль `docview.py` без Gradio.

## Technical Context

**Language/Version**: Python 3.12, окружение — `uv`

**Primary Dependencies**: новых нет. Gradio 6.32.0 (`gr.Dataframe` с `select`, `gr.render`,
`gr.Accordion`), `psycopg`.

**Storage**: новых таблиц и миграций нет; только чтение (12a FR-015).

**Testing**: `pytest`, уровни tech-context. Модульные — `docview` на данных, собранных
в тесте; новые строки `fields` и `show`. Интеграционные — расширения общих функций
и обработчики `screen` на синтетических договорах со вставленными тестом значениями,
статусами и решениями (моделей нет). Браузера нет; щелчки — quickstart Б.

**Target Platform**: macOS (ноутбук аналитика) и Linux x86_64.

**Project Type**: CLI-приложение с локальным веб-экраном, один пакет.

**Performance Goals**: SC-003 — список из 56 договоров ≤ 2 с (ориентир, замер
на ноутбуке); `split_fresh` без чтения текста (R-11); файлы при открытии списка
не читаются (R-8).

**Constraints**: без своей логики (12a FR-010); текст договоров только через `md_text`
(R-12); состояние `gr.State` хешируемо (R-10); поле «Договор» окна вопросов
не трогается (FR-013).

**Scale/Scope**: 1 новый модуль (`docview.py`); расширения `fieldview.py`
(`text_sha256`, `FieldStatusView`, `load_statuses`), `registry.py` (запуск этапа),
`checks.py` (`extraction_runs`, `split_fresh`), `pageview.py` (`copy_state`),
`render.py` (строки `fields` и `show`), `screen.py` (вкладка), `screenview.py`
(области «Документы» готовы); документация.

Неясностей (NEEDS CLARIFICATION) нет: вопросы закрыты уточнениями 2026-12-01.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип / раздел | Как выполняется в плане | До | После |
|---|---|---|---|
| I. Данные не покидают машину | Только чтение базы и копий; ничего в журнал и терминал; тексты через `md_text` | ✅ | ✅ |
| II. Исходный файл — источник истины | Значение → цитата на странице файла одним щелчком; проверка копии в сведениях | ✅ | ✅ |
| III. Нет значения без цитаты | У найденного значения — цитата и пункт; «не найдено» и «отклонено» без цитаты и без кнопки | ✅ | ✅ |
| IV. «Не найдено» допустимо | «Не найдено» — обычный исход, не ошибка | ✅ | ✅ |
| V. Сначала замер | SC-003 — ориентир, замер на ноутбуке; без порогов в коде | ✅ | ✅ |
| VI. Этапы независимы | Вкладка ничего не запускает (12a FR-007) | ✅ | ✅ |
| VII. Сомнительное — человеку | «Требует просмотра» и «отклонено» заметны, решения видны, недействующее решение отмечено | ✅ | ✅ |
| VIII. Простота | Общие функции, без новых таблиц и зависимостей; отбор в памяти | ✅ | ✅ |
| Технический контекст | Решений не меняет; новые строки `fields` и `show` — в README и CLAUDE.md | ✅ | ✅ |
| Разработка с ИИ-агентом | Моделей нет; критическое — Opus (ниже) | ✅ | ✅ |

**Результат**: нарушений нет.

## Отступления от части B и спецификации, дополнения

| # | Что было | Что в плане | Почему | Где записано |
|---|---|---|---|---|
| 1 | Часть B: «таблица полей — `fieldview.load_fields`» | + `load_statuses`, и `fields` выводит статусы и решения | Сейчас ни одна команда не показывает статусы одного договора, а FR-009/SC-002 требуют сравнения с командной строкой | research.md R-2 |
| 2 | Часть B: «запуск — `stage_status.run_id`; расширить `show_document`» | Так же; `show` печатает запуск | FR-011, SC-004 | research.md R-3 |
| 3 | Часть B: «целостность — та же проверка, что у `verify`» | Проверка `pageview` с кэшем (`copy_state`), как в 12b | Уточнение 2026-12-01; без повторного хеша | research.md R-8 |
| 4 | — | `split_fresh` без чтения текста (`extraction_runs`) | SC-003 на 56 договорах | research.md R-11 |
| 5 | Файл фичи: «поле с несколькими значениями» | Поля прототипа однозначные; особый случай вступит в силу с многозначными полями | Шесть полей — по одному значению | spec.md Edge Cases |

## Распределение по моделям (CLAUDE.md «Model routing»)

Критические (Opus пишет тесты и код): правила показа статуса и решения
(`docview.build_fields_table`: слова, «⚠», недействующее решение, ссылки только у найденного
с цитатой) — правило решения о том, что аналитик видит как проверенное; защиты
приватности вкладки (только `md_text`, ничего в журнал, только чтение — тесты счётчиков
таблиц и журнала).
По умолчанию (Opus — тесты, Sonnet — код): `load_statuses` и строки `fields`; запуск этапа
в `show_document` и строки `show`; `extraction_runs` и `split_fresh`; `copy_state`;
`docview.build_rows`, `filter_rows`, `build_details`; обработчики и раскладка в `screen.py`;
`screenview`; документация.
Механические (Haiku): синтетические данные статусов и решений для тестов (помощник
вставки строк `field_value`/`field_status`/`field_decision` в `tests/integration/`).

## Project Structure

### Documentation (this feature)

```text
specs/016-documents-and-fields/
├── spec.md
├── plan.md                    # этот файл
├── research.md                # Phase 0: R-1–R-13
├── data-model.md              # Phase 1
├── quickstart.md              # Phase 1: А — сервер разработки, Б — ноутбук аналитика
├── contracts/documents-tab.md # Phase 1: программный вход, вкладка, изменения команд
├── checklists/requirements.md
└── tasks.md                   # /speckit-tasks
```

### Source Code (repository root)

```text
src/docreader/
├── docview.py      # новый: PartyCell, DocListRow, FieldRow, FieldGroup, FieldsTable, PageLine, DetailsView; build_rows, table_cells, filter_rows, build_fields_table, build_details
├── fieldview.py    # + FieldsView.text_sha256, FieldStatusView, load_statuses
├── registry.py     # + запуск текущего результата этапа (stages[stage]["run"])
├── checks.py       # + extraction_runs; split_fresh без чтения текста
├── pageview.py     # + copy_state (open_view на ней)
├── render.py       # + строки статуса и решения в fields; запуск этапа в show
├── screenview.py   # области «Документы» готовы
└── screen.py       # + documents_load, document_open, page_open_number, DocumentArea; вкладка «Документы»

tests/
├── unit/test_docview.py
├── unit/test_render_fields_status.py
├── unit/test_render_show_runs.py
├── integration/field_rows.py               # помощник: вставка значений, статусов, решений
├── integration/test_field_rows.py          # проверка помощника
├── integration/test_field_statuses.py      # load_statuses, fields --json
├── integration/test_show_runs.py           # show_document с запусками
├── integration/test_checks_fresh.py        # extraction_runs, split_fresh без текста
├── integration/test_copy_state.py          # pageview.copy_state
└── integration/test_screen_documents.py    # обработчики вкладки
```

**Structure Decision**: один пакет `src/docreader`; Gradio только в `screen.py`.

## Complexity Tracking

Отступлений от принципов нет.
