"""SQLite 持久化：四表一次建齐 + WAL（T0.5）。

设计原则：M0 就把 M1/M2/M3 需要的表建好，避免二/三期做 schema 迁移。
- sessions      会话（M1）
- messages      消息（M1，流式 /chat/stream 落库）
- image_records 生图记录（M2，ComfyUI 参数预留）
- audio_records 语音记录（M3，Q10 要求 voice_id 参与缓存隔离）
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import aiosqlite
from loguru import logger

from app.config import settings

SCHEMA_SQL = """
-- M1：会话
CREATE TABLE IF NOT EXISTS sessions (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL DEFAULT '新会话',
    persona_id    TEXT,
    system_prompt TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'active',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at DESC);

-- M1：消息
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('system','user','assistant')),
    content     TEXT NOT NULL,
    token_count INTEGER,
    meta        TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

-- M2：生图记录（字段一次预留，避免迁移）
CREATE TABLE IF NOT EXISTS image_records (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    message_id      INTEGER REFERENCES messages(id) ON DELETE SET NULL,
    prompt          TEXT,
    negative_prompt TEXT,
    workflow        TEXT,
    seed            INTEGER,
    width           INTEGER,
    height          INTEGER,
    steps           INTEGER,
    cfg_scale       REAL,
    file_path       TEXT,
    status          TEXT NOT NULL DEFAULT 'pending',
    extra           TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_image_session ON image_records(session_id, id);

-- M3：语音记录（Q10：voice_id 参与缓存 key，避免换音色命中错误缓存）
CREATE TABLE IF NOT EXISTS audio_records (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    message_id   INTEGER REFERENCES messages(id) ON DELETE SET NULL,
    text         TEXT,
    voice_id     TEXT,
    engine       TEXT,
    file_path    TEXT,
    duration_ms  INTEGER,
    sample_rate  INTEGER,
    status       TEXT NOT NULL DEFAULT 'pending',
    extra        TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audio_session ON audio_records(session_id, id);
CREATE INDEX IF NOT EXISTS idx_audio_voice ON audio_records(voice_id, text);
"""

EXPECTED_TABLES = ("sessions", "messages", "image_records", "audio_records")


class Database:
    """轻量 aiosqlite 封装，单连接串行访问（本地单机应用足够）。"""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or settings.DB_PATH
        self._conn: aiosqlite.Connection | None = None

    @property
    def connected(self) -> bool:
        return self._conn is not None

    async def connect(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA synchronous=NORMAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.execute("PRAGMA busy_timeout=5000")
        await self._conn.commit()
        logger.info(f"[db] connected: {self.db_path} (WAL on)")

    async def init_schema(self) -> None:
        if self._conn is None:
            raise RuntimeError("database not connected")
        await self._conn.executescript(SCHEMA_SQL)
        await self._conn.commit()
        logger.info(f"[db] schema ready: {', '.join(EXPECTED_TABLES)}")

    async def fetch_all(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        if self._conn is None:
            raise RuntimeError("database not connected")
        async with self._conn.execute(sql, tuple(params)) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def execute(self, sql: str, params: Iterable[Any] = ()) -> None:
        if self._conn is None:
            raise RuntimeError("database not connected")
        await self._conn.execute(sql, tuple(params))
        await self._conn.commit()

    async def table_names(self) -> list[str]:
        rows = await self.fetch_all(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        return [row["name"] for row in rows]

    async def journal_mode(self) -> str:
        rows = await self.fetch_all("PRAGMA journal_mode")
        return rows[0]["journal_mode"] if rows else "unknown"

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
            logger.info("[db] closed")
