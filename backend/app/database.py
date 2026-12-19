"""SQLite 持久化：M0 四表 + V1.1 四表与一增列 + V1.2 一表一增列，WAL（T0.5 / T1.15 / T1.27）。

设计原则：M0 就把 M1/M2/M3 需要的表建好，避免二期做 schema 迁移。
V1.1（T1.15）新增 profiles / persona_presets / preset_companions / settings
四表，sessions 增 profile_id 列。
V1.2（T1.27 / T1.29）新增 user_profile 单行表，profiles 增 birthday 列；
profiles.my_nickname 列保留但弃用。

迁移硬约束（IMA 03 条目 4.2）：V1.0 旧库免手工迁移、向后兼容。
init_schema() 内幂等执行：建表 → 增列 → 写内置种子 → 旧会话归并到默认伴侣
→ 建用户档案默认行（首启迁昵称），可重复启动，不改 V1.0 四表已有列与数据。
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

-- ============================================================ V1.1（T1.15）
-- 伴侣档案：一伴侣一行（D2 / D4）
CREATE TABLE IF NOT EXISTS profiles (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    alias           TEXT NOT NULL DEFAULT '',
    avatar          TEXT NOT NULL DEFAULT '🙂',
    tagline         TEXT NOT NULL DEFAULT '',
    call_me         TEXT NOT NULL DEFAULT '',
    my_nickname     TEXT NOT NULL DEFAULT '',
    relations       TEXT NOT NULL DEFAULT '[]',
    impression      TEXT NOT NULL DEFAULT '',
    affinity        INTEGER NOT NULL DEFAULT 50,
    gender          TEXT NOT NULL DEFAULT '保密',
    personality_id  TEXT NOT NULL DEFAULT 'default',
    source          TEXT NOT NULL DEFAULT 'manual',
    preset_id       TEXT,
    is_default      INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_profiles_created ON profiles(created_at DESC);

-- 性格 / 人设预设：取代 V1.0 硬编码 4 预设，支持增删改与恢复默认
CREATE TABLE IF NOT EXISTS persona_presets (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    system_prompt   TEXT NOT NULL,
    is_builtin      INTEGER NOT NULL DEFAULT 0,
    sort            INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

-- 系统预置伴侣库（只读种子，D3：附近的人）
CREATE TABLE IF NOT EXISTS preset_companions (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    avatar          TEXT NOT NULL DEFAULT '🙂',
    tagline         TEXT NOT NULL DEFAULT '',
    personality_id  TEXT NOT NULL DEFAULT 'default',
    relations       TEXT NOT NULL DEFAULT '[]',
    impression      TEXT NOT NULL DEFAULT '',
    affinity        INTEGER NOT NULL DEFAULT 50,
    gender          TEXT NOT NULL DEFAULT '保密',
    bio             TEXT NOT NULL DEFAULT '',
    sort            INTEGER NOT NULL DEFAULT 0
);

-- 两层配置：global（全局默认） / session（会话覆盖）
-- 可空业务字段表示「不覆盖，沿用 config.py 默认值」，保证 V1.0 默认路径零变化。
CREATE TABLE IF NOT EXISTS settings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    scope           TEXT NOT NULL,
    session_id      TEXT NOT NULL DEFAULT '',
    profile_id      TEXT,
    context_rounds  INTEGER,
    max_chars       INTEGER,
    temperature     REAL,
    top_p           REAL,
    max_tokens      INTEGER,
    stream_enabled  INTEGER NOT NULL DEFAULT 1,
    updated_at      TEXT NOT NULL,
    UNIQUE (scope, session_id)
);

-- ============================================================ V1.2（T1.27 / D7）
-- 用户档案：全局单行（id 恒为 1），昵称 / 头像 / 生日 / 签名等
CREATE TABLE IF NOT EXISTS user_profile (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    name        TEXT NOT NULL DEFAULT '我',
    nickname    TEXT NOT NULL DEFAULT '',
    gender      TEXT NOT NULL DEFAULT '保密',
    avatar      TEXT NOT NULL DEFAULT '🙂',
    birthday    TEXT,
    signature   TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- ============================================================ 2026-11-30 临时增强
-- 运行时状态 KV：设置页动态模型选择的落库位置（全局单行，不动 settings 两层配置表）
CREATE TABLE IF NOT EXISTS app_state (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- ============================================================ V1.4（T1.42）发现 · 直播
-- 直播间（节目）定义：一行 = 一个直播间卡片；is_builtin 标识系统内置节目。
-- host_preset_id 指向预置库角色；friend_profile_id 为空时表示用户未加该主播为好友。
-- synopsis 为主题与内容梗概（V1.4.1 设置页可编辑）；show_danmaku 控制详情页弹幕展示。
-- reserved_fields 为 JSON 数组 [{key, label, value}]，在「直播间设置」里配置。
CREATE TABLE IF NOT EXISTS live_rooms (
    id                TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    title             TEXT NOT NULL DEFAULT '',
    avatar            TEXT NOT NULL DEFAULT '🎙️',
    host_name         TEXT NOT NULL DEFAULT '',
    host_preset_id    TEXT,
    friend_profile_id TEXT,
    topic             TEXT NOT NULL DEFAULT '',
    synopsis          TEXT NOT NULL DEFAULT '',
    viewers_base      INTEGER NOT NULL DEFAULT 0,
    likes_base        INTEGER NOT NULL DEFAULT 0,
    reserved_fields   TEXT NOT NULL DEFAULT '[]',
    show_danmaku      INTEGER NOT NULL DEFAULT 1,
    is_builtin        INTEGER NOT NULL DEFAULT 0,
    status            TEXT NOT NULL DEFAULT 'live',
    sort              INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

-- 一次直播会话：用户进入某直播间的一条「在场记录」，用于新开 / 续播与退出
CREATE TABLE IF NOT EXISTS live_sessions (
    id              TEXT PRIMARY KEY,
    room_id         TEXT NOT NULL REFERENCES live_rooms(id) ON DELETE CASCADE,
    status          TEXT NOT NULL DEFAULT 'active',  -- active | closed
    mode            TEXT NOT NULL DEFAULT 'new',     -- new | resume
    round_count     INTEGER NOT NULL DEFAULT 0,
    window_seconds  INTEGER NOT NULL DEFAULT 180,
    last_round_at   TEXT,
    created_at      TEXT NOT NULL,
    closed_at       TEXT,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_live_sessions_room ON live_sessions(room_id, created_at DESC);

-- 直播间消息：host（伴侣每轮 5 项结构化回复）/ user（用户发言）
-- payload 为 JSON：{room_info, scene, speech, danmaku, reserved}
CREATE TABLE IF NOT EXISTS live_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL REFERENCES live_sessions(id) ON DELETE CASCADE,
    room_id     TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('host','user')),
    content     TEXT NOT NULL DEFAULT '',
    payload     TEXT,
    trigger     TEXT NOT NULL DEFAULT 'enter',  -- enter | user | timeout
    round_no    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_live_messages_session ON live_messages(session_id, id);

-- ============================================================ V1.6（T1.69 / D40）长期记忆与提醒
-- profile_id 为空串表示全局记忆（NULL 不参与 SQLite 唯一约束，故用空串）
CREATE TABLE IF NOT EXISTS memories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id  TEXT NOT NULL DEFAULT '',
    key         TEXT NOT NULL,
    content     TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT 'model',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    hit_count   INTEGER NOT NULL DEFAULT 0,
    UNIQUE (profile_id, key)
);
CREATE INDEX IF NOT EXISTS idx_memories_profile ON memories(profile_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS reminders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id  TEXT NOT NULL DEFAULT '',
    content     TEXT NOT NULL,
    due_at      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  TEXT NOT NULL,
    done_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(due_at, status);

-- ============================================================ V1.7（T1.73 / D43）发现 · 剧本杀
-- 剧本定义：一行一个剧本；content 存整份 chatbuddy.script/v1 结构化定义（JSON），
-- 与导入 / 导出 / 创作编辑器格式一一映射，只含定义不含游玩记录。
CREATE TABLE IF NOT EXISTS script_scripts (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    genre       TEXT NOT NULL DEFAULT '',
    cover       TEXT NOT NULL DEFAULT '🎭',
    summary     TEXT NOT NULL DEFAULT '',
    author      TEXT NOT NULL DEFAULT '',
    difficulty  TEXT NOT NULL DEFAULT '入门',
    player_role TEXT NOT NULL DEFAULT '',
    content     TEXT NOT NULL DEFAULT '{}',
    is_builtin  INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'active',
    sort        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_script_scripts_sort ON script_scripts(is_builtin DESC, sort ASC);

-- 一次游玩会话：阶段状态机 / 线索册 / 结局的落库位置
CREATE TABLE IF NOT EXISTS script_sessions (
    id               TEXT PRIMARY KEY,
    script_id        TEXT NOT NULL REFERENCES script_scripts(id) ON DELETE CASCADE,
    status           TEXT NOT NULL DEFAULT 'active',  -- active | closed | finished
    mode             TEXT NOT NULL DEFAULT 'new',     -- new | resume
    current_stage_id TEXT NOT NULL DEFAULT '',
    stage_round      INTEGER NOT NULL DEFAULT 0,
    round_count      INTEGER NOT NULL DEFAULT 0,
    clues_found      TEXT NOT NULL DEFAULT '[]',
    flags            TEXT NOT NULL DEFAULT '{}',
    ending_id        TEXT NOT NULL DEFAULT '',
    last_round_at    TEXT,
    created_at       TEXT NOT NULL,
    closed_at        TEXT,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_script_sessions_script ON script_sessions(script_id, created_at DESC);

-- 剧本杀对话消息：user（A/B 选项或自由输入）/ narrator（旁白）/ npc（对白）/ system
-- payload 为 JSON：每轮 6 项结构 {narration,dialogues,options,clue_updates,stage_advance,ending}
CREATE TABLE IF NOT EXISTS script_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL REFERENCES script_sessions(id) ON DELETE CASCADE,
    script_id   TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('user','narrator','npc','system')),
    speaker     TEXT NOT NULL DEFAULT '',
    avatar      TEXT NOT NULL DEFAULT '',
    content     TEXT NOT NULL DEFAULT '',
    payload     TEXT,
    trigger     TEXT NOT NULL DEFAULT 'enter',  -- enter | option_a | option_b | free | stage | ending
    stage_no    INTEGER NOT NULL DEFAULT 0,
    round_no    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_script_messages_session ON script_messages(session_id, id);
"""

EXPECTED_TABLES = (
    "sessions",
    "messages",
    "image_records",
    "audio_records",
    "profiles",
    "persona_presets",
    "preset_companions",
    "settings",
    "user_profile",
    "app_state",
    "live_rooms",
    "live_sessions",
    "live_messages",
    # V1.6（T1.69）：业务表 9 -> 11
    "memories",
    "reminders",
    # V1.7（T1.73）：业务表 15 -> 18
    "script_scripts",
    "script_sessions",
    "script_messages",
)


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

    async def _ensure_column(self, table: str, column: str, declaration: str) -> bool:
        """幂等增列：V1.0 旧库无该列时补上，已有则跳过。"""
        rows = await self.fetch_all(f"PRAGMA table_info({table})")
        if any(row["name"] == column for row in rows):
            return False
        if self._conn is None:
            raise RuntimeError("database not connected")
        await self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        logger.info(f"[db] migrated: {table}.{column} added")
        return True

    async def init_schema(self) -> None:
        if self._conn is None:
            raise RuntimeError("database not connected")
        # V1.2：首次建 user_profile 表即为「首次进入 V1.2」，用作昵称一次性迁移标志
        # （与 gender_added 同一模式：只在首启迁移一次，此后重启不覆盖用户编辑）
        first_v12 = "user_profile" not in await self.table_names()
        await self._conn.executescript(SCHEMA_SQL)
        # sessions.profile_id 统一走增列，保证新库 / V1.0 旧库路径一致
        await self._ensure_column("sessions", "profile_id", "TEXT")
        # V1.1.1：性别字段（女 / 男 / 保密，默认保密），新旧库路径一致
        gender_added = await self._ensure_column(
            "profiles", "gender", "TEXT NOT NULL DEFAULT '保密'"
        )
        await self._ensure_column("preset_companions", "gender", "TEXT NOT NULL DEFAULT '保密'")
        # V1.2：伴侣生日（可空，YYYY-MM-DD），预置种子不填
        await self._ensure_column("profiles", "birthday", "TEXT")
        # V1.4.1：直播间主题与内容梗概、弹幕展示开关
        await self._ensure_column("live_rooms", "synopsis", "TEXT NOT NULL DEFAULT ''")
        await self._ensure_column("live_rooms", "show_danmaku", "INTEGER NOT NULL DEFAULT 1")
        await self._conn.commit()

        # V1.1 幂等迁移（建种子 / 归并旧会话 / 建全局配置行）
        # gender_added 仅首次增列为 True：种子性别回填后，再把已添加伴侣按 preset_id 回填一次
        from app.profile.migration import migrate_v11, migrate_v12, migrate_v14, migrate_v16, migrate_v17

        await migrate_v11(self, gender_added=gender_added)
        # V1.2 幂等迁移：用户档案默认行 + 首启一次性迁移昵称
        await migrate_v12(self, first_run=first_v12)
        # V1.4 幂等迁移：内置 10 个直播节目（每次启动按 profiles 现状刷新好友绑定）
        await migrate_v14(self)
        # V1.6 幂等迁移：memories / reminders 两表（CREATE TABLE IF NOT EXISTS 已覆盖建表，
        # 此处做存在性校验与幂等断言，V1.0 旧库免手工迁移）
        await migrate_v16(self)
        # V1.7 幂等迁移：三表就绪校验 + 内置剧本《雨夜来信》种子
        await migrate_v17(self)
        logger.info(f"[db] schema ready: {', '.join(EXPECTED_TABLES)}")

    async def fetch_all(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        if self._conn is None:
            raise RuntimeError("database not connected")
        async with self._conn.execute(sql, tuple(params)) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def fetch_one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = await self.fetch_all(sql, params)
        return rows[0] if rows else None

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
