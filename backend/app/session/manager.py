"""会话管理、多轮上下文拼接与 4K 窗口裁剪（T1.2 / T1.3 / T1.18）。

- 会话创建 / 查询 / 历史，消息持久化到 SQLite（M0 已建表）；
- 4K 上下文按「轮数 + 长度」双阈值裁剪，system_prompt 每轮重新注入；
- 一次完整轮（user + assistant）原子式落库，避免失败时留下孤立 user 消息；
- 人设绑定会话：update_persona 只改 sessions 表，历史消息不变。

V1.1（T1.18）只增不改：
- sessions.profile_id 绑定伴侣；create_session 把档案编译进 system_prompt；
- build_context 支持 max_turns / max_chars 由两层配置传入，算法本身与默认值不变；
- 新增 list_sessions 供微信三栏中间栏会话列表使用。

V1.2（T1.30 / D9）会话与伴侣一对一：
- create_session 对同一伴侣幂等：已有 active 会话则直接返回（reused=True），不再新建；
- 不传 profile_id 时按默认伴侣同样幂等；显式 persona_id / system_prompt 的 V1.0 兼容路径
  复用默认伴侣的现有会话并应用所传入设，不额外建会话；
- 不做启动时自动去重（脏数据已人工清理），不变量由「创建幂等 + 删除伴侣时会话并入默认伴侣」共同保证。
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from loguru import logger

from app.config import settings
from app.database import Database
from app.profile.service import CompanionService
from app.session.personas import resolve_persona
from app.utils.exceptions import BadRequestError, NotFoundError


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def estimate_tokens(text: str) -> int:
    """中文粗略估算：约 1.6 字符 / token（仅用于裁剪与统计，不追求精确）。"""
    return max(1, math.ceil(len(text) / 1.6))


@dataclass
class ContextResult:
    messages: list[dict[str, str]] = field(default_factory=list)
    used_turns: int = 0
    estimated_chars: int = 0
    estimated_tokens: int = 0
    truncated: bool = False
    history_count: int = 0
    max_turns: int = settings.CONTEXT_MAX_TURNS
    max_chars: int = settings.CONTEXT_MAX_CHARS

    def as_dict(self) -> dict[str, Any]:
        return {
            "used_turns": self.used_turns,
            "estimated_chars": self.estimated_chars,
            "estimated_tokens": self.estimated_tokens,
            "truncated": self.truncated,
            "max_turns": self.max_turns,
            "max_chars": self.max_chars,
            "num_ctx": settings.OLLAMA_NUM_CTX,
            "history_count": self.history_count,
        }


class SessionManager:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def find_session_by_profile(self, profile_id: str) -> dict[str, Any] | None:
        """V1.2：查某伴侣现有的 active 会话（一对一不变量下最多一条；多条时取最近更新）。"""
        if not profile_id:
            return None
        return await self.db.fetch_one(
            "SELECT * FROM sessions WHERE profile_id = ? AND status = 'active' "
            "ORDER BY updated_at DESC LIMIT 1",
            (profile_id,),
        )

    @staticmethod
    def _session_dict(row: dict[str, Any], *, reused: bool) -> dict[str, Any]:
        return {
            "session_id": row["id"],
            "title": row["title"],
            "persona_id": row["persona_id"],
            "system_prompt": row["system_prompt"],
            "profile_id": row.get("profile_id"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "reused": reused,
        }

    async def create_session(
        self,
        *,
        title: str | None = None,
        persona_id: str | None = None,
        system_prompt: str | None = None,
        profile_id: str | None = None,
    ) -> dict[str, Any]:
        companions = CompanionService(self.db)

        # V1.1：显式绑定伴侣时，档案编译进 system_prompt（D4）
        bound_profile_id: str | None = None
        explicit_persona = persona_id is not None or system_prompt is not None
        if profile_id:
            profile = await companions.get_profile(profile_id)
            prompt, pid = await companions.compile_prompt(profile["id"])
            bound_profile_id = profile["id"]
        elif explicit_persona:
            # V1.0 兼容路径：显式人设 / 自定义 prompt 走原解析逻辑，挂默认伴侣
            pid, prompt = resolve_persona(persona_id, system_prompt)
            default = await companions.get_default_profile()
            bound_profile_id = default["id"]
        else:
            # V1.1 默认路径：不传参数时套用默认伴侣档案
            default = await companions.get_default_profile()
            prompt, pid = await companions.compile_prompt(default["id"])
            bound_profile_id = default["id"]

        # V1.2（D9）：同一伴侣只允许一个会话 —— 已有则幂等返回，不新建
        existing = await self.find_session_by_profile(bound_profile_id)
        if existing is not None:
            if explicit_persona:
                # V1.0 兼容：显式传入人设 / prompt 时，复用现有会话并应用该人设（语义同 update_persona）
                await self.update_persona(
                    existing["id"], persona_id=persona_id, system_prompt=system_prompt
                )
                existing = await self.get_session(existing["id"])
            logger.info(
                f"[session] reused: {existing['id']} profile={bound_profile_id}"
            )
            return self._session_dict(existing, reused=True)

        session_id = "sess_" + uuid.uuid4().hex[:24]
        safe_title = (title or "新会话").strip()[:100]
        now = _now()
        await self.db.execute(
            "INSERT INTO sessions "
            "(id, title, persona_id, system_prompt, status, profile_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'active', ?, ?, ?)",
            (session_id, safe_title, pid, prompt, bound_profile_id, now, now),
        )
        logger.info(
            f"[session] created: {session_id} persona={pid} profile={bound_profile_id}"
        )
        return {
            "session_id": session_id,
            "title": safe_title,
            "persona_id": pid,
            "system_prompt": prompt,
            "profile_id": bound_profile_id,
            "created_at": now,
            "updated_at": now,
            "reused": False,
        }

    async def get_session(self, session_id: str) -> dict[str, Any]:
        rows = await self.db.fetch_all("SELECT * FROM sessions WHERE id = ?", (session_id,))
        if not rows:
            raise NotFoundError("会话不存在，请先创建会话")
        return rows[0]

    async def list_sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        """微信三栏中间栏会话列表：伴侣信息 + 最后一条消息预览。"""
        rows = await self.db.fetch_all(
            "SELECT s.id, s.title, s.persona_id, s.profile_id, s.created_at, s.updated_at, "
            "       p.name AS profile_name, p.avatar AS profile_avatar, "
            "       (SELECT content FROM messages m WHERE m.session_id = s.id "
            "        ORDER BY m.id DESC LIMIT 1) AS last_message, "
            "       (SELECT role FROM messages m WHERE m.session_id = s.id "
            "        ORDER BY m.id DESC LIMIT 1) AS last_role, "
            "       (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS message_count "
            "FROM sessions s LEFT JOIN profiles p ON p.id = s.profile_id "
            "WHERE s.status = 'active' "
            "ORDER BY s.updated_at DESC LIMIT ?",
            (max(1, min(limit, 200)),),
        )
        result = []
        for row in rows:
            item = dict(row)
            item["last_message"] = (item.get("last_message") or "").replace("\n", " ")[:120]
            item["last_role"] = item.get("last_role") or "assistant"
            result.append(item)
        return result

    async def update_persona(
        self,
        session_id: str,
        *,
        persona_id: str | None = None,
        system_prompt: str | None = None,
    ) -> dict[str, Any]:
        current = await self.get_session(session_id)
        if persona_id is None and system_prompt is None:
            raise BadRequestError("persona_id / system_prompt 至少提供一个")

        custom = (system_prompt or "").strip()
        if custom:
            # 自定义 prompt 一律标记为 custom，避免「预设 id + 自定义内容」语义不一致
            pid = "custom"
            prompt = custom[: settings.MAX_SYSTEM_PROMPT_CHARS]
        else:
            pid, prompt = resolve_persona(persona_id, None)

        now = _now()
        await self.db.execute(
            "UPDATE sessions SET persona_id = ?, system_prompt = ?, updated_at = ? WHERE id = ?",
            (pid, prompt, now, session_id),
        )
        logger.info(f"[session] persona updated: {session_id} -> {pid}")
        return {
            "session_id": session_id,
            "title": current["title"],
            "persona_id": pid,
            "system_prompt": prompt,
            "created_at": current["created_at"],
            "updated_at": now,
        }

    async def append_turn(
        self,
        session_id: str,
        user_text: str,
        assistant_text: str,
        *,
        usage: dict[str, Any] | None = None,
    ) -> None:
        """一次完整轮落库；assistant 为空时不落（避免脏历史）。"""
        now = _now()
        await self.db.execute(
            "INSERT INTO messages (session_id, role, content, token_count, meta, created_at) "
            "VALUES (?, 'user', ?, ?, NULL, ?)",
            (session_id, user_text, estimate_tokens(user_text), now),
        )
        if assistant_text:
            import json

            await self.db.execute(
                "INSERT INTO messages (session_id, role, content, token_count, meta, created_at) "
                "VALUES (?, 'assistant', ?, ?, ?, ?)",
                (
                    session_id,
                    assistant_text,
                    estimate_tokens(assistant_text),
                    json.dumps(usage or {}, ensure_ascii=False),
                    now,
                ),
            )
        await self.db.execute(
            "UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id)
        )

    async def get_history(self, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
        await self.get_session(session_id)
        rows = await self.db.fetch_all(
            "SELECT id, role, content, token_count, created_at FROM messages "
            "WHERE session_id = ? AND role IN ('user','assistant') "
            "ORDER BY id DESC LIMIT ?",
            (session_id, max(1, min(limit, 500))),
        )
        return list(reversed(rows))

    async def build_context(
        self,
        session_id: str,
        user_message: str,
        *,
        max_turns: int | None = None,
        max_chars: int | None = None,
    ) -> ContextResult:
        """拼 system + 裁剪后的历史 + 当前 user，并做 4K 双阈值裁剪。

        V1.1：阈值可由两层配置覆盖，默认值与裁剪算法与 V1.0 完全一致（D6）。
        """
        turns = int(max_turns or settings.CONTEXT_MAX_TURNS)
        chars = int(max_chars or settings.CONTEXT_MAX_CHARS)
        session = await self.get_session(session_id)
        system_prompt = session["system_prompt"] or settings.DEFAULT_SYSTEM_PROMPT

        # 多取一些，保证「按轮裁剪」时有完整轮可选
        rows = await self.db.fetch_all(
            "SELECT role, content FROM messages "
            "WHERE session_id = ? AND role IN ('user','assistant') "
            "ORDER BY id DESC LIMIT ?",
            (session_id, turns * 2 + 8),
        )

        selected: list[dict[str, str]] = []
        used_chars = len(system_prompt) + len(user_message)
        used_turns = 0
        for row in rows:
            if used_turns >= turns:
                break
            length = len(row["content"])
            if used_chars + length > chars:
                break
            selected.append({"role": row["role"], "content": row["content"]})
            used_chars += length
            if row["role"] == "user":
                used_turns += 1
        selected.reverse()

        messages = (
            [{"role": "system", "content": system_prompt}]
            + selected
            + [{"role": "user", "content": user_message}]
        )
        result = ContextResult(
            messages=messages,
            used_turns=used_turns,
            estimated_chars=used_chars,
            estimated_tokens=estimate_tokens("".join(m["content"] for m in messages)),
            truncated=len(selected) < len(rows),
            history_count=len(rows),
            max_turns=turns,
            max_chars=chars,
        )
        logger.debug(
            f"[context] session={session_id} turns={used_turns} "
            f"chars={used_chars} est_tokens={result.estimated_tokens} truncated={result.truncated}"
        )
        return result
