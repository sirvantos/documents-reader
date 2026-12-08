# Data Model: Проверка и исправление значений на экране (12e)

Новых таблиц нет. Меняются одна проверка столбца и один список этапов (миграция 0010,
research R-7); остальное — типы в памяти.

## Хранимое

### `field_decision` (фича 06, миграция 0008; меняется 0010)

| Столбец | Было | Стало |
|---|---|---|
| `answers_sha256` | `NOT NULL`, `^[0-9a-f]{64}$` | `NULL` допустим; `NULL` — решение с экрана; непустое — хеш файла ответов, как раньше |

Остальное без изменений: одна строка на (договор, поле) — действующее решение; вид
`confirm | correct | absent`; у `correct` — `value_text`, `value_normalized`, необязательный
`clause_key`; `system_result` и `system_normalized` — значение системы, по которому принято
решение; `decided_at`.

**Переходы**:

| Действие | Строка `field_decision` | Затем |
|---|---|---|
| подтвердить / исправить / «в договоре нет» (экран или файл ответов) | вставка или замена (`ON CONFLICT`) | `checks.recheck` документа |
| отменить (экран или `check undo`) | удаление | `checks.recheck` документа |
| повторное извлечение с другим значением | без изменений | статус `needs_review` + `system_changed` (правило 06) |
| удаление документа | удаляется каскадом | — |

### `field_status` (фича 06)

Не меняется. После решения его пересчитывает `checks.recheck` (`evaluate_document`):
действующее решение → `accepted` (+`human_confirmed` / `human_corrected`) или `not_found`
(+`human_absent`); значение системы изменилось → `needs_review` + `system_changed`; без
решения — статус по правилам.

### `eval_result.stage` (фича 02; меняется 0010)

Добавляется `review_time` — замер SC-004 (research R-9). Метрики записи:
`values`, `screen_seconds`, `page_seconds`, `screen_per_value`, `page_per_value`, `ratio`
(`screen_seconds / page_seconds`). Случаев (`eval_case`) нет.

## В памяти (`decisions.py`)

### `Action` (StrEnum)

`confirm`, `correct`, `absent`, `undo`.

### `Shown` (frozen dataclass, хешируемая)

Поле договора, каким его увидел аналитик (research R-4).

| Поле | Откуда |
|---|---|
| `document_id`, `field` | — |
| `system_result` | `field_value.result` (`found`, `not_found`, `rejected`, `failed`) |
| `system_normalized` | `field_value.value_normalized` |
| `status` | `field_status.status` |
| `flags` | `field_status.flags` (кортеж) |
| `decision_kind` | `field_decision.kind` или `None` |
| `decision_normalized` | `field_decision.value_normalized` или `None` |

Равенство двух записей — «ничего не изменилось» (FR-007).

### `Decision` (фича 06, `check_queue.Decision`; переезжает в `decisions.py`)

`kind`, `value_text`, `value_normalized`, `clause_key`. `check_queue` импортирует её
оттуда.

### Ошибки

| Класс | Когда | Текст (пример) |
|---|---|---|
| `DecisionRejected(code)` | исправление не приводится (`kind_invalid`), пусто (`empty`), пункта нет (`clause_unknown`), действие недопустимо (`not_allowed`) | «Не похоже на дату: …» / «Пункта 9.9 в договоре нет» |
| `Conflict` | показанное ≠ текущее под блокировкой | «Значение уже изменилось (другая вкладка, команда или повторное извлечение) — показано текущее состояние» |
| `UserError` (общий) | документ удалён, полей нет или устарели | как у `fields` |

Все — подклассы `DocreaderError`: экран показывает текст, команда печатает его с кодом 1.

## Очередь на экране (`check_queue.queue_cards`)

Карточка — тот же словарь, что в `cards.json` (`key`, `document_id`, `field`, `status`,
`reasons`, `flags`, `system`, `decision`), плюс для экрана: `quote_start`, `quote_end`,
`text_sha256` найденного значения (переход 12b). Порядок — `sort_cards`.

Состояние вкладки (`gr.State`, хешируемое):

| Поле | Смысл |
|---|---|
| `current` | ключ открытой карточки или `None` |
| `skipped` | `frozenset` ключей, пропущенных в этом сеансе |
| `shown` | `Shown` открытой карточки |

Выбор следующей: первая карточка после `current` в порядке очереди, не в `skipped`; после
конца — с начала; все оставшиеся пропущены — сообщение и «Начать заново» (очищает
`skipped`).

## Таблица полей (12d, `docview.FieldRow`)

Добавляются `actions: tuple[str, ...]` (допустимые `Action` по `allowed_actions`) и
`shown: Shown | None` (`None`, когда действий нет).
