# Воспроизведение спайков Lab2

Это исследовательские CLI-пробы, не модельный HTTP-сервис. Нужен Apple Silicon,
Python/MLX из [lock-файла Lab1](../lab1/requirements-local.lock.txt), PyYAML и jsonschema.
Модели заранее скачаны; runner не загружает веса и не вызывает облачные API.
Фиксированные revision и SHA256 находятся в `docs/experiments/results/lab2/*/protocol.json`.
Промпт один для обеих моделей, не меняется после просмотра результатов test.

Из корня рабочей копии (`PYTHON` — путь к изолированному Python):

```sh
"$PYTHON" experiments/lab2/spike.py --name qwen4b --model-dir /path/to/Qwen3-4B-4bit --revision 4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25
"$PYTHON" experiments/lab2/spike.py --name qwen06b --model-dir /path/to/Qwen3-0.6B-4bit --revision 73e3e38d981303bc594367cd910ea6eb48349da8
"$PYTHON" experiments/lab2/summarize.py
```

Runner откажется перезаписывать существующую папку результата: для повторного
эксперимента используйте чистую копию, сохранив старые результаты отдельно.
Не запускайте модели параллельно при сравнении времени/памяти.

Для проверки схем нужны `openapi-spec-validator==0.9.0`, `PyYAML`, `jsonschema`:

```sh
"$PYTHON" experiments/lab2/check_contract.py
```

[Ноутбук](../../docs/experiments/lab2.ipynb) читает сохранённые результаты,
пересчитывает метрики через командный evaluator и проверяет целостность протокола.
Он не запускает долгую генерацию и не требует MLX/GPU. Для исполнения нужны
`nbformat`, `nbclient`, `ipykernel`, `jsonschema`, `PyYAML`, `openapi-spec-validator`.

Test-выборка Quality не передавалась модели вместе с разметкой; в контекст идёт
только поле input. Повторное использование опубликованного test для выбора
модели делает его development benchmark для команды: это не независимая
приёмка продукта. Эталоны и пороги не изменялись.

Первый неудачный протокол массива сохранён в snapshots как точный архив кода/промпта;
для исполнения архивного кода его нужно вернуть на исходный путь spike.py в отдельной копии.
Текущий runner используется без --batch-spike: он обрабатывает один объект на внутренний вызов.
Архив содержит тот же исторический флаг порционного опыта.

Проверочные зависимости зафиксированы в `requirements-check.txt`; фактические
версии библиотек модельных прогонов — в `docs/experiments/results/lab2/environment.json`.
Ruff E402 для spike.py намеренно исключён из проверки: путь репозитория
добавляется перед импортом командного evaluator при запуске CLI по имени файла.
