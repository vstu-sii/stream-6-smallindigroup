# Lab3: AI Engineer — Prototype Deliverables

Рабочий внутренний AI endpoint принимает порцию отзывов, вызывает локальный
Qwen3-4B-4bit, валидирует JSON и точные цитаты, возвращает структурированный
результат или типизированную атомарную ошибку. Повтор с прежним ключом берёт
сохранённый результат; конфликт тела и параллельная генерация запрещены.

Зависит от PR #12 (Lab2); до его merge базовая ветка — lab2-model-design.

## Реализация

- ml/models/baseline.py: pinned MLX baseline в отменяемом subprocess.
- backend/routers/ai.py и backend/model_app.py: async API, SQLite idempotency ≥24 ч, auth, limits, atomic errors.
- ml/tracing/: OpenTelemetry SDK, локальный JSONL exporter, loopback dashboard.
- ml/client.py: transport retry тем же ключом, максимум одна новая генерация с новым ключом.
- Dockerfile.ai/compose.ai.yml: Linux HTTP proxy, модель остаётся на Mac.
- docs/model-service.md: команда запуска, env, Docker и путь вызова с Render.

## Проверки и факты

- Реальный fast HTTP-eval: 23 первых запроса + 23 cached transport replay, ровно 23 LLM SDK spans.
- 21 HTTP 200 и 2 HTTP 502 из-за неточных цитат. На 15 test: precision 53,8%, recall 43,8%, critical_missed 4/4.
- 20192 input / 1765 output tokens, mean HTTP 8,63 с, p95 9,46 с; cloud API cost 0 ₽.
- Docker-образ собран; Linux Docker → host.docker.internal → native Mac MLX вернул 200 с problems=[].
- API unit/integration tests включают crash-safe cache, timeout kill, capacity, malformed output, proxy uncertainty, SDK exporter и retry bounds.
- Notebook пересчитывает сохранённые метрики и токены, проверяет связь spans с запросами; без новых LLM-вызовов.

## Материальные ограничения

Quality gates PRD не пройдены, CI rules-пороги не ослаблялись и не выданы за
успешный LLM eval. Контрольный runtime100 не измерен. Cold model process per
portion пока медленный. Одна реплика/uvicorn worker, для масштабирования нужен
общий idempotency store.

Живой Render → Mac требует публичного HTTPS ingress и приватных env-настроек
Delivery. В этой ветке проверен код proxy, а не изменён действующий Render;
публичный туннель автоматически не открыт. Сквозной UI/storage и командная
сдача Lab3 остаются зонами совместной интеграции.
