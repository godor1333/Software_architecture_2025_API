CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Сырая телеметрия: гипертаблица, разбивка на чанки по 1 дню, сжатие старше 7 дней, хранение 90 дней
CREATE TABLE IF NOT EXISTS telemetry (
    ts           TIMESTAMPTZ NOT NULL,
    machine_id   TEXT        NOT NULL,
    temperature  REAL, vibration REAL, load REAL, rpm REAL, current REAL
);
SELECT create_hypertable('telemetry', 'ts', chunk_time_interval => INTERVAL '1 day', if_not_exists => TRUE);
CREATE INDEX IF NOT EXISTS telemetry_machine_ts ON telemetry (machine_id, ts DESC);
ALTER TABLE telemetry SET (timescaledb.compress, timescaledb.compress_segmentby = 'machine_id');
SELECT add_compression_policy('telemetry', INTERVAL '7 days', if_not_exists => TRUE);
SELECT add_retention_policy('telemetry', INTERVAL '90 days', if_not_exists => TRUE);

-- Почасовые агрегаты (continuous aggregate) — для дашборда и карточки станка
CREATE MATERIALIZED VIEW IF NOT EXISTS telemetry_hourly WITH (timescaledb.continuous) AS
SELECT time_bucket('1 hour', ts) AS bucket, machine_id,
       avg(temperature) AS avg_temp, avg(vibration) AS avg_vib, max(vibration) AS max_vib, avg(load) AS avg_load
FROM telemetry GROUP BY bucket, machine_id WITH NO DATA;
SELECT add_continuous_aggregate_policy('telemetry_hourly', start_offset => INTERVAL '3 days', end_offset => INTERVAL '1 minute',
                                       schedule_interval => INTERVAL '5 minutes', if_not_exists => TRUE);

-- Прогнозы модели (раз в 10 минут на станок)
CREATE TABLE IF NOT EXISTS predictions (
    ts           TIMESTAMPTZ NOT NULL,
    machine_id   TEXT        NOT NULL,
    probability  REAL        NOT NULL,
    model        TEXT,
    features     JSONB,
    PRIMARY KEY (machine_id, ts)
);
SELECT create_hypertable('predictions', 'ts', chunk_time_interval => INTERVAL '7 days', if_not_exists => TRUE);

-- Тревоги и их подтверждение инженерами
CREATE TABLE IF NOT EXISTS alerts (
    alert_id     TEXT PRIMARY KEY,
    machine_id   TEXT NOT NULL,
    ts           TIMESTAMPTZ NOT NULL,
    severity     TEXT NOT NULL CHECK (severity IN ('warning', 'critical')),
    probability  REAL NOT NULL,
    reasons      JSONB,
    status       TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged')),
    ack_by       TEXT,
    ack_at       TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS alerts_open_idx ON alerts (ts DESC) WHERE status = 'open';
CREATE INDEX IF NOT EXISTS alerts_machine_idx ON alerts (machine_id, ts DESC);
