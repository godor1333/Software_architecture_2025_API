"""Repository + хранилище объектов.

ObjectStorage   — S3-совместимое хранилище файлов (raw/, masks/, previews/): S3Storage (клиент minio-py) / LocalStorage;
StudyRepository — метаданные исследований и результаты в PostgreSQL (PgStudyRepository) / в памяти;
JobQueue        — очередь задач сегментации (Producer–Consumer) в PostgreSQL: SELECT … FOR UPDATE SKIP LOCKED.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path


class ObjectStorage(ABC):
    @abstractmethod
    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None: ...

    @abstractmethod
    def get(self, key: str) -> bytes: ...


class LocalStorage(ObjectStorage):
    def __init__(self, root: str = "storage") -> None:
        self.root = Path(root)

    def put(self, key, data, content_type="application/octet-stream"):
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, key):
        return (self.root / key).read_bytes()


class S3Storage(ObjectStorage):
    def __init__(self, endpoint: str, access: str, secret: str, bucket: str = "mri") -> None:
        from minio import Minio

        self.c, self.bucket = Minio(endpoint, access_key=access, secret_key=secret, secure=False), bucket
        for attempt in range(60):  # хранилище может стартовать позже сервиса
            try:
                if not self.c.bucket_exists(bucket):
                    self.c.make_bucket(bucket)
                break
            except Exception:
                if attempt == 59:
                    raise
                time.sleep(2)

    def put(self, key, data, content_type="application/octet-stream"):
        self.c.put_object(self.bucket, key, io.BytesIO(data), len(data), content_type=content_type)

    def get(self, key):
        r = self.c.get_object(self.bucket, key)
        try:
            return r.read()
        finally:
            r.close()
            r.release_conn()


class StudyRepository(ABC):
    @abstractmethod
    def create(self, study: dict) -> None: ...

    @abstractmethod
    def update(self, study_id: str, **fields) -> None: ...

    @abstractmethod
    def get(self, study_id: str) -> dict | None: ...

    @abstractmethod
    def list(self, limit: int = 50) -> list[dict]: ...


class JobQueue(ABC):
    @abstractmethod
    def push(self, study_id: str) -> None: ...

    @abstractmethod
    def pop(self) -> str | None: ...

    def done(self, study_id: str, ok: bool, error: str | None = None) -> None:  # noqa: B027
        pass


class InMemoryRepo(StudyRepository, JobQueue):
    def __init__(self) -> None:
        self.d: dict[str, dict] = {}
        self.q: list[str] = []
        self._lock = threading.Lock()

    def create(self, study):
        self.d[study["study_id"]] = dict(study)

    def update(self, study_id, **fields):
        self.d[study_id].update(fields)

    def get(self, study_id):
        return self.d.get(study_id)

    def list(self, limit=50):
        return list(self.d.values())[-limit:]

    def push(self, study_id):
        with self._lock:
            self.q.append(study_id)

    def pop(self):
        with self._lock:
            return self.q.pop(0) if self.q else None


class PgRepo(StudyRepository, JobQueue):
    COLS = ["study_id", "patient_ref", "filename", "status", "shape", "spacing", "model", "tumor_volume_ml",
            "tumor_voxels", "max_slice", "error", "created_at", "processed_at", "processing_ms"]

    def __init__(self, dsn: str) -> None:
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(dsn, min_size=1, max_size=int(os.getenv("DB_POOL_SIZE", 5)), kwargs={"autocommit": True},
                                   open=True, timeout=30)

    def create(self, s):
        with self.pool.connection() as c:
            c.execute("INSERT INTO studies(study_id, patient_ref, filename, status, shape, spacing) VALUES (%s,%s,%s,%s,%s,%s) "
                      "ON CONFLICT (study_id) DO NOTHING",
                      (s["study_id"], s.get("patient_ref"), s["filename"], s["status"], json.dumps(s.get("shape")),
                       json.dumps(s.get("spacing"))))

    def update(self, study_id, **f):
        if not f:
            return
        for k in ("shape", "spacing"):
            if k in f:
                f[k] = json.dumps(f[k])
        sets = ", ".join(f"{k}=%s" for k in f)
        with self.pool.connection() as c:
            c.execute(f"UPDATE studies SET {sets} WHERE study_id=%s", (*f.values(), study_id))

    def _row(self, r):
        d = dict(zip(self.COLS, r))
        for k in ("created_at", "processed_at"):
            d[k] = d[k].isoformat() if d[k] else None
        return d

    def get(self, study_id):
        with self.pool.connection() as c:
            r = c.execute(f"SELECT {', '.join(self.COLS)} FROM studies WHERE study_id=%s", (study_id,)).fetchone()
        return self._row(r) if r else None

    def list(self, limit=50):
        with self.pool.connection() as c:
            rows = c.execute(f"SELECT {', '.join(self.COLS)} FROM studies ORDER BY created_at DESC LIMIT %s", (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def push(self, study_id):
        with self.pool.connection() as c:
            c.execute("INSERT INTO seg_jobs(study_id) VALUES (%s) ON CONFLICT (study_id) DO UPDATE SET status='queued', "
                      "attempts=0, locked_at=NULL", (study_id,))

    def pop(self):
        """Атомарно забирает задачу: несколько воркеров не получат одну и ту же (SKIP LOCKED).
        Задачи «зависших» воркеров (locked_at старше 10 минут) возвращаются в очередь."""
        with self.pool.connection() as c, c.transaction():
            r = c.execute("""UPDATE seg_jobs SET status='running', attempts=attempts+1, locked_at=now()
                             WHERE study_id = (SELECT study_id FROM seg_jobs
                                               WHERE (status='queued' OR (status='running' AND locked_at < now() - interval '10 minutes'))
                                                 AND attempts < 3
                                               ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
                             RETURNING study_id""").fetchone()
        return r[0] if r else None

    def done(self, study_id, ok, error=None):
        with self.pool.connection() as c:
            c.execute("UPDATE seg_jobs SET status=%s, error=%s WHERE study_id=%s", ("done" if ok else "failed", error, study_id))


def make_storage() -> ObjectStorage:
    ep = os.getenv("S3_ENDPOINT")
    if ep:
        return S3Storage(ep, os.getenv("S3_ACCESS_KEY", "minio"), os.getenv("S3_SECRET_KEY", "minio123"), os.getenv("S3_BUCKET", "mri"))
    return LocalStorage(os.getenv("LOCAL_STORAGE", "storage"))


_MEM = InMemoryRepo()


def make_repo():
    dsn = os.getenv("DATABASE_URL")
    return PgRepo(dsn) if dsn else _MEM
