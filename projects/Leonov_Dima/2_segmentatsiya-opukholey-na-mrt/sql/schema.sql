-- Метаданные исследований и результаты сегментации
CREATE TABLE IF NOT EXISTS studies (
    study_id         TEXT PRIMARY KEY,
    patient_ref      TEXT,                       -- псевдонимизированный идентификатор пациента (без ФИО)
    filename         TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('queued', 'done', 'failed')),
    shape            JSONB,
    spacing          JSONB,                      -- шаг вокселя, мм
    model            TEXT,
    tumor_volume_ml  NUMERIC(10, 2),
    tumor_voxels     INTEGER,
    max_slice        INTEGER,
    error            TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at     TIMESTAMPTZ,
    processing_ms    INTEGER
);
CREATE INDEX IF NOT EXISTS studies_patient_idx ON studies (patient_ref, created_at DESC);
CREATE INDEX IF NOT EXISTS studies_status_idx ON studies (status) WHERE status <> 'done';

-- Очередь задач сегментации (Producer–Consumer, SELECT ... FOR UPDATE SKIP LOCKED)
CREATE TABLE IF NOT EXISTS seg_jobs (
    study_id    TEXT PRIMARY KEY REFERENCES studies(study_id) ON DELETE CASCADE,
    status      TEXT NOT NULL DEFAULT 'queued',
    attempts    INTEGER NOT NULL DEFAULT 0,
    locked_at   TIMESTAMPTZ,
    error       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS seg_jobs_queue_idx ON seg_jobs (created_at) WHERE status IN ('queued', 'running');
