# Lab4 — воспроизведение бесплатно

[Требования](https://sii.sergeivolchkov.ru/labs/lab4) · [протокол/поправки](protocol.md) · [отчёт](../../docs/experiments/lab4.md).

## Готовые измерения: без модели и без сети

Из корня этой ветки, Python 3.12:

```sh
python -m pip install -r backend/requirements-dev.txt
python experiments/lab4/report.py
PYTHONPATH=backend python -m pytest backend/tests experiments/lab4/test_tool.py experiments/lab4/test_pipeline.py experiments/lab4/test_cache.py -q
```

Установка пакетов использует интернет, не API-оплату. После установки report
и тесты офлайн. report сверяет source hashes, пересчитывает метрики/coverage,
SDK token counts, повторно обрабатывает реальные F-выходы по контракту I и
сравнивает их со свежим HTTP I. Notebook делает ту же проверку, новых генераций
при его выполнении нет. Для notebook нужны nbformat 5.11.1, nbclient 0.11.0,
ipykernel 7.4.0; установка только для повторного выполнения, готовые outputs
уже сохранены.

## Новые реальные прогоны: Apple Silicon и уже установленные веса

MLX 0.32.4, mlx-lm 0.32.2, Transformers 5.23.0; остальные зависимости
ml/requirements.txt. Qwen3-4B-4bit revision
`4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25`, weights SHA-256 в protocol.json.
Раннер не скачивает модель, HF offline включён. MODEL_PYTHON — Python MLX-venv,
без resolve symlink. Session должна быть новой; результаты не перезаписываются.

```sh
MODEL_PYTHON=/absolute/path/to/venv/bin/python
MODEL_DIR=/absolute/path/to/Qwen3-4B-4bit
"$MODEL_PYTHON" experiments/lab4/run_ab.py --model-dir "$MODEL_DIR" --session tune-new --split tune
"$MODEL_PYTHON" experiments/lab4/run_selected.py --model-dir "$MODEL_DIR" --session fresh-ai-new --split final --arms a i
"$MODEL_PYTHON" experiments/lab4/run_context_ablation.py --model-dir "$MODEL_DIR" --session context-new --split tune --arms g
"$MODEL_PYTHON" experiments/lab4/runtime_smoke.py --model-dir "$MODEL_DIR" --session runtime-new
```

run_selected.py — команда НОВОГО полного A/I end-to-end. Сохранённое исследование
использовало A/D и F inference, затем F/I assembly AB на идентичных ответах;
новый полный A/I не приписывается уже выполненным опытам. E/H — только tune.
Исторические раннеры и snapshots сохранены как provenance. replay_assembly.py
— исходный writer эксперимента I; для безопасной повторной проверки готовых
артефактов используйте report.py, который переобрабатывает F без перезаписи.

Runtime-smoke создаёт отдельный localhost API и случайный временный bearer,
закрывает сервер после опыта. Четыре known critical, повторы/перезапуск с
кэшем, другой batch с новой генерацией, 401 без токена. SQLite/секреты под
.runtime, в Git только synthetic результаты и трассы без auth. Существующий
Render/агент Lab3 не переключается. Раннер ждёт уже активную Lab3-порцию;
посторонняя нагрузка не изолирована, это не полный runtime100 benchmark.

I — F requests и явная host policy metadata, не JSON repair. Test уже изучался,
diagnostic написан агентом и требует Quality review. Precision/recall и ложные
тревоги пока не проходят продуктовую приёмку. Подробнее — в отчёте.
