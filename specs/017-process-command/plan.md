# Implementation Plan: Одна команда обработки

**Branch**: `017-process-command` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/017-process-command/spec.md` (уточнения
2026-12-02); технические заметки — часть B `docs/features/14-process-command.md`.

## Summary

Новая команда `docreader process [ПУТЬ|ID…] [--label] [--json]` и модуль `pipeline.py`:
блокировка «одна обработка» (`pg_try_advisory_lock`), приём путей (`intake.run_intake`),
проверка служб этапов, у которых есть работа, затем этапы по порядку `STAGES` — этап
за этапом, каждый один раз, через функции отдельных команд. Функции этапов получают
параметр `only` (сужает их собственный выбор по умолчанию) и `on_document` (ход работы);
своей логики этапов у `pipeline` нет. Документ допускается к этапу, только если все ранние
этапы выполнены. Ход работы — события; из них строятся текст (stderr — ход, stdout —
сводка) и JSON Lines для экрана 12g. Вывод без имён файлов и текста договоров.

## Technical Context

**Language/Version**: Python 3.12, окружение — `uv`

**Primary Dependencies**: новых нет. `psycopg` (рекомендательная блокировка), `argparse`.

**Storage**: PostgreSQL; новых таблиц и миграций нет.

**Testing**: `pytest`, уровни tech-context. Модульные — правило допуска, выбор служб
по кандидатам, разбор аргументов, коды завершения, отрисовка сводки и JSON Lines.
Интеграционные — `process` на синтетических договорах с поддельными службами
(`use_engine`, `ScriptedModel`, `HashEmbedder`, `DownEmbedder`); параметр `only`
у каждой функции этапа; сравнение с семью командами (SC-002); прерывание; блокировка.
Реальные модели — quickstart Б.

**Target Platform**: macOS (ноутбук аналитика) и Linux x86_64.

**Project Type**: CLI-приложение, один пакет.

**Performance Goals**: SC-004 — не дольше суммы семи команд + 5 % (ориентир, замер на
ноутбуке). Накладные расходы `pipeline` — несколько запросов `stage_status` на этап.

**Constraints**: вывод без имён файлов и текста (принцип I, R-11); на сервере разработки
модели не запускаются (`ModelsForbidden`, R-4); поведение отдельных команд не меняется.

**Scale/Scope**: 1 новый модуль (`pipeline.py`); параметры `only`/`on_document`
в шести функциях этапов, `label` в `run_checks`; `guards.ModelsForbidden` в трёх
загрузчиках; `render.py` (ход, сводка, JSON Lines); `cli.py` (подкоманда); документация
(README, CLAUDE.md, tech-context).

Неясностей (NEEDS CLARIFICATION) нет: вопросы закрыты уточнениями 2026-12-02 и research.md.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип / раздел | Как выполняется в плане | До | После |
|---|---|---|---|
| I. Данные не покидают машину | Только локальные службы этапов; в выводе нет имён файлов и текста договоров (R-11), тест | ✅ | ✅ |
| II. Исходный файл — источник истины | Приём — функция `add`, копии не меняются | ✅ | ✅ |
| III. Нет значения без цитаты | Извлечение — функция фичи 05 без изменений | ✅ | ✅ |
| IV. «Не найдено» допустимо | Не затрагивается | ✅ | ✅ |
| V. Сначала замер | Этапы не меняются, замер качества не нужен; SC-004 — ориентир, замер на ноутбуке | ✅ | ✅ |
| VI. Этапы независимы и перезапускаемы | Этапы не вызывают друг друга; `pipeline` вызывает их по очереди, каждый читает сохранённый результат; отдельные команды остаются; повтор не создаёт дубликатов (R-2) | ✅ | ✅ |
| VII. Сомнительное — человеку | «Требует просмотра», «ошибка», отклонённые файлы и недопущенные этапы — в сводке с причиной | ✅ | ✅ |
| VIII. Простота | Без новых таблиц, зависимостей и признака остановки «на вырост» (R-9); блокировка — средство PostgreSQL | ✅ | ✅ |
| Технический контекст | Решений не меняет; договорённость о `process` дописывается в «Договорённости между этапами» (R-14) | ✅ | ✅ |
| Правила кода | События и итог — `dataclass`; `except Exception` нет (ошибки документов ловят этапы); состояния — из `stages.py` | ✅ | ✅ |
| Разработка с ИИ-агентом | Моделей на сервере нет; тесты на синтетике с подделками | ✅ | ✅ |

**Результат**: нарушений нет.

## Отступления от части B и спецификации, дополнения

| # | Что было | Что в плане | Почему | Где записано |
|---|---|---|---|---|
| 1 | Часть B: «вынести тела команд из `cli.py` в функции» | Не нужно: функции уже в модулях; добавляются `only` и `on_document` | Тела команд — только вызов и печать | research.md R-1, R-2 |
| 2 | Часть B: «функция принимает признак остановки» | Не делается: Ctrl+C в командной строке; признак добавит 12g | Принцип VIII | research.md R-9 |
| 3а | Research R-11 (первая версия): причины этапов уже очищены | Причины `failed` чтения и распознавания и `needs_review` распознавания заменяются постоянным текстом; хранимые причины не меняются | В них первая строка сообщения исключения (analyze C1); очистка в этапах — вне рамок | research.md R-11; spec.md FR-008 |
| 3 | Spec FR-008: «имена файлов» в выводе | Имён файлов нет: счётчики отклонённых и путь отчёта приёма | Принцип I: в именах — названия реальных договоров | research.md R-11; spec.md FR-008 |
| 4 | Уточнение 2026-12-02, вопрос 5: «пропущен с той же причиной» | Причина называет невыполненный ранний этап | Причины команд советуют отдельную команду | research.md R-3; spec.md Edge Cases |
| 5 | Spec сценарий 3.1: «ничего не обрабатывается» | Приём выполняется до проверки служб; этапы — нет | Какие службы нужны, известно после приёма (сканы) | research.md R-5; spec.md |
| 6 | Spec FR-011: «не создаёт записей о запусках» | Не создаёт записей о запусках **этапов**; приём путей пишет свою, как `add` | Без приёма не узнать, новые ли файлы | research.md R-7; spec.md |
| 7 | — | `guards.ModelsForbidden` и пропуск его в проверке служб | Edge case «модели запрещены» и проверка служб автотестами | research.md R-4 |
| 8 | — | `label` у `run_checks` | Метка всех запусков (Assumptions) | research.md R-12 |

## Распределение по моделям (CLAUDE.md «Model routing»)

Критические (Opus пишет тесты и код):
- правила решения `pipeline`: допуск документа к этапу (R-3), охват команды (R-6),
  «делать нечего» (R-7), коды завершения и их порядок (R-9);
- проверка служб: какие службы нужны по кандидатам, сбор всех недоступных, пропуск
  `ModelsForbidden` (R-4) — касается защиты, не дающей моделям работать на сервере;
- `guards.ModelsForbidden` в трёх загрузчиках (защита «модели запрещены»);
- защита приватности вывода: нет имён файлов и текста (R-11), тест на узнаваемых именах;
- блокировка «одна обработка» (R-8);
- `pipeline.process` целиком — порядок этапов, сборка событий и `ProcessResult`,
  остановка, прерывание и повтор: это одна функция с правилами допуска и остановки,
  делить её между моделями нельзя;
- тест сравнения с семью командами (SC-002): тест пишет Opus, а правки по нему — в тех же
  правилах `pipeline`.

По умолчанию (Opus — тесты, Sonnet — код): параметры `only` и `on_document` в шести
функциях этапов, `label` в `run_checks`; отрисовка хода, сводки и JSON Lines;
документация (без тестов).

Механические (Haiku): подкоманда `process` в `cli.py` (аргументы, вызов, печать) —
поверх готовых функций и отрисовки; вспомогательный код тестов (синтетическая папка,
установка поддельных служб).

## Project Structure

### Documentation (this feature)

```text
specs/017-process-command/
├── spec.md
├── plan.md                     # этот файл
├── research.md                 # Phase 0: R-1–R-14
├── data-model.md               # Phase 1
├── quickstart.md               # Phase 1: А — сервер разработки, Б — ноутбук аналитика
├── contracts/process-cli.md    # Phase 1: команда, вывод, коды, программный вход
├── checklists/requirements.md
└── tasks.md                    # /speckit-tasks
```

### Source Code (repository root)

```text
src/docreader/
├── pipeline.py      # новый: ProcessRequest, события, ProcessResult; process, check_services, admitted, exit_code
├── guards.py        # + ModelsForbidden
├── ocr_engines.py   # load_engine → ModelsForbidden
├── llm.py           # load_client → ModelsForbidden
├── embedding.py     # load_embedder → ModelsForbidden
├── recognition.py   # + only, on_document
├── reading.py       # + only, on_document
├── parsing.py       # + only, on_document
├── extraction.py    # + only, on_document
├── checks.py        # + only, on_document, label
├── indexing.py      # + only, on_document
├── render.py        # + ход, сводка, JSON Lines process
└── cli.py           # + подкоманда process

tests/
├── unit/test_pipeline_rules.py        # допуск, охват аргументов, коды, выбор служб
├── unit/test_render_process.py        # сводка, ход, JSON Lines, нет имён файлов
├── unit/test_llm_guard.py, test_embedding_guard.py, test_ocr_engines_guard.py  # + ModelsForbidden
├── integration/process_fixtures.py    # синтетическая папка и поддельные службы (T001)
├── integration/test_process_fixtures.py
├── integration/test_stage_only.py     # only и on_document у шести этапов
├── integration/test_process.py        # сценарии 1–4, особые случаи, прерывание, запрет моделей
├── integration/test_process_cli.py    # подкоманда: аргументы, --json, коды
├── integration/test_process_output_guard.py  # нет имён файлов и текста (R-11)
├── integration/test_process_lock.py   # одновременный запуск
└── integration/test_process_parity.py # SC-002: process против семи команд
```

**Structure Decision**: один пакет `src/docreader`; логика команды — в `pipeline.py`,
печать — в `render.py`, `cli.py` только связывает.

## Complexity Tracking

Отступлений от принципов нет.
