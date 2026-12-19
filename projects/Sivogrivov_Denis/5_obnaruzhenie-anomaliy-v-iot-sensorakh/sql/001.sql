CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE TABLE IF NOT EXISTS readings(
 ts timestamptz NOT NULL, event_id text NOT NULL, sensor text NOT NULL,
 temperature double precision NOT NULL, noise double precision NOT NULL,
 pm25 double precision NOT NULL, humidity double precision NOT NULL,
 score double precision NOT NULL, anomaly boolean NOT NULL, factor text NOT NULL,
 deviation double precision NOT NULL, PRIMARY KEY(ts,event_id));
SELECT create_hypertable('readings','ts',chunk_time_interval=>INTERVAL '1 day',if_not_exists=>TRUE);
CREATE INDEX IF NOT EXISTS by_station ON readings(sensor,ts DESC);
CREATE INDEX IF NOT EXISTS by_event ON readings(event_id);
CREATE INDEX IF NOT EXISTS by_alert ON readings(ts DESC) WHERE anomaly;
SELECT add_retention_policy('readings',INTERVAL '90 days',if_not_exists=>TRUE);
