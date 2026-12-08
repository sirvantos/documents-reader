# Contract: решения аналитика на экране и в командах (12e)

Модель данных — [../data-model.md](../data-model.md); решения — [../research.md](../research.md).

## 1. Программный вход (`src/docreader/decisions.py`, без Gradio)

```text
allowed_actions(status, system_result, decision, stale) -> frozenset[Action]
current(conn, settings, document_id, field) -> Shown
    # DocreaderError: документ не найден, полей нет, проверки устарели
typed_decision(conn, document_id, field, text, clause) -> Decision      # kind=correct
    # DecisionRejected: empty | kind_invalid | clause_unknown
store_decision(conn, document_id, field, decision, system_result, system_normalized,
               answers_sha256: str | None) -> None                      # без транзакции и пересчёта
decide(conn, settings, shown: Shown, decision: Decision) -> Shown
    # одна транзакция: lock(doc, checks) → current == shown? → allowed? → store → recheck
    # Conflict | DecisionRejected(not_allowed) | DocreaderError; возвращает current() после записи
undo(conn, settings, document_id, field, shown: Shown | None) -> UndoResult
    # одна транзакция: lock → (shown: сверка) → allowed(undo)? → DELETE → recheck
    # UndoResult(document_id, field, had_decision: bool, status: str)
```

`check_queue.load_answers` вызывает `store_decision` (с хешем файла) и прежний `recheck`;
`parse_answers` — `typed_decision` для ответа `typed`. Коды ошибок файла ответов прежние,
плюс `clause_unknown`.

`check_queue.queue_cards(conn, settings) -> list[dict]` — карточки `build_queue` без
картинок и файлов, в порядке `sort_cards`; `build_queue` строится на ней.

## 2. Вкладка «Документы»: таблица полей (US1)

Под строкой поля, у которого `actions` не пусто, — кнопки в порядке: «Подтвердить»
(`confirm`), «Исправить» (`correct`), «В договоре нет» (`absent`), «Отменить решение»
(`undo`); кнопка уже принятого решения («Подтвердить» после «подтверждено», «В договоре
нет» после «в договоре нет») не показывается (R-6). «Исправить» показывает: поле «Значение, как в договоре», поле «Пункт
(необязательно)», «Сохранить» (и Enter в поле значения). После сохранения:

| Исход | Что видно |
|---|---|
| сохранено | таблица перерисована из базы; над ней «Сохранено: ‹поле› — ‹вид решения словами›» |
| `DecisionRejected` | причина рядом с полем ввода; введённое остаётся; ничего не записано |
| `Conflict` | «Значение уже изменилось…»; таблица перерисована с текущим состоянием |
| документ удалён / поля устарели | текст причины вместо таблицы (как 12d) |

Значение системы и строка решения показываются, как в 12d (`render.field_decision_line`).

## 3. Вкладка «Очередь» (US2)

Третья вкладка левой колонки, после «Вопросы» и «Документы» (дополнение 12a FR-005).

Сверху: «Осталось: N» (все карточки очереди в базе сейчас) и «пропущено в этом сеансе: K»,
если K > 0. Затем карточка:

```text
D-0007 · Сумма с НДС                        требует просмотра
Значение системы: 1 250 000,00 (как в тексте: «1 250 000,00 руб.»)
Причины: сумма прописью не совпадает с цифрами
⚠ Значение системы изменилось после решения (прежнее решение: исправлено — 1 200 000,00)
Цитата: «…»
[1 · верно] [3 · другое значение] [4 · в договоре нет] [0 · пропустить]
```

- для `rejected` вместо значения системы — «Предложение модели (не подтверждено): …», без
  перехода; «1 · верно» не показана, если `system_result != found`;
- при открытии карточки с найденным значением и цитатой область просмотра справа
  открывает страницу с выделением (как «Открыть» в 12d);
- «3 · другое значение» показывает поля значения и пункта и «Сохранить»; Enter в поле
  значения сохраняет;
- после сохранения или пропуска — следующая карточка (data-model, «Очередь на экране»);
  исходы ошибок — как в таблице раздела 2;
- пусто: «Значений для просмотра нет»; остались только пропущенные: «Остались только
  пропущенные: K» и кнопка «Начать заново»;
- «Обновить» перечитывает очередь (после команд в терминале).

### Клавиши

| Клавиша (`ev.code`) | Кнопка (`elem_id`) |
|---|---|
| `Digit1`, `Numpad1` | `review-confirm` |
| `Digit3`, `Numpad3` | `review-correct` |
| `Digit4`, `Numpad4` | `review-absent` |
| `Digit0`, `Numpad0` | `review-skip` |

Не срабатывают: фокус в `input`, `textarea`, `select`; нажат Ctrl, Alt или Meta; кнопка
не видна (`offsetParent === null`: вкладка «Очередь» закрыта или кнопки нет у карточки).
Скрипт передаётся в `launch(head=…)` строкой, без внешних ссылок.

## 4. Команда `docreader check undo`

```text
docreader check undo ID ПОЛЕ [--json]
```

`ПОЛЕ` — имя поля каталога (`contract_number`, `customer_name_short`,
`contractor_name_short`, `amount_without_vat`, `amount_with_vat`, `contract_end_date`).

| Случай | Вывод (текст) | Код |
|---|---|---|
| решение было | `D-0007 amount_with_vat: решение отменено; статус: требует просмотра` | 0 |
| решения не было | `D-0007 amount_with_vat: решения не было, ничего не изменено` | 0 |
| неизвестный документ, поле или нет извлечения | причина, как у `check` | 1 |
| проверки устарели | `Проверки D-0007 устарели — docreader check D-0007` | 1 |

`--json`: `{"document_id", "field", "had_decision", "status"}`. Значений нет: вывод можно
отправлять агенту (как вывод других `check`).

## 5. Команда `docreader eval review-time`

```text
docreader eval review-time --values N --screen MM:SS --page MM:SS [--label МЕТКА] [--json]
```

Записывает запись этапа `review_time` (data-model). Вывод: номер записи, `values`,
секунды на экране и на странице очереди, на одно значение, отношение. `N` ≥ 1, время > 0,
иначе код 1 с причиной. Вывод можно отправлять агенту.

## 6. Что не меняется

`check queue`, страница очереди и формат её файлов; `fields`, `list`, `ask-table`,
таблица полей 12d (кроме кнопок), просмотр страниц 12b.
