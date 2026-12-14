# Решения по модели — Lab4

14.12.2026 · роль «Модель», AI Engineer.
[Требования](https://sii.sergeivolchkov.ru/labs/lab4) · [метрики/ограничения](experiments/lab4.md) · [ADR-003](adr/003-model-safety-pipeline.md).

## ML-004: два прохода и явная политика сборки I

Статус: opt-in исследовательский кандидат, default/live остаётся baseline Lab3.

Проблема: A пропускал critical и неверно копировал цитаты. B/C не исправили
critical на tune; D улучшил safety, но остались пропуски/ложные тревоги.
Контрастный E и fixed-action F не гарантировали валидную сборку; F находил
четыре известных риска в focused pass, но ordinary metadata блокировало один.
Короткий H ухудшил tune recall. Все неудачные исходы сохранены.

Решение I: оставить pinned локальную Qwen3-4B-4bit и неизменённые модельные
запросы F. Safety определяется отдельно; ordinary извлекает код/номера
фрагментов. Host разрешает ID в точные Unicode-цитаты и назначает metadata:
обычные жалобы medium, not_delivered high, safety critical; owner доставки
marketplace, остальных seller. Owner — рабочая маршрутизация, не вина.
Action — фиксированный нейтральный русский шаблон по коду.

Внутренний контракт I явно допускает advisory severity/owner/action, но
не использует их. Невалидный JSON, неизвестный/дублированный код, неверный ID
и root schema не ремонтируются. Ordinary safety-hint не дублирует focused
safety; при отрицательном focused и положительном ordinary — явная ошибка
SAFETY_DISAGREEMENT. Публичный POST/OpenAPI и атомарность порции прежние.

Доказательства: A/D — реальные paired генерации; F/I — A/B сборки на тех же
154 реальных F-generations (0 новых вызовов I reprocessing). F-ошибки не
переписаны. Свежий HTTP I batch из четырёх critical проверен отдельно, включая
новую генерацию с другим batch. Все results совпали с assembly I.

Цена: coarse severity и owner теряют тонкую модельную градацию/неоднозначность.
Два прохода увеличивают холодные tokens/time; ложные critical и низкие
precision/recall остаются. Test уже изучался, diagnostic написан агентом;
нужны независимый Quality holdout и semantic evidence review. Это не готовый MVP.
RAG не применяется: задача — извлечение из самого отзыва.

## ML-005: проверенный extraction cache для новой попытки той же порции

Ключ: SHA-256(worker-token namespace, batch_id, весь ReviewInput,
model revision + prompt/tool implementation version). TTL чтения 24h,
≤1000 записей, private SQLite 0600. Просроченные строки удаляются при следующей
записи; TTL не гарантирует немедленного физического удаления с диска.

Только analyzed после schema/evidence; на cache-hit проверяется заново.
needs_review/ошибки не записываются. Успешные отзывы могут пережить ошибку
порции в частном кэше, но публичный ответ остаётся атомарным. Изменение
batch/токена/входа/версии приводит к новой генерации. Старый idempotency cache
хранит ответ конкретной попытки отдельно.

Цена: локальный диск и фрагменты отзывов в игнорируемом AI_RUNTIME_DIR.
По умолчанию TRACE_CAPTURE_CONTENT=0; SQLite/секреты не публикуются.
Cloud API 0 ₽, ранее установленные веса, новых тарифов нет. Электричество и
амортизация не измерены. Реальный cold/cache/restart замер — [ml-cost](ml-cost.md).

C и G сокращали контекст с потерей recall, оба отклонены. Сокращение без потери
качества пока не подтверждено; принятая оптимизация — кэш без изменения results.

## Включение и откат

I: AI_MODEL_MODULE=ml.models.candidate_v4, отдельный AI_RUNTIME_DIR и локальный
порт. Переменная проверяется по allowlist двух модулей. Для отката верните
ml.models.baseline и перезапустите свой API с новым runtime либо новыми ключами
попыток. Прежние idempotency ответы специально сохраняются до TTL.

Render relay не знает о внутренних проходах; живой сервис/агент Lab3 этим PR
не переключались. Совместное переключение — отдельный шаг после ревью команды.

## Ревизия 2 — действующее решение S2

Решения выше относятся к первой ревизии I и сохраняются как история. Теперь
выбран opt-in `ml.models.candidate_v4r2`: новый бесплатный pinned instruct
checkpoint + R-context + application guards S2. Подробные причины, альтернативы
и цена — [ADR-004](adr/004-instruct-model-and-guards.md).

До guards LLM-R: precision 94,1%, recall 91,4%; после прозрачной S2 policy:
100% / 94,3%, все неизменённые targets пройдены на известном development test.
Правила по тексту не содержат IDs/expected labels. Модельная severity явно
рекомендательная; public priority/metadata защищены приложением. JSON/code/IDs
не ремонтируются. Неудачные исходники/прогоны и original R сохранены.

В production только frozen train-context, не Quality test data. KV-cache общего
префикса приватен и не содержит текущих reviews, extraction cache отдельно.
Проверены новая генерация после restart, нулевой cache reuse на 100 свежих
анализах, budget AI-этапа 159,97 s. Это не полный CSV-to-report benchmark.

Понадобилась только бесплатная загрузка 2,263 GB; API 0 ₽. Тест уже изучался;
независимая human-проверка и общекомандный production rollout остаются отдельно.
