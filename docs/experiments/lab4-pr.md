## Описание изменений

Lab4 по роли «Модель» / AI Engineer, итоговая ревизия S2. Предыдущий I не проходил product targets; теперь на известном 41-review test **precision 100%, recall 94,3%, critical missed/false critical 0**. Все 17 исходных targets из tests/evals/thresholds.json пройдены, пороги не изменены. Дополнительная диагностика: 24/24 valid, 12/12 рисков найдено, 0 ложных critical.

Выбран бесплатный pinned Qwen3-4B-Instruct-2507-4bit. Чистая LLM-R уже даёт 94,1% / 91,4%; S2 дополнительно применяет прозрачные text-grounded правила без review IDs/expected labels. Severity модели advisory, конечная priority/metadata защищены приложением. JSON/code/IDs не ремонтируются. Все исходные R/I ошибки сохранены.

925 реальных локальных генераций, cloud API **0 ₽**, weights/prefix binaries/секреты не публикуются. Новая бесплатная загрузка 2,263 GB. Static-prefix cache содержит только train-context, копируется для каждого review и сохраняется private safetensors. Extraction cache отдельно. Context P→R: −1,03% logical input без регрессии ни одного target; сильная компрессия Q отклонена по качеству.

Свежий HTTP smoke: четыре critical, идемпотентность, новый attempt с cache, restart, другой batch. **100 свежих анализов, 0 extraction hits, cold-prefix timed: 159,97 s**. Это AI-этап; полный CSV-to-report/Render cold start отдельно. Live Render/Mac agent Lab3 не переключались, default baseline прежний, новый module opt-in.

- [Итоговый отчёт](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/docs/experiments/lab4.md), [выполненный notebook](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/docs/experiments/lab4.ipynb).
- [Стоимость](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/docs/ml-cost.md), [ADR-004 и цена](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/docs/adr/004-instruct-model-and-guards.md).
- [Команды воспроизведения](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/experiments/lab4/revision2/README.md).

## Тип изменений

- [x] Новая функциональность
- [x] Исправление ошибки
- [x] Инфраструктура
- [x] Документация
- [ ] Рефакторинг

## Проверки

- [x] Ruff lint и format
- [x] 81 локальный backend/tool/cache/guard/Quality test
- [x] Все unchanged PRD targets + extra diagnostic + regression canary
- [x] Source/raw/SDK hashes и все 100 fresh HTTP результатов проверены офлайн
- [x] Notebook выполнен без ошибок, новых model calls при выполнении нет
- [ ] CI и Docker build нового коммита

## Дополнительная информация

Stacked PR: base lab3-model-prototype, зависит от #13/#12. Model binary не включён в Docker/репозиторий. Новый opt-in: AI_MODEL_MODULE=ml.models.candidate_v4r2, новые pinned веса, отдельный runtime и новые attempt keys.

Это известный development benchmark: test/diagnostic использовались при разработке, нужен новый human-labeled holdout. S2 — гибридный pipeline с ограниченными эвристиками, не безошибочная самостоятельная LLM. Остаются 2 пропущенных description_mismatch и одна ошибка tone. Общекомандный production-ready DoD/приёмка человеком отдельно.
