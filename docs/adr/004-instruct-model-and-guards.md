# ADR-004: instruct checkpoint, S2 guards и сохраняемый prefix-cache

Дата: 14.12.2026. Статус: выбран для opt-in AI-кандидата, supersedes эксперимент ADR-003; live Lab3 прежний.

## Контекст и решение

Ранний Qwen3-4B в новых LOO few-shot опытах не удержал качество. На тех же
L-примерах проверен бесплатный Qwen3-4B-Instruct-2507-4bit, pinned revision
50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b и опубликованный weights SHA-256.

Выбран R: полный guide, source only, без служебных ID/рейтинга в запросе.
12 team tune + один явно агентский low-severity пример зафиксированы в
production train-context; test labels не читаются runtime. Сильное сокращение
Q отклонено из-за потери качества. Вариант R сам даёт 94,1% precision / 91,4%
recall на известном test; application policy S2 улучшает конечный разбор.

JSON, коды и source IDs проверяются строго. Severity модели в приватном
протоколе рекомендательная; конечную priority задаёт приложение по виду
проблемы и факту цитаты. Маркеры инструкций/рекламы, явные tone cues, разрешившаяся
доставка и factual safety boundaries проверяются ограниченными правилами без
review IDs/expected labels. Это гибридный pipeline, не исправление JSON и не
утверждение о безошибочной LLM. Original R/ошибки остаются в raw.

Общий статический train-prefix кэшируется в RAM и private safetensors, клонируется
для каждого review. Текущий review в prefix не записывается. Модель/версия/tokens
входят в ключ, запись атомарная 0600. Extraction cache по namespace/batch/input/
version отдельный, 24h eligibility. Model process остаётся изолированным,
прерывание native deadline убивает процесс до terminal error.

## Цена решения

API 0 ₽; новая бесплатная загрузка 2,263 GB, prefix-file около 453 MB.
Электричество/амортизация не измерены. Логический prompt больше старого I,
экономится локальный prefill благодаря KV-cache; нельзя переносить это на
произвольный cloud tariff. Source-only context дал −1,03% logical input без
регрессии 17 targets при одинаковой S2 policy. Фактический AI-stage runtime100
с холодным prefix: 159,97 s; полный CSV-to-report путь не измерен.

Правила ограничены словарём и могут ошибаться на новых формулировках. Весь test
уже использовался при разработке; нужен новый human-labeled holdout. Подозрительный
отзыв не исключается и не объявляется доказанной накруткой. Оставшиеся ошибки
описаны в отчёте. Общекомандная приёмка/staging/Render rollout отдельно.

## Проверка и откат

[Полный отчёт](../experiments/lab4.md), [стоимость](../ml-cost.md), offline checker
с неизменёнными targets и canary, реальные fresh HTTP/SDK traces.

Opt-in AI_MODEL_MODULE=ml.models.candidate_v4r2 и новые pinned веса, отдельный
AI_RUNTIME_DIR. Откат — ml.models.baseline с исходными весами; старые attempt
keys возвращают сохранённый ответ до TTL, поэтому для нового анализа нужны
новые ключи либо отдельный runtime. Live Render этим PR не переключался.
