"""V1.6 P1 · 长期记忆、本地提醒与聊天统计（T1.69 / D40）。

长期记忆把「4K 窗口记忆」升级为「记得你」，也是 D5 梦境字段的自然延伸；
提醒只存本机，下次打开时由伴侣主动提起（不实现后台推送）。
两表由 migrate_v16 幂等建立，profile_id 为空串表示全局记忆。
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from app.tools.builtin.local import WEEKDAYS, _local_now, _parse_dt, _period
from app.tools.registry import ParamSpec, ToolContext, ToolSpec

SCOPE_GLOBAL = ""


def _now_text() -> str:
    return _local_now().strftime("%Y-%m-%d %H:%M:%S")


def _safe_key(raw: str) -> str:
    return re.sub(r"\s+", " ", str(raw or "").strip())[:60]


async def save_memory(args: dict[str, Any], ctx: ToolContext) -> str:
    key = _safe_key(args.get("key"))
    content = re.sub(r"\s+", " ", str(args.get("content") or "").strip())[:500]
    if not key or not content:
        return "写入失败：key 与 content 都不能为空。"
    scope = str(args.get("scope") or "profile")
    profile_id = "" if scope == "global" else await ctx.resolve_profile_id()
    existing = await ctx.db.fetch_one(
        "SELECT id FROM memories WHERE profile_id = ? AND key = ?", (profile_id, key)
    )
    if existing:
        await ctx.db.execute(
            "UPDATE memories SET content = ?, source = ?, updated_at = ? WHERE id = ?",
            (content, "model", _now_text(), existing["id"]),
        )
        return f"已更新记忆「{key}」：{content}"
    await ctx.db.execute(
        "INSERT INTO memories (profile_id, key, content, source, created_at, updated_at, hit_count) "
        "VALUES (?, ?, ?, 'model', ?, ?, 0)",
        (profile_id, key, content, _now_text(), _now_text()),
    )
    return f"已记住「{key}」：{content}"


async def recall_memory(args: dict[str, Any], ctx: ToolContext) -> str:
    keyword = str(args.get("keyword") or "").strip()[:60]
    limit = max(1, min(int(args.get("limit") or 8), 10))
    profile_id = await ctx.resolve_profile_id()
    clauses = ["profile_id IN (?, '')"]
    params: list[Any] = [profile_id]
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("(key LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\')")
        params.extend((f"%{escaped}%", f"%{escaped}%"))
    params.append(limit)
    rows = await ctx.db.fetch_all(
        "SELECT * FROM memories WHERE " + " AND ".join(clauses)
        + " ORDER BY hit_count DESC, updated_at DESC LIMIT ?",
        params,
    )
    if not rows:
        return "没有相关长期记忆，不要编造用户没说过的事。"
    for row in rows:
        await ctx.db.execute(
            "UPDATE memories SET hit_count = hit_count + 1 WHERE id = ?", (row["id"],)
        )
    lines = [f"检索到 {len(rows)} 条长期记忆："]
    for row in rows:
        scope = "共同" if not row["profile_id"] else "本伴侣"
        lines.append(f"- [{scope}] {row['key']}：{str(row['content'])[:200]}")
    return "\n".join(lines)


def _normalize_due(raw: str) -> str | None:
    text = str(raw or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:19], fmt).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    parsed = _parse_dt(text)
    return parsed.strftime("%Y-%m-%d %H:%M") if parsed else None


async def set_reminder(args: dict[str, Any], ctx: ToolContext) -> str:
    content = re.sub(r"\s+", " ", str(args.get("content") or "").strip())[:300]
    due_at = _normalize_due(args.get("due_at"))
    if not content or not due_at:
        return "设置失败：content 与合法的 due_at（YYYY-MM-DD HH:MM）都不能为空。"
    profile_id = await ctx.resolve_profile_id()
    await ctx.db.execute(
        "INSERT INTO reminders (profile_id, content, due_at, status, created_at, done_at) "
        "VALUES (?, ?, ?, 'pending', ?, NULL)",
        (profile_id, content, due_at, _now_text()),
    )
    return f"已设置提醒：{due_at} · {content}"


async def list_reminders(args: dict[str, Any], ctx: ToolContext) -> str:
    include_done = bool(args.get("include_done"))
    limit = max(1, min(int(args.get("limit") or 8), 20))
    profile_id = await ctx.resolve_profile_id()
    clause = "" if include_done else "AND status = 'pending'"
    rows = await ctx.db.fetch_all(
        "SELECT * FROM reminders WHERE profile_id IN (?, '') " + clause
        + " ORDER BY due_at ASC LIMIT ?",
        (profile_id, limit),
    )
    if not rows:
        return "当前没有待办提醒。"
    now = _local_now().strftime("%Y-%m-%d %H:%M")
    lines = [f"共有 {len(rows)} 条提醒（现在 {now}）："]
    for row in rows:
        flag = "已到期" if row["due_at"] <= now and row["status"] == "pending" else row["status"]
        lines.append(f"- {row['due_at']} [{flag}] {str(row['content'])[:160]}")
    return "\n".join(lines)


async def get_conversation_stats(args: dict[str, Any], ctx: ToolContext) -> str:
    rows = await ctx.db.fetch_all(
        "SELECT role, created_at FROM messages "
        + ("WHERE session_id = ? " if ctx.session_id else "")
        + "ORDER BY id DESC LIMIT 1000",
        (ctx.session_id,) if ctx.session_id else (),
    )
    if not rows:
        return "还没有聊天记录，暂无统计。"
    total_turns = sum(1 for row in rows if row["role"] == "user")
    hours: Counter[int] = Counter()
    days: set[str] = set()
    for row in rows:
        when = _parse_dt(row.get("created_at"))
        if when is None:
            continue
        hours[when.hour] += 1
        days.add(when.date().isoformat())
    top_hour, top_count = hours.most_common(1)[0] if hours else (0, 0)
    today = _local_now().date()
    streak = 0
    cursor = today
    if (today - timedelta(days=1)).isoformat() in days and today.isoformat() not in days:
        cursor = today - timedelta(days=1)
    while cursor.isoformat() in days:
        streak += 1
        cursor -= timedelta(days=1)
    last_day = max(days) if days else today.isoformat()
    gap = (today - datetime.fromisoformat(last_day).date()).days
    return (
        f"聊天统计：共 {total_turns} 轮发言、{len(rows)} 条消息；"
        f"最常聊的时段是 {_period(top_hour)}（{top_hour}:00-{top_hour}:59，{top_count} 条）；"
        f"当前连续 {streak} 天、共 {len(days)} 天有聊天；"
        f"距上次聊天 {gap} 天；今天是 {WEEKDAYS[today.weekday()]}"
    )


# ---- 供 GET /tools 与设置页「查看 / 删除」入口复用的行级读写 ----

async def list_memory_rows(db: Any, limit: int = 50) -> list[dict[str, Any]]:
    return await db.fetch_all(
        "SELECT id, profile_id, key, content, source, created_at, updated_at, hit_count "
        "FROM memories ORDER BY updated_at DESC LIMIT ?", (max(1, min(limit, 200)),)
    )


async def list_reminder_rows(db: Any, limit: int = 50) -> list[dict[str, Any]]:
    return await db.fetch_all(
        "SELECT id, profile_id, content, due_at, status, created_at, done_at "
        "FROM reminders ORDER BY due_at ASC LIMIT ?", (max(1, min(limit, 200)),)
    )


async def delete_memory_row(db: Any, row_id: int) -> bool:
    row = await db.fetch_one("SELECT id FROM memories WHERE id = ?", (row_id,))
    if not row:
        return False
    await db.execute("DELETE FROM memories WHERE id = ?", (row_id,))
    return True


async def delete_reminder_row(db: Any, row_id: int) -> bool:
    row = await db.fetch_one("SELECT id FROM reminders WHERE id = ?", (row_id,))
    if not row:
        return False
    await db.execute("DELETE FROM reminders WHERE id = ?", (row_id,))
    return True


MEMORY_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="save_memory", label="记住", group="p1",
        description="把用户的偏好、约定、承诺或重要日期写入长期记忆",
        parameters={
            "key": ParamSpec("key", "str", required=True, max_length=60, hint="记忆条目名"),
            "content": ParamSpec("content", "str", required=True, max_length=500, hint="内容"),
            "scope": ParamSpec("scope", "str", default="profile",
                               choices=("profile", "global")),
        },
        handler=save_memory, aliases=("记住", "记下来"),
    ),
    ToolSpec(
        name="recall_memory", label="回忆", group="p1",
        description="按关键词检索长期记忆里的偏好、约定与承诺",
        parameters={
            "keyword": ParamSpec("keyword", "str", max_length=60, hint="关键词，可空"),
            "limit": ParamSpec("limit", "int", default=8, hint="最多 10 条"),
        },
        handler=recall_memory, aliases=("你还记得", "回忆"),
    ),
    ToolSpec(
        name="set_reminder", label="设置提醒", group="p1",
        description="设置一条本地提醒，到点或下次聊天时提起",
        parameters={
            "content": ParamSpec("content", "str", required=True, max_length=300),
            "due_at": ParamSpec("due_at", "str", required=True, max_length=40,
                                hint="YYYY-MM-DD HH:MM"),
        },
        handler=set_reminder, aliases=("提醒我", "设个提醒"),
    ),
    ToolSpec(
        name="list_reminders", label="查看提醒", group="p1",
        description="列出待办 / 已到期的本地提醒",
        parameters={
            "include_done": ParamSpec("include_done", "bool", default=False),
            "limit": ParamSpec("limit", "int", default=8),
        },
        handler=list_reminders, aliases=("有什么提醒", "待办"),
    ),
    ToolSpec(
        name="get_conversation_stats", label="聊天统计", group="p1",
        description="统计聊了多少轮、最常聊的时段与连续天数",
        parameters={}, handler=get_conversation_stats, aliases=("聊了多久", "统计"),
    ),
]
