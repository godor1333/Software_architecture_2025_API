CREATE TABLE IF NOT EXISTS decisions (id uuid PRIMARY KEY, payload jsonb NOT NULL, decision jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS decisions_created_idx ON decisions(created_at DESC);
