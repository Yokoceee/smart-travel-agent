"""记忆的持久化层：SQLite。

选 SQLite 而不是 Redis / 向量库的原因：这个项目的记忆是结构化字段为主，
查询模式简单（按 user_id 取一条），SQLite 零依赖、可随项目一起打包，
也便于导出观察。语义记忆层同样落在这里，等真的需要大规模相似度检索时
再换向量库，接口不变。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import DATA_DIR

DEFAULT_DB = DATA_DIR / "memory.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    user_id    TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    conversation_id TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    summary         TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role            TEXT NOT NULL,
    content         TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS trips (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL,
    destination TEXT NOT NULL,
    start_date  TEXT,
    end_date    TEXT,
    plan        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trips_user ON trips(user_id, id);

CREATE TABLE IF NOT EXISTS memories (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT NOT NULL,
    kind       TEXT NOT NULL,
    text       TEXT NOT NULL,
    source     TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memories_user ON memories(user_id, kind);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class MemoryStore:
    def __init__(self, db_path: Path | str = DEFAULT_DB) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    # ---------------- 用户画像 ----------------

    def load_profile(self, user_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT data FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def save_profile(self, user_id: str, data: dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO profiles(user_id, data, updated_at) VALUES(?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, "
                "updated_at=excluded.updated_at",
                (user_id, json.dumps(data, ensure_ascii=False), _now()),
            )

    # ---------------- 对话历史 ----------------

    def ensure_conversation(self, conversation_id: str, user_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO conversations"
                "(conversation_id, user_id, created_at, updated_at) VALUES(?,?,?,?)",
                (conversation_id, user_id, _now(), _now()),
            )

    def add_message(self, conversation_id: str, role: str, content: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO messages(conversation_id, role, content, created_at) VALUES(?,?,?,?)",
                (conversation_id, role, content, _now()),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (_now(), conversation_id),
            )

    def recent_messages(self, conversation_id: str, limit: int = 10) -> list[dict]:
        """取最近 N 轮，用于滑动窗口。"""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content FROM messages WHERE conversation_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def message_count(self, conversation_id: str) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM messages WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
        return int(row["n"])

    def load_summary(self, conversation_id: str) -> str | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT summary FROM conversations WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
        return row["summary"] if row else None

    def save_summary(self, conversation_id: str, summary: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE conversations SET summary = ?, updated_at = ? WHERE conversation_id = ?",
                (summary, _now(), conversation_id),
            )

    # ---------------- 语义记忆 ----------------

    def add_memory(self, user_id: str, kind: str, text: str, source: str = "") -> None:
        """写入一条长期记忆。相同内容不重复写。"""
        text = text.strip()
        if not text:
            return
        with self._lock, self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM memories WHERE user_id = ? AND kind = ? AND text = ?",
                (user_id, kind, text),
            ).fetchone()
            if exists:
                return
            conn.execute(
                "INSERT INTO memories(user_id, kind, text, source, created_at) VALUES(?,?,?,?,?)",
                (user_id, kind, text, source, _now()),
            )

    def list_memories(self, user_id: str, kind: str | None = None) -> list[dict]:
        sql = "SELECT kind, text, source, created_at FROM memories WHERE user_id = ?"
        params: list[Any] = [user_id]
        if kind:
            sql += " AND kind = ?"
            params.append(kind)
        sql += " ORDER BY id DESC"
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def search_memories(self, user_id: str, keyword: str, limit: int = 5) -> list[dict]:
        """按关键词检索历史记忆。

        当前是子串匹配；等记忆量变大、需要按语义相似度召回时，
        在这里换成向量检索即可，调用方无感。
        """
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT kind, text, created_at FROM memories"
                " WHERE user_id = ? AND text LIKE ? ORDER BY id DESC LIMIT ?",
                (user_id, f"%{keyword}%", limit),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------------- 历史行程 ----------------

    def save_trip(self, user_id: str, plan: dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO trips(user_id, destination, start_date, end_date,"
                " plan, created_at) VALUES(?,?,?,?,?,?)",
                (
                    user_id,
                    plan.get("destination", ""),
                    str(plan.get("start_date", "")),
                    str(plan.get("end_date", "")),
                    json.dumps(plan, ensure_ascii=False),
                    _now(),
                ),
            )

    def list_trips(self, user_id: str, limit: int = 5) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT destination, start_date, end_date, created_at FROM trips"
                " WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]


_store: MemoryStore | None = None
_store_lock = threading.Lock()


def get_store(db_path: Path | str | None = None) -> MemoryStore:
    """进程内共享的存储实例。"""
    global _store
    with _store_lock:
        if _store is None or db_path is not None:
            _store = MemoryStore(db_path or DEFAULT_DB)
        return _store
