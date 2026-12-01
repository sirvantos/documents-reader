# Implementation Plan: Окно вопросов и ответов

**Branch**: `015-question-window` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/015-question-window/spec.md` (уточнения
2026-12-01); технические заметки — часть B `docs/features/12c-question-window.md`; общие
правила экрана — `specs/013-web-screen-shell/spec.md`; просмотр — `specs/014-page-view-and-highlight/`.

## Summary

Вкладка «Вопросы» экрана 12a получает окно: поля «Вопрос» и «Договор», кнопку «Спросить»,
строку состояния и историю ответов сеанса. Ответ даёт та же `answer.ask`, что команда
`ask` (R-1); данные окна собирает новый модуль `questionview.py` без Gradio тем же кодом
`render.py`, что текст `ask` (R-2). У каждой подтверждённой цитаты и каждого
просмотренного пункта — кнопка, которая одним щелчком открывает справа страницу
с выделением через просмотр 12b (диапазон с `text_sha256`, R-3, R-4). Вопросы идут
по одному: очередь Gradio с `concurrency_limit=1` и замок модуля (R-5). Ответ
помечается устаревшим, если текст договора изменился, и без ссылок, если договор удалён
(R-7). Ничего не пишется в базу; история — в памяти вкладки.

## Technical Context

**Language/Version**: Python 3.12, окружение — `uv`

**Primary Dependencies**: новых нет. Gradio 6.32.0 (`gr.render`, `concurrency_limit`),
`psycopg`.

**Storage**: новых таблиц и миграций нет. Окно читает `document_text.text_sha256`;
история — `gr.State` (память сервера).

**Testing**: `pytest`, уровни tech-context. Модульные — `questionview` на `Answer`,
собранных в тесте. Интеграционные — обработчики `screen` на `make_answer_contracts`
с записанными ответами (`RecordedModel`, `tests/recordings/09-text-answers/`)
и `ScriptedModel`, подставные поиск и реранкер (`TopicEmbedder`, `TableReranker`).
Браузера нет; щелчки — quickstart Б.

**Target Platform**: macOS (ноутбук аналитика) и Linux x86_64.

**Project Type**: CLI-приложение с локальным веб-экраном, один пакет.

**Performance Goals**: SC-004 — экран не более чем на 2 с дольше `ask` (ориентир,
замер на ноутбуке). Окно добавляет к `answer.ask` один запрос сумм и сборку данных.

**Constraints**: без своей логики ответа (12a FR-010); модели — только через
`answer.ask` (здесь `DOCREADER_FORBID_MODELS=1` — ввод недоступен); текст договора
не попадает в журнал и терминал (12a FR-011); экранирование текста в Markdown (R-8).

**Scale/Scope**: 1 новый модуль (`questionview.py`), правки `render.py` (открытые
помощники, `COUNTING_WARNING`), `cli.py` (берёт `COUNTING_WARNING` из `render`),
`screenview.py` (область вопросов готова), `screen.py` (окно, обработчики, раскладка
с `render=False`); документация (tech-context, README, CLAUDE.md «Commands»).

Неясностей (NEEDS CLARIFICATION) нет: вопросы закрыты уточнениями 2026-12-01.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип / раздел | Как выполняется в плане | До | После |
|---|---|---|---|
| I. Данные не покидают машину | Модели — локальные серверы `answer.ask`; история только в памяти; в журнал и терминал — ни вопросов, ни ответов (R-8) | ✅ | ✅ |
| II. Исходный файл — источник истины | Цитата открывается на странице исходного файла одним щелчком (12b) | ✅ | ✅ |
| III. Нет значения без цитаты | Окно показывает исходы проверки цитат 09 и ничего не меняет (FR-009); неподтверждённое — отдельно и без ссылки | ✅ | ✅ |
| IV. «Не найдено» допустимо | «Не найдено» показано с развёрнутым списком просмотренных пунктов | ✅ | ✅ |
| V. Сначала замер | Порогов нет; SC-004 — ориентир, замер на ноутбуке | ✅ | ✅ |
| VI. Этапы независимы | Окно только читает и вызывает порядок ответа; этапы не запускает (12a FR-007) | ✅ | ✅ |
| VII. Сомнительное — человеку | Неподтверждённые утверждения, устаревший ответ, удалённый договор помечены | ✅ | ✅ |
| VIII. Простота | Без показа по частям, без новых зависимостей, без хранения истории | ✅ | ✅ |
| Технический контекст | Решений не меняет; `ui` — строка в README и CLAUDE.md | ✅ | ✅ |
| Разработка с ИИ-агентом | Моделей на сервере нет; записанные ответы 09 уже есть | ✅ | ✅ |

**Результат**: нарушений нет.

## Отступления от части B и спецификации, дополнения

| # | Что было | Что в плане | Почему | Где записано |
|---|---|---|---|---|
| 1 | Контракт 12b: «12c — документ и текст цитаты» | 12c открывает цитату диапазоном с `text_sha256` | Диапазон уже найден проверкой 09; сумма даёт пометку устаревшей цитаты | research.md R-3 |
| 2 | Часть B: «Переход по цитате … диапазон символов» | Так же; просмотренный пункт — диапазон всего пункта | FR-004 «открыть любой» | research.md R-4 |
| 3 | — | Предупреждение о вопросе на подсчёт, как у `ask` | 12a FR-010 | research.md R-1 |
| 4 | SC-003: «ни из той же, ни из другой вкладки» | Из той же — нельзя; из другой — ждёт в очереди | Особый случай «две вкладки»; SC-003 исправлен | spec.md, research.md R-5 |

## Распределение по моделям (CLAUDE.md «Model routing»)

Критические (Opus пишет тесты и код): защиты приватности окна — экранирование `md_text`,
ничего в журнал и терминал, ничего в базу (R-8); замок одного вопроса (R-5).
По умолчанию (Opus — тесты, Sonnet — код): открытые помощники `render.py`;
`questionview` (`build_answer_view`, `mark_entry`); обработчики `question_ask`,
`question_views`, `page_open_link`; область вопросов в `screenview`; раскладка окна
в `screen.run`; документация.
Механические (Haiku): перенос `COUNTING_WARNING` из `cli.py` в `render.py`.

## Project Structure

### Documentation (this feature)

```text
specs/015-question-window/
├── spec.md
├── plan.md                      # этот файл
├── research.md                  # Phase 0: R-1–R-10
├── data-model.md                # Phase 1: Link, ClaimView, UnconfirmedView, PassageView, AnswerView, QuestionEntry, QuestionArea
├── quickstart.md                # Phase 1: А — сервер разработки, Б — ноутбук аналитика
├── contracts/question-window.md # Phase 1: программный вход и окно на экране
├── checklists/requirements.md
└── tasks.md                     # /speckit-tasks
```

### Source Code (repository root)

```text
src/docreader/
├── questionview.py   # новый: Link, ClaimView, …, build_answer_view, mark_entry, md_text — без Gradio и без базы
├── render.py         # + answer_head, page_list_text, pages_text, place_text, passage_tail, retry_line, provenance_line, COUNTING_WARNING
├── cli.py            # COUNTING_WARNING из render
├── screenview.py     # область вопросов: READY с подсказкой
└── screen.py         # + QuestionEntry, QuestionArea, question_ask, question_views, page_open_link, окно в run

tests/
├── unit/test_questionview.py              # новый
├── unit/test_screenview.py                # + область вопросов готова
└── integration/test_screen_questions.py   # новый
```

**Structure Decision**: один пакет `src/docreader`; граница 12a «Gradio только
в `screen.py`» сохраняется.

## Complexity Tracking

Отступлений от принципов нет.
