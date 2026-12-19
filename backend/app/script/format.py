"""V1.7 剧本格式 chatbuddy.script/v1（T1.73 / D47）。

单一 JSON schema，导入 / 导出 / 自定义创作编辑器三者共用同一份定义结构；
只含剧本定义，不含 id / is_builtin / 时间戳 / 任何游玩记录。

职责：
- clean_script_definition：字段清洗 + 必填 / 枚举 / 长度 / 数量 / 引用完整性校验；
- script_columns / definition_from_row：定义与 script_scripts 行的双向映射（content 存 JSON）；
- export_payload / parse_import_payload：导出文件与导入文件的构造与校验。
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.utils.exceptions import BadRequestError

SCRIPT_EXPORT_SCHEMA = "chatbuddy.script/v1"

# 文本字段长度上限（沿用工程 2000 字符量级，长文本单独放宽）
_TEXT_LIMITS = {
    "title": 60, "genre": 60, "cover": 8, "summary": 600,
    "author": 40, "difficulty": 20, "player_role": 300,
    "opening": 4000, "gm_prompt": 4000,
}
_ROLE_LIMITS = {"id": 40, "name": 40, "avatar": 8, "persona": 600, "secret": 600}
_STAGE_LIMITS = {"id": 40, "title": 60, "setting": 600, "goal": 600, "narration": 600}
_CLUE_LIMITS = {"id": 40, "name": 60, "description": 600, "stage_id": 40}
_ENDING_LIMITS = {"id": 40, "title": 60, "narration": 1200, "condition": 400}

# V1.7.1：剧本级「系统」设定（场外提示的功能 / 限制 / 触发称呼）。
# 存进 content JSON，导入 / 导出 / 创作同构；旧剧本缺该字段时自动取默认值。
_SYSTEM_LIMITS = {
    "name": 20, "description": 300, "capabilities": 1000,
    "restrictions": 1000, "prompt": 1000,
}

_REQUIRED_TOP = ("title", "opening", "gm_prompt")
# condition 里可能出现 c1 / e1 形式的定义内 id，校验其确实存在
_CONDITION_ID = re.compile(r"\b([resc]\d{1,3})\b")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _text(value: Any, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _clean_fields(raw: dict[str, Any], limits: dict[str, int]) -> dict[str, Any]:
    return {key: _text(raw.get(key), limit) for key, limit in limits.items()}


def default_system_config() -> dict[str, Any]:
    """V1.7.1 系统设定的出厂默认值（旧剧本 / 未配置项共用）。"""
    return {
        "enabled": True,
        "name": "系统",
        "description": "场外提示系统，只依据当前剧情进度回答提问、给出可操作的下一步建议。",
        "capabilities": "提示下一步可以做什么；解释当前局面、阶段目标与已获线索；复盘已有信息",
        "restrictions": "不剧透角色秘密与结局；不替用户做决定；不虚构线索册之外的信息；不推进剧情轮次",
        "prompt": "",
    }


def normalize_system_config(raw: Any) -> dict[str, Any]:
    """把任意来源的 system 设定清洗成完整结构；键缺失取默认值，显式空串保留。"""
    out = default_system_config()
    if not isinstance(raw, dict):
        return out
    for key, limit in _SYSTEM_LIMITS.items():
        if key in raw:
            out[key] = _text(raw[key], limit)
    out["enabled"] = raw.get("enabled") is not False
    out["name"] = out["name"] or "系统"
    return out


def new_script_id() -> str:
    return "script_user_" + uuid.uuid4().hex[:10]


def new_session_id() -> str:
    return "script_sess_" + uuid.uuid4().hex[:20]


def _unique_ids(items: list[dict[str, Any]], label: str) -> set[str]:
    seen: set[str] = set()
    for item in items:
        key = item.get("id") or ""
        if not key:
            raise BadRequestError(f"{label} 的 id 不能为空")
        if key in seen:
            raise BadRequestError(f"{label} 的 id 重复：{key}")
        seen.add(key)
    return seen


def clean_script_definition(raw: Any) -> dict[str, Any]:
    """把任意来源的剧本定义清洗成标准结构；不合法抛 BadRequestError（1002）。"""
    if not isinstance(raw, dict):
        raise BadRequestError("剧本定义必须是对象")
    data: dict[str, Any] = _clean_fields(raw, _TEXT_LIMITS)
    for field in _REQUIRED_TOP:
        if not data[field]:
            raise BadRequestError(f"{field} 不能为空")
    data.setdefault("cover", "")
    data["cover"] = data["cover"] or "🎭"
    data["author"] = data["author"] or "本地创作"
    data["difficulty"] = data["difficulty"] or "入门"
    data["genre"] = data["genre"] or "未分类"

    def _list(key: str, upper: int, label: str) -> list[Any]:
        value = raw.get(key)
        if value is None:
            return []
        if not isinstance(value, list):
            raise BadRequestError(f"{key} 必须是数组")
        if len(value) > upper:
            raise BadRequestError(f"{key} 数量超过上限 {upper}")
        return value[:upper]

    roles = [_clean_fields(x, _ROLE_LIMITS) if isinstance(x, dict) else {}
             for x in _list("roles", settings.SCRIPT_MAX_ROLES, "roles")]
    raw_stages = _list("stages", settings.SCRIPT_MAX_STAGES, "stages")
    stages = [_clean_fields(x, _STAGE_LIMITS) if isinstance(x, dict) else {}
              for x in raw_stages]
    clues = [_clean_fields(x, _CLUE_LIMITS) if isinstance(x, dict) else {}
             for x in _list("clues", settings.SCRIPT_MAX_CLUES, "clues")]
    endings = [_clean_fields(x, _ENDING_LIMITS) if isinstance(x, dict) else {}
               for x in _list("endings", settings.SCRIPT_MAX_ENDINGS, "endings")]

    role_ids = _unique_ids(roles, "roles")
    stage_ids = _unique_ids(stages, "stages")
    clue_ids = _unique_ids(clues, "clues")
    ending_ids = _unique_ids(endings, "endings")
    if not stage_ids:
        raise BadRequestError("stages 至少需要 1 个阶段")
    if not ending_ids:
        raise BadRequestError("endings 至少需要 1 个结局")

    # max_rounds：1 ~ SCRIPT_MAX_STAGE_ROUNDS，缺省按配置上限
    for stage, origin in zip(stages, raw_stages):
        origin = origin if isinstance(origin, dict) else {}
        try:
            rounds = int(origin.get("max_rounds") or 0)
        except (TypeError, ValueError):
            rounds = 0
        if rounds <= 0:
            rounds = settings.SCRIPT_MAX_STAGE_ROUNDS
        stage["max_rounds"] = min(max(1, rounds), settings.SCRIPT_MAX_STAGE_ROUNDS)
        raw_ids = origin.get("clue_ids")
        if not isinstance(raw_ids, list):
            raw_ids = []
        stage["clue_ids"] = [str(x).strip()[:40] for x in raw_ids[:settings.SCRIPT_MAX_CLUES]
                             if str(x).strip()]

    # 引用完整性：clue.stage_id 指向存在的阶段；stage.clue_ids 与 clue.stage_id 双向一致；
    # endings.condition 中出现的定义内 id 必须存在。
    all_ids = role_ids | stage_ids | clue_ids | ending_ids
    for clue in clues:
        if clue["stage_id"] and clue["stage_id"] not in stage_ids:
            raise BadRequestError(f"线索 {clue['id']} 引用了不存在的阶段 {clue['stage_id']}")
    clue_stage = {c["id"]: c["stage_id"] for c in clues}
    for stage in stages:
        for cid in stage["clue_ids"]:
            if cid not in clue_ids:
                raise BadRequestError(f"阶段 {stage['id']} 引用了不存在的线索 {cid}")
            if clue_stage.get(cid) and clue_stage[cid] != stage["id"]:
                raise BadRequestError(f"线索 {cid} 与阶段 {stage['id']} 双向引用不一致")
    for ending in endings:
        for token in _CONDITION_ID.findall(ending["condition"]):
            if token not in all_ids:
                raise BadRequestError(f"结局 {ending['id']} 引用了不存在的 id {token}")

    sort_raw = raw.get("sort")
    try:
        sort = int(sort_raw)
    except (TypeError, ValueError):
        sort = 0
    data.update({
        "roles": roles, "stages": stages, "clues": clues, "endings": endings,
        "system": normalize_system_config(raw.get("system")),
        "sort": max(0, min(sort, 100000)),
    })
    return data


def script_columns(definition: dict[str, Any]) -> dict[str, Any]:
    """定义 -> 数据库列：元数据提为顶层列，其余结构化部分进 content JSON。"""
    content_keys = ("opening", "gm_prompt", "roles", "stages", "clues", "endings", "system")
    return {
        "title": definition["title"],
        "genre": definition.get("genre") or "未分类",
        "cover": definition.get("cover") or "🎭",
        "summary": definition.get("summary") or "",
        "author": definition.get("author") or "本地创作",
        "difficulty": definition.get("difficulty") or "入门",
        "player_role": definition.get("player_role") or "",
        "content": json.dumps({k: definition.get(k) for k in content_keys}, ensure_ascii=False),
        "sort": int(definition.get("sort") or 0),
    }


def definition_from_row(row: dict[str, Any]) -> dict[str, Any]:
    """数据库行 -> 导出格式的单条定义（不含 id / is_builtin / 时间戳 / 游玩数据）。"""
    try:
        content = json.loads(row.get("content") or "{}")
    except (TypeError, ValueError):
        content = {}
    if not isinstance(content, dict):
        content = {}
    return {
        "title": row.get("title") or "",
        "genre": row.get("genre") or "未分类",
        "cover": row.get("cover") or "🎭",
        "summary": row.get("summary") or "",
        "author": row.get("author") or "本地创作",
        "difficulty": row.get("difficulty") or "入门",
        "player_role": row.get("player_role") or "",
        "opening": str(content.get("opening") or ""),
        "gm_prompt": str(content.get("gm_prompt") or ""),
        "roles": content.get("roles") or [],
        "stages": content.get("stages") or [],
        "clues": content.get("clues") or [],
        "endings": content.get("endings") or [],
        "system": normalize_system_config(content.get("system")),
        "sort": int(row.get("sort") or 0),
    }


def content_of(row: dict[str, Any]) -> dict[str, Any]:
    """读取 content JSON（引擎用），任何情况都返回 dict。"""
    try:
        value = json.loads(row.get("content") or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def export_payload(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema": SCRIPT_EXPORT_SCHEMA,
        "app": "chatbuddy",
        "exported_at": _now(),
        "count": len(rows),
        "scripts": [definition_from_row(row) for row in rows],
    }


def parse_import_payload(payload: Any, *, size_bytes: int | None = None) -> list[dict[str, Any]]:
    """导入文件整体校验：schema 精确匹配、大小上限、逐条清洗。

    返回 [{definition, mode, target_id}]，mode 由导入界面的逐条策略给出（缺省 create）。
    """
    if size_bytes is not None and size_bytes > settings.SCRIPT_MAX_IMPORT_BYTES:
        raise BadRequestError("导入文件超过大小上限")
    if not isinstance(payload, dict):
        raise BadRequestError("导入内容必须是 JSON 对象")
    if payload.get("schema") != SCRIPT_EXPORT_SCHEMA:
        raise BadRequestError(f"schema 必须为 {SCRIPT_EXPORT_SCHEMA}")
    raw_scripts = payload.get("scripts")
    if not isinstance(raw_scripts, list) or not raw_scripts:
        raise BadRequestError("导入文件里没有剧本")
    if len(raw_scripts) > 50:
        raise BadRequestError("单次最多导入 50 个剧本")
    result: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_scripts):
        if not isinstance(raw, dict):
            raise BadRequestError(f"第 {index + 1} 个剧本格式不正确")
        definition = clean_script_definition(raw)
        mode = "overwrite" if str(raw.get("mode") or "") == "overwrite" else "create"
        result.append({
            "definition": definition,
            "mode": mode,
            "target_id": str(raw.get("target_id") or "").strip()[:100],
            "index": index,
        })
    return result
