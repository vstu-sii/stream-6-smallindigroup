# Бесплатное подключение модели к Render

**Подключено 13.12.2026:** [API](https://smallindigroup-model-api.onrender.com), [Swagger](https://smallindigroup-model-api.onrender.com/docs), [Render dashboard](https://dashboard.render.com/web/srv-dcfg67lg1s2s73ag64fg).
Deploy dep-dcfg67tg1s2s73ag65h0: Live, исходный код cbfa618.
[Доказательство реального внешнего POST](experiments/results/lab3/render-smoke.json): без токена 401, с токеном 200, идемпотентный повтор идентичен; также проверена порция с жалобой и без жалоб.
Клиентский env для приватной передачи команде — `.runtime/team-client.env`. Токены не публикуются.


Выбран режим **исходящего HTTPS relay**:

`команда → Render Free API ⇄ агент на Mac → локальный AI API → Qwen3-4B`.

Mac сам забирает задания через HTTPS/443. Входящий порт на Mac не открывается,
Cloudflare и домен не требуются. Первый вариант Cloudflare Quick Tunnel не
смог установить TLS-соединение на 7844 в текущей сети; проверки TLS/VPN не
отключались. Поэтому активное подключение использует только Render.

## Бесплатная конфигурация

[Render Blueprint](../render-ai.yaml): `plan: free`, Auto-Deploy Off,
`Dockerfile.ai`, ветка `lab3-model-prototype`, health `/health`. Это отдельный
AI-сервис; командный UI Delivery не переключается. В workspace проверены
Hobby, отсутствие карты и начислений, $0 monthly build spend limit,
750 free instance hours, 5 GB bandwidth, 500 build minutes на месяц.
Платные API, диски, workers и тарифы не используются.

## Render env

| Ключ | Значение |
|---|---|
| `AI_MODE` | `relay` |
| `AI_WORKER_TOKEN` | Случайный секрет для клиентов API |
| `AI_RELAY_AGENT_TOKEN` | Другой секрет для Mac agent, не раздаётся клиентам |
| `AI_ATTEMPT_TIMEOUT_SECONDS` | `90` |

Локальный `.runtime/render.env` подготовлен только для приватного импорта в
Render. Секреты не коммитятся. Native-токен модели остаётся на Mac в
`.runtime/worker-token`, а агентский — в `.runtime/render-agent-token`.
Клиентский секрет — `.runtime/render-client-token`.

## Агент на Mac

Нужны pinned веса и окружение из [инструкции модели](model-service.md).
После создания сервиса Render используйте его проверенный HTTPS URL:

```sh
/path/to/mlx/python experiments/lab3/share.py start \
  --python /path/to/mlx/python \
  --model-dir /path/to/Qwen3-4B-4bit \
  --render-url https://smallindigroup-model-api.onrender.com
/path/to/mlx/python experiments/lab3/share.py status
/path/to/mlx/python experiments/lab3/share.py stop
```

Скрипт запускает local API и `ml.relay_agent`, сохраняет PID/URL в
`.runtime/sharing.json`. Не меняет параметры сна и не создаёт login item.
Mac должен оставаться включённым и не спать. При отключённом агенте API
возвращает MODEL_UNAVAILABLE, не выдумывает результат.

`/health` на Render показывает `model_connected`; успешный health до подключения
агента — только живой relay, не доказательство генерации. Подключение подтверждает
POST с реальным синтетическим отзывом и ответом с model_version/results.

## Вызов командой

`AI_API_URL=https://<service>.onrender.com`, `AI_API_TOKEN=<AI_WORKER_TOKEN Render>`.
POST `/internal/ai/reviews/analyze` использует прежний контракт, bearer и
Idempotency-Key. Рабочий async-клиент — [ml/client.py](../ml/client.py).
Секрет сообщается участникам приватно, не добавляется в URL/логи/публичный PR.

## Доставка, ошибки, перезапуски

В Render одна ограниченная очередь (одна незавершённая порция), два отдельных
права: client может отправлять/читать результат, agent — получать задания и
возвращать валидированный результат. Lease не позволяет старому ответу
переписать новое задание. Недостоверные цитаты/схема не публикуются как успех.

Исходный Idempotency-Key без изменений доходит до native API. При обрыве связи,
истечении lease и перезапуске Render он сохраняется. Канонический 24-часовой
SQLite-кэш находится на Mac; потеря памяти бесплатного Render ведёт к доставке
прежнего ключа, а не новой генерации. Временный ответ 409/429 не превращается
в окончательный; максимум одной новой генерации по терминальной ошибке
контролирует caller `ml/client.py` в общем deadline.

Native API действительно останавливает subprocess до 504. Relay возвращает
409 REQUEST_IN_PROGRESS, если за 25 секунд результат ещё не доставлен:
не утверждает, что удалённая генерация остановилась. Транспортный повтор
использует тот же ключ.

## Ограничения

Это учебный бесплатный доступ, не гарантия 24/7 и не прохождение PRD качества.
Mac/агент могут выключиться; после простоя Render может просыпаться около
минуты. Пока агент опрашивает очередь, сервис использует free instance hours.
[Официальные ограничения Render Free](https://render.com/docs/free).
При исчерпании бесплатных квот и отсутствии карты работа приостанавливается;
платёжный метод и paid instance не подключались. После добавления карты
условия оплаты нужно пересмотреть до дальнейшего использования.


## Действующий адрес и вызов

Для команды: `AI_API_URL=https://smallindigroup-model-api.onrender.com`, `AI_API_TOKEN` из приватного `.runtime/team-client.env`.
В текущей рабочей копии агент оставлен работающим. После перезагрузки Mac выполните start с `--render-url https://smallindigroup-model-api.onrender.com`. Макбук должен оставаться включённым и не спать.

```sh
set -a
source .runtime/team-client.env
set +a
curl -sS "$AI_API_URL/internal/ai/reviews/analyze" \
  -H "Authorization: Bearer $AI_API_TOKEN" \
  -H 'Idempotency-Key: demo-review:attempt-1' \
  -H 'Content-Type: application/json' \
  --data-binary @experiments/lab3/request.json
```

Передавайте клиентский env участникам приватно. Файл не входит в Git и не должен попадать в PR.
