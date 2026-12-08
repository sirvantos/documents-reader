# Implementation Plan: Маршрут и условия в ответе на экране

**Branch**: `019-route-on-screen` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/019-route-on-screen/spec.md` (уточнения
2026-12-08); технические заметки — часть B `docs/features/12f-route-on-screen.md`; окно
вопросов — `specs/015-question-window/`; выбор маршрута — `specs/012-question-routing/`;
ответ по таблице — `specs/011-table-answers/`; конституция 4.4.0.

## Summary

Окно вопросов экрана отвечает и по таблице полей: маршрут выбирается теми же правилами,
что `ask --auto`, — через общую функцию `asking.ask_routed`, которую вызывают и командная
строка, и экран. Над каждым ответом — строка маршрута и пометки; ответ по таблице
показан как в `ask-table`: заголовок, условие, список договоров таблицей, «не учтено»,
сведения о получении. Аналитик выбирает маршрут сам («авто / таблица / текст», на один
вопрос) или выполняет вопрос по другому маршруту кнопкой под ответом. Щелчок по договору
в списке открывает его во вкладке «Документы», по значению — страницу с выделенной
цитатой. Ответ по таблице помечается устаревшим, если таблица изменилась. Окну нужны
только службы выбранного маршрута. Фича ничего не пишет в базу.

## Technical Context

**Language/Version**: Python 3.12, окружение — `uv`

**Primary Dependencies**: новых нет. Gradio 6.32.0 (`gr.Radio`, `gr.Dataframe.select`,
`gr.Tabs(selected=…)` с `id` вкладок, `gr.render`), `psycopg`.

**Storage**: PostgreSQL 17; изменений схемы нет (только чтение).

**Testing**: `pytest`, уровни tech-context. Модульные — `manual_route`, `manual_refusal`,
`route_line`, `SCREEN_NOTES` по кодам, `build_table_view` (слова совпадают с
`render_table_text` на тех же ответах), `cell_target`, `questions_ready` по службам.
Интеграционные — `ask_routed` на синтетических договорах с подставной моделью и
записанными ответами фичи 10 (`RecordedModel`, `tests/recordings/10-table-answers/`) и
поисковыми фейками фичи 08: совпадение с выводом `ask --auto` (SC-001 по построению);
`ask --auto` до и после переноса — тот же текст и `--json`; `table_fingerprint` меняется
от решения, проверок, удаления договора и не меняется без изменений; обработчики окна
без браузера (вопрос, отказ, смена маршрута, переходы, «устарел»); `field_link` против
кнопки «Открыть» 12d. Браузер — quickstart А2 и Б.

**Target Platform**: macOS (ноутбук аналитика) и Linux x86_64.

**Project Type**: CLI-приложение с локальным веб-экраном, один пакет.

**Performance Goals**: показ ответа добавляет к времени `ask --auto` не больше 2 с
(SC-004): один вызов `load_rows` для отпечатка на перерисовку; таблица ответа — до `list_rows` строк
сразу.

**Constraints**: FR-011 (результаты общих функций не меняются, база только читается);
12a FR-011 (ничего о договорах в журнал и терминал); текст и значения договоров на экране
— через `md_text` и ячейки `Dataframe`; `gr.State` хешируем (`QuestionEntry` `eq=False`);
одна модель — один запрос (`_MODEL_LOCK`, `concurrency_id="model"`).

**Scale/Scope**: новые модули `asking.py`, `routeview.py`; изменения `routing.py`
(`manual_route`), `render.py` (выделить `route_line`, `table_head`, `table_cell_text`,
`excluded_line`), `cli.py` (`_cmd_ask_auto` через `ask_routed`), `screenview.py`
(`questions_ready` по языковой модели, область «questions» при недоступном поиске),
`screen.py` (выбор маршрута, ответ по таблице, кнопка другого маршрута, переходы, `id`
вкладок, `field_link`, выделение выбора договора из `on_select`); документация.

Неясностей (NEEDS CLARIFICATION) нет: вопросы закрыты уточнениями 2026-12-08 и research.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип / раздел | Как выполняется в плане | До | После |
|---|---|---|---|
| I. Данные не покидают машину | Модели локальные, как у `ask --auto`; ничего в журнал и терминал; новых сетевых обращений нет | ✅ | ✅ |
| II. Исходный файл — источник истины | Значение из ответа по таблице одним щелчком открывает страницу с выделенной цитатой | ✅ | ✅ |
| III. Нет значения без цитаты | Ответ по таблице — те же значения и пометки, что в командной строке; исправленное аналитиком помечено | ✅ | ✅ |
| IV. «Не найдено» допустимо | «Таких договоров нет», «не учтено» по причинам — как в командной строке | ✅ | ✅ |
| V. Сначала замер | SC-001/SC-004 — проверка аналитика по quickstart Б; правила маршрута не меняются | ✅ | ✅ |
| VI. Этапы независимы | Экран этапов не запускает | ✅ | ✅ |
| VII. Сомнительное — человеку | «Не учтено» с причинами и переход к договору; ответ по таблице только по проверенным значениям (уточнение) | ✅ | ✅ |
| VIII. Простота (4.4.0) | Экран ничего не пишет; порядок «маршрут → ответ» один для командной строки и экрана; новых зависимостей и таблиц нет | ✅ | ✅ |
| Технический контекст | Решений не меняет | ✅ | ✅ |
| Разработка с ИИ-агентом | Модели в автотестах — подставные и записанные ответы фичи 10; критическое — Opus (ниже) | ✅ | ✅ |

**Результат**: нарушений нет.

## Отступления от части B и спецификации, дополнения

| # | Что было | Что в плане | Почему | Где записано |
|---|---|---|---|---|
| 1 | Часть B: «лучше одна общая функция» | `asking.ask_routed`; `ask --auto` переводится на неё без изменения вывода | Совпадение экрана и CLI по построению | research R-1 |
| 2 | FR-002: «теми же словами, что командная строка» | Строка маршрута — те же слова; пометки — те же коды, слова экрана без команд и параметров CLI | Указания «docreader ask-table», «--document» на экране вводят в заблуждение | research R-3 |
| 3 | 12c: окно активно при трёх службах | Активно при языковой модели; маршрут «текст» без поиска — причина в строке состояния | Уточнение 2026-12-08 (фича 11 FR-008) | research R-8 |
| 4 | 12c: `render.COUNTING_WARNING` над ответом по тексту | `SCREEN_COUNTING` с предложением «Выполнить по таблице» | US2 п. 3 | research R-3 |
| 5 | — | `RouteDecision.method = "manual"` | Строка «выбран вручную» тем же способом | research R-2 |
| 6 | 12a: вкладки без `id` | `id` «questions», «documents», «queue» | Переключение вкладки из ответа | research R-7 |

## Распределение по моделям (CLAUDE.md «Model routing»)

Критические (Opus пишет тесты и код):
- `routing.manual_route` и `asking.manual_refusal` — правила маршрута и отказа;
- `asking.ask_routed` и перевод `cli._cmd_ask_auto` на неё — порядок «маршрут → ответ»,
  от которого зависит SC-001;
- `asking.table_fingerprint` — правило «ответ устарел»;
- `screenview.questions_ready` по службам маршрута — правило, когда окно вызывает модели.
По умолчанию (Opus — тесты, Sonnet — код): `routeview.py` (строка маршрута, пометки,
`build_table_view`, `cell_target`); выделение `route_line`, `table_head`,
`table_cell_text`, `excluded_line` в `render.py`; `screen.field_link`; обработчики окна
(выбор маршрута, кнопка другого маршрута, таблица ответа, переходы, «устарел»), выделение
выбора договора из `on_select`; документация.
Механические (Haiku): `id` вкладок левой колонки.

## Project Structure

### Documentation (this feature)

```text
specs/019-route-on-screen/
├── spec.md
├── plan.md                  # этот файл
├── research.md              # Phase 0: R-1–R-9
├── data-model.md            # Phase 1
├── quickstart.md            # Phase 1: А — сервер разработки, Б — ноутбук аналитика
├── contracts/route-window.md
├── checklists/requirements.md
└── tasks.md                 # /speckit-tasks
```

### Source Code (repository root)

```text
src/docreader/
├── asking.py        # новый: Routed, ask_routed, manual_refusal, table_fingerprint
├── routeview.py     # новый: RouteLineView, TableView, TableRowView, SCREEN_NOTES,
│                    #   SCREEN_COUNTING, COLUMN_FIELDS, build_route_view, build_table_view, cell_target
├── routing.py       # + manual_route (method="manual")
├── render.py        # + route_line, table_head, table_cell_text, excluded_line (выделены)
├── cli.py           # _cmd_ask_auto → asking.ask_routed
├── screenview.py    # questions_ready по языковой модели; область «questions» без поиска
└── screen.py        # выбор маршрута, ответ по таблице, кнопка другого маршрута, переходы,
                     #   id вкладок, field_link, open_document (из on_select)

tests/
├── unit/test_manual_route.py          # manual_route
├── unit/test_routing_render.py        # (есть) + route_line
├── unit/test_render_table_parts.py    # table_head, table_cell_text, excluded_line; вывод ask-table прежний
├── unit/test_routeview.py             # пометки, build_table_view против render_table_text, cell_target
├── unit/test_screenview.py            # questions_ready по службам
├── integration/test_asking.py         # ask_routed: таблица/текст/вручную, совпадение с ask --auto; manual_refusal
├── integration/test_ask_auto_cli.py   # (есть) держит текст, --json и коды ask --auto при переносе
├── integration/test_table_fingerprint.py
└── integration/test_screen_route.py   # обработчики окна, переходы, field_link, «устарел»
```

**Structure Decision**: один пакет `src/docreader`; Gradio только в `screen.py`; порядок
«маршрут → ответ» — в `asking.py`, данные для показа — в `routeview.py`, без Gradio.

## Complexity Tracking

Отступлений от принципов нет.
