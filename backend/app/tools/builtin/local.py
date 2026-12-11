"""V1.6 P0 · 六个本地内置工具（T1.68 / D39）。

全部本地、只读、零联网、不新增表：盘活 user_profile / profiles /
messages / sessions / persona_presets 已有字段，补齐 IQ2 量化模型在
时间感、关系感、检索与算术上的短板。

时间事实同时供 protocol 的被动注入锚点复用（current_time_facts /
relationship_facts），保证「模型不调用工具也知道现在几点」。
"""
from __future__ import annotations

import ast
import json
import random
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.tools.registry import ParamSpec, ToolContext, ToolSpec

WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")

PERIODS = (
    (0, 4, "凌晨"), (5, 6, "清晨"), (7, 10, "上午"), (11, 12, "中午"),
    (13, 16, "下午"), (17, 18, "傍晚"), (19, 22, "晚上"), (23, 23, "深夜"),
)

# 公历节日静态表（零联网）
SOLAR_FESTIVALS = {
    (1, 1): "元旦", (2, 14): "情人节", (3, 8): "妇女节", (3, 12): "植树节",
    (4, 1): "愚人节", (5, 1): "劳动节", (5, 4): "青年节", (6, 1): "儿童节",
    (7, 1): "建党节", (8, 1): "建军节", (9, 10): "教师节", (10, 1): "国庆节",
    (10, 31): "万圣夜", (11, 11): "双十一", (12, 24): "平安夜", (12, 25): "圣诞节",
}

TERM_NAMES = (
    "小寒", "大寒", "立春", "雨水", "惊蛰", "春分", "清明", "谷雨",
    "立夏", "小满", "芒种", "夏至", "小暑", "大暑", "立秋", "处暑",
    "白露", "秋分", "寒露", "霜降", "立冬", "小雪", "大雪", "冬至",
)

# 21 世纪（2000-2099）二十四节气 C 值；日 = int(Y*0.2422 + C) - int((Y-1)/4)
TERM_C21 = (
    5.4055, 20.12, 3.87, 18.73, 5.63, 20.646, 4.81, 20.1,
    5.52, 21.04, 5.678, 21.37, 7.108, 22.83, 7.5, 23.13,
    7.646, 23.042, 8.318, 23.438, 7.438, 22.36, 7.18, 21.94,
)


def _period(hour: int) -> str:
    for start, end, name in PERIODS:
        if start <= hour <= end:
            return name
    return "晚上"


def _local_now() -> datetime:
    return datetime.now().astimezone()


def _tz_label(now: datetime) -> str:
    offset = now.utcoffset() or timedelta(0)
    hours = int(offset.total_seconds() // 3600)
    name = now.tzname() or ""
    return f"UTC{'+' if hours >= 0 else '-'}{abs(hours):02d}:00" + (f"（{name}）" if name else "")


def solar_term_table(year: int) -> dict[tuple[int, int], str]:
    """返回当年 {(月, 日): 节气名}；仅覆盖 2000-2099 的近似通用公式。"""
    if not 2000 <= year <= 2099:
        return {}
    y = year % 100
    leap = (y - 1) // 4
    table: dict[tuple[int, int], str] = {}
    for index, name in enumerate(TERM_NAMES):
        month = index // 2 + 1
        day = int(y * 0.2422 + TERM_C21[index]) - leap
        day = max(1, min(day, 31))
        table[(month, day)] = name
    return table


def current_time_facts(now: datetime | None = None) -> dict[str, Any]:
    now = now or _local_now()
    period = _period(now.hour)
    festival = SOLAR_FESTIVALS.get((now.month, now.day))
    term = solar_term_table(now.year).get((now.month, now.day))
    weekday = WEEKDAYS[now.weekday()]
    anchor = (
        f"现在是 {now.year}年{now.month}月{now.day}日 {now.hour:02d}:{now.minute:02d} "
        f"{weekday}（{period}）"
    )
    lines = [anchor, f"时区：{_tz_label(now)}"]
    if term:
        lines.append(f"今日节气：{term}")
    if festival:
        lines.append(f"今日节日：{festival}")
    if period in ("深夜", "凌晨"):
        lines.append("这个时间通常该休息了，语气放轻一些")
    return {"anchor": anchor, "text": "；".join(lines), "period": period,
            "weekday": weekday, "term": term, "festival": festival}


async def get_current_time(args: dict[str, Any], ctx: ToolContext) -> str:
    return current_time_facts()["text"]


# ---------------------------------------------------------------- 时间解析辅助

def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone()
    except (ValueError, TypeError):
        return None


def _days_between(earlier: datetime, later: datetime) -> int:
    return (later.date() - earlier.date()).days


def _birthday_countdown(birthday: str | None, today: date) -> str | None:
    if not birthday:
        return None
    try:
        parsed = date.fromisoformat(str(birthday)[:10])
    except ValueError:
        return None
    try:
        next_day = parsed.replace(year=today.year)
    except ValueError:  # 2 月 29 日
        next_day = date(today.year, 2, 28)
    if next_day < today:
        try:
            next_day = parsed.replace(year=today.year + 1)
        except ValueError:
            next_day = date(today.year + 1, 2, 28)
    return f"还有 {(next_day - today).days} 天（{next_day.isoformat()}）"


async def relationship_facts(ctx: ToolContext, anchor_only: bool = False) -> str:
    """关系时间轴事实；锚点模式只保留最关键的「认识天数 / 多久没聊」。"""
    db = ctx.db
    profile_id = await ctx.resolve_profile_id()
    now = _local_now()
    today = now.date()
    parts: list[str] = []

    profile = None
    if profile_id:
        profile = await db.fetch_one("SELECT * FROM profiles WHERE id = ?", (profile_id,))
    if profile:
        created = _parse_dt(profile.get("created_at"))
        if created:
            days = _days_between(created, now)
            parts.append(f"你们认识第 {max(0, days) + 1} 天（{created.date().isoformat()} 起）")
        countdown = _birthday_countdown(profile.get("birthday"), today)
        if countdown:
            parts.append(f"TA 的生日倒计时 {countdown}")

    if ctx.session_id:
        last = await db.fetch_one(
            "SELECT created_at FROM messages WHERE session_id = ? "
            "ORDER BY id DESC LIMIT 1", (ctx.session_id,)
        )
        last_dt = _parse_dt((last or {}).get("created_at"))
        if last_dt:
            gap = _days_between(last_dt, now)
            if gap > 0:
                parts.append(f"距上次聊天已 {gap} 天")
            else:
                parts.append(f"上次聊天在 {last_dt.hour:02d}:{last_dt.minute:02d}，今天还聊过")

    user = await db.fetch_one("SELECT birthday FROM user_profile WHERE id = 1")
    user_countdown = _birthday_countdown((user or {}).get("birthday"), today)
    if user_countdown:
        parts.append(f"用户的生日倒计时 {user_countdown}")

    if anchor_only:
        return "；".join(parts[:2])
    return "；".join(parts) if parts else "暂无关系时间轴数据（档案或聊天记录为空）"


async def get_relationship_timeline(args: dict[str, Any], ctx: ToolContext) -> str:
    return await relationship_facts(ctx)


# ---------------------------------------------------------------- 聊天检索

async def search_chat_history(args: dict[str, Any], ctx: ToolContext) -> str:
    keyword = str(args.get("keyword") or "").strip()[:60]
    days = int(args.get("days") or 0)
    limit = max(1, min(int(args.get("limit") or 5), 5))
    clauses = ["m.role IN ('user','assistant')"]
    params: list[Any] = []
    if ctx.session_id:
        clauses.append("m.session_id = ?")
        params.append(ctx.session_id)
    if keyword:
        # LIKE 通配符转义，避免用户输入 % / _ 造成全表命中
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("m.content LIKE ? ESCAPE '\\'")
        params.append(f"%{escaped}%")
    if days > 0:
        since = (_local_now() - timedelta(days=days)).astimezone(timezone.utc).isoformat(
            timespec="milliseconds"
        )
        clauses.append("m.created_at >= ?")
        params.append(since)
    params.append(limit)
    rows = await ctx.db.fetch_all(
        "SELECT m.role, m.content, m.created_at FROM messages m WHERE "
        + " AND ".join(clauses) + " ORDER BY m.id DESC LIMIT ?",
        params,
    )
    if not rows:
        return "没有找到相关聊天记录，请不要编造过去说过的话。"
    lines = [f"检索到 {len(rows)} 条历史消息（关键词：{keyword or '不限'}）："]
    for row in rows:
        when = _parse_dt(row["created_at"])
        stamp = when.strftime("%Y-%m-%d %H:%M") if when else str(row["created_at"])[:16]
        who = "用户" if row["role"] == "user" else "伴侣"
        content = re.sub(r"\s+", " ", str(row["content"]))[:120]
        lines.append(f"- {stamp} {who}：{content}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 档案

async def get_profile(args: dict[str, Any], ctx: ToolContext) -> str:
    target = str(args.get("target") or "both")
    sections: list[str] = []
    if target in ("user", "both"):
        user = await ctx.db.fetch_one("SELECT * FROM user_profile WHERE id = 1")
        if user:
            sections.append(
                "用户档案："
                f"名称={user.get('name')}，昵称={user.get('nickname') or '未填'}，"
                f"性别={user.get('gender')}，生日={user.get('birthday') or '未填'}，"
                f"签名={user.get('signature') or '未填'}"
            )
    if target in ("companion", "both"):
        profile_id = await ctx.resolve_profile_id()
        profile = None
        if profile_id:
            profile = await ctx.db.fetch_one("SELECT * FROM profiles WHERE id = ?", (profile_id,))
        if profile:
            try:
                relations = json.loads(profile.get("relations") or "[]")
            except json.JSONDecodeError:
                relations = []
            sections.append(
                "伴侣档案："
                f"名称={profile.get('name')}，别名={profile.get('alias') or '无'}，"
                f"称呼我={profile.get('call_me') or '无'}，生日={profile.get('birthday') or '未填'}，"
                f"关系={','.join(str(r) for r in relations) or '未填'}，"
                f"印象={profile.get('impression') or '未填'}，好感度={profile.get('affinity')}"
            )
        else:
            sections.append("伴侣档案：当前会话未绑定伴侣档案")
    return "；".join(sections) if sections else "没有可读取的档案"


# ---------------------------------------------------------------- 计算（白名单 AST）

_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
_ALLOWED_UNARY = (ast.UAdd, ast.USub)


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
            and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, _ALLOWED_UNARY):
        value = _eval_node(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and isinstance(node.op, _ALLOWED_BINOPS):
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            if right == 0:
                raise ValueError("除数不能为 0")
            return left / right
        if isinstance(node.op, ast.FloorDiv):
            if right == 0:
                raise ValueError("除数不能为 0")
            return left // right
        if isinstance(node.op, ast.Mod):
            if right == 0:
                raise ValueError("除数不能为 0")
            return left % right
        if abs(right) > 32:
            raise ValueError("幂次过大")
        return left ** right
    raise ValueError("表达式含不允许的成分")


def _fmt_number(value: float) -> str:
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.6g}"


async def calculate(args: dict[str, Any], ctx: ToolContext) -> str:
    """三种白名单用法：算术表达式 / 两日期天数差 / 日期偏移；禁用 eval。"""
    expression = str(args.get("expression") or "").strip()
    date_from, date_to = args.get("date_from"), args.get("date_to")
    base_date, offset = args.get("date"), args.get("days")

    if expression:
        if len(expression) > 120 or any(ch in expression for ch in "[]{}'\";"):
            return "表达式过长或含非法字符，请改用简单四则表达式。"
        try:
            tree = ast.parse(expression, mode="eval")
            value = _eval_node(tree)
            return f"{expression} = {_fmt_number(value)}"
        except (ValueError, SyntaxError, OverflowError, ZeroDivisionError) as exc:
            return f"无法计算：{exc}。仅支持数字与 + - * / // % ** 和括号。"
    if date_from and date_to:
        try:
            start, end = date.fromisoformat(str(date_from)[:10]), date.fromisoformat(str(date_to)[:10])
            return f"{start.isoformat()} 到 {end.isoformat()} 相差 {(end - start).days} 天"
        except ValueError:
            return "日期需为 YYYY-MM-DD 格式。"
    if base_date and offset is not None:
        try:
            start = date.fromisoformat(str(base_date)[:10])
            days = int(offset)
            if abs(days) > 36500:
                return "偏移天数过大。"
            return f"{start.isoformat()} 加 {days} 天 = {(start + timedelta(days=days)).isoformat()}"
        except (ValueError, TypeError):
            return "日期需为 YYYY-MM-DD，天数为整数。"
    return "请提供 expression、date_from+date_to 或 date+days 中的一组参数。"


# ---------------------------------------------------------------- 随机

async def random_choice(args: dict[str, Any], ctx: ToolContext) -> str:
    kind = str(args.get("kind") or "choose")
    if kind == "coin":
        return "抛出结果：" + random.choice(("正面", "反面"))
    if kind == "dice":
        sides = max(2, min(int(args.get("sides") or 6), 1000))
        return f"掷出 {sides} 面骰子：{random.randint(1, sides)} 点"
    options = [str(item) for item in (args.get("options") or []) if str(item).strip()]
    if not options:
        return "没有给候选选项，请让用户先给出选项。"
    return "随机选择结果：" + random.choice(options)


LOCAL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="get_current_time", label="当前时间", group="p0",
        description="读取本机日期、星期、时段、时区、节气与节日",
        parameters={}, handler=get_current_time, aliases=("时间", "现在几点"),
    ),
    ToolSpec(
        name="get_relationship_timeline", label="关系时间轴", group="p0",
        description="查认识天数、上次聊天距今、双方生日倒计时",
        parameters={}, handler=get_relationship_timeline, aliases=("认识多久", "关系"),
    ),
    ToolSpec(
        name="search_chat_history", label="聊天记录检索", group="p0",
        description="按关键词或天数查旧聊天，能查到上下文窗口之外的历史",
        parameters={
            "keyword": ParamSpec("keyword", "str", max_length=60, hint="关键词"),
            "days": ParamSpec("days", "int", hint="最近 N 天"),
            "limit": ParamSpec("limit", "int", default=5, hint="最多 5 条"),
        },
        handler=search_chat_history, aliases=("翻聊天记录", "之前说过"),
    ),
    ToolSpec(
        name="get_profile", label="档案查询", group="p0",
        description="读取用户或当前伴侣的昵称、生日、关系、印象与好感度",
        parameters={"target": ParamSpec("target", "str", default="both",
                                        choices=("user", "companion", "both"))},
        handler=get_profile, aliases=("档案", "我叫什么"),
    ),
    ToolSpec(
        name="calculate", label="计算", group="p0",
        description="四则与百分比表达式、两日期天数差、日期加减天数",
        parameters={
            "expression": ParamSpec("expression", "str", max_length=120, hint="如 (12+8)*3"),
            "date_from": ParamSpec("date_from", "date", hint="起始日期"),
            "date_to": ParamSpec("date_to", "date", hint="结束日期"),
            "date": ParamSpec("date", "date", hint="基准日期"),
            "days": ParamSpec("days", "int", hint="偏移天数"),
        },
        handler=calculate, aliases=("算一下", "日期差"),
    ),
    ToolSpec(
        name="random_choice", label="随机选择", group="p0",
        description="抛硬币、掷骰子或从候选里随机选一个",
        parameters={
            "kind": ParamSpec("kind", "str", default="choose",
                              choices=("coin", "dice", "choose")),
            "options": ParamSpec("options", "list", hint="候选列表"),
            "sides": ParamSpec("sides", "int", default=6, hint="骰子面数"),
        },
        handler=random_choice, aliases=("抛硬币", "掷骰子", "帮我选"),
    ),
]
