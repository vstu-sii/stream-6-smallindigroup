# Lab4: итерации промптов и решения

Одна локальная pinned Qwen3-4B-4bit, revision
`4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25`, temp=0, seed=0, thinking=false.
Все исходы, включая неудачные, сохранены; hashes — в protocol.json.

| Arm | Изменение | Решение |
|---|---|---|
| A | точная копия Lab2/Lab3 | контроль |
| B | full safety-first | отклонён: critical пропущен на tune |
| C | compact safety-first | отклонён: critical пропущен, ниже recall |
| D | safety отдельно + ordinary, source IDs | полный A/D, остались пропуск и ложные тревоги |
| E | контрастное отрицание/выцветание/метафора | только tune, 11/12 valid |
| F | четыре поля проблемы, действие добавляет host | полный retest; ordinary safety metadata блокирует один critical |
| H | короткий code/IDs prompt + policy host | только tune, recall хуже F |
| I | неизменённые F requests + явная policy host из H | выбранный opt-in исследовательский кандидат |
| G | убрать metadata из ordinary payload I | только tune, отклонён по recall |

У I нет новых prompt-файлов: используются f-safety-triage.txt/f-ordinary.txt.
I сравнивается с F на идентичных 154 реальных raw-generations (новых вызовов
при reprocessing нет), затем проверяется свежим HTTP batch четырёх critical.
Исходные F-ошибки не исправлены задним числом.

Модель выбирает source IDs; host разрешает их в буквальные Unicode-цитаты.
Существование цитаты не доказывает её смысл. Severity/owner/action I задаёт
host: ordinary medium, not_delivered high, safety critical; owner доставки
marketplace, остальных seller — маршрутизация, не вина. Advisory metadata
модели явно допускается, но не используется. Неизвестный код, неверный ID,
JSON и root schema не исправляются. Противоречие двух safety-проходов —
явная ошибка, не пустой успешный результат.

[Метрики и ограничения](../../docs/experiments/lab4.md) · [план и поправки](../../experiments/lab4/protocol.md).
Промпты после измерений не изменяются. Live Render остаётся baseline Lab3.

## Действующая ревизия 2

I выше — исторический кандидат первой ревизии. Выбран новый бесплатный
Qwen3-4B-Instruct-2507-4bit, R (полный r2-l guide, без metadata) + S2 guards.
Frozen production-context — r2-contexts.json и r2-selection.json: 12 team tune
+ один явно агентский low-severity пример. В test labels runtime не обращается.

J/K/L/N на старом checkpoint сохранены как неудачные варианты. P/Q/R — полное
реальное сравнение контекстов нового checkpoint; Q ухудшил качество и отклонён.
R сам достигает 94,1% precision / 91,4% recall. S2 — отдельная прозрачная policy
iteration на тех же raw, не ремонт исходного R. Guardrails/цена/оставшиеся ошибки
описаны в итоговом отчёте. Сильное сокращение Q не выдаётся за экономию без потерь.
