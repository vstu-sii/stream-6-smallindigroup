# Lab3: AI Engineer — Prototype Deliverables

Рабочий baseline Qwen3-4B-4bit доступен команде через защищённый POST /internal/ai/reviews/analyze.

**Живой API:** https://smallindigroup-model-api.onrender.com/docs
**Интеграция и переменные:** docs/render-ai.md и docs/model-service.md.

Ветка зависит от PR #12 (Lab2); база PR пока lab2-model-design.

## Реализация

- ml/models/baseline.py: pinned MLX в отменяемом subprocess, структурированный выход и проверка цитат.
- backend/routers/ai.py: async API, bearer, SQLite idempotency на Mac ≥24 ч, ограничения и атомарные ошибки.
- ml/tracing/: OpenTelemetry SDK, локальные JSONL spans и dashboard.
- ml/client.py: повтор доставки тем же ключом, максимум одна новая генерация.
- backend/routers/relay.py + ml/relay_agent.py: бесплатный Render relay, Mac сам забирает задания через HTTPS/443. Нет входящего туннеля и платной облачной модели.
- Dockerfile.ai, render-ai.yaml: отдельный Free web service; командный сайт Delivery не переключён.

## Проверки

- 18 тестов model API/relay: auth, конфликт ключей, replay, timeout kill, network uncertainty, lease и восстановление после потери cloud-cache.
- Реальные HTTP-evals: 23 первых запроса и 23 cached replay; 23 LLM SDK spans, 20192 input / 1765 output tokens, cloud API cost 0 ₽.
- Реальный внешний Render: без токена 401, с токеном 200, replay идентичен. Порция из двух отзывов вернула жалобу и problems=[]; координаты цитаты проверены.
- Доказательство: docs/experiments/results/lab3/render-smoke.json. Код Live deploy: cbfa618, deploy dep-dcfg67tg1s2s73ag65h0.
- Docker собран; notebook выполнен и пересчитывает сохранённые результаты без новых LLM-вызовов.

## Бесплатность и доступность

Render Hobby/Free, карты нет, build spend limit $0, Auto-Deploy Off. Не подключены paid instance, диск, worker или платный API. Mac-агент оставлен работающим. Он требует включённого Mac без сна; команды start/status/stop в docs/render-ai.md. Клиентский env в .runtime/team-client.env передаётся только приватно, в Git не включён.

## Ограничения качества

Baseline пока не прошёл PRD: на fast15 precision 53,8%, recall 43,8%, critical_missed 4/4. Это рабочая исходная точка, не продуктовая приёмка. Пороги Quality не ослаблялись; полный runtime100 не измерен. UI/storage и общая командная сдача требуют интеграции Delivery.
