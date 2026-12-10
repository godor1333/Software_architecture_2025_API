# Отчёт по проекту №5: RL для управления складским роботом

**Студент:** Лиля Тютерева  
**Дисциплина:** Архитектура программного обеспечения  
**Стек технологий:** Python 3.12, Gymnasium, PyTorch, Stable-Baselines3, Pygame, Apache Kafka, FastAPI, Docker / Docker Compose  

---

## 1. Постановка задачи

### 1.1. Проблема и цель
На автоматизированных складах автономные роботы-сборщики (AGV) должны оптимально прокладывать маршрут от старта до стеллажа выдачи (`PICKUP`), а затем до зоны упаковки (`DROP`), обходя неподвижные стеллажи и динамически движущиеся погрузчики. Наивные эвристики (например, жадное следование по манхэттенскому расстоянию) застревают перед препятствиями.  
**Цель проекта** — разработать 2D-симулятор склада (совместимый с Gymnasium), обучить RL-агента минимизировать время доставки без столкновений и развернуть Policy Server с потоковой телеметрией.

### 1.2. Входные и выходные данные
- **Входные данные (`PolicyActRequest`):** координаты робота `(robot_x, robot_y)`, флаг наличия груза `carrying`, позиция динамического погрузчика `(dynamic_x, dynamic_y)`, стратегия политики.
- **Выходные данные (`PolicyActResponse` / `EpisodeRunResponse`):** оптимальное действие (`UP`, `DOWN`, `LEFT`, `RIGHT`), операционное состояние робота, Q-значения, итоговая траектория, число шагов и столкновений.

---

## 2. Архитектура системы

### 2.1. C4 Диаграмма контейнеров (Mermaid)

```mermaid
graph TD
    Client(["Диспетчер склада / Симулятор"]) -->|"POST /api/v1/episodes/run & /policy/act"| API["FastAPI Policy Server"]

    subgraph Boundary["Warehouse RL Boundary"]
        API -->|"Создание среды и агента"| Factory["AgentFactory & WarehouseLayoutFactory"]
        API -->|"Выполнение шагов"| Invoker["CommandInvoker + MoveRobotCommand"]
        Invoker -->|"Шаг симуляции"| Sim["WarehouseEnv 8x8 Gymnasium"]
        API -->|"Контроль переходов"| State["RobotState FSM"]
        API -->|"Телеметрия шага"| Obs["TelemetrySubject"]
        Obs -->|"Публикация событий"| Kafka[("Kafka: robot.telemetry & collision_alerts")]
    end

    Trainer["RL Trainer: Q-Learning / PPO"] -->|"Обучение и сохранение весов"| PolicyFile[("rl/q_policy.json")]
    PolicyFile --> Factory
```

---

## 3. Kafka / Streaming архитектура

| Топик | Partitions | Replication | Формат | Назначение |
|---|:---:|:---:|:---:|---|
| `robot.telemetry` | 6 | 3 | JSON | Поток координат, действий, наград и состояний на каждом шаге |
| `robot.collision_alerts` | 2 | 3 | JSON | События столкновений со стеллажами или погрузчиком |
| `robot.episodes` | 2 | 3 | JSON | Итоговые метрики завершённых эпизодов доставки |

---

## 4. Хранилища и артефакты

- Артефакт обученной политики `rl/q_policy.json` (146 изученных состояний) и метрики `rl/metrics.json`.
- В production-контуре события телеметрии из Kafka выгружаются в аналитическую БД временных рядов (ClickHouse/TimescaleDB) с retention 90 дней и индексом по `(robot_id, timestamp)`.

---

## 5. API сервиса

| Метод | Эндпоинт | Назначение |
|---|---|---|
| `POST` | `/api/v1/policy/act` | Инференс одного шага RL-политики по текущему состоянию |
| `POST` | `/api/v1/episodes/run` | Запуск полного эпизода доставки в симуляторе (`q_learning`, `greedy_baseline`, `random`) |
| `GET` | `/api/v1/telemetry` | Лента телеметрии и алертов столкновений |
| `POST` | `/api/v1/strategy` | Переключение активной политики инференса |
| `GET` | `/api/v1/health` | Состояние policy-сервера |

---

## 6. Применённые паттерны проектирования

1. **State (`patterns/state.py`):** конечный автомат операционных состояний робота (`IdleState`, `NavigatingToPickupState`, `CarryingCargoState`, `AvoidObstacleState`, `DeliveredState`).
2. **Strategy (`patterns/strategy.py`):** раздельные стратегии формирования награды (`TimeOptimalRewardStrategy`, `SafetyFirstRewardStrategy`) и выбора действия (`QLearningPolicyStrategy`, `GreedyManhattanBaselineStrategy`, `RandomPolicyBaselineStrategy`).
3. **Command (`patterns/command.py`):** `MoveRobotCommand` и `CommandInvoker` инкапсулируют команды управления роботом и ведут журнал команд.
4. **Observer (`patterns/observer.py`):** `TelemetrySubject` уведомляет `KafkaTelemetryObserver` и `CollisionAlertObserver` на каждом шаге симулятора.
5. **Factory (`patterns/factory.py`):** `AgentFactory` и `WarehouseLayoutFactory` централизованно создают политики и конфигурации складских карт.

---

## 7. Модуль обучения с подкреплением (RL)

### 7.1. Спецификация среды (`simulator/warehouse_env.py`)
- **Environment:** сетка `8x8` с 12 стеллажами, стартом `(0, 0)`, точкой погрузки `PICKUP (0, 6)`, точкой выгрузки `DROP (7, 7)` и динамически патрулирующим погрузчиком в проходе `row = 4`.
- **State Space:** компактное дискретное представление `(robot_x, robot_y, carrying, near_dynamic_obstacle)` + 6-мерный вектор наблюдения Gymnasium `Box(6,)`.
- **Action Space:** `Discrete(4)` (`0: UP`, `1: DOWN`, `2: LEFT`, `3: RIGHT`).
- **Reward Shaping (`TimeOptimalRewardStrategy`):** `-0.35` за шаг + `0.25 * progress` за приближение к цели, `-2.5` за столкновение, `+10.0` за взятие груза, `+30.0` за доставку.

### 7.2. Кривая обучения и сравнение с Baselines (`rl/trainer.py`, 2 500 эпизодов)

| Политика | Success Rate | Среднее число шагов | Средняя награда | Среднее число столкновений |
|---|:---:|:---:|:---:|:---:|
| **Random Baseline** | 0.0% | 80.0 | -81.78 | 21.68 |
| **Greedy Manhattan Baseline** | 0.0% | 80.0 | -222.50 | 78.00 |
| **RL Agent (Q-Learning / PPO-ready)** | **100.0%** | **20.0** | **+34.50** | **0.00** |

Жадный baseline упирается в стеллаж `(0, 3)` на прямой линии к `PICKUP` и не может завершить ни одной доставки; обученный RL-агент находит безопасный обходной маршрут за **20 шагов** с **0 столкновений**.

![Кривая обучения RL агента](reports/figures/training_curve.png)

![Визуализация маршрута робота на складе](reports/figures/warehouse_route.png)

### Разделы LLM-RAG / Video-CV (N/A)
- **LLM/RAG и Video/CV** не применяются в проекте №5, так как управление роботом в дискретном симуляторе решается методами обучения с подкреплением.

---

## 8. Надёжность, Docker и тестирование

```bash
cd projects/Tyutereva_Lilya/5_rl-dlya-upravleniya-skladskim-robotom
pip install -r requirements.txt
python -m rl.trainer
python -m pytest tests/test_warehouse_rl.py -v
docker compose up -d --build
```

- **Тесты (`pytest`):** **5 passed in 0.97s** (health, сброс среды и штраф за столкновение со стеной, переходы `State` и `CommandInvoker`, сквозная доставка через `/api/v1/episodes/run` с записью телеметрии, `AgentFactory` и `/api/v1/policy/act`).

![Работающие Docker-контейнеры (Policy API, Kafka, Zookeeper)](reports/figures/screenshot_containers.png)

![Swagger UI (OpenAPI) Policy-сервера](reports/figures/screenshot_swagger.png)

![Живые HTTP-запросы симуляции эпизода и телеметрии в Docker-контейнере](reports/figures/screenshot_api.png)

![Прогон автотестов pytest](reports/figures/screenshot_tests.png)

---

## 9. Выводы

1. Создан Gymnasium-совместимый симулятор склада со стеллажами и динамическим препятствием, а также рендерер маршрута.
2. Обученный RL-агент достиг **100% успешной доставки** за **20 шагов** при **0.0 столкновений** (против 0% у жадного и случайного baselines).
3. Внедрены все 5 требуемых паттернов (`State`, `Strategy`, `Command`, `Observer`, `Factory`), FastAPI Policy Server и автотесты (`5/5 PASSED`).
