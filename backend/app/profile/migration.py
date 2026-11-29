"""V1.1 幂等迁移（T1.15，IMA 03 条目 4.2 硬约束）。

由 Database.init_schema() 在每次启动时调用，V1.0 旧库免手工迁移、向后兼容：
1. 写入内置性格预设（INSERT OR IGNORE，保留 default/sweet/witty/listener 兼容回归）；
2. 写入 16 个只读预置伴侣种子；
3. 无伴侣时创建「默认伴侣」，并把所有 profile_id 为空的旧会话挂到它；
4. 建立 global 配置行（业务字段留空 = 不覆盖，沿用 config.py 默认值）。
5. V1.1.1：按只读种子回填 preset_companions.gender（INSERT OR IGNORE 不会更新已有行）。
6. V1.1.1：仅首次增列时，把已由预置库添加的伴侣按 preset_id 回填性别一次（此后用户可自由编辑，重启不覆盖）。

所有步骤可重复执行；不改动 V1.0 四表已有列与数据。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from loguru import logger

from app.profile.seeds import BUILTIN_PERSONAS, DEFAULT_PROFILE, PRESET_COMPANIONS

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
