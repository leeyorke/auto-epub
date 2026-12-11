"""任务库（SQLite）：批次 / 书籍任务 / 进度事件。

与翻译进度文件（`~/.auto-epub/cache/*.json`）是两份独立状态：
前者是 Web 队列的真相（状态、事件流），后者是引擎断点续传的真相，
两者谁也不写对方的文件（红线 5）。所有迁移都在本文件收口，
API 层不许自己拼 SQL 改状态。

状态机：queued → running → completed | completed_with_failures | failed
         ↘ cancelling → cancelled；服务重启时 running/cancelling → interrupted。
"""

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

TERMINAL_STATUSES = (
    "completed",
    "completed_with_failures",
    "failed",
    "cancelled",
    "interrupted",
)
ACTIVE_STATUSES = ("queued", "running", "cancelling")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    target_lang TEXT NOT NULL,
    provider_id TEXT,
    provider_name TEXT,
    provider_model TEXT,
    provider_base_url TEXT,
    translate_toc INTEGER NOT NULL DEFAULT 1,
    translate_images INTEGER NOT NULL DEFAULT 0,
    resume INTEGER NOT NULL DEFAULT 1,
    concurrency INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS book_jobs (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(id),
    sha256 TEXT NOT NULL,
    display_name TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    output_path TEXT NOT NULL,
    status TEXT NOT NULL,
    provider_id TEXT,
    provider_name TEXT,
    provider_model TEXT,
    provider_base_url TEXT,
    target_lang TEXT NOT NULL,
    translate_toc INTEGER NOT NULL DEFAULT 1,
    translate_images INTEGER NOT NULL DEFAULT 0,
    resume INTEGER NOT NULL DEFAULT 1,
    error TEXT,
    completed_chapters INTEGER NOT NULL DEFAULT 0,
    total_chapters INTEGER NOT NULL DEFAULT 0,
    completed_chunks INTEGER NOT NULL DEFAULT 0,
    total_chunks INTEGER NOT NULL DEFAULT 0,
    concurrency INTEGER NOT NULL DEFAULT 1,
    failed_chapters TEXT NOT NULL DEFAULT '[]',
    current_stage TEXT,
    current_chapter INTEGER,
    current_title TEXT,
    current_chunk INTEGER,
    current_total_chunks INTEGER,
    log_file TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    job_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    type TEXT NOT NULL,
    ts TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (job_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_jobs_batch ON book_jobs(batch_id, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_active ON book_jobs(sha256, target_lang, status);
"""


# 增量迁移：旧 jobs.db 缺的新列在这里补（ALTER ADD COLUMN 带默认值，
# 既有行自动取默认值，历史任务与事件不丢、不重建表）。
_ADDED_COLUMNS = {
    "batches": {
        "concurrency": "INTEGER NOT NULL DEFAULT 1",
    },
    "book_jobs": {
        "completed_chunks": "INTEGER NOT NULL DEFAULT 0",
        "total_chunks": "INTEGER NOT NULL DEFAULT 0",
        "concurrency": "INTEGER NOT NULL DEFAULT 1",
    },
}


class JobStore:
    """单连接 + 一把锁：本地单进程场景下最简单且足够（API 与 worker 同进程）。"""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA)
            self._migrate_columns()
            self._conn.commit()

    def _migrate_columns(self) -> None:
        """把 _ADDED_COLUMNS 里库里还没有的列补齐（表名/列名全是代码内常量）。"""
        for table, columns in _ADDED_COLUMNS.items():
            existing = {
                row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")
            }
            for column, ddl in columns.items():
                if column not in existing:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------- 行转换 ----------

    @staticmethod
    def _job_dict(row: sqlite3.Row) -> Dict[str, Any]:
        data = dict(row)
        data["failed_chapters"] = json.loads(data.pop("failed_chapters") or "[]")
        for key in ("translate_toc", "translate_images", "resume"):
            data[key] = bool(data[key])
        return data

    # ---------- 批次/任务创建 ----------

    def create_batch(self, batch: Dict[str, Any], jobs: List[Dict[str, Any]]) -> str:
        batch_id = uuid.uuid4().hex
        now = _now()
        with self._lock:
            self._conn.execute(
                "INSERT INTO batches (id, created_at, target_lang, provider_id,"
                " provider_name, provider_model, provider_base_url, translate_toc,"
                " translate_images, resume, concurrency)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    batch_id,
                    now,
                    batch["target_lang"],
                    batch.get("provider_id"),
                    batch.get("provider_name"),
                    batch.get("provider_model"),
                    batch.get("provider_base_url"),
                    int(batch.get("translate_toc", True)),
                    int(batch.get("translate_images", False)),
                    int(batch.get("resume", True)),
                    int(batch.get("concurrency") or 1),
                ),
            )
            for job in jobs:
                self._conn.execute(
                    "INSERT INTO book_jobs (id, batch_id, sha256, display_name,"
                    " stored_path, output_path, status, provider_id, provider_name,"
                    " provider_model, provider_base_url, target_lang, translate_toc,"
                    " translate_images, resume, concurrency, created_at)"
                    " VALUES (?,?,?,?,?,?,'queued',?,?,?,?,?,?,?,?,?,?)",
                    (
                        job["id"],
                        batch_id,
                        job["sha256"],
                        job["display_name"],
                        job["stored_path"],
                        job["output_path"],
                        job.get("provider_id"),
                        job.get("provider_name"),
                        job.get("provider_model"),
                        job.get("provider_base_url"),
                        job["target_lang"],
                        int(job.get("translate_toc", True)),
                        int(job.get("translate_images", False)),
                        int(job.get("resume", True)),
                        int(job.get("concurrency") or 1),
                        now,
                    ),
                )
            self._conn.commit()
        return batch_id

    @staticmethod
    def new_job_id() -> str:
        return uuid.uuid4().hex

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM book_jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return self._job_dict(row) if row else None

    def get_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if row is None:
                return None
            batch = dict(row)
            jobs = self._conn.execute(
                "SELECT * FROM book_jobs WHERE batch_id = ? ORDER BY created_at, rowid",
                (batch_id,),
            ).fetchall()
        batch["jobs"] = [self._job_dict(j) for j in jobs]
        return batch

    def list_batches(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM batches ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        result = []
        for row in rows:
            batch = self.get_batch(row["id"])
            if batch is not None:
                result.append(batch)
        return result

    def active_job_for(self, sha256: str, target_lang: str) -> Optional[Dict[str, Any]]:
        placeholders = ",".join("?" * len(ACTIVE_STATUSES))
        with self._lock:
            row = self._conn.execute(
                f"SELECT * FROM book_jobs WHERE sha256 = ? AND target_lang = ?"
                f" AND status IN ({placeholders}) ORDER BY created_at LIMIT 1",
                (sha256, target_lang, *ACTIVE_STATUSES),
            ).fetchone()
        return self._job_dict(row) if row else None

    def output_path_exists(self, output_path: str) -> bool:
        """别的任务是否已占用这个输出路径（文件可能尚未由 worker 写出）。"""
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM book_jobs WHERE output_path = ? LIMIT 1",
                (output_path,),
            ).fetchone()
        return row is not None

    def provider_in_use(self, provider_id: str) -> bool:
        placeholders = ",".join("?" * len(ACTIVE_STATUSES))
        with self._lock:
            row = self._conn.execute(
                f"SELECT 1 FROM book_jobs WHERE provider_id = ?"
                f" AND status IN ({placeholders}) LIMIT 1",
                (provider_id, *ACTIVE_STATUSES),
            ).fetchone()
        return row is not None

    # ---------- 状态与进度字段 ----------

    _UPDATABLE = {
        "completed_chapters",
        "total_chapters",
        "completed_chunks",
        "total_chunks",
        "concurrency",
        "failed_chapters",
        "current_stage",
        "current_chapter",
        "current_title",
        "current_chunk",
        "current_total_chunks",
        "log_file",
        "started_at",
        "finished_at",
        "error",
    }

    def update_job(self, job_id: str, **fields: Any) -> None:
        updates = {k: v for k, v in fields.items() if k in self._UPDATABLE}
        if not updates:
            return
        if "failed_chapters" in updates:
            updates["failed_chapters"] = json.dumps(
                updates["failed_chapters"], ensure_ascii=False
            )
        assignments = ", ".join(f"{k} = ?" for k in updates)
        with self._lock:
            self._conn.execute(
                f"UPDATE book_jobs SET {assignments} WHERE id = ?",
                (*updates.values(), job_id),
            )
            self._conn.commit()

    def set_status(self, job_id: str, status: str, error: Optional[str] = None) -> None:
        now = _now()
        assignments = "status = ?"
        values: List[Any] = [status]
        if status == "running":
            assignments += ", started_at = ?, finished_at = NULL"
            values.append(now)
        if status in TERMINAL_STATUSES:
            assignments += ", finished_at = ?"
            values.append(now)
        if error is not None:
            assignments += ", error = ?"
            values.append(error)
        with self._lock:
            self._conn.execute(
                f"UPDATE book_jobs SET {assignments} WHERE id = ?",
                (*values, job_id),
            )
            self._conn.commit()

    def increment_completed(self, job_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE book_jobs SET completed_chapters = completed_chapters + 1"
                " WHERE id = ?",
                (job_id,),
            )
            self._conn.commit()

    def increment_completed_chunks(self, job_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE book_jobs SET completed_chunks = completed_chunks + 1"
                " WHERE id = ?",
                (job_id,),
            )
            self._conn.commit()

    def reset_progress(self, job_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE book_jobs SET completed_chapters = 0, total_chapters = 0,"
                " completed_chunks = 0, total_chunks = 0,"
                " failed_chapters = '[]', current_stage = NULL,"
                " current_chapter = NULL, current_title = NULL,"
                " current_chunk = NULL, current_total_chunks = NULL, error = NULL"
                " WHERE id = ?",
                (job_id,),
            )
            self._conn.commit()

    # ---------- 事件 ----------

    def append_event(
        self, job_id: str, event_type: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM events"
                " WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            seq = int(row["next_seq"])
            ts = _now()
            self._conn.execute(
                "INSERT INTO events (job_id, seq, type, ts, payload_json)"
                " VALUES (?,?,?,?,?)",
                (job_id, seq, event_type, ts, json.dumps(payload, ensure_ascii=False)),
            )
            self._conn.commit()
        return {
            "seq": seq,
            "job_id": job_id,
            "type": event_type,
            "ts": ts,
            "payload": payload,
        }

    def list_events(
        self, job_id: str, after: int = 0, limit: int = 1000
    ) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE job_id = ? AND seq > ?"
                " ORDER BY seq LIMIT ?",
                (job_id, after, limit),
            ).fetchall()
        return [
            {
                "seq": int(r["seq"]),
                "job_id": r["job_id"],
                "type": r["type"],
                "ts": r["ts"],
                "payload": json.loads(r["payload_json"]),
            }
            for r in rows
        ]

    # ---------- 启动恢复 ----------

    def recover_on_startup(self) -> int:
        """running/cancelling → interrupted；queued 原样保留继续排队。"""
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE book_jobs SET status = 'interrupted', finished_at = ?"
                " WHERE status IN ('running', 'cancelling')",
                (_now(),),
            )
            self._conn.commit()
            return cursor.rowcount
