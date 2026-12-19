CREATE TABLE IF NOT EXISTS frames(id uuid PRIMARY KEY,camera text NOT NULL,ts timestamptz NOT NULL,inference_ms real NOT NULL,boxes jsonb NOT NULL);
CREATE INDEX IF NOT EXISTS frames_ts ON frames(ts DESC);
CREATE TABLE IF NOT EXISTS incidents(id uuid PRIMARY KEY,frame_id uuid REFERENCES frames(id) ON DELETE CASCADE,kind text NOT NULL,person_index int NOT NULL);
CREATE INDEX IF NOT EXISTS incidents_frame ON incidents(frame_id);
CREATE INDEX IF NOT EXISTS incidents_kind ON incidents(kind);
CREATE USER grafana_reader WITH PASSWORD 'demo_reader';
GRANT CONNECT ON DATABASE safety TO grafana_reader;
GRANT USAGE ON SCHEMA public TO grafana_reader;
GRANT SELECT ON frames,incidents TO grafana_reader;
