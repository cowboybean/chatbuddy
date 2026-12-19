"""V1.7 发现 · 剧本杀服务层（T1.74 / D43~D47）。

职责：
- 剧本 CRUD 与导入导出，统一走 chatbuddy.script/v1 单一 schema（format.py）；
- 每轮固定 6 项结构化输出：narration / dialogues / options / clue_updates /
  stage_advance / ending；四级兜底解析（JSON → fenced JSON → 中文标签 → 整段）；
- A/B/C 三种 trigger（option_a / option_b / free）统一进入 submit_round，落库可回放；
- 阶段状态机：stay / next / ending:<id> 后端校验不越级，超轮次强制收敛，结局落 finished；
- enter(new/resume)、leave、消息历史；全程复用全局 TaskLock，与聊天 / 直播互斥。

不新增错误码与 HTTP 状态码；业务异常沿用 BadRequestError / NotFoundError /
LockBusyError / UpstreamError。
"""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from loguru import logger

from app.config import settings
from app.llm.ollama_client import OllamaClient
from app.script.format import (
    SCRIPT_EXPORT_SCHEMA,
    clean_script_definition,
    content_of,
    definition_from_row,
    export_payload,
    new_script_id,
    new_session_id,
    parse_import_payload,
    script_columns,
)
from app.state import TaskLock, TaskType
from app.utils.exceptions import BadRequestError, LockBusyError, NotFoundError, UpstreamError

TRIGGERS = ("enter", "option_a", "option_b", "free", "stage", "ending")

# 中文标签兜底（模型不按 JSON 输出时仍能抽出结构）
_LABELS = {
    "narration": ("本轮旁白", "旁白", "场景旁白", "叙述"),
    "dialogues": ("NPC对白", "角色对白", "对白"),
    "options": ("A/B选项", "候选行动", "选项"),
    "clue_updates": ("本轮线索", "新获线索", "线索"),
    "stage_advance": ("阶段推进", "推进"),
    "ending": ("结局块", "结局"),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _text(value: Any, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _json_loads(raw: Any, fallback: Any) -> Any:
    try:
        return json.loads(raw) if raw else fallback
    except (TypeError, ValueError):
        return fallback


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """尽力从模型输出里抽出一个 JSON 对象（允许 fenced 代码块 / 前后噪声）。"""
    cleaned = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.S | re.I)
    if fenced:
        try:
            obj = json.loads(fenced.group(1))
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(cleaned[start:end + 1])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    return None


def _split_by_labels(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, aliases in _LABELS.items():
        for alias in aliases:
            match = re.search(rf"【{re.escape(alias)}】\s*(.+?)(?=【|$|```)", text, re.S)
            if match:
                result[key] = match.group(1).strip()
                break
    return result


def _clean_dialogues(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    for item in raw[:4]:
        if not isinstance(item, dict):
            continue
        content = _text(
            item.get("content") or item.get("text") or item.get("对白"), 500
        )
        if not content:
            continue
        out.append({
            "speaker": _text(item.get("speaker") or item.get("name"), 40) or "NPC",
            "avatar": _text(item.get("avatar"), 8) or "🎭",
            "content": content,
        })
    return out


def _clean_options(raw: Any) -> list[dict[str, str]]:
    """固定 2 项 A/B；不足用 FALLBACK_* 补齐，保证 A/B 恒有内容（D44 / D45）。"""
    items = raw if isinstance(raw, list) else []
    cleaned: list[dict[str, str]] = []
    for item in items[:settings.SCRIPT_OPTION_COUNT]:
        if isinstance(item, dict):
            text = _text(item.get("text") or item.get("content") or item.get("文案"), 120)
        else:
            text = _text(item, 120)
        if text:
            cleaned.append(text)
    defaults = [settings.FALLBACK_OPTION_A, settings.FALLBACK_OPTION_B]
    for index in range(settings.SCRIPT_OPTION_COUNT):
        if index >= len(cleaned):
            cleaned.append(defaults[index] if index < len(defaults) else f"继续行动 {index + 1}")
    return [
        {"option_id": key, "text": cleaned[index]}
        for index, key in enumerate(("a", "b")[:settings.SCRIPT_OPTION_COUNT])
    ]


def _clean_ending(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {
        "id": _text(raw.get("id"), 40),
        "title": _text(raw.get("title"), 60),
        "narration": _text(raw.get("narration") or raw.get("content"), 1200),
    }


def parse_script_round_payload(raw: str) -> dict[str, Any]:
    """把模型原始输出解析成 6 项；任何情况都返回完整结构（四级兜底，D45）。

    优先级：JSON 对象 → fenced JSON → 中文标签 → 整段兜底。
    """
    text = (raw or "").strip()
    obj = _extract_json_object(text)
    narration, dialogues, options_raw, clue_raw, advance, ending = "", [], None, [], "stay", {}

    if obj is not None:
        narration = _text(obj.get("narration") or obj.get("旁白") or obj.get("本轮旁白"), 600)
        dialogues = _clean_dialogues(obj.get("dialogues") or obj.get("对白"))
        options_raw = obj.get("options") or obj.get("选项")
        clue_raw = obj.get("clue_updates") or obj.get("线索") or []
        advance = _text(obj.get("stage_advance") or obj.get("推进"), 60) or "stay"
        ending = _clean_ending(obj.get("ending") or obj.get("结局"))

    labeled = _split_by_labels(text)
    if not narration:
        narration = _text(labeled.get("narration"), 600)
    if not dialogues and labeled.get("dialogues"):
        dialogues = [
            {"speaker": "NPC", "avatar": "🎭", "content": _text(line.strip(" -·•\t"), 500)}
            for line in re.split(r"[\n；;]", labeled["dialogues"])
            if _text(line.strip(" -·•\t"), 500)
        ][:4]
    if options_raw is None and labeled.get("options"):
        options_raw = [
            _text(line.strip(" -·•\t"), 120)
            for line in re.split(r"[\n；;]", labeled["options"])
            if _text(line.strip(" -·•\t"), 120)
        ][:2]
    if not clue_raw and labeled.get("clue_updates"):
        clue_raw = [x.strip() for x in re.split(r"[、,，\s]+", labeled["clue_updates"]) if x.strip()]
    if advance == "stay" and labeled.get("stage_advance"):
        advance = labeled["stage_advance"].strip().split()[0]
    if not ending and labeled.get("ending"):
        ending = {"id": "", "title": "", "narration": _text(labeled["ending"], 1200)}

    # 最后兜底：整段文本（去掉 JSON / 标签噪声）作为旁白
    if not narration:
        narration = _text("" if obj else re.sub(r"【[^】]+】", "", text).strip(), 600)
    if not narration:
        narration = settings.FALLBACK_NARRATION

    if isinstance(clue_raw, str):
        clue_raw = [clue_raw]
    clue_updates = [_text(x, 40) for x in (clue_raw if isinstance(clue_raw, list) else [])
                    if _text(x, 40)][:settings.SCRIPT_MAX_CLUES]
    if advance not in ("stay", "next") and not advance.startswith("ending:"):
        advance = "stay"
    return {
        "narration": narration,
        "dialogues": dialogues,
        "options": _clean_options(options_raw),
        "clue_updates": clue_updates,
        "stage_advance": advance,
        "ending": ending,
    }


class ScriptService:
    def __init__(self, db: Any, llm: OllamaClient, lock: TaskLock) -> None:
        self.db = db
        self.llm = llm
        self.lock = lock

    # ============================================================ 配置
    def config(self) -> dict[str, Any]:
        return {
            "schema": SCRIPT_EXPORT_SCHEMA,
            "option_count": settings.SCRIPT_OPTION_COUNT,
            "max_stages": settings.SCRIPT_MAX_STAGES,
            "max_roles": settings.SCRIPT_MAX_ROLES,
            "max_clues": settings.SCRIPT_MAX_CLUES,
            "max_endings": settings.SCRIPT_MAX_ENDINGS,
            "max_stage_rounds": settings.SCRIPT_MAX_STAGE_ROUNDS,
            "max_import_bytes": settings.SCRIPT_MAX_IMPORT_BYTES,
            "max_text_chars": 2000,
            "max_tokens": settings.SCRIPT_MAX_TOKENS,
        }

    # ============================================================ 剧本 CRUD
    async def _get_script_row(self, script_id: str) -> dict[str, Any]:
        row = await self.db.fetch_one(
            "SELECT * FROM script_scripts WHERE id = ?", (script_id,)
        )
        if row is None:
            raise NotFoundError("剧本不存在")
        return row

    async def has_history(self, script_id: str) -> bool:
        row = await self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM script_messages WHERE script_id = ? AND role != 'user'",
            (script_id,),
        )
        return int((row or {}).get("n") or 0) > 0

    async def _latest_session(self, script_id: str) -> dict[str, Any] | None:
        return await self.db.fetch_one(
            "SELECT * FROM script_sessions WHERE script_id = ? "
            "ORDER BY (status = 'active') DESC, created_at DESC LIMIT 1",
            (script_id,),
        )

    def _script_meta(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row.get("title") or "",
            "genre": row.get("genre") or "",
            "cover": row.get("cover") or "🎭",
            "summary": row.get("summary") or "",
            "author": row.get("author") or "",
            "difficulty": row.get("difficulty") or "",
            "player_role": row.get("player_role") or "",
            "is_builtin": bool(row.get("is_builtin")),
            "sort": int(row.get("sort") or 0),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }

    async def list_scripts(self) -> list[dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM script_scripts WHERE status = 'active' "
            "ORDER BY is_builtin DESC, sort ASC, created_at ASC"
        )
        out = []
        for row in rows:
            item = self._script_meta(row)
            item["has_history"] = await self.has_history(row["id"])
            session = await self._latest_session(row["id"])
            item["session"] = self._public_session(session, content_of(row)) if session else None
            out.append(item)
        return out

    async def get_script(self, script_id: str) -> dict[str, Any]:
        row = await self._get_script_row(script_id)
        item = self._script_meta(row)
        item.update(definition_from_row(row))
        item["has_history"] = await self.has_history(script_id)
        session = await self._latest_session(script_id)
        item["session"] = self._public_session(session, content_of(row)) if session else None
        return item

    async def _unique_title(self, base: str, exclude_id: str = "") -> str:
        rows = await self.db.fetch_all("SELECT id, title FROM script_scripts")
        taken = {str(r["title"]) for r in rows if r["id"] != exclude_id}
        name, index = base, 2
        while name in taken and index < 100:
            suffix = f" · {index}"
            name = f"{base[: max(1, 60 - len(suffix))]}{suffix}"
            index += 1
        return name

    async def _next_sort(self) -> int:
        row = await self.db.fetch_one("SELECT COALESCE(MAX(sort), 0) AS m FROM script_scripts")
        return int((row or {}).get("m") or 0) + 1

    async def create_script(self, raw: Any, *, builtin: bool = False,
                            script_id: str | None = None) -> dict[str, Any]:
        definition = clean_script_definition(raw)
        columns = script_columns(definition)
        sid = script_id or new_script_id()
        now = _now()
        columns["title"] = await self._unique_title(columns["title"])
        if not builtin and columns["sort"] == 0:
            columns["sort"] = await self._next_sort()
        await self.db.execute(
            "INSERT INTO script_scripts "
            "(id, title, genre, cover, summary, author, difficulty, player_role, content, "
            " is_builtin, status, sort, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)",
            (
                sid, columns["title"], columns["genre"], columns["cover"], columns["summary"],
                columns["author"], columns["difficulty"], columns["player_role"],
                columns["content"], 1 if builtin else 0, columns["sort"], now, now,
            ),
        )
        return await self.get_script(sid)

    async def update_script(self, script_id: str, raw: Any) -> dict[str, Any]:
        row = await self._get_script_row(script_id)
        if row.get("is_builtin"):
            raise BadRequestError("内置剧本不可编辑，可导出后新建副本")
        definition = clean_script_definition(raw)
        columns = script_columns(definition)
        columns["title"] = await self._unique_title(columns["title"], exclude_id=script_id)
        columns["updated_at"] = _now()
        columns["sort"] = int(row.get("sort") or 0)
        assignments = ", ".join(f"{key} = ?" for key in columns)
        await self.db.execute(
            f"UPDATE script_scripts SET {assignments} WHERE id = ?",
            (*columns.values(), script_id),
        )
        # 定义变更后清掉该剧本的游玩记录，避免旧会话状态与新阶段不匹配
        await self.db.execute("DELETE FROM script_messages WHERE script_id = ?", (script_id,))
        await self.db.execute("DELETE FROM script_sessions WHERE script_id = ?", (script_id,))
        return await self.get_script(script_id)

    async def delete_script(self, script_id: str) -> dict[str, Any]:
        row = await self._get_script_row(script_id)
        if row.get("is_builtin"):
            raise BadRequestError("内置剧本不可删除")
        sessions = await self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM script_sessions WHERE script_id = ?", (script_id,)
        )
        await self.db.execute("DELETE FROM script_messages WHERE script_id = ?", (script_id,))
        await self.db.execute("DELETE FROM script_sessions WHERE script_id = ?", (script_id,))
        await self.db.execute("DELETE FROM script_scripts WHERE id = ?", (script_id,))
        return {"script_id": script_id, "deleted_sessions": int((sessions or {}).get("n") or 0)}

    async def export_scripts(self, ids: list[str] | None = None) -> dict[str, Any]:
        rows = await self.db.fetch_all(
            "SELECT * FROM script_scripts WHERE status = 'active' "
            "ORDER BY is_builtin DESC, sort ASC, created_at ASC"
        )
        wanted = {str(x) for x in (ids or []) if x}
        if wanted:
            rows = [row for row in rows if row["id"] in wanted]
        if not rows:
            raise BadRequestError("没有可导出的剧本")
        return export_payload(rows)

    async def import_scripts(self, payload: Any, *, size_bytes: int | None = None) -> dict[str, Any]:
        items = parse_import_payload(payload, size_bytes=size_bytes)
        created: list[str] = []
        overwritten: list[str] = []
        skipped: list[dict[str, str]] = []
        for item in items:
            definition = item["definition"]
            if item["mode"] == "overwrite":
                target = None
                if item["target_id"]:
                    target = await self.db.fetch_one(
                        "SELECT * FROM script_scripts WHERE id = ?", (item["target_id"],)
                    )
                if target is None:
                    target = await self.db.fetch_one(
                        "SELECT * FROM script_scripts WHERE title = ? AND is_builtin = 0 "
                        "ORDER BY created_at ASC LIMIT 1",
                        (definition["title"],),
                    )
                if target is not None:
                    if target.get("is_builtin"):
                        skipped.append({"title": definition["title"], "reason": "内置剧本不可覆盖"})
                        continue
                    columns = script_columns(definition)
                    columns["updated_at"] = _now()
                    assignments = ", ".join(f"{key} = ?" for key in columns)
                    await self.db.execute(
                        f"UPDATE script_scripts SET {assignments} WHERE id = ?",
                        (*columns.values(), target["id"]),
                    )
                    await self.db.execute("DELETE FROM script_messages WHERE script_id = ?", (target["id"],))
                    await self.db.execute("DELETE FROM script_sessions WHERE script_id = ?", (target["id"],))
                    overwritten.append(target["id"])
                    continue
            script = await self.create_script(definition)
            created.append(script["id"])
        return {
            "created": created,
            "overwritten": overwritten,
            "skipped": skipped,
            "total": len(created) + len(overwritten),
            "scripts": await self.list_scripts(),
        }

    # ============================================================ 会话 / 消息
    async def _get_session(self, session_id: str) -> dict[str, Any]:
        row = await self.db.fetch_one(
            "SELECT * FROM script_sessions WHERE id = ?", (session_id,)
        )
        if row is None:
            raise NotFoundError("剧本会话不存在")
        return row

    def _public_session(self, session: dict[str, Any], content: dict[str, Any]) -> dict[str, Any]:
        stages = content.get("stages") or []
        clues = content.get("clues") or []
        endings = content.get("endings") or []
        stage_id = session.get("current_stage_id") or ""
        index = next((i for i, s in enumerate(stages) if isinstance(s, dict) and s.get("id") == stage_id), 0)
        found = _json_loads(session.get("clues_found"), [])
        if not isinstance(found, list):
            found = []
        return {
            "id": session["id"],
            "script_id": session["script_id"],
            "status": session["status"],
            "mode": session["mode"],
            "current_stage_id": stages[index].get("id") if stages and isinstance(stages[index], dict) else "",
            "stage_no": index + 1,
            "stage_count": len(stages),
            "stage_round": int(session.get("stage_round") or 0),
            "round_count": int(session.get("round_count") or 0),
            "clues_found": found,
            "clues": [
                {"id": c.get("id"), "name": c.get("name"), "description": c.get("description"),
                 "stage_id": c.get("stage_id")}
                for c in clues if isinstance(c, dict) and c.get("id") in set(found)
            ],
            "clue_total": len(clues),
            "ending_id": session.get("ending_id") or "",
            "endings": [{"id": e.get("id"), "title": e.get("title")}
                        for e in endings if isinstance(e, dict)],
            "last_round_at": session.get("last_round_at"),
            "created_at": session.get("created_at"),
        }

    async def _message_dict(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row.get("id"),
            "role": row["role"],
            "speaker": row.get("speaker") or "",
            "avatar": row.get("avatar") or "",
            "content": row.get("content") or "",
            "payload": _json_loads(row.get("payload"), None),
            "trigger": row.get("trigger") or "enter",
            "stage_no": int(row.get("stage_no") or 0),
            "round_no": int(row.get("round_no") or 0),
            "created_at": row.get("created_at"),
        }

    async def list_messages(self, script_id: str, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
        session = await self._get_session(session_id)
        if session["script_id"] != script_id:
            raise BadRequestError("会话与剧本不匹配")
        rows = await self.db.fetch_all(
            "SELECT * FROM script_messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, max(1, min(limit, 500))),
        )
        return [await self._message_dict(row) for row in reversed(rows)]

    # ============================================================ 进入 / 退出
    async def enter_script(self, script_id: str, mode: str = "new") -> dict[str, Any]:
        row = await self._get_script_row(script_id)
        mode = (mode or "new").strip()
        if mode not in ("new", "resume"):
            raise BadRequestError("mode 只能是 new 或 resume")
        content = content_of(row)
        now = _now()
        if mode == "resume":
            session = await self._latest_session(script_id)
            if session is None:
                mode = "new"
            else:
                return {
                    "mode": "resume", "skipped": False,
                    "session": self._public_session(session, content),
                    "messages": await self.list_messages(script_id, session["id"]),
                }

        # new：关旧会话 → 清历史 → 建会话 → 落开场旁白 → 生成第一轮，整段持同一把锁
        task_id = uuid.uuid4().hex[:12]
        if not self.lock.try_acquire(TaskType.CHAT, task_id=task_id):
            raise LockBusyError()
        try:
            await self.db.execute(
                "UPDATE script_sessions SET status = 'closed', closed_at = ?, updated_at = ? "
                "WHERE script_id = ? AND status = 'active'",
                (now, now, script_id),
            )
            await self.db.execute("DELETE FROM script_messages WHERE script_id = ?", (script_id,))
            await self.db.execute("DELETE FROM script_sessions WHERE script_id = ?", (script_id,))
            session_id = new_session_id()
            stages = content.get("stages") or []
            first_stage = stages[0].get("id") if stages and isinstance(stages[0], dict) else ""
            await self.db.execute(
                "INSERT INTO script_sessions "
                "(id, script_id, status, mode, current_stage_id, stage_round, round_count, "
                " clues_found, flags, ending_id, last_round_at, created_at, closed_at, updated_at) "
                "VALUES (?, ?, 'active', 'new', ?, 0, 0, '[]', '{}', '', NULL, ?, NULL, ?)",
                (session_id, script_id, first_stage, now, now),
            )
            await self.db.execute(
                "INSERT INTO script_messages "
                "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
                " stage_no, round_no, created_at) "
                "VALUES (?, ?, 'narrator', '旁白', '', ?, NULL, 'enter', 1, 0, ?)",
                (session_id, script_id, _text(content.get("opening"), 4000), now),
            )
            session = await self._get_session(session_id)
            generated = await self._generate_round(
                row, content, session, trigger="enter", lock_held=True
            )
            messages = await self.list_messages(script_id, session_id)
        finally:
            self.lock.release()
        return {
            "mode": "new",
            "skipped": bool(generated.get("skipped")),
            "session": self._public_session(await self._get_session(session_id), content),
            "messages": messages,
        }

    async def leave_script(self, script_id: str, session_id: str) -> dict[str, Any]:
        session = await self._get_session(session_id)
        if session["script_id"] != script_id:
            raise BadRequestError("会话与剧本不匹配")
        now = _now()
        if session["status"] == "active":
            await self.db.execute(
                "UPDATE script_sessions SET status = 'closed', closed_at = ?, updated_at = ? WHERE id = ?",
                (now, now, session_id),
            )
        return {"session_id": session_id, "status": "closed", "messages_kept": True}

    # ============================================================ 每轮生成
    def _system_prompt(self, script: dict[str, Any], content: dict[str, Any]) -> str:
        bits = [
            _text(content.get("gm_prompt"), 4000),
            f"【剧本】{script.get('title') or ''}｜题材：{script.get('genre') or ''}｜"
            f"用户扮演：{script.get('player_role') or '在场者'}",
        ]
        roles = content.get("roles") or []
        if roles:
            bits.append("【角色】" + "；".join(
                f"{r.get('name')}({r.get('id')}) {r.get('avatar') or ''}：{_text(r.get('persona'), 160)}"
                for r in roles if isinstance(r, dict)
            ))
        stages = content.get("stages") or []
        if stages:
            bits.append("【阶段】" + "；".join(
                f"{s.get('id')} {s.get('title')}：目标 {_text(s.get('goal'), 160)}"
                for s in stages if isinstance(s, dict)
            ))
        clues = content.get("clues") or []
        if clues:
            bits.append("【线索】" + "；".join(
                f"{c.get('id')} {c.get('name')}（{c.get('stage_id')}）：{_text(c.get('description'), 120)}"
                for c in clues if isinstance(c, dict)
            ))
        endings = content.get("endings") or []
        if endings:
            bits.append("【结局】" + "；".join(
                f"{e.get('id')} {e.get('title')}：{_text(e.get('condition'), 120)}"
                for e in endings if isinstance(e, dict)
            ))
        bits.append(
            "每轮严格输出一个 JSON 对象，六个键：narration / dialogues / options / "
            "clue_updates / stage_advance / ending；options 固定 2 项（a、b），"
            "不要输出 JSON 之外的解释文字。"
        )
        return "\n".join(bits)[: max(2000, settings.CONTEXT_MAX_CHARS // 2)]

    def _round_user_message(
        self, trigger: str, message: str, content: dict[str, Any],
        session: dict[str, Any], clues_found: list[str],
    ) -> str:
        stages = content.get("stages") or []
        stage_id = session.get("current_stage_id") or ""
        stage = next((s for s in stages if isinstance(s, dict) and s.get("id") == stage_id), {})
        bits = [
            f"当前阶段 {stage.get('id') or stage_id}「{stage.get('title') or ''}」："
            f"{_text(stage.get('setting'), 300)} 目标：{_text(stage.get('goal'), 300)}",
            f"本阶段已进行 {int(session.get('stage_round') or 0)} 轮；"
            f"已获线索：{', '.join(clues_found) or '（暂无）'}",
        ]
        if trigger == "enter":
            bits.append("请开始第一轮：给出旁白、NPC 对白与两个 A/B 候选行动，等待用户选择。")
        else:
            label = {"option_a": "选择 A", "option_b": "选择 B", "free": "自由输入"}.get(trigger, "行动")
            bits.append(f"用户本轮{label}：「{_text(message, 500)}」。请据此推进剧情并给出新一轮 6 项输出。")
        bits.append("不要替用户做决定；结局轮不输出 options（由前端结局页接管）。")
        return "\n".join(bits)

    async def _build_context(
        self, script: dict[str, Any], content: dict[str, Any],
        session: dict[str, Any], trigger: str, user_message: str,
    ) -> list[dict[str, str]]:
        """上下文组装：gm_prompt + 剧本设定 + 当前阶段 + 线索 + 最近 N 轮消息压缩。

        沿用 4K 双阈值裁剪语义：轮数按 SCRIPT_SUMMARY_MESSAGES，总字符按 CONTEXT_MAX_CHARS。
        """
        clues_found = _json_loads(session.get("clues_found"), [])
        if not isinstance(clues_found, list):
            clues_found = []
        context: list[dict[str, str]] = [
            {"role": "system", "content": self._system_prompt(script, content)}
        ]
        rows = await self.db.fetch_all(
            "SELECT role, speaker, content, payload FROM script_messages "
            "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session["id"], max(2, settings.SCRIPT_SUMMARY_MESSAGES * 3)),
        )
        budget = max(2000, settings.CONTEXT_MAX_CHARS // 2)
        used = 0
        picked: list[dict[str, str]] = []
        for row in reversed(rows):
            if len(picked) >= settings.SCRIPT_SUMMARY_MESSAGES:
                break
            if row["role"] == "user":
                text = f"用户：{_text(row.get('content'), 300)}"
                role = "user"
            elif row["role"] == "narrator":
                text = f"旁白：{_text(row.get('content'), 300)}"
                role = "assistant"
            elif row["role"] == "npc":
                text = f"{row.get('speaker') or 'NPC'}：{_text(row.get('content'), 300)}"
                role = "assistant"
            else:
                text = f"结局：{_text(row.get('content'), 300)}"
                role = "assistant"
            if used + len(text) > budget:
                break
            used += len(text)
            picked.append({"role": role, "content": text})
        context.extend(picked)
        context.append({
            "role": "user",
            "content": self._round_user_message(trigger, user_message, content, session, clues_found),
        })
        return context

    def _state_machine(
        self, parsed: dict[str, Any], session: dict[str, Any], content: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        """校验 stage_advance / clue_updates，返回 (状态更新, 收敛原因)。

        不越级：next 只进到下一阶段；ending 只在最后阶段且 id 存在时允许；
        超 max_rounds / SCRIPT_MAX_STAGE_ROUNDS 时强制收敛，保证体验能走到结局。
        """
        stages = [s for s in (content.get("stages") or []) if isinstance(s, dict)]
        endings = [e for e in (content.get("endings") or []) if isinstance(e, dict)]
        ending_ids = {str(e.get("id")) for e in endings}
        stage_id = session.get("current_stage_id") or ""
        index = next((i for i, s in enumerate(stages) if s.get("id") == stage_id), 0)
        current = stages[index] if stages else {}
        last = index >= len(stages) - 1
        try:
            max_rounds = min(max(1, int(current.get("max_rounds") or settings.SCRIPT_MAX_STAGE_ROUNDS)),
                             settings.SCRIPT_MAX_STAGE_ROUNDS)
        except (TypeError, ValueError):
            max_rounds = settings.SCRIPT_MAX_STAGE_ROUNDS
        stage_round = int(session.get("stage_round") or 0) + 1
        found = _json_loads(session.get("clues_found"), [])
        if not isinstance(found, list):
            found = []
        found_set = {str(x) for x in found}
        allowed_clues = set(str(x) for x in (current.get("clue_ids") or []))
        new_clues = [c for c in parsed["clue_updates"]
                     if c in allowed_clues and c not in found_set][:settings.SCRIPT_MAX_CLUES]
        all_found = found + [c for c in new_clues if c not in found_set]

        advance = parsed["stage_advance"]
        forced = ""
        if advance.startswith("ending:"):
            eid = advance.split(":", 1)[1].strip()
            if not last or eid not in ending_ids:
                advance, forced = "stay", "ending_not_allowed"
        elif advance == "next":
            if last:
                # 最后阶段不能直接 next，按已获线索量收敛到结局
                eid = self._ending_by_clues(endings, all_found)
                advance = f"ending:{eid}" if eid else "stay"
                forced = "last_stage_next"
        if advance == "stay" and stage_round >= max_rounds:
            forced = forced or "max_rounds"
            if last:
                eid = self._ending_by_clues(endings, all_found)
                advance = f"ending:{eid}" if eid else "stay"
            else:
                advance = "next"

        ending_block: dict[str, str] = {}
        next_stage = stage_id
        next_stage_round = stage_round
        status = "active"
        ending_id = ""
        if advance == "next":
            next_stage = str(stages[index + 1].get("id") or stage_id) if index + 1 < len(stages) else stage_id
            next_stage_round = 0
        elif advance.startswith("ending:"):
            eid = advance.split(":", 1)[1].strip()
            target = next((e for e in endings if str(e.get("id")) == eid), None)
            if target:
                ending_block = {
                    "id": eid,
                    "title": _text(target.get("title"), 60),
                    "narration": _text(target.get("narration"), 1200)
                    or _text(parsed["ending"].get("narration"), 1200),
                }
            else:
                ending_block = _clean_ending(parsed["ending"]) or {
                    "id": eid, "title": "结局", "narration": _text(parsed["narration"], 1200),
                }
            status = "finished"
            ending_id = eid
            next_stage_round = stage_round
        return ({
            "clue_updates": new_clues,
            "clues_found": all_found,
            "stage_advance": advance,
            "current_stage_id": next_stage,
            "stage_round": next_stage_round,
            "status": status,
            "ending_id": ending_id,
            "ending": ending_block,
        }, forced)

    @staticmethod
    def _ending_by_clues(endings: list[dict[str, Any]], clues_found: list[str]) -> str:
        """超轮次 / 最后阶段 next 时的确定性收敛：线索少取最后一个结局（遗憾线）。"""
        if not endings:
            return ""
        if len(clues_found) < 3 and len(endings) > 1:
            return str(endings[-1].get("id") or "")
        return str(endings[0].get("id") or "")

    async def _generate_round(
        self,
        script: dict[str, Any],
        content: dict[str, Any],
        session: dict[str, Any],
        trigger: str,
        user_message: str = "",
        *,
        lock_held: bool = False,
    ) -> dict[str, Any]:
        """生成一轮 6 项结构化回复并落库；返回 {skipped, payload, ending, ...}。"""
        if session.get("status") == "finished":
            return {"skipped": True, "reason": "finished", "round_no": int(session["round_count"])}

        task_id = uuid.uuid4().hex[:12]
        acquired_here = False
        if not lock_held:
            if not self.lock.try_acquire(TaskType.CHAT, task_id=task_id):
                raise LockBusyError()
            acquired_here = True
        try:
            if await self.db.fetch_one(
                "SELECT 1 AS ok FROM script_sessions WHERE id = ?", (session["id"],)
            ) is None:
                logger.info(f"[script] round skipped: session gone {session['id']}")
                return {"skipped": True, "reason": "session_gone", "round_no": int(session["round_count"])}
            context = await self._build_context(script, content, session, trigger, user_message)
            result = await asyncio.wait_for(
                self.llm.chat(context, options={"num_predict": settings.SCRIPT_MAX_TOKENS}),
                timeout=settings.OLLAMA_READ_TIMEOUT + 5,
            )
            parsed = parse_script_round_payload(result.content)
        except LockBusyError:
            raise
        except Exception as exc:  # noqa: BLE001 — 上游异常统一转业务错误
            logger.warning(f"[script] generation failed: {type(exc).__name__}: {exc}")
            raise UpstreamError(f"剧本回复生成失败：{type(exc).__name__}") from exc
        finally:
            if acquired_here:
                self.lock.release()

        # 生成期间会话可能被另一处 enter / 删除清掉：优雅跳过而非撞外键 500
        alive = await self.db.fetch_one(
            "SELECT 1 AS ok FROM script_sessions WHERE id = ?", (session["id"],)
        )
        if alive is None:
            logger.warning(f"[script] session vanished during generation: {session['id']}")
            return {"skipped": True, "reason": "session_gone", "round_no": int(session["round_count"])}

        state, forced = self._state_machine(parsed, session, content)
        round_no = int(session["round_count"]) + 1
        stage_no = next((i + 1 for i, s in enumerate(content.get("stages") or [])
                         if isinstance(s, dict) and s.get("id") == session.get("current_stage_id")), 1)
        payload = {
            "narration": parsed["narration"],
            "dialogues": parsed["dialogues"],
            "options": [] if state["status"] == "finished" else parsed["options"],
            "clue_updates": state["clue_updates"],
            "stage_advance": state["stage_advance"],
            "ending": state["ending"],
            "round_no": round_no,
            "stage_no": stage_no,
            "trigger": trigger,
            "clues_found": state["clues_found"],
            "forced": forced,
        }
        now = _now()
        await self.db.execute(
            "INSERT INTO script_messages "
            "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
            " stage_no, round_no, created_at) "
            "VALUES (?, ?, 'narrator', '旁白', '', ?, ?, ?, ?, ?, ?)",
            (session["id"], script["id"], parsed["narration"],
             json.dumps(payload, ensure_ascii=False), trigger, stage_no, round_no, now),
        )
        for dialogue in parsed["dialogues"]:
            await self.db.execute(
                "INSERT INTO script_messages "
                "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
                " stage_no, round_no, created_at) "
                "VALUES (?, ?, 'npc', ?, ?, ?, NULL, ?, ?, ?, ?)",
                (session["id"], script["id"], dialogue["speaker"], dialogue["avatar"],
                 dialogue["content"], trigger, stage_no, round_no, now),
            )
        if state["ending"]:
            await self.db.execute(
                "INSERT INTO script_messages "
                "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
                " stage_no, round_no, created_at) "
                "VALUES (?, ?, 'system', '结局', '🏁', ?, ?, 'ending', ?, ?, ?)",
                (session["id"], script["id"], state["ending"].get("narration") or "",
                 json.dumps(state["ending"], ensure_ascii=False), stage_no, round_no, now),
            )
        flags = _json_loads(session.get("flags"), {})
        if not isinstance(flags, dict):
            flags = {}
        if forced:
            flags["last_forced"] = forced
        await self.db.execute(
            "UPDATE script_sessions SET current_stage_id = ?, stage_round = ?, round_count = ?, "
            "clues_found = ?, flags = ?, ending_id = ?, status = ?, last_round_at = ?, "
            "updated_at = ? WHERE id = ?",
            (
                state["current_stage_id"], state["stage_round"], round_no,
                json.dumps(state["clues_found"], ensure_ascii=False),
                json.dumps(flags, ensure_ascii=False), state["ending_id"], state["status"],
                now, now, session["id"],
            ),
        )
        return {
            "skipped": False,
            "round_no": round_no,
            "payload": payload,
            "ending": state["ending"],
            "message": await self._message_dict({
                "id": None, "role": "narrator", "speaker": "旁白", "avatar": "",
                "content": parsed["narration"], "payload": json.dumps(payload, ensure_ascii=False),
                "trigger": trigger, "stage_no": stage_no, "round_no": round_no, "created_at": now,
            }),
        }

    async def submit_round(
        self, script_id: str, session_id: str, trigger: str, message: str = "",
    ) -> dict[str, Any]:
        """A/B/C 三种 trigger 统一入口：先原子落库用户消息，再生成新一轮 6 项。"""
        row = await self._get_script_row(script_id)
        session = await self._get_session(session_id)
        if session["script_id"] != script_id:
            raise BadRequestError("会话与剧本不匹配")
        trigger = (trigger or "free").strip()
        if trigger not in ("option_a", "option_b", "free"):
            raise BadRequestError("trigger 只能是 option_a / option_b / free")
        if session.get("status") == "finished":
            raise BadRequestError("本次游玩已结束，可重新开始")
        user_text = _text(message, 500)
        if not user_text:
            raise BadRequestError("本轮内容不能为空")
        round_no = int(session["round_count"]) + 1
        stage_no = next((i + 1 for i, s in enumerate(content_of(row).get("stages") or [])
                         if isinstance(s, dict) and s.get("id") == session.get("current_stage_id")), 1)
        await self.db.execute(
            "INSERT INTO script_messages "
            "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
            " stage_no, round_no, created_at) "
            "VALUES (?, ?, 'user', '我', '🙂', ?, NULL, ?, ?, ?, ?)",
            (session_id, script_id, user_text, trigger, stage_no, round_no, _now()),
        )
        generated = await self._generate_round(
            row, content_of(row), session, trigger, user_text
        )
        generated["messages"] = await self.list_messages(script_id, session_id)
        generated["session"] = self._public_session(
            await self._get_session(session_id), content_of(row)
        )
        generated["script_id"] = script_id
        return generated
