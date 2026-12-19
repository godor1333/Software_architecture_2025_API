# Исправление генерации NL→SQL

Распаковать в корень существующего проекта (где compose.yaml), заменить app/core.py и tests/test_core.py.

```powershell
docker compose up -d --build --no-deps api worker
docker compose exec api python -m pytest -q
docker compose exec api python -m app.demo --engine llm
```

LLM выбирает metric, dimension, filter, top в структурированном JSON; SQL строит сервер по прежнему каталогу и проверяет Validator. Резервный алгоритм не подменяет LLM. Смена префикса Redis предотвращает использование старых результатов. Запрос удаления таблицы отклоняется до обращения к модели.

Локальные тесты: 29/29, включая имитацию ответа Ollama. Реальный Ollama, SQLGlot в Docker и PostgreSQL нужно проверить на целевом ПК. Старые записи истории сохраняются. Ожидается DONE=3, REJECTED=1, ERROR=0; это не подтвержденный результат.
