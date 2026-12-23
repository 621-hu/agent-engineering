"""基于标准库 sqlite3 的会话检查点与事件审计日志。

参考 ingyukoh/incident-copilot 的 SqliteSaver 与 statelyai/agent 的 AgentEventLog：
- sessions 表保存可恢复的 IncidentState 快照（含 waiting_approval 挂起态）；
- events 表追加不可变的事件流，用于断线重放与审计追溯。

设置环境变量 INCIDENT_DB=runs.sqlite 即可启用，无需新增第三方依赖。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class SQLiteCheckpointer:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._memory_conn: sqlite3.Connection | None = None
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        if self.db_path == ":memory:":
            if self._memory_conn is None:
                self._memory_conn = sqlite3.connect(
                    ":memory:", timeout=10, check_same_thread=False
                )
                self._memory_conn.row_factory = sqlite3.Row
            return self._memory_conn
        # 文件库每次新建连接，天然适配 FastAPI 线程池调用，避免跨线程复用连接
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def _connection(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            if self.db_path != ":memory:":
                conn.close()

    def _init_db(self) -> None:
        with self._lock, self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    incident_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    incident_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_incident ON events(incident_id, id);
                """
            )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def save_session(self, state: dict[str, Any]) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                "INSERT INTO sessions(incident_id, state_json, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(incident_id) DO UPDATE SET "
                "state_json=excluded.state_json, updated_at=excluded.updated_at",
                (state["incident_id"], json.dumps(state, ensure_ascii=False), self._now()),
            )

    def load_session(self, incident_id: str) -> dict[str, Any] | None:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT state_json FROM sessions WHERE incident_id=?", (incident_id,)
            ).fetchone()
        return json.loads(row["state_json"]) if row else None

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT state_json FROM sessions ORDER BY updated_at DESC"
            ).fetchall()
        return [json.loads(r["state_json"]) for r in rows]

    def append_event(self, incident_id: str, event: str, data: dict[str, Any]) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                "INSERT INTO events(incident_id, event, data_json, created_at) VALUES (?, ?, ?, ?)",
                (incident_id, event, json.dumps(data, ensure_ascii=False), self._now()),
            )

    def get_events(self, incident_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT id, event, data_json, created_at FROM events WHERE incident_id=? ORDER BY id",
                (incident_id,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "event": r["event"],
                "data": json.loads(r["data_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def close(self) -> None:
        with self._lock:
            if self._memory_conn is not None:
                self._memory_conn.close()
                self._memory_conn = None
