## Описание изменений

Lab4 по роли «Модель» / AI Engineer. Baseline A пропускал 4/4 известных critical; opt-in кандидат I выдаёт 4/4 в валидных публичных результатах. Два прохода, source-ID цитаты, фиксированные права evidence tool, явная политика severity/owner/action, приватный 24h extraction cache. По умолчанию остаётся baseline; работающие Render/Mac-агент не переключались.

509 реальных локальных генераций, cloud API 0 ₽. Сохранены неудачные A/B/C/D/E/F/H/G и протоколы. A/D — paired inference; F/I — A/B сборки на идентичных 154 реальных F-generations, без приписывания новых вызовов I. Свежий HTTP I batch из четырёх critical прошёл cold/replay/cache/restart/другой batch: все results совпали, SDK 16 generation spans + 8 cache-hit spans.

- [Отчёт и комплект пяти шагов](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/docs/experiments/lab4.md), [выполненный notebook](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/docs/experiments/lab4.ipynb).
- [Стоимость](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/docs/ml-cost.md), [решения/цена](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/docs/ml-changes.md), ADR-003.
- [Воспроизведение](https://github.com/vstu-sii/stream-6-smallindigroup/blob/lab4-model-infrastructure/experiments/lab4/README.md), ml/prompts_v2, ml/tools, raw/SDK traces в docs/experiments/results/lab4.

## Тип изменений

- [x] Новая функциональность
- [x] Исправление ошибки
- [x] Инфраструктура
- [x] Документация
- [ ] Рефакторинг

## Проверки

- [x] Ruff lint и format
- [x] 68 локальных backend/tool/cache/pipeline/Quality тестов
- [x] OpenAPI: 2 документа, 13 примеров
- [x] Notebook выполнен: 6 code cells, 0 errors; новые model calls не выполняет
- [x] report.py пересчитывает метрики, сверяет hashes/SDK counters и reprocessing с fresh HTTP
- [ ] Docker build: GitHub CI

## Дополнительная информация

Stacked PR: base `lab3-model-prototype`, зависит от #13 и далее #12. Модель/веса/SQLite/секреты не публикуются, новых платных ресурсов нет.

Это development retest после изучения test-ошибок, не независимый holdout. Diagnostic написан агентом, нужен Quality review. **2 ложных critical на основном test, precision 59,5%, recall 62,9%**; продуктовые пороги не достигнуты, runtime100 не измерен. Coarse severity/owner назначает host, а не модель. C/G сокращали контекст с потерей recall и отклонены; принятая оптимизация — кэш без изменения results. Кандидат не включается в живой сервис автоматически.
