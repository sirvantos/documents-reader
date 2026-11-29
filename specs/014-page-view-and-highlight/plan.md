# Implementation Plan: Просмотр страницы договора с подсветкой цитаты

**Branch**: `014-page-view-and-highlight` | **Date**: 2026-11-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/014-page-view-and-highlight/spec.md` (уточнения
2026-11-29); технические заметки — часть B `docs/features/12b-page-view-and-highlight.md`
(где расходится со спецификацией, верна спецификация); общие правила экрана —
`specs/013-web-screen-shell/spec.md`; общие решения — `docs/tech-context.md`.

## Summary

Правая колонка экрана 12a получает просмотр страницы: поля «Документ», «Цитата»,
«Страница», кнопки листания, изображение страницы с выделенными строками цитаты
и сообщения на русском. Сборка данных — новый модуль `pageview.py` без Gradio: цитата
(диапазон `#start-end` или текст, найденный `textnorm.locate`) → строки по `text_span` →
прямоугольники из `page_text` → PNG той же функцией `pageimage.render_page`, что страницы
проверки фич 02 и 06 (R-1). Решение «что выделять и что сказать» — чистая функция
`place_quote` с четырьмя правилами FR-004 (R-3). Изображение готовится только для
открываемой страницы и лежит во временной папке экрана (R-5). Развёрнутые при
распознавании сканы поворачиваются в положение для чтения (`render_page(turn=…)`, R-6).
Исходный файл сверяется по SHA-256 (R-7), устаревшая цитата отмечается (R-8). Итог SC-003
записывается в таблицу результатов командами `eval highlight pick|load` и новым этапом
`highlight` (миграция 0009, R-9).

## Technical Context

**Language/Version**: Python 3.12, окружение — `uv`

**Primary Dependencies**: новых нет. Gradio 6.32.0 (12a), `pypdfium2` и Pillow (уже
в `pageimage.py`), `psycopg`.

**Storage**: новых таблиц нет. Миграция `0009_highlight.sql` добавляет этап `highlight`
в проверку `eval_result.stage` (R-9). Экран ничего не пишет в базу (12a FR-015); PNG
страниц — во временной папке экрана `screen/tmp/<порт>/pages/`, очищается при запуске
и остановке (12a). Файл отметок SC-003 — в `$DOCREADER_DATA_DIR/eval/`.

**Testing**: `pytest`, уровни tech-context. Модульные — `place_quote` на синтетических
участках и строках (правила (а)–(г), две страницы, несмежные строки), `parse_quote_input`,
поворот `render_page(turn=…)` на картинке с известными прямоугольниками.
Интеграционные — `open_view` на синтетических договорах (`make_contract_ru` — 3 страницы;
листание — `make_digital(pages=12)`; страница с `/Rotate`; сканы `rotated_90`/`rotated_180` с записанным
распознаванием `tests/recordings/13-scan-recognition/tesseract/` — `rotated_90`, `rotated_180`, `page_rotate_90`), отсутствующий и изменённый файл, устаревший
диапазон, страница вне документа, только одна отрисовка на запрос; `eval highlight
pick|load` на значениях полей, вставленных тестом; миграция 0009. Браузера в автотестах
нет: экран проверяется `curl` (А3) и quickstart Б.

**Target Platform**: macOS (ноутбук аналитика) и Linux x86_64.

**Project Type**: CLI-приложение с локальным веб-экраном, один пакет.

**Performance Goals**: SC-001 — страница с выделением ≤ 2 с на ноутбуке (ориентир).
Одна страница при 110 точках на дюйм; хеш оригинала — один раз на документ (R-7, R-11).

**Constraints**: без языковой модели (FR-003); `DOCREADER_FORBID_MODELS=1` не мешает
просмотру — моделей в нём нет; исходный файл только читается (FR-009); изображения
и файл отметок — только в папке данных (принцип I); в терминал и журнал экрана текст
договора не попадает (12a FR-011).

**Scale/Scope**: 2 новых модуля (`pageview.py`, `highlight_eval.py`), правки
`pageimage.py` (`DPI`, `turn`), `review.py` (берёт `DPI` из `pageimage`), `screen.py`
(область), `cli.py` (`eval highlight`), `outcomes.py` (`EvalStage.HIGHLIGHT`), `render.py` (слово этапа
и итог записи `highlight`), миграция
0009, синтетический случай с прерванными строками цитаты, документация (tech-context,
README, CLAUDE.md «Commands»).

Неясностей (NEEDS CLARIFICATION) нет: вопросы закрыты уточнениями 2026-11-29. Открыто
то, что проверяется только на ноутбуке: SC-001 и SC-003 (quickstart Б).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип / раздел | Как выполняется в плане | До | После |
|---|---|---|---|
| I. Данные не покидают машину | Изображения страниц — во временной папке экрана в папке данных, удаляются при остановке; файл отметок — в папке данных; ни одной внешней загрузки (12a FR-002) | ✅ | ✅ |
| II. Исходный файл — источник истины | Переход от цитаты к месту на странице за один шаг — цель фичи; оригинал только читается и сверяется по SHA-256 (R-7) | ✅ | ✅ |
| III. Нет значения без цитаты | Место цитаты находит программа (`textnorm.locate`, `text_span`), не модель (FR-003) | ✅ | ✅ |
| IV. «Не найдено» допустимо | «Цитата не найдена в тексте» — сообщение, а не ошибка; ничего не выделяется наугад | ✅ | ✅ |
| V. Сначала замер | SC-003 — запись в таблицу результатов (R-9); порогов без замера нет (R-3) | ✅ | ✅ |
| VI. Этапы независимы | Просмотр читает сохранённые результаты 01, 03, 05, 13 и ничего не запускает | ✅ | ✅ |
| VII. Сомнительное — человеку | Частично отмеченная, многократная, устаревшая цитата и изменённый оригинал получают сообщение с причиной | ✅ | ✅ |
| VIII. Простота | Экран только показывает; одна отрисовка для экрана и страниц проверки; новых зависимостей нет | ✅ | ✅ |
| Технический контекст | Без изменений решений; команды `eval highlight` — в README и CLAUDE.md | ✅ | ✅ |
| Разработка с ИИ-агентом | Моделей нет; правила решения и миграция — Opus (ниже) | ✅ | ✅ |

**Результат**: нарушений нет.

## Отступления от части B и спецификации, дополнения

| # | Что было | Что в плане | Почему | Где записано |
|---|---|---|---|---|
| 1 | Часть B: «вход — документ, страница или цитата (диапазон)» | Цитата — диапазон или текст; на экране диапазон пишется `#start-end` | Уточнение 2026-11-29 (два вида) | research.md R-2 |
| 2 | Часть B: «повёрнутая страница» без подробностей | Два поворота: `/Rotate` (уже учтён) и `page_recognition.turn` (новое в `render_page`) | Развёрнутый при распознавании скан иначе показан боком | research.md R-6 |
| 3 | — | Сверка SHA-256 оригинала при первом открытии документа | Особый случай «исходный файл изменён» нельзя распознать без хеша | research.md R-7 |
| 4 | SC-003: «записано в таблицу результатов» | `eval highlight pick|load`, этап `highlight`, миграция 0009 | Уточнение 2026-11-29 | research.md R-9 |

## Распределение по моделям (CLAUDE.md «Model routing»)

Критические (Opus пишет тесты и код): миграция 0009 и `EvalStage.HIGHLIGHT`; правило
решения `place_quote` (FR-004 (а)–(г), части, несмежные строки); защиты приватности
области — изображения только во временной папке экрана, ничего в журнал, сверка
оригинала только на чтение.
По умолчанию (Opus — тесты, Sonnet — код): `parse_quote_input`; `open_view` (сборка
`PageView`, сообщения о документе и файле, устаревшая цитата, кэш изображений, блокировка
pdfium); `render_page(turn=…)`; обработчики области в `screen.py` после её каркаса; `highlight_eval`
(выборка, файл, загрузка, слово этапа и итог записи в `render.py`); документация.
Механические (Haiku; CLAUDE.md: генераторы синтетических файлов, разбор аргументов CLI):
перенос `DPI`; синтетический случай с прерванными строками; разбор аргументов
`eval highlight` в `cli.py`.

## Project Structure

### Documentation (this feature)

```text
specs/014-page-view-and-highlight/
├── spec.md
├── plan.md                  # этот файл
├── research.md              # Phase 0: R-1–R-11
├── data-model.md            # Phase 1: QuoteInput, PageRequest, Placement, Note, PageView, файл отметок, миграция 0009
├── quickstart.md            # Phase 1: А — сервер разработки, Б — ноутбук аналитика
├── contracts/page-view.md   # Phase 1: программный вход и область на экране
├── contracts/cli.md         # Phase 1: eval highlight pick|load
├── checklists/requirements.md
└── tasks.md                 # /speckit-tasks
```

### Source Code (repository root)

```text
src/docreader/
├── migrations/0009_highlight.sql   # новый: этап highlight в eval_result.stage
├── outcomes.py              # + EvalStage.HIGHLIGHT
├── pageimage.py             # + DPI (из review.py), render_page(..., turn=0)
├── review.py                # DPI из pageimage
├── pageview.py              # новый: QuoteInput, parse_quote_input, place_quote, PageRequest, PageView, open_view — без Gradio
├── highlight_eval.py        # новый: pick (файл отметок), load (запись этапа highlight)
├── screen.py                # + область просмотра в правой колонке
├── render.py                # + слово этапа и итог записи highlight (eval results, eval show)
└── cli.py                   # + eval highlight pick|load

tests/
├── unit/test_pageview_place.py      # новый: правила (а)–(г), части, несмежные строки
├── unit/test_pageview_input.py      # новый: #start-end, текст, пусто
├── unit/test_pageimage_turn.py      # новый: поворот изображения и прямоугольников
├── integration/test_pageview.py     # новый: open_view на синтетических договорах и сканах
├── integration/test_screen_page_view.py  # новый: обработчики области, папка изображений, журнал
├── unit/test_make_pdfs.py           # новый: договор с прерванными строками цитаты
├── integration/test_highlight_eval.py  # новый: pick, load, ошибки файла, запись
├── integration/test_migration_0009.py  # новый: этап highlight принят, прежние записи целы
└── synthetic/make_pdfs.py           # + договор, где строки цитаты прерваны строкой другой колонки
```

**Structure Decision**: один пакет `src/docreader`, как в прежних фичах; граница 12a
«Gradio только в `screen.py`» сохраняется: `pageview.py` и `highlight_eval.py` без Gradio.

## Complexity Tracking

Отступлений от принципов нет.
