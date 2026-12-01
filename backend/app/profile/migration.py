"""V1.1 幂等迁移（T1.15，IMA 03 条目 4.2 硬约束）。

由 Database.init_schema() 在每次启动时调用，V1.0 旧库免手工迁移、向后兼容：
1. 写入内置性格预设（INSERT OR IGNORE，保留 default/sweet/witty/listener 兼容回归）；
2. 写入 16 个只读预置伴侣种子；
3. 无伴侣时创建「默认伴侣」，并把所有 profile_id 为空的旧会话挂到它；
4. 建立 global 配置行（业务字段留空 = 不覆盖，沿用 config.py 默认值）。
5. V1.1.1：按只读种子回填 preset_companions.gender（INSERT OR IGNORE 不会更新已有行）。
6. V1.1.1：仅首次增列时，把已由预置库添加的伴侣按 preset_id 回填性别一次（此后用户可自由编辑，重启不覆盖）。
7. V1.2（migrate_v12）：建 user_profile 默认行；首次进入 V1.2 时一次性迁移 my_nickname。

所有步骤可重复执行；不改动 V1.0 四表已有列与数据。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from loguru import logger

from app.profile.seeds import (
    BUILTIN_PERSONAS,
    DEFAULT_PROFILE,
    DEFAULT_USER_PROFILE,
    PRESET_COMPANIONS,
)

if TYPE_CHECKING:
    from app.database import Database

DEFAULT_PROFILE_ID = "prof_000000000000000000000000"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


async def migrate_v11(db: "Database", *, gender_added: bool = False) -> None:
    now = _now()
    now_tuple = (now, now)

    # 1. 内置性格预设（内置项每次启动补齐；用户自定义项不受影响）
    for item in BUILTIN_PERSONAS:
        await db.execute(
            "INSERT OR IGNORE INTO persona_presets "
            "(id, name, description, system_prompt, is_builtin, sort, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 1, ?, ?, ?)",
            (
                item["id"], item["name"], item["description"], item["system_prompt"],
                item["sort"], *now_tuple,
            ),
        )

    # 2. 预置伴侣库（只读种子）
    for index, item in enumerate(PRESET_COMPANIONS, start=1):
        gender = item.get("gender", "保密")
        await db.execute(
            "INSERT OR IGNORE INTO preset_companions "
            "(id, name, avatar, tagline, personality_id, relations, impression, affinity, "
            " gender, bio, sort) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item["id"], item["name"], item["avatar"], item["tagline"],
                item["personality_id"], json.dumps(item["relations"], ensure_ascii=False),
                item["impression"], item["affinity"], gender, item["bio"], index,
            ),
        )
        # V1.1.1：旧库已有种子行不会被 INSERT OR IGNORE 覆盖，按事实源幂等回填性别
        await db.execute(
            "UPDATE preset_companions SET gender = ? WHERE id = ?", (gender, item["id"])
        )

    # 2.5 V1.1.1：仅首次增列时一次性回填已添加伴侣的性别，之后不再覆盖用户编辑
    if gender_added:
        await db.execute(
            "UPDATE profiles SET gender = COALESCE("
            "(SELECT gender FROM preset_companions WHERE id = profiles.preset_id), '保密') "
            "WHERE preset_id IS NOT NULL AND TRIM(preset_id) != ''"
        )

    # 3. 默认伴侣 + 旧会话归并
    default_row = await db.fetch_one("SELECT id FROM profiles WHERE is_default = 1 LIMIT 1")
    if default_row is None:
        count_row = await db.fetch_one("SELECT COUNT(*) AS n FROM profiles")
        if count_row and count_row["n"] > 0:
            # 异常兜底：有伴侣但没有默认项，把最早创建的一个设为默认
            await db.execute(
                "UPDATE profiles SET is_default = 1 "
                "WHERE id = (SELECT id FROM profiles ORDER BY created_at ASC LIMIT 1)"
            )
            default_row = await db.fetch_one("SELECT id FROM profiles WHERE is_default = 1 LIMIT 1")
        else:
            p = DEFAULT_PROFILE
            await db.execute(
                "INSERT INTO profiles "
                "(id, name, alias, avatar, tagline, call_me, my_nickname, relations, "
                " impression, affinity, gender, personality_id, source, preset_id, is_default, "
                " created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 1, ?, ?)",
                (
                    DEFAULT_PROFILE_ID, p["name"], p["alias"], p["avatar"], p["tagline"],
                    p["call_me"], p["my_nickname"],
                    json.dumps(p["relations"], ensure_ascii=False),
                    p["impression"], p["affinity"], p.get("gender", "保密"),
                    p["personality_id"], p["source"], *now_tuple,
                ),
            )
            default_row = {"id": DEFAULT_PROFILE_ID}
            logger.info("[migrate] V1.0 -> V1.1: default profile created")

    default_id = default_row["id"] if default_row else DEFAULT_PROFILE_ID
    await db.execute(
        "UPDATE sessions SET profile_id = ? "
        "WHERE profile_id IS NULL OR TRIM(profile_id) = ''",
        (default_id,),
    )

    # 4. 全局配置行（业务字段留空 = 不覆盖，沿用 config.py 默认值，保证 V1.0 零回退）
    await db.execute(
        "INSERT OR IGNORE INTO settings (scope, session_id, stream_enabled, updated_at) "
        "VALUES ('global', '', 1, ?)",
        (now,),
    )
    logger.info(f"[migrate] V1.1.1 ready: default_profile={default_id} gender=保密")
    return default_id


async def migrate_v12(db: "Database", *, first_run: bool = False) -> None:
    """V1.2 幂等迁移（T1.27 / D7）。

    1. 建 user_profile 默认行（INSERT OR IGNORE，可重复执行）；
    2. 仅首次进入 V1.2（first_run）时，把 profiles.my_nickname 现有非空值
       一次性迁移到 user_profile.nickname（优先默认伴侣，否则取最早创建的非空值）；
       此后 my_nickname 列保留但弃用，重启不再覆盖用户编辑；
    3. 迁入昵称非空时，重新同步全部会话的 system_prompt（改读用户昵称）。

    不改动 V1.0 四表已有列与数据。
    """
    now = _now()
    user = DEFAULT_USER_PROFILE
    await db.execute(
        "INSERT OR IGNORE INTO user_profile "
        "(id, name, nickname, gender, avatar, birthday, signature, created_at, updated_at) "
        "VALUES (1, ?, '', ?, ?, NULL, '', ?, ?)",
        (user["name"], user["gender"], user["avatar"], now, now),
    )

    if not first_run:
        return

    rows = await db.fetch_all(
        "SELECT my_nickname FROM profiles WHERE TRIM(my_nickname) != '' "
        "ORDER BY is_default DESC, created_at ASC"
    )
    nickname = next(
        ((row["my_nickname"] or "").strip() for row in rows if (row["my_nickname"] or "").strip()),
        "",
    )
    if not nickname:
        logger.info("[migrate] V1.2: user_profile ready, no legacy my_nickname to migrate")
        return

    await db.execute(
        "UPDATE user_profile SET nickname = ? WHERE id = 1 AND TRIM(nickname) = ''",
        (nickname[:30],),
    )
    # 昵称改由用户档案提供：重新编译全部会话的 system_prompt，保证多轮一致
    from app.profile.service import CompanionService

    companions = CompanionService(db)
    for row in await db.fetch_all("SELECT id FROM profiles"):
        await companions.sync_profile_sessions(row["id"])
    logger.info("[migrate] V1.1 -> V1.2: my_nickname migrated to user_profile.nickname")


# ---------------------------------------------------------------- V1.4（T1.42）
# 系统内置的唯一一个直播节目。主播绑定预置库角色「苏晚 pc_02」（深夜电台撰稿人，
# 与「直播间主播」人设天然契合）。friend_profile_id 不写死：每次启动按 profiles
# 中是否已把该预置角色添加为伴侣动态刷新，保证「已加好友 / 未加好友」判定实时准确。
BUILTIN_LIVE_ROOM = {
    "id": "live_room_builtin_suwan",
    "name": "深夜电台",
    "title": "苏晚的深夜电台 · 今晚聊聊那些没说出口的话",
    "avatar": "🌙",
    "host_name": "苏晚",
    "host_preset_id": "pc_02",
    "topic": "深夜电台 / 安静聊天 / 听众来信",
    "viewers_base": 1286,
    "likes_base": 42318,
    "reserved_fields": "[]",
}


async def migrate_v14(db: "Database") -> str:
    """V1.4 幂等迁移：内置 1 个直播节目 + 刷新好友绑定。

    1. live_rooms 缺内置行时插入（INSERT OR IGNORE，不覆盖用户后续改名 / 设置）；
    2. 每次启动按 profiles.preset_id 刷新 friend_profile_id：
       用户把该主播加为伴侣 → 记下 profile_id（进入直播间时加载聊天记录摘要）；
       删除该伴侣或从未添加 → 置空（不加载聊天记录）。
    3. 不改动 V1.0~V1.3 任何表已有列与数据，可重复执行。

    返回内置直播间 id，供启动日志与验收脚本使用。
    """
    now = _now()
    room = BUILTIN_LIVE_ROOM
    await db.execute(
        "INSERT OR IGNORE INTO live_rooms "
        "(id, name, title, avatar, host_name, host_preset_id, friend_profile_id, topic, "
        " viewers_base, likes_base, reserved_fields, is_builtin, status, sort, "
        " created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, 1, 'live', 1, ?, ?)",
        (
            room["id"], room["name"], room["title"], room["avatar"], room["host_name"],
            room["host_preset_id"], room["topic"], room["viewers_base"],
            room["likes_base"], room["reserved_fields"], now, now,
        ),
    )
    friend = await db.fetch_one(
        "SELECT id FROM profiles WHERE preset_id = ? ORDER BY created_at ASC LIMIT 1",
        (room["host_preset_id"],),
    )
    friend_id = friend["id"] if friend else None
    await db.execute(
        "UPDATE live_rooms SET friend_profile_id = ? WHERE id = ? AND is_builtin = 1",
        (friend_id, room["id"]),
    )
    logger.info(
        f"[migrate] V1.4 ready: builtin_room={room['id']} friend={'yes' if friend_id else 'no'}"
    )
    return room["id"]
