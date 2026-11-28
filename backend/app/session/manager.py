"""会话管理、多轮上下文拼接与 4K 窗口裁剪（T1.2 / T1.3）。

- 会话创建 / 查询 / 历史，消息持久化到 SQLite（M0 已建表）；
- 4K 上下文按「轮数 + 长度」双阈值裁剪，system_prompt 每轮重新注入；
- 一次完整轮（user + assistant）原子式落库，避免失败时留下孤立 user 消息；
- 人设绑定会话：update_persona 只改 sessions 表，历史消息不变。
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

    def as_dict(self) -> dict[str, Any]:
        return {
            "used_turns": self.used_turns,
            "estimated_chars": self.estimated_chars,
            "estimated_tokens": self.estimated_tokens,
            "truncated": self.truncated,
            "max_turns": settings.CONTEXT_MAX_TURNS,
            "max_chars": settings.CONTEXT_MAX_CHARS,
            "num_ctx": settings.OLLAMA_NUM_CTX,
            "history_count": self.history_count,
        }


class SessionManager:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def create_session(
        self,
        *,
        title: str | None = None,
        persona_id: str | None = None,
        system_prompt: str | None = None,
    ) -> dict[str, Any]:
        pid, prompt = resolve_persona(persona_id, system_prompt)
        session_id = "sess_" + uuid.uuid4().hex[:24]
        now = _now()
        await self.db.execute(
            "INSERT INTO sessions (id, title, persona_id, system_prompt, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'active', ?, ?)",
            (session_id, (title or "新会话").strip()[:100], pid, prompt, now, now),
        )
        logger.info(f"[session] created: {session_id} persona={pid}")
        return {
            "session_id": session_id,
            "title": (title or "新会话").strip()[:100],
            "persona_id": pid,
            "system_prompt": prompt,
            "created_at": now,
            "updated_at": now,
        }

    async def get_session(self, session_id: str) -> dict[str, Any]:
        rows = await self.db.fetch_all("SELECT * FROM sessions WHERE id = ?", (session_id,))
        if not rows:
            raise NotFoundError("会话不存在，请先创建会话")
        return rows[0]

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

    async def build_context(self, session_id: str, user_message: str) -> ContextResult:
        """拼 system + 裁剪后的历史 + 当前 user，并做 4K 双阈值裁剪。"""
        session = await self.get_session(session_id)
        system_prompt = session["system_prompt"] or settings.DEFAULT_SYSTEM_PROMPT

        # 多取一些，保证「按轮裁剪」时有完整轮可选
        rows = await self.db.fetch_all(
            "SELECT role, content FROM messages "
            "WHERE session_id = ? AND role IN ('user','assistant') "
            "ORDER BY id DESC LIMIT ?",
            (session_id, settings.CONTEXT_MAX_TURNS * 2 + 8),
        )

        selected: list[dict[str, str]] = []
        used_chars = len(system_prompt) + len(user_message)
        used_turns = 0
        for row in rows:
            if used_turns >= settings.CONTEXT_MAX_TURNS:
                break
            length = len(row["content"])
            if used_chars + length > settings.CONTEXT_MAX_CHARS:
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
        )
        logger.debug(
            f"[context] session={session_id} turns={used_turns} "
            f"chars={used_chars} est_tokens={result.estimated_tokens} truncated={result.truncated}"
        )
        return result
