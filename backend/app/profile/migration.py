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


# ---------------------------------------------------------------- V1.4 / V1.4.1（T1.42 / T1.50）
# 系统内置的 10 个直播节目，主播均来自预置伴侣库（16 位中选 10 位）。
# 「深夜电台 / 苏晚」为 V1.4 原有节目，V1.4.1 保留并顺延为 sort=1，其余 9 个新增。
# friend_profile_id 不写死：每次启动按 profiles 中是否已把该预置角色添加为伴侣动态刷新，
# 保证「已加好友 / 未加好友」判定实时准确。
BUILTIN_LIVE_ROOMS = [
    {
        "id": "live_room_builtin_suwan",
        "name": "深夜电台",
        "title": "苏晚的深夜电台 · 今晚聊聊那些没说出口的话",
        "avatar": "🌙",
        "host_name": "苏晚",
        "host_preset_id": "pc_02",
        "topic": "深夜电台 / 安静聊天 / 听众来信",
        "synopsis": "凌晨一点的电台，苏晚读听众来信，也聊聊那些白天没说出口的话。",
        "viewers_base": 1286,
        "likes_base": 42318,
        "sort": 1,
    },
    {
        "id": "live_room_builtin_linxiaoman",
        "name": "甜品与旧书店",
        "title": "林小满的周末面包店 · 今天也有刚出炉的可颂",
        "avatar": "🌸",
        "host_name": "林小满",
        "host_preset_id": "pc_01",
        "topic": "甜品 / 旧书店 / 周末散步",
        "synopsis": "林小满把周末逛到的面包店和旧书店搬进直播间，边吃边聊最近读到的一本书。",
        "viewers_base": 864,
        "likes_base": 18720,
        "sort": 2,
    },
    {
        "id": "live_room_builtin_guqing",
        "name": "阳台植物夜话",
        "title": "顾清的绿植时间 · 给每盆植物起个名字",
        "avatar": "🍃",
        "host_name": "顾清",
        "host_preset_id": "pc_03",
        "topic": "植物 / 慢生活 / 阳台",
        "synopsis": "顾清在阳台给十几盆绿植浇水，聊哪盆又长了新叶，也聊怎么把日子过慢一点。",
        "viewers_base": 632,
        "likes_base": 12080,
        "sort": 3,
    },
    {
        "id": "live_room_builtin_xiayou",
        "name": "夜跑路线分享",
        "title": "夏柚的夜跑电台 · 二十条没走完的徒步路线",
        "avatar": "🍊",
        "host_name": "夏柚",
        "host_preset_id": "pc_05",
        "topic": "跑步 / 徒步 / 城市夜景",
        "synopsis": "夏柚刚跑完五公里，边拉伸边分享最近发现的城市夜跑路线和没走完的徒步计划。",
        "viewers_base": 1052,
        "likes_base": 26430,
        "sort": 4,
    },
    {
        "id": "live_room_builtin_xuxingye",
        "name": "插画边角的小涂鸦",
        "title": "许星野的冷笑话画室 · 画稿边角藏了什么",
        "avatar": "✨",
        "host_name": "许星野",
        "host_preset_id": "pc_06",
        "topic": "插画 / 冷笑话 / 创作",
        "synopsis": "许星野边画稿边讲冷笑话，镜头会扫过画纸边角那些给朋友的小涂鸦。",
        "viewers_base": 918,
        "likes_base": 21050,
        "sort": 5,
    },
    {
        "id": "live_room_builtin_jiangyan",
        "name": "旧书摊摘抄",
        "title": "江砚的旧书摊 · 今天翻到哪一页",
        "avatar": "📖",
        "host_name": "江砚",
        "host_preset_id": "pc_09",
        "topic": "阅读 / 摘抄 / 旧书",
        "synopsis": "江砚在旧书摊前站了一下午，挑几段摘抄念给直播间的人听，也说说为什么划了线。",
        "viewers_base": 745,
        "likes_base": 15360,
        "sort": 6,
    },
    {
        "id": "live_room_builtin_chengye",
        "name": "球场复盘",
        "title": "程野的周末球场 · 输了球也请全场喝饮料",
        "avatar": "🏀",
        "host_name": "程野",
        "host_preset_id": "pc_11",
        "topic": "篮球 / 球场 / 周末",
        "synopsis": "程野刚打完一场球，坐下来复盘最后那个球，顺便聊聊球场上最吵的那个人。",
        "viewers_base": 1374,
        "likes_base": 33780,
        "sort": 7,
    },
    {
        "id": "live_room_builtin_ruanruan",
        "name": "毛绒玩具夜聊",
        "title": "阮软的玩偶架 · 三只不同年份的小熊",
        "avatar": "🧸",
        "host_name": "阮软",
        "host_preset_id": "pc_13",
        "topic": "毛绒玩具 / 校园 / 夜聊",
        "synopsis": "阮软把书包上的三只小熊排成一排，讲它们分别是哪一年挂上去的，以及背后的故事。",
        "viewers_base": 1108,
        "likes_base": 28940,
        "sort": 8,
    },
    {
        "id": "live_room_builtin_jinan",
        "name": "深夜歌单",
        "title": "纪南的深夜散步歌单 · 给心情配一首歌",
        "avatar": "🎧",
        "host_name": "纪南",
        "host_preset_id": "pc_14",
        "topic": "音乐 / 歌单 / 深夜散步",
        "synopsis": "纪南戴着耳机在夜里散步，按直播间的情绪即时配歌，也讲讲每首歌背后的场景。",
        "viewers_base": 990,
        "likes_base": 24110,
        "sort": 9,
    },
    {
        "id": "live_room_builtin_wenzhou",
        "name": "手写贺卡时间",
        "title": "闻舟的旧书桌 · 不急不躁把话说完",
        "avatar": "🌊",
        "host_name": "闻舟",
        "host_preset_id": "pc_16",
        "topic": "手写 / 贺卡 / 老朋友",
        "synopsis": "闻舟在旧书桌前写今年的贺卡，聊那些每年都寄一张卡的老朋友，也听你把话慢慢说完。",
        "viewers_base": 688,
        "likes_base": 16420,
        "sort": 10,
    },
]

# 兼容 V1.4 旧引用（v14_smoke 等按单个内置节目断言）
BUILTIN_LIVE_ROOM = BUILTIN_LIVE_ROOMS[0]


async def migrate_v14(db: "Database") -> str:
    """V1.4 / V1.4.1 幂等迁移：内置 10 个直播节目 + 刷新好友绑定。

    1. live_rooms 缺内置行时插入（INSERT OR IGNORE，不覆盖用户后续改名 / 设置）；
    2. 旧库中已存在的内置行若 synopsis 为空，补一次内容梗概（不覆盖用户已编辑值）；
    3. 每次启动按 profiles.preset_id 刷新 friend_profile_id：
       用户把该主播加为伴侣 → 记下 profile_id（进入直播间时加载聊天记录摘要）；
       删除该伴侣或从未添加 → 置空（不加载聊天记录）。
    4. 不改动 V1.0~V1.4 任何表已有列与数据，可重复执行。

    返回主内置直播间 id（深夜电台），供启动日志与旧验收脚本使用。
    """
    now = _now()
    for room in BUILTIN_LIVE_ROOMS:
        await db.execute(
            "INSERT OR IGNORE INTO live_rooms "
            "(id, name, title, avatar, host_name, host_preset_id, friend_profile_id, topic, "
            " synopsis, viewers_base, likes_base, reserved_fields, show_danmaku, "
            " is_builtin, status, sort, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, '[]', 1, 1, 'live', ?, ?, ?)",
            (
                room["id"], room["name"], room["title"], room["avatar"], room["host_name"],
                room["host_preset_id"], room["topic"], room["synopsis"],
                room["viewers_base"], room["likes_base"], room["sort"], now, now,
            ),
        )
        # 旧库：V1.4 的「深夜电台」行没有 synopsis，首次升级补上；用户改过则保留
        await db.execute(
            "UPDATE live_rooms SET synopsis = ? "
            "WHERE id = ? AND TRIM(COALESCE(synopsis, '')) = ''",
            (room["synopsis"], room["id"]),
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
        f"[migrate] V1.4.1 ready: builtin_rooms={len(BUILTIN_LIVE_ROOMS)} "
        f"primary={BUILTIN_LIVE_ROOMS[0]['id']}"
    )
    return BUILTIN_LIVE_ROOMS[0]["id"]


async def migrate_v16(db: "Database") -> None:
    """V1.6（T1.69 / D40）：memories / reminders 幂等就绪校验。

    建表由 SCHEMA_SQL 的 CREATE TABLE IF NOT EXISTS 完成；本函数做存在性与
    唯一约束校验，保证 V1.0 旧库免手工迁移、连续调用两次结果一致。
    """
    tables = set(await db.table_names())
    missing = {"memories", "reminders"} - tables
    if missing:
        # 兜底：极端情况下 SCHEMA_SQL 未覆盖时显式补建（幂等）
        if "memories" in missing:
            await db.execute(
                "CREATE TABLE IF NOT EXISTS memories ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT NOT NULL DEFAULT '', "
                "key TEXT NOT NULL, content TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'model', "
                "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
                "hit_count INTEGER NOT NULL DEFAULT 0, UNIQUE (profile_id, key))"
            )
        if "reminders" in missing:
            await db.execute(
                "CREATE TABLE IF NOT EXISTS reminders ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT NOT NULL DEFAULT '', "
                "content TEXT NOT NULL, due_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', "
                "created_at TEXT NOT NULL, done_at TEXT)"
            )
    names = await db.table_names()
    assert "memories" in names and "reminders" in names, "V1.6 tables not ready"
    logger.info("[migrate] V1.6 ready: memories / reminders (idempotent)")


# ---------------------------------------------------------------- V1.7（T1.73 / D43 / T1.81）
async def migrate_v17(db: "Database") -> str:
    """V1.7 幂等迁移：三表就绪校验 + 内置剧本《雨夜来信》种子。

    1. 三表由 SCHEMA_SQL 的 CREATE TABLE IF NOT EXISTS 建立；此处做存在性断言，
       极端情况下显式补建（幂等），保证 V1.0 旧库免手工迁移；
    2. 内置剧本以固定 id=script_builtin_rainynight INSERT OR IGNORE 落库，
       内容由 app/script/seeds.py 提供（chatbuddy.script/v1 单条目），
       经 clean_script_definition 校验后写入 content JSON；不覆盖用户后续编辑；
    3. 旧库中 content 缺失 / 结构不完整时补一次（仅补齐，不覆盖已有内容）。
    """
    tables = set(await db.table_names())
    expected = {"script_scripts", "script_sessions", "script_messages"}
    missing = expected - tables
    if missing:
        if "script_scripts" in missing:
            await db.execute(
                "CREATE TABLE IF NOT EXISTS script_scripts ("
                "id TEXT PRIMARY KEY, title TEXT NOT NULL, genre TEXT NOT NULL DEFAULT '', "
                "cover TEXT NOT NULL DEFAULT '🎭', summary TEXT NOT NULL DEFAULT '', "
                "author TEXT NOT NULL DEFAULT '', difficulty TEXT NOT NULL DEFAULT '入门', "
                "player_role TEXT NOT NULL DEFAULT '', content TEXT NOT NULL DEFAULT '{}', "
                "is_builtin INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'active', "
                "sort INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
        if "script_sessions" in missing:
            await db.execute(
                "CREATE TABLE IF NOT EXISTS script_sessions ("
                "id TEXT PRIMARY KEY, script_id TEXT NOT NULL REFERENCES script_scripts(id) ON DELETE CASCADE, "
                "status TEXT NOT NULL DEFAULT 'active', mode TEXT NOT NULL DEFAULT 'new', "
                "current_stage_id TEXT NOT NULL DEFAULT '', stage_round INTEGER NOT NULL DEFAULT 0, "
                "round_count INTEGER NOT NULL DEFAULT 0, clues_found TEXT NOT NULL DEFAULT '[]', "
                "flags TEXT NOT NULL DEFAULT '{}', ending_id TEXT NOT NULL DEFAULT '', "
                "last_round_at TEXT, created_at TEXT NOT NULL, closed_at TEXT, updated_at TEXT NOT NULL)"
            )
        if "script_messages" in missing:
            await db.execute(
                "CREATE TABLE IF NOT EXISTS script_messages ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "session_id TEXT NOT NULL REFERENCES script_sessions(id) ON DELETE CASCADE, "
                "script_id TEXT NOT NULL, "
                "role TEXT NOT NULL CHECK (role IN ('user','narrator','npc','system')), "
                "speaker TEXT NOT NULL DEFAULT '', avatar TEXT NOT NULL DEFAULT '', "
                "content TEXT NOT NULL DEFAULT '', payload TEXT, "
                "trigger TEXT NOT NULL DEFAULT 'enter', stage_no INTEGER NOT NULL DEFAULT 0, "
                "round_no INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)"
            )

    from app.script.format import clean_script_definition, script_columns
    from app.script.seeds import BUILTIN_SCRIPT, BUILTIN_SCRIPT_ID

    definition = clean_script_definition(BUILTIN_SCRIPT)
    columns = script_columns(definition)
    now = _now()
    await db.execute(
        "INSERT OR IGNORE INTO script_scripts "
        "(id, title, genre, cover, summary, author, difficulty, player_role, content, "
        " is_builtin, status, sort, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'active', ?, ?, ?)",
        (
            BUILTIN_SCRIPT_ID, columns["title"], columns["genre"], columns["cover"],
            columns["summary"], columns["author"], columns["difficulty"],
            columns["player_role"], columns["content"], columns["sort"], now, now,
        ),
    )
    row = await db.fetch_one(
        "SELECT content FROM script_scripts WHERE id = ?", (BUILTIN_SCRIPT_ID,)
    )
    try:
        current = json.loads((row or {}).get("content") or "{}")
    except (TypeError, ValueError):
        current = {}
    if not isinstance(current, dict) or not current.get("opening") or not current.get("stages"):
        await db.execute(
            "UPDATE script_scripts SET content = ?, updated_at = ? WHERE id = ?",
            (columns["content"], now, BUILTIN_SCRIPT_ID),
        )

    names = await db.table_names()
    assert expected.issubset(set(names)), "V1.7 tables not ready"
    logger.info(
        f"[migrate] V1.7 ready: 3 script tables (idempotent), "
        f"builtin={BUILTIN_SCRIPT_ID} roles={len(definition['roles'])} "
        f"stages={len(definition['stages'])} clues={len(definition['clues'])} "
        f"endings={len(definition['endings'])}"
    )
    return BUILTIN_SCRIPT_ID
