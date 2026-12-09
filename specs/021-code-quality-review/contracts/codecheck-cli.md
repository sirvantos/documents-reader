# Контракт: `scripts/codecheck.py` и шаг проверки кода

## Запуск

```
uv run python scripts/codecheck.py                # все проверки DR (обычная проверка кода)
uv run python scripts/codecheck.py --exceptions   # список всех исключений с причинами (FR-004)
uv run python scripts/codecheck.py --duplicates   # замер дублирования: порог, пар, доля (SC-002)
uv run python scripts/codecheck.py PATH…          # только эти файлы или папки (для тестов)
```

Правила и списки — `pyproject.toml`, `[tool.codecheck]` (data-model, раздел 1). Корень
проекта — папка с этим `pyproject.toml`; `--config FILE` задаёт другой (тесты).
Только стандартная библиотека; сети, базы и папки данных не касается; читает только файлы
`.py` из `paths` и `test_paths` и `pyproject.toml`.

## Вывод

Находки, по строке, в порядке файл → строка:

```
src/docreader/foo.py:12:5: DR101 адрес не на этой машине: https://example.org/…
src/docreader/foo.py:40:1: DR104 запись в файл в модуле не из writer_modules — добавьте модуль с причиной или уберите запись
src/a.py:10-31 ~ src/b.py:200-222: DR201 повтор 134 лексем (порог 100)
src/docreader/bar.py:7:20: DR301 исключение без причины: # noqa: S608
== codecheck: 4 находки
```

Без находок — одна строка `== codecheck: находок нет`. Текст причин — по-русски, с
подсказкой, что сделать (как ошибки команд).

`--exceptions`: по строке на исключение — `место  коды  причина`, затем исключения уровня
правила из `pyproject.toml` (`S101`, `S311`, `writer_modules`, `network_modules`), итог —
число по кодам.

`--duplicates`: `порог N лексем; пар M (из них с исключением K); доля X,X% лексем src+scripts`,
затем пары по убыванию длины.

## Коды выхода

| Код | Когда |
|---|---|
| 0 | находок нет (`--exceptions`, `--duplicates` — всегда 0, если конфиг читается) |
| 1 | есть находки |
| 2 | ошибка конфигурации: нет `[tool.codecheck]`, неверный тип, пустая причина в таблице |

## Коды находок

| Код | Где действует | Исключение |
|---|---|---|
| DR101 адрес не на этой машине | src, scripts, tests | `# noqa: DR101 — причина` |
| DR102 сетевой клиент вне `network_modules` | src, scripts, tests | модуль в `network_modules` или `# noqa` |
| DR103 программа, отправляющая данные с машины | src, scripts, tests | `# noqa: DR103 — причина` |
| DR104 запись в файлы вне `writer_modules` | src, scripts | модуль в `writer_modules` |
| DR105 своя проверка «внутри папки данных» вне `config.inside_data_dir` | src, scripts | `# noqa: DR105 — причина` |
| DR106 закрытый ключ или токен | src, scripts, tests | `# noqa: DR106 — причина` |
| DR107 клиент HTTP без `trust_env=False`; клиент OpenAI, у которого `http_client` — не прямой вызов клиента httpx; любой вызов `requests` — урок L-04 | src, scripts | `# noqa: DR107 — причина` на первой строке вызова |
| DR201 повтор не короче порога | src, scripts | `# noqa: DR201 — причина` на строке фрагмента |
| DR302 `except`, всё тело которого `pass`, `...`, строка документации, `continue` или возврат пустого (`None`, `""`, `b""`, `()`, `[]`, `{}`, `set()`…; `0` и `False` — ответ, не пустое) — урок L-09 | src, scripts | `# noqa: DR302 — причина` на первой строке `except` |
| DR301 исключение без причины | src, scripts; в tests — для S105–S107 и DR-кодов; `pyproject.toml` — коды `S` в `ignore` и `per-file-ignores` ruff без комментария-причины | — |

## Шаг в обычной проверке кода

`scripts/check.sh`: после `== mypy` — `== codecheck` → `uv run python scripts/codecheck.py`.
ruff запускается как раньше; правила `S` входят в его конфигурацию.

`compose.yaml`, сервис `lint`: `ruff check . && mypy && python scripts/codecheck.py`.
