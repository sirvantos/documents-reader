# Data Model: Одна команда обработки (фича 14)

Новых таблиц, столбцов и миграций нет. Команда читает и пишет те же таблицы, что этапы
(`document`, `stage_status`, `run` и таблицы результатов), только через их функции.
Единственное новое в базе — рекомендательная блокировка сеанса (research R-8), она ничего
не хранит.

## Изменения функций этапов (сигнатуры)

Шесть функций получают два необязательных параметра; без них поведение прежнее.

| Функция | `only` | `on_document` | Прочее |
|---|---|---|---|
| `recognition.recognize_documents` | + | + | — |
| `reading.read_documents` | + | + | — |
| `parsing.parse_documents` | + | + | — |
| `extraction.extract_documents` | + | + | — |
| `checks.run_checks` | + | + | + `label` (R-12) |
| `indexing.index_documents` | + | + | — |

- `only: Collection[str] | None` — сужает **выбор по умолчанию** этапа (без `seqs`/`ids`
  и `--all`) до этих идентификаторов `D-…`. Вместе с `seqs`/`ids` или `all_documents`
  (у `run_checks` — `all_`, `again`; у `recognize_documents` — ещё `force`, `pages`) —
  `ValueError` (ошибка программы, не пользователя: так `process` не вызывает).
- `on_document: Callable[[str, int, int], None] | None` — вызывается перед обработкой
  каждого выбранного документа: идентификатор, номер с 1, всего выбрано.

`guards.ModelsForbidden(EnvironmentProblem)` — новый подкласс; его бросают
`ocr_engines.load_engine`, `llm.load_client`, `embedding.load_embedder` при
`DOCREADER_FORBID_MODELS` (текст и код 2 прежние).

## Модуль `pipeline.py` (не хранится)

### `ProcessRequest`
| Поле | Тип | Смысл |
|---|---|---|
| `paths` | `list[Path]` | пути к файлам и папкам для приёма |
| `ids` | `list[str]` | идентификаторы `D-…` из аргументов |
| `label` | `str \| None` | метка всех запусков |

Пустые `paths` и `ids` — охват «все документы реестра» (`scope = None`). Аргументы есть,
но документов по ним нет (пустая папка, все файлы отклонены, все идентификаторы
неизвестны) — охват пуст (`scope = set()`), ничего не обрабатывается (research R-6).

### `ServiceProblem`
| Поле | Тип | Смысл |
|---|---|---|
| `stage` | `Stage` | этап, которому нужна служба |
| `service` | `str` | «движок распознавания» / «языковая модель» / «модель поиска» |
| `message` | `str` | сообщение исключения с подсказкой, как запустить |

### События (`ProcessEvent` — объединение)
| Событие | Поля |
|---|---|
| `IntakeDone` | `run_id`, `added`, `existing`, `rejected: dict[str, int]` (код причины → число), `report_path`, `interrupted` |
| `ServicesChecked` | `needed: list[str]`, `problems: list[ServiceProblem]` |
| `StageStarted` | `stage`, `number` (1…6), `total` (6), `documents` (допущено к этапу) |
| `DocumentStarted` | `stage`, `document_id`, `number`, `total` |
| `StageFinished` | `stage`, `run_id \| None`, `counts: dict[State, int]`, `stopped: str \| None`, `interrupted: bool` |

### `DocumentSummary`
| Поле | Тип | Смысл |
|---|---|---|
| `document_id` | `str` | `D-…` |
| `stages` | `dict[Stage, StageCell]` | по каждому этапу после команды |

`StageCell`: `state: State`, `reason: str | None`, `ran: bool` (этап выполнялся в этой
команде), `blocked: bool` (документ не был допущен к этапу: не выполнен ранний этап). Для невыполненного этапа, к которому документ не был допущен, `reason` — «не
выполнен этап «<имя>»» (research R-3), если в `stage_status` нет своей причины.

### `ProcessResult`
| Поле | Тип | Смысл |
|---|---|---|
| `intake` | `IntakeDone \| None` | итог приёма, если были пути |
| `unknown_ids` | `list[str]` | указанные, но не найденные в реестре |
| `services` | `ServicesChecked` | |
| `stage_runs` | `dict[Stage, int]` | номера запусков этапов этой команды |
| `documents` | `list[DocumentSummary]` | охват, по идентификатору |
| `outcome` | `Outcome` | `done` / `nothing_to_do` / `services_unavailable` / `stopped` / `interrupted` |
| `stop_reason` | `str \| None` | причина при `stopped` (служба перестала отвечать, модели запрещены) |
| `seconds` | `float` | общее время |

`exit_code(result)`: `interrupted` → 130; `services_unavailable`, `stopped` → 2;
`unknown_ids` не пуст → 1; иначе 0 (research R-9).

## Правило допуска (research R-3)

```
admitted(stage) = { d ∈ scope : ∀ s ∈ STAGES before stage: state(d, s) ∈ {done, needs_review} }
```
`scope = None` (без аргументов) → `only` для первого этапа — `None`, для следующих — все
документы реестра, допущенные по правилу (документы с «ошибкой» на раннем этапе исключены).

## Переходы состояний

Команда не вводит новых состояний и переходов: все переходы `stage_status` делают функции
этапов (`stages.set_state`, `reset_later`, `reset_stage`).
