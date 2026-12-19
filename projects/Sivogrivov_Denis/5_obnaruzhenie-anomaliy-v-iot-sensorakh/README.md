# Обнаружение аномалий в IoT-сенсорах города

Сивогривов Д.Е. • МА 26 ПМ • Проект № 5

FastAPI и генератор передают в Kafka измерения четырёх станций. Обработчик сопоставляет результат Isolation Forest с порогом отклонения, сохраняет ряд в TimescaleDB и публикует тревоги. [Отчёт](REPORT.md) · [PDF](REPORT.pdf) · [Word](REPORT.docx)

## Запуск в Windows
Запустите Docker Desktop в режиме Linux-контейнеров. Распакуйте архив. В папке с docker-compose.yml введите powershell в адресной строке Проводника и нажмите Enter.

```powershell
docker compose up -d --build
docker compose ps -a
```

Контейнер topics создаёт топики один раз и завершается с кодом 0. Остальные шесть сервисов работают постоянно. При первом запуске дождитесь готовности Kafka и базы. Если запуск прервался из-за задержки, посмотрите журналы и повторите docker compose up -d.

- [Панель](http://localhost:8050/) и [Swagger](http://localhost:8050/docs)
- [Grafana](http://localhost:3050/d/city-iot) — admin / citydemo при первом запуске с параметрами по умолчанию. При необходимости откройте Dashboards → Городские датчики.
- [Тревоги](http://localhost:8050/alerts) и [результаты эксперимента](http://localhost:8050/metrics/offline)

Переменные DB_PASSWORD и GRAFANA_PASSWORD задаются в .env по образцу .env.example до первой инициализации томов. Для демонстрации достаточно значений по умолчанию. Используйте буквы и цифры для совместимости со строкой подключения. BROKER и DATABASE_URL заданы внутри Compose. API доступен только на локальном интерфейсе хоста, без авторизации.

## Демонстрация
Откройте POST /readings в Swagger → Try it out, замените пример целиком и нажмите Execute.

```json
{"sensor":"S01","temperature":81,"noise":58,"pm25":22,"humidity":55}
```

После ответа 202 найдите event_id в GET /readings и /alerts. Для повторной отправки сохраните event_id и ts из ответа и добавьте оба поля к исходным данным. На панели Grafana выберите последние 15 минут. Генератор отправляет новое измерение примерно раз в две секунды.

```powershell
docker compose exec api python -m unittest discover -s tests -v
docker compose exec api python smoke.py
docker compose exec api python -m app.evaluate
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic city.alerts.v1 --from-beginning --max-messages 1
docker compose logs --tail=80 detector api db kafka
```

Ожидаемый результат smoke.py в Docker — PASS kafka. Скрипт отправляет событие дважды и ищет одну строку и тревогу через API. Команда evaluate пишет файлы внутри контейнера. Для копирования на хост используйте docker compose cp api:/srv/artifacts/. ./artifacts/

## Локальный вариант без брокера
Python 3.12, SQLite, те же модель и обработчик. Автоматического генератора и Grafana в этом режиме нет. Не запускайте одновременно с Docker на том же порту.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.api:local --factory --port 8050
```

В другом окне PowerShell из той же папки выполните py smoke.py. Для остановки локального API нажмите Ctrl+C. Для остановки Docker с сохранением томов выполните docker compose down. Повторный запуск — docker compose up -d.

## Материалы
В artifacts лежат CSV с разметкой, метрики, схема OpenAPI локального запуска, журналы тестов и графики. В sql находится инициализация TimescaleDB, в grafana — источник данных и дашборд. В tests находятся модульные и интеграционные сценарии. Локальные тесты используют SQLite и имитацию брокера.

Для просмотра сохранённых данных без сервера откройте DEMO.html в браузере. На панели доступны 84 измерения и 7 тревог локального запуска. Меняйте станцию и показатель выпадающими списками.
