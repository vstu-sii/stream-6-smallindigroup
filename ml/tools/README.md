# Инструменты модели: фиксированные права и точные цитаты

Модель не получает shell, файловый путь, URL или произвольное имя функции.
Пайплайн вызывает только два заранее заданных инструмента. Это ограничения
контракта и кода; отдельная песочница ОС для процесса не заявляется.

## evidence.verify/v1

Вход: `{"text":"abc DEF","quotes":["DEF"]}`.
Выход: `{"version":"evidence.verify/v1","valid":true,"spans":[{"text":"DEF","start":4,"end":7}]}`.
[input schema](evidence.schema.json), [output schema](evidence.output.schema.json), код [evidence.py](evidence.py),
обёртка [client.py](client.py).

Текст ≤4000 Unicode code points, до 20 непустых цитат; лишние поля запрещены.
CLI input ограничен 128 KiB UTF-8 bytes.
Capability `evidence.verify` проверяется до запуска в host и повторно в tool.
Команда subprocess фиксирована; payload не может подставить исполняемый файл,
путь или URL. Tool не содержит операций чтения файлов, сети или записи.
Дедлайн 2 секунды, при timeout subprocess.run убивает и дожидается дочернего
процесса. Реальный timeout проверен тестом, а не имитацией.

Ненайденная цитата: `valid=false`, `start=end=-1`. При отказе прав —
`PermissionError(TOOL_FORBIDDEN)`; некорректный ввод/вывод — явный ToolError;
таймаут — `ToolError(TOOL_TIMEOUT)`. Никакого пустого успешного анализа.
В native API ошибка инструмента завершает всю попытку 503 MODEL_UNAVAILABLE;
некорректная модельная структура/ID — 502 INVALID_MODEL_OUTPUT. Клиент может
использовать одну новую попытку с новым idempotency key в общем бюджете.
Повтор доставки прежней попытки использует прежний ключ.

## source-evidence/v1

[source.py](source.py): `segments(text, {"source.read"})` возвращает
`[{id,text,start,end}]`; `resolve(text,[id],capabilities)` возвращает
`[{text,start,end}]`. Capability `source.read` обязательна в коде. Строка ≤4000,
ID — существующие уникальные целые числа (bool запрещён). Исходный регистр,
символы и Unicode offsets сохраняются; ни пересказа, ни поиска в других отзывах.
Функция локальная и ограничена длиной строки; отдельного subprocess нет.
Общий native deadline 90 секунд охватывает оба инструмента и модель.

Модель выбирает ID как данные. Host разрешает только эти ID текущего отзыва,
затем независимо вызывает evidence.verify с двухсекундным timeout.
Инструменты не проверяют достоверность физического происшествия, семантическую
поддержку жалобы или вину продавца. Это проверяется Quality и человеком.

Проверки: `python -m pytest experiments/lab4/test_tool.py experiments/lab4/test_pipeline.py -q`.
