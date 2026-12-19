-- Аналитическое хранилище решений антифрода.
-- ReplacingMergeTree по tx_id: повторная доставка из Kafka (at-least-once) не создаёт дублей после слияния / FINAL.
CREATE TABLE IF NOT EXISTS tx_decisions
(
    tx_id             String,
    user_id           String,
    ts                DateTime,
    amount            Float64,
    merchant_category LowCardinality(String),
    ip_country        LowCardinality(String),
    device_id         String,
    score             Float32,
    decision          LowCardinality(String),
    decided_by        LowCardinality(String),
    model             LowCardinality(String),
    reasons           String,
    inserted_at       DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(inserted_at)
PARTITION BY toYYYYMM(ts)
ORDER BY (tx_id)
TTL ts + INTERVAL 2 YEAR;

-- Сводка по часам для дашборда (материализованное представление считает агрегаты при вставке)
CREATE TABLE IF NOT EXISTS decisions_hourly
(
    hour     DateTime,
    decision LowCardinality(String),
    cnt      UInt64,
    amount   Float64
)
ENGINE = SummingMergeTree
ORDER BY (hour, decision);

CREATE MATERIALIZED VIEW IF NOT EXISTS decisions_hourly_mv TO decisions_hourly AS
SELECT toStartOfHour(ts) AS hour, decision, count() AS cnt, sum(amount) AS amount
FROM tx_decisions GROUP BY hour, decision;
