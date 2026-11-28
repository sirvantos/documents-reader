# Data model: выбор маршрута вопроса (фича 11)

Таблиц и миграции нет: выбор маршрута ничего не читает из базы и не пишет (FR-012).
Решения — [research.md](research.md).

## `RouteDecision` (`routing.py`)

| Поле | Тип | Правило |
|---|---|---|
| `route` | `table` \| `text` | R-2, R-4 |
| `method` | `cues` \| `document` \| `default` | по признакам, по договору, по умолчанию |
| `group` | код группы признаков или нет | `count_contracts`, `list_contracts`, `contracts_filter`, `existence`, `content` (R-2); нет при `default`; при `document` — группа признаков, если была |
| `document_id` | `D-0015` или нет | только при `method = document` |
| `document_source` | `question` \| `parameter` \| нет | откуда взят договор (R-4) |
| `second_part` | bool | в другой части вопроса есть признак другого маршрута (FR-004) |
| `counting_cue` | код группы таблицы или нет | признак подсчёта договоров в вопросе (R-3) |
| `several_documents` | bool | в вопросе несколько идентификаторов реестра, `--document` нет |
| `version` | строка | `ROUTING_VERSION` (`11.1`) |

`to_json()` — все поля; текста вопроса нет. `label()` — название группы по-русски.

## Пометки вывода (`render.py`)

Коды: `second_part`, `default_route`, `not_a_count` (FR-007), `several_documents`,
`passages_ignored`, `include_unreviewed_ignored`, `table_no_answer` (FR-009). Текст каждой —
из кода и названий команд, без текста вопроса (R-5).

## Вопрос замера (`scripts/quickstart_routing.py`)

`RoutingQuestion(file_tag, number, text, route)`: `file_tag` — `table`, `text` или
`questions` (по ключу командной строки), `number` — номер в своём файле, `route` —
ожидаемый маршрут (вид файла или ключ `route` вопроса). Файлы — в папке данных.
