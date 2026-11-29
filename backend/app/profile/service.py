"""V1.1 伴侣体系服务层（T1.16 / T1.17 / T1.18 / T1.19）。

单一 CompanionService 聚合四块业务，全部只依赖 Database，便于在
SessionManager / API 路由 / 迁移脚本间复用，避免循环引用：
- profiles           伴侣档案 CRUD + 编译 system_prompt + 会话同步（D4）
- persona_presets    性格预设 CRUD / reset（取代 V1.0 硬编码 4 预设）
- preset_companions  附近的人随机推荐 + 一键添加（D3）
- settings           全局默认 / 会话覆盖两层配置（F 模块）

统一响应沿用 Q12 错误码；不新增错误码与 HTTP 状态码。
"""
from __future__ import annotations

import json
import random
import uuid
from datetime import date, datetime, timezone
from typing import Any

from loguru import logger

from app.config import settings
from app.profile.seeds import BUILTIN_PERSONAS, GENDER_OPTIONS, RELATION_OPTIONS
from app.utils.exceptions import BadRequestError, NotFoundError


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _new_id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:24]


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _relations(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if not isinstance(value, list):
        return []
    cleaned = [str(item).strip() for item in value if str(item).strip()]
    return [item for item in cleaned if item in RELATION_OPTIONS][:6]


def _affinity(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 50
    return max(0, min(100, number))


def _gender(value: Any) -> str:
    """V1.1.1：性别取值白名单，非法 / 空值一律回退「保密」。"""
    text = _text(value, 8)
    return text if text in GENDER_OPTIONS else "保密"


def _today() -> date:
    # 本地单机应用：按本机当天日期计算（非 UTC）
    return datetime.now().astimezone().date()


def validate_birthday(value: Any) -> str:
    """V1.2：生日格式校验（YYYY-MM-DD）。空值返回 ''，非法格式 / 未来日期拒绝。"""
    text = _text(value, 10)
    if not text:
        return ""
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise BadRequestError("生日格式应为 YYYY-MM-DD")
    if parsed > _today():
        raise BadRequestError("生日不能晚于今天")
    return parsed.isoformat()


def calc_age(birthday: Any, today: date | None = None) -> int | None:
    """V1.2：由生日推导周岁；空 / 非法 / 未来日期返回 None。"""
    try:
        born = datetime.strptime((birthday or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return None
    current = today or _today()
    age = current.year - born.year - ((current.month, current.day) < (born.month, born.day))
    return age if age >= 0 else None


def compile_system_prompt(
    profile: dict[str, Any],
    preset: dict[str, Any] | None,
    user: dict[str, Any] | None = None,
) -> str:
    """把伴侣档案编译进 system_prompt（D4）。

    以性格预设原文为基础（保留 V1.0 四个预设关键词，兼容回归），
    追加档案字段段落；每轮 build_context 重新注入 sessions.system_prompt，
    保证多轮一致。梦境字段 impression 只作为静态文本参与，不自动产出。
    V1.2：「用户在你这里的昵称」改读 user_profile.nickname（user 参数），
    为空不写入；profiles.my_nickname 已弃用，不再读取。
    """
    base = ((preset or {}).get("system_prompt") or settings.DEFAULT_SYSTEM_PROMPT).strip()
    name = profile.get("name") or "伴侣"
    alias = profile.get("alias") or ""
    call_me = profile.get("call_me") or ""
    my_nickname = (user or {}).get("nickname") or ""
    tagline = profile.get("tagline") or ""
    relations = profile.get("relations") or []
    if isinstance(relations, str):
        relations = _relations(relations)
    impression = profile.get("impression") or ""
    affinity = _affinity(profile.get("affinity"))
    gender = _gender(profile.get("gender"))

    bits = [f"你的名字是{name}" + (f"，备注名是「{alias}」" if alias else "")]
    if gender != "保密":
        # V1.1.1：仅非保密值写入性别锚点，避免模型在自称 / 第三人称上混用他 / 她
        bits.append(f"你是{gender}性伴侣，请在自称与第三人称上保持一致")
    if call_me:
        bits.append(f"你称呼用户为「{call_me}」")
    if my_nickname:
        bits.append(f"用户在你这里的昵称是「{my_nickname}」")
    if tagline:
        bits.append(f"你的一句话设定：{tagline}")
    if relations:
        bits.append(f"你与用户的关系：{'、'.join(relations)}")
    if impression:
        bits.append(f"你对用户的印象：{impression}")
    bits.append(f"你对用户的好感度：{affinity}/100（仅影响语气亲疏，不要主动提起数值）")

    prompt = (
        base
        + "\n【你的档案】"
        + "；".join(bits)
        + "。\n请始终保持以上身份与设定贯穿整段对话，不主动声明自己是 AI 或模型。"
    )
    return prompt[: settings.MAX_SYSTEM_PROMPT_CHARS]


class CompanionService:
    def __init__(self, db: Any) -> None:
        self.db = db

    # ============================================================ profiles
    async def _profile_row(self, profile_id: str) -> dict[str, Any]:
        row = await self.db.fetch_one("SELECT * FROM profiles WHERE id = ?", (profile_id,))
        if row is None:
            raise NotFoundError("伴侣不存在")
        return row

    async def _preset_row(self, preset_id: str) -> dict[str, Any] | None:
        return await self.db.fetch_one(
            "SELECT * FROM persona_presets WHERE id = ?", (preset_id,)
        )

    async def _user_row(self) -> dict[str, Any]:
        """V1.2：读取用户档案（单行），供编译 system_prompt 取昵称；缺行时返回空。"""
        return await self.db.fetch_one("SELECT * FROM user_profile WHERE id = 1") or {}

    def _profile_dict(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        # V1.2：my_nickname 已弃用（值已迁至 user_profile.nickname），对外不再返回
        item.pop("my_nickname", None)
        item["relations"] = _relations(row.get("relations"))
        item["is_default"] = bool(row.get("is_default"))
        item["affinity"] = _affinity(row.get("affinity"))
        item["gender"] = _gender(row.get("gender"))
        # V1.2：生日（可空）与自动推导的周岁（age 不手填、不入库）
        item["birthday"] = (row.get("birthday") or "").strip()
        item["age"] = calc_age(item["birthday"])
        return item

    async def list_profiles(self) -> list[dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT p.*, pp.name AS personality_name FROM profiles p "
            "LEFT JOIN persona_presets pp ON pp.id = p.personality_id "
            "ORDER BY p.is_default DESC, p.created_at ASC"
        )
        return [self._profile_dict(row) for row in rows]

    async def get_profile(self, profile_id: str) -> dict[str, Any]:
        row = await self._profile_row(profile_id)
        item = self._profile_dict(row)
        preset = await self._preset_row(item["personality_id"])
        item["personality_name"] = (preset or {}).get("name", "")
        item["system_prompt"] = compile_system_prompt(item, preset, await self._user_row())
        return item

    async def get_default_profile(self) -> dict[str, Any]:
        row = await self.db.fetch_one("SELECT * FROM profiles WHERE is_default = 1 LIMIT 1")
        if row is None:
            rows = await self.db.fetch_all("SELECT * FROM profiles ORDER BY created_at LIMIT 1")
            row = rows[0] if rows else None
        if row is None:
            raise NotFoundError("尚无伴侣，请先添加")
        return self._profile_dict(row)

    async def _validate_profile(self, data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if not partial or "name" in data:
            name = _text(data.get("name"), 30)
            if not name:
                raise BadRequestError("姓名不能为空")
            result["name"] = name
        for key, limit in (
            ("alias", 30), ("avatar", 8), ("tagline", 120),
            ("call_me", 30), ("impression", 500),
        ):
            if not partial or key in data:
                result[key] = _text(data.get(key), limit)
        # V1.2：my_nickname 已弃用（迁至 user_profile.nickname），不再读取 / 写入该列
        if not partial or "relations" in data:
            result["relations"] = _relations(data.get("relations"))
        if not partial or "affinity" in data:
            result["affinity"] = _affinity(data.get("affinity"))
        if not partial or "gender" in data:
            result["gender"] = _gender(data.get("gender"))
        if not partial or "birthday" in data:
            result["birthday"] = validate_birthday(data.get("birthday"))
        if not partial or "personality_id" in data:
            pid = _text(data.get("personality_id"), 50) or "default"
            preset = await self._preset_row(pid)
            if preset is None:
                raise BadRequestError("所选性格预设不存在")
            result["personality_id"] = pid
        return result

    async def create_profile(self, data: dict[str, Any]) -> dict[str, Any]:
        values = await self._validate_profile(data)
        source = _text(data.get("source"), 20) or "manual"
        if source not in ("manual", "preset"):
            source = "manual"
        preset_id = _text(data.get("preset_id"), 50) or None
        profile_id = _new_id("prof_")
        now = _now()
        await self.db.execute(
            "INSERT INTO profiles "
            "(id, name, alias, avatar, tagline, call_me, my_nickname, relations, "
            " impression, affinity, gender, birthday, personality_id, source, preset_id, is_default, "
            " created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
            (
                profile_id, values["name"], values["alias"], values["avatar"] or "🙂",
                values["tagline"], values["call_me"],
                json.dumps(values["relations"], ensure_ascii=False),
                values["impression"], values["affinity"], values["gender"],
                values["birthday"] or None,
                values["personality_id"], source, preset_id, now, now,
            ),
        )
        logger.info(f"[profile] created: {profile_id} name={values['name']} source={source}")
        return await self.get_profile(profile_id)

    async def update_profile(self, profile_id: str, data: dict[str, Any]) -> dict[str, Any]:
        current = await self._profile_row(profile_id)
        values = await self._validate_profile(data, partial=True)
        if not values:
            raise BadRequestError("没有可更新的字段")
        columns = list(values.keys())
        params: list[Any] = []
        for key in columns:
            value = values[key]
            params.append(json.dumps(value, ensure_ascii=False) if key == "relations" else value)
        params.extend([_now(), profile_id])
        await self.db.execute(
            f"UPDATE profiles SET {', '.join(f'{col} = ?' for col in columns)}, "
            "updated_at = ? WHERE id = ?",
            tuple(params),
        )
        # D4：档案变更即时同步到该伴侣的全部会话，保证后续多轮一致
        await self.sync_profile_sessions(profile_id)
        logger.info(f"[profile] updated: {profile_id} fields={columns}")
        return await self.get_profile(profile_id)

    async def delete_profile(self, profile_id: str) -> dict[str, Any]:
        current = await self._profile_row(profile_id)
        if current.get("is_default"):
            raise BadRequestError("默认伴侣不可删除")
        default = await self.get_default_profile()
        preset = await self._preset_row(default["personality_id"])
        prompt = compile_system_prompt(default, preset, await self._user_row())
        default_session = await self.db.fetch_one(
            "SELECT id, updated_at FROM sessions WHERE profile_id = ? AND status = 'active' "
            "ORDER BY updated_at DESC LIMIT 1",
            (default["id"],),
        )
        merged_into: str | None = None
        moved_messages = 0
        rows = await self.db.fetch_all(
            "SELECT id FROM sessions WHERE profile_id = ? AND status = 'active'",
            (profile_id,),
        )
        now = _now()
        for row in rows:
            if default_session is None:
                # 默认伴侣尚无会话：直接改挂（D2 既有口径），不删除消息
                await self.db.execute(
                    "UPDATE sessions SET profile_id = ?, system_prompt = ?, updated_at = ? "
                    "WHERE id = ?",
                    (default["id"], prompt, now, row["id"]),
                )
                default_session = {"id": row["id"], "updated_at": now}
                merged_into = row["id"]
                continue
            # V1.2（D9 一对一）：默认伴侣已有会话时，把被删伴侣会话的消息并入该会话，
            # 消息不删除；原会话记录与其会话级配置移除
            count_row = await self.db.fetch_one(
                "SELECT COUNT(*) AS n FROM messages WHERE session_id = ?", (row["id"],)
            )
            moved_messages += int((count_row or {}).get("n") or 0)
            await self.db.execute(
                "UPDATE messages SET session_id = ? WHERE session_id = ?",
                (default_session["id"], row["id"]),
            )
            await self.db.execute(
                "UPDATE image_records SET session_id = ? WHERE session_id = ?",
                (default_session["id"], row["id"]),
            )
            await self.db.execute(
                "UPDATE audio_records SET session_id = ? WHERE session_id = ?",
                (default_session["id"], row["id"]),
            )
            await self.db.execute(
                "DELETE FROM settings WHERE scope = 'session' AND session_id = ?",
                (row["id"],),
            )
            await self.db.execute("DELETE FROM sessions WHERE id = ?", (row["id"],))
            merged_into = default_session["id"]
        if rows and merged_into:
            # 承接会话统一刷新 system_prompt 与 updated_at（消息刚并入，列表排序应提前）
            await self.db.execute(
                "UPDATE sessions SET system_prompt = ?, updated_at = ? WHERE id = ?",
                (prompt, now, merged_into),
            )
        await self.db.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        await self.db.execute("DELETE FROM settings WHERE profile_id = ?", (profile_id,))
        logger.info(
            f"[profile] deleted: {profile_id}, sessions merged into {merged_into}, "
            f"moved_messages={moved_messages}"
        )
        return {
            "id": profile_id, "rebound_to": default["id"],
            "merged_into": merged_into, "moved_messages": moved_messages,
        }

    async def compile_prompt(self, profile_id: str) -> tuple[str, str]:
        """返回 (编译后的 system_prompt, personality_id)，供 create_session 使用。"""
        profile = await self.get_profile(profile_id)
        preset = await self._preset_row(profile["personality_id"])
        return (
            compile_system_prompt(profile, preset, await self._user_row()),
            profile["personality_id"],
        )

    async def sync_profile_sessions(self, profile_id: str) -> str:
        profile = await self.get_profile(profile_id)
        preset = await self._preset_row(profile["personality_id"])
        prompt = compile_system_prompt(profile, preset, await self._user_row())
        await self.db.execute(
            "UPDATE sessions SET system_prompt = ?, persona_id = ?, updated_at = ? "
            "WHERE profile_id = ?",
            (prompt, profile["personality_id"], _now(), profile_id),
        )
        return prompt

    async def sync_all_sessions(self) -> int:
        """V1.2：用户档案（昵称）变更后，重新编译全部伴侣会话的 system_prompt。"""
        rows = await self.db.fetch_all("SELECT id FROM profiles")
        for row in rows:
            await self.sync_profile_sessions(row["id"])
        return len(rows)

    # ============================================================ persona_presets
    def _preset_dict(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["is_builtin"] = bool(row.get("is_builtin"))
        return item

    async def list_presets(self) -> list[dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM persona_presets ORDER BY is_builtin DESC, sort ASC, created_at ASC"
        )
        return [self._preset_dict(row) for row in rows]

    async def get_preset(self, preset_id: str) -> dict[str, Any]:
        row = await self._preset_row(preset_id)
        if row is None:
            raise NotFoundError("性格预设不存在")
        return self._preset_dict(row)

    async def personas_compat(self) -> list[dict[str, Any]]:
        """V1.0 GET /personas 兼容格式（由表驱动，Q6 / m1_smoke 依赖）。"""
        rows = await self.list_presets()
        return [
            {
                "id": row["id"], "name": row["name"],
                "description": row["description"], "system_prompt": row["system_prompt"],
            }
            for row in rows
        ]

    async def create_preset(self, data: dict[str, Any]) -> dict[str, Any]:
        name = _text(data.get("name"), 30)
        prompt = _text(data.get("system_prompt"), settings.MAX_SYSTEM_PROMPT_CHARS)
        if not name or not prompt:
            raise BadRequestError("预设名称与 system_prompt 均不能为空")
        preset_id = _new_id("pp_")
        now = _now()
        await self.db.execute(
            "INSERT INTO persona_presets "
            "(id, name, description, system_prompt, is_builtin, sort, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 0, 999, ?, ?)",
            (preset_id, name, _text(data.get("description"), 120), prompt, now, now),
        )
        return await self.get_preset(preset_id)

    async def update_preset(self, preset_id: str, data: dict[str, Any]) -> dict[str, Any]:
        await self.get_preset(preset_id)
        columns: list[str] = []
        params: list[Any] = []
        if "name" in data:
            name = _text(data.get("name"), 30)
            if not name:
                raise BadRequestError("预设名称不能为空")
            columns.append("name = ?")
            params.append(name)
        if "description" in data:
            columns.append("description = ?")
            params.append(_text(data.get("description"), 120))
        if "system_prompt" in data:
            prompt = _text(data.get("system_prompt"), settings.MAX_SYSTEM_PROMPT_CHARS)
            if not prompt:
                raise BadRequestError("system_prompt 不能为空")
            columns.append("system_prompt = ?")
            params.append(prompt)
        if not columns:
            raise BadRequestError("没有可更新的字段")
        columns.append("updated_at = ?")
        params.extend([_now(), preset_id])
        await self.db.execute(
            f"UPDATE persona_presets SET {', '.join(columns)} WHERE id = ?", tuple(params)
        )
        # 预设变更同步引用它的伴侣档案与会话
        rows = await self.db.fetch_all(
            "SELECT id FROM profiles WHERE personality_id = ?", (preset_id,)
        )
        for row in rows:
            await self.sync_profile_sessions(row["id"])
        return await self.get_preset(preset_id)

    async def delete_preset(self, preset_id: str) -> dict[str, Any]:
        preset = await self.get_preset(preset_id)
        if preset["is_builtin"]:
            raise BadRequestError("内置预设不可删除，可使用「恢复默认」重置")
        rows = await self.db.fetch_all(
            "SELECT id FROM profiles WHERE personality_id = ?", (preset_id,)
        )
        for row in rows:
            await self.db.execute(
                "UPDATE profiles SET personality_id = 'default', updated_at = ? WHERE id = ?",
                (_now(), row["id"]),
            )
            await self.sync_profile_sessions(row["id"])
        await self.db.execute("DELETE FROM persona_presets WHERE id = ?", (preset_id,))
        return {"id": preset_id, "rebound_profiles": len(rows)}

    async def reset_presets(self) -> list[dict[str, Any]]:
        """恢复默认：删除全部自定义预设，把内置预设重置为种子原文。"""
        now = _now()
        rows = await self.db.fetch_all(
            "SELECT id FROM profiles WHERE personality_id NOT IN "
            "(SELECT id FROM persona_presets WHERE is_builtin = 1)"
        )
        for row in rows:
            await self.db.execute(
                "UPDATE profiles SET personality_id = 'default', updated_at = ? WHERE id = ?",
                (now, row["id"]),
            )
            await self.sync_profile_sessions(row["id"])
        await self.db.execute("DELETE FROM persona_presets WHERE is_builtin = 0")
        for item in BUILTIN_PERSONAS:
            await self.db.execute(
                "INSERT INTO persona_presets "
                "(id, name, description, system_prompt, is_builtin, sort, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 1, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name = excluded.name, "
                "description = excluded.description, system_prompt = excluded.system_prompt, "
                "sort = excluded.sort, updated_at = excluded.updated_at",
                (item["id"], item["name"], item["description"], item["system_prompt"],
                 item["sort"], now, now),
            )
        return await self.list_presets()

    # ============================================================ preset_companions
    def _preset_companion_dict(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["relations"] = _relations(row.get("relations"))
        item["affinity"] = _affinity(row.get("affinity"))
        item["gender"] = _gender(row.get("gender"))
        return item

    async def nearby(self, count: int = 3) -> list[dict[str, Any]]:
        rows = await self.db.fetch_all("SELECT * FROM preset_companions ORDER BY sort")
        if not rows:
            return []
        count = max(1, min(int(count or 3), len(rows)))
        added = await self.db.fetch_all(
            "SELECT preset_id FROM profiles WHERE preset_id IS NOT NULL AND preset_id != ''"
        )
        added_ids = {row["preset_id"] for row in added}
        pool = [row for row in rows if row["id"] not in added_ids]
        if len(pool) < count:
            # 已添加过多导致不足 3 个时，回退到全库，仍保证同批不重复
            pool = rows
        picked = random.sample(pool, count)
        return [self._preset_companion_dict(row) for row in picked]

    async def add_preset_companion(self, preset_id: str) -> tuple[dict[str, Any], bool]:
        row = await self.db.fetch_one(
            "SELECT * FROM preset_companions WHERE id = ?", (preset_id,)
        )
        if row is None:
            raise NotFoundError("预置伴侣不存在")
        existing = await self.db.fetch_one(
            "SELECT * FROM profiles WHERE preset_id = ?", (preset_id,)
        )
        if existing is not None:
            return await self.get_profile(existing["id"]), True
        data = {
            "name": row["name"], "avatar": row["avatar"], "tagline": row["tagline"],
            "personality_id": row["personality_id"],
            "relations": _relations(row.get("relations")),
            "impression": row["impression"], "affinity": row["affinity"],
            "gender": _gender(row.get("gender")),
            "source": "preset", "preset_id": preset_id,
        }
        return await self.create_profile(data), False

    # ============================================================ settings
    _SETTING_FIELDS = (
        "profile_id", "context_rounds", "max_chars",
        "temperature", "top_p", "max_tokens", "stream_enabled",
    )

    def _setting_dict(self, row: dict[str, Any] | None) -> dict[str, Any]:
        if row is None:
            return {}
        return {key: row.get(key) for key in self._SETTING_FIELDS}

    async def get_settings(self, scope: str = "global", session_id: str = "") -> dict[str, Any]:
        if scope not in ("global", "session"):
            raise BadRequestError("scope 只能是 global 或 session")
        key = "" if scope == "global" else (session_id or "")
        row = await self.db.fetch_one(
            "SELECT * FROM settings WHERE scope = ? AND session_id = ?", (scope, key)
        )
        global_row = await self.db.fetch_one(
            "SELECT * FROM settings WHERE scope = 'global' AND session_id = ''"
        )
        effective = await self.resolve(key if scope == "session" else "")
        return {
            "scope": scope,
            "session_id": key,
            "config": self._setting_dict(row),
            "global": self._setting_dict(global_row),
            "effective": effective,
        }

    async def update_settings(self, data: dict[str, Any]) -> dict[str, Any]:
        scope = _text(data.get("scope"), 20) or "global"
        if scope not in ("global", "session"):
            raise BadRequestError("scope 只能是 global 或 session")
        session_id = "" if scope == "global" else _text(data.get("session_id"), 100)
        if scope == "session" and not session_id:
            raise BadRequestError("会话级配置必须提供 session_id")

        columns: list[str] = []
        params: list[Any] = []
        for field in self._SETTING_FIELDS:
            if field not in data:
                continue
            value = data[field]
            if field in ("context_rounds", "max_chars", "max_tokens") and value is not None:
                try:
                    value = max(1, int(value))
                except (TypeError, ValueError):
                    raise BadRequestError(f"{field} 必须是正整数")
            if field in ("temperature", "top_p") and value is not None:
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    raise BadRequestError(f"{field} 必须是数值")
            if field == "stream_enabled" and value is not None:
                value = 1 if value in (True, 1, "1", "true", "yes") else 0
            if field == "profile_id" and value:
                value = _text(value, 50)
            columns.append(field)
            params.append(value)
        if not columns:
            raise BadRequestError("没有可更新的配置项")

        # UPSERT：保持 global / session 各一行，幂等
        set_clause = ", ".join(f"{col} = excluded.{col}" for col in columns)
        await self.db.execute(
            f"INSERT INTO settings (scope, session_id, {', '.join(columns)}, updated_at) "
            f"VALUES (?, ?, {', '.join('?' for _ in columns)}, ?) "
            f"ON CONFLICT(scope, session_id) DO UPDATE SET {set_clause}, updated_at = excluded.updated_at",
            (scope, session_id, *params, _now()),
        )
        return await self.get_settings(scope, session_id)

    async def resolve(self, session_id: str = "") -> dict[str, Any]:
        """两层配置解析：session 覆盖 global，global 覆盖 config.py 默认值。

        可空字段保持 None，表示「不向 Ollama 传该 option」，保证 V1.0 默认路径零回退。
        """
        global_row = await self.db.fetch_one(
            "SELECT * FROM settings WHERE scope = 'global' AND session_id = ''"
        )
        session_row = None
        if session_id:
            session_row = await self.db.fetch_one(
                "SELECT * FROM settings WHERE scope = 'session' AND session_id = ?",
                (session_id,),
            )

        def pick(key: str, default: Any) -> Any:
            for row in (session_row, global_row):
                if row is not None and row.get(key) is not None:
                    return row[key]
            return default

        return {
            "context_rounds": int(pick("context_rounds", settings.CONTEXT_MAX_TURNS)),
            "max_chars": int(pick("max_chars", settings.CONTEXT_MAX_CHARS)),
            "temperature": pick("temperature", None),
            "top_p": pick("top_p", None),
            "max_tokens": pick("max_tokens", None),
            "stream_enabled": bool(pick("stream_enabled", 1)),
            "profile_id": pick("profile_id", None),
        }
