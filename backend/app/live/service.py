"""V1.4 发现 · 直播服务层（T1.43 / D17~D22）。

职责：
- 直播间卡片列表与详情（好友判定实时按 profiles.preset_id 动态解析，不依赖启动缓存）；
- 进入直播间：新开（清空历史 + 开场轮）或续播（加载历史、不删除）；
- 每轮回复固定 5 项结构化 payload：room_info / scene / speech / danmaku / reserved；
  模型输出稳健解析（JSON → 中文标签 → 整段兜底），任何模型/mock 都返回完整 5 项；
- 3 分钟发言窗口：用户发言生成下一轮；超时以上一轮弹幕为触发上下文自动回复；
- 退出（关闭会话、保留消息）、直播间设置（保留字段）。

复用 OllamaClient.chat（非流式）与全局 TaskLock（与聊天互斥，Q2 语义不变）。
不新增错误码与 HTTP 状态码；业务异常沿用 BadRequestError / NotFoundError / LockBusyError。
"""
from __future__ import annotations

import asyncio
import json
import random
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from loguru import logger

from app.config import settings
from app.llm.ollama_client import OllamaClient
from app.state import TaskLock, TaskType
from app.utils.exceptions import BadRequestError, LockBusyError, NotFoundError, UpstreamError

# 导出的 JSON 带 schema 标记，导入时用于兼容判断（未来格式升级可据此迁移）。
ROOM_EXPORT_SCHEMA = "chatbuddy.live_rooms/v1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _json_loads(raw: Any, fallback: Any) -> Any:
    try:
        return json.loads(raw) if raw else fallback
    except (TypeError, ValueError):
        return fallback


# ---------------------------------------------------------------- 直播间字段清洗
# V1.4.1 设置更新、V1.4.2 新增 / 导入共用同一套清洗与校验，避免两处口径不一致。
_ROOM_TEXT_LIMITS = {
    "name": 40, "title": 120, "topic": 100,
    "avatar": 8, "host_name": 40, "synopsis": 600,
}
_REQUIRED_ROOM_FIELDS = ("name", "host_name", "avatar")


def _clean_room_patch(patch: dict[str, Any]) -> dict[str, Any]:
    """把请求体里的直播间字段清洗成可直接落库的列值（未知字段忽略）。"""
    updates: dict[str, Any] = {}
    for field, limit in _ROOM_TEXT_LIMITS.items():
        if field not in patch or patch.get(field) is None:
            continue
        value = _text(patch.get(field), limit)
        if field in _REQUIRED_ROOM_FIELDS and not value:
            raise BadRequestError(f"{field} 不能为空")
        updates[field] = value

    for field, upper in (("viewers_base", 10_000_000), ("likes_base", 100_000_000)):
        if field not in patch or patch.get(field) is None:
            continue
        value = patch.get(field)
        if isinstance(value, bool):
            raise BadRequestError(f"{field} 必须是非负整数")
        try:
            number = int(value)
        except (TypeError, ValueError) as exc:
            raise BadRequestError(f"{field} 必须是非负整数") from exc
        if number < 0 or number > upper:
            raise BadRequestError(f"{field} 超出允许范围")
        updates[field] = number

    if patch.get("show_danmaku") is not None:
        updates["show_danmaku"] = 1 if bool(patch.get("show_danmaku")) else 0

    if "reserved_fields" in patch and patch.get("reserved_fields") is not None:
        reserved = patch.get("reserved_fields")
        if not isinstance(reserved, list):
            raise BadRequestError("reserved_fields 必须是数组")
        cleaned: list[dict[str, str]] = []
        for item in reserved[:12]:
            if not isinstance(item, dict):
                continue
            label = _text(item.get("label") or item.get("key"), 30)
            value = _text(item.get("value"), 120)
            key = _text(item.get("key") or label, 30)
            if label or value:
                cleaned.append({"key": key, "label": label or key, "value": value})
        updates["reserved_fields"] = json.dumps(cleaned, ensure_ascii=False)

    return updates


# ---------------------------------------------------------------- 兜底素材
FALLBACK_SCENE = (
    "镜头里，主播坐在暖黄色台灯下，耳机挂在颈侧，手边是一杯还冒着热气的温水。"
    "背景是深夜电台直播间，书架与旧唱片安静地立着，气氛松弛而专注。"
)
FALLBACK_DANMAKU = [
    "今晚的开场好温柔，先坐下了",
    "刚进来，错过了什么吗？",
    "这个 BGM 好适合深夜听",
    "主播今天的声音有点沙，注意休息呀",
]
FALLBACK_SPEECH = "欢迎来到今晚的直播间，我们慢慢聊。"

# 模型输出里常见的中文标签
_LABELS = {
    "scene": ("画面描述", "当前画面", "画面", "场景"),
    "speech": ("主播本轮要说的话", "主播要说的话", "主播发言", "主播的话", "主播说", "发言", "主播"),
    "danmaku": ("热心观众弹幕", "观众弹幕", "弹幕", "弹幕内容"),
}


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """从模型输出里尽力抽出一个 JSON 对象（允许代码块包裹 / 前后噪声）。"""
    cleaned = text.strip()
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


def _split_by_labels(text: str) -> dict[str, Any]:
    """中文标签兜底：【画面】…【主播】…【弹幕】…（也接受【画面描述】等别名）。"""
    result: dict[str, Any] = {}
    for key, aliases in _LABELS.items():
        for alias in aliases:
            pattern = re.compile(
                rf"【{re.escape(alias)}】\s*(.+?)(?=【|$|```)", re.S
            )
            match = pattern.search(text)
            if match:
                result[key] = match.group(1).strip()
                break
    return result


def parse_round_payload(raw: str) -> dict[str, Any]:
    """把模型原始输出解析成 scene / speech / danmaku 三项。

    优先级：JSON 对象 → 中文标签 → 整段作为主播话。任何情况都返回非空三项。
    """
    text = (raw or "").strip()
    scene, speech, danmaku = "", "", []

    obj = _extract_json_object(text)
    if obj is not None:
        scene = _text(obj.get("scene") or obj.get("画面描述") or obj.get("画面"), 600)
        speech = _text(
            obj.get("speech") or obj.get("主播要说的话") or obj.get("主播话")
            or obj.get("主播发言") or obj.get("reply"), 800,
        )
        raw_dm = obj.get("danmaku") or obj.get("弹幕") or []
        if isinstance(raw_dm, str):
            raw_dm = [raw_dm]
        if isinstance(raw_dm, list):
            danmaku = [_text(item, 120) for item in raw_dm if _text(item, 120)][:6]

    if not (scene and speech):
        labeled = _split_by_labels(text)
        scene = scene or _text(labeled.get("scene"), 600)
        speech = speech or _text(labeled.get("speech"), 800)
        dm_raw = labeled.get("danmaku")
        if not danmaku and dm_raw:
            danmaku = [
                _text(line.strip(" -·•\t"), 120)
                for line in re.split(r"[\n；;]", dm_raw)
                if _text(line.strip(" -·•\t"), 120)
            ][:6]

    # 最后兜底：整段文本（去掉 JSON / 标签噪声）作为主播本轮要说的话
    if not speech:
        plain = _extract_json_object(text)
        speech = _text("" if plain else re.sub(r"【[^】]+】", "", text).strip(), 800)
        speech = speech or FALLBACK_SPEECH
    if not scene:
        scene = FALLBACK_SCENE
    if not danmaku:
        danmaku = list(FALLBACK_DANMAKU[:3])

    return {"scene": scene, "speech": speech, "danmaku": danmaku}


class LiveService:
    def __init__(self, db: Any, llm: OllamaClient, lock: TaskLock) -> None:
        self.db = db
        self.llm = llm
        self.lock = lock

    # ============================================================ 直播间 / 卡片
    async def _resolve_friend(self, room: dict[str, Any]) -> dict[str, Any]:
        """D17：好友判定实时按 profiles.preset_id 解析（运行中加好友即时生效）。

        返回 { is_friend, friend_profile_id, has_chat_summary }。
        """
        preset_id = room.get("host_preset_id")
        if not preset_id:
            return {"is_friend": False, "friend_profile_id": None, "has_chat_summary": False}
        row = await self.db.fetch_one(
            "SELECT id FROM profiles WHERE preset_id = ? ORDER BY created_at ASC LIMIT 1",
            (preset_id,),
        )
        profile_id = row["id"] if row else None
        has_summary = False
        if profile_id:
            msg = await self.db.fetch_one(
                "SELECT m.id FROM messages m JOIN sessions s ON s.id = m.session_id "
                "WHERE s.profile_id = ? AND m.role IN ('user','assistant') LIMIT 1",
                (profile_id,),
            )
            has_summary = msg is not None
        return {
            "is_friend": profile_id is not None,
            "friend_profile_id": profile_id,
            "has_chat_summary": has_summary,
        }

    def _room_dict(self, row: dict[str, Any], friend: dict[str, Any] | None = None) -> dict[str, Any]:
        item = dict(row)
        item["is_builtin"] = bool(row.get("is_builtin"))
        item["show_danmaku"] = bool(row.get("show_danmaku", 1))
        item["reserved_fields"] = _json_loads(row.get("reserved_fields"), [])
        item["friend"] = friend or {"is_friend": False, "friend_profile_id": None, "has_chat_summary": False}
        item.setdefault("synopsis", "")
        return item

    async def list_rooms(self) -> list[dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM live_rooms WHERE status = 'live' ORDER BY is_builtin DESC, sort ASC, created_at ASC"
        )
        result = []
        for row in rows:
            friend = await self._resolve_friend(row)
            item = self._room_dict(row, friend)
            # 卡片显示当前在线人数（按该房间累计轮数小幅增长）
            count = await self.db.fetch_one(
                "SELECT COALESCE(SUM(round_count), 0) AS n FROM live_sessions WHERE room_id = ?",
                (row["id"],),
            )
            rounds = int((count or {}).get("n") or 0)
            item["viewers"] = int(row["viewers_base"]) + rounds * 7 + (rounds * 13) % 29
            item["likes"] = int(row["likes_base"]) + rounds * 53
            result.append(item)
        return result

    async def recommend_rooms(self, count: int = 9, exclude: list[str] | None = None) -> list[dict[str, Any]]:
        """V1.4.1：随机推荐 count 个直播间（默认 9 个，即 10 个节目里随机漏掉 1 个）。

        exclude 为上一批 id：优先从没出现过的节目里抽；不够 count 时再用其余节目随机补足，
        最后整体打乱。保证同批不重复，且每次刷新都是一次新的随机。
        """
        rooms = await self.list_rooms()
        if not rooms:
            return []
        target = min(max(1, count), len(rooms))
        excluded = {str(x) for x in (exclude or []) if x}
        fresh = [room for room in rooms if room["id"] not in excluded]
        picked = random.sample(fresh, min(target, len(fresh)))
        if len(picked) < target:
            taken = {room["id"] for room in picked}
            rest = [room for room in rooms if room["id"] not in taken]
            picked += random.sample(rest, min(target - len(picked), len(rest)))
            random.shuffle(picked)
        return picked

    async def get_room(self, room_id: str) -> dict[str, Any]:
        row = await self.db.fetch_one("SELECT * FROM live_rooms WHERE id = ?", (room_id,))
        if row is None:
            raise NotFoundError("直播间不存在")
        friend = await self._resolve_friend(row)
        item = self._room_dict(row, friend)
        item["has_history"] = await self.has_history(room_id)
        item["session"] = await self._latest_session(room_id)
        item["window_seconds"] = settings.LIVE_WINDOW_SECONDS
        return item

    async def has_history(self, room_id: str) -> bool:
        row = await self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM live_messages WHERE room_id = ? AND role = 'host'",
            (room_id,),
        )
        return int((row or {}).get("n") or 0) > 0

    async def _latest_session(self, room_id: str) -> dict[str, Any] | None:
        return await self.db.fetch_one(
            "SELECT * FROM live_sessions WHERE room_id = ? "
            "ORDER BY (status = 'active') DESC, created_at DESC LIMIT 1",
            (room_id,),
        )

    async def _get_session(self, session_id: str) -> dict[str, Any]:
        row = await self.db.fetch_one("SELECT * FROM live_sessions WHERE id = ?", (session_id,))
        if row is None:
            raise NotFoundError("直播会话不存在")
        return row

    # ============================================================ 好友聊天摘要
    async def chat_summary(self, room: dict[str, Any]) -> str:
        """D17：已加好友 → 该伴侣会话最近 N 条消息本地规则压缩成摘要；未加好友 → 空串。"""
        friend = await self._resolve_friend(room)
        if not friend["is_friend"]:
            return ""
        profile_id = friend["friend_profile_id"]
        rows = await self.db.fetch_all(
            "SELECT m.role, m.content FROM messages m JOIN sessions s ON s.id = m.session_id "
            "WHERE s.profile_id = ? AND m.role IN ('user','assistant') "
            "ORDER BY m.id DESC LIMIT ?",
            (profile_id, max(1, settings.LIVE_SUMMARY_MESSAGES)),
        )
        if not rows:
            return ""
        lines = []
        for row in reversed(rows):
            who = "用户" if row["role"] == "user" else "你（主播）"
            lines.append(f"{who}：{_text(row['content'], 70)}")
        return (
            "【你与这位观众此前的私聊记录摘要（仅作背景，不要在直播里逐条复述）】\n"
            + "\n".join(lines)
        )

    # ============================================================ 结构化生成
    def _system_prompt(self, room: dict[str, Any], summary: str) -> str:
        host = room.get("host_name") or "主播"
        topic = room.get("topic") or "日常聊天"
        synopsis = _text(room.get("synopsis"), 600)
        bits = [
            f"你是「{host}」，正在自己的直播间《{room.get('name') or '直播间'}》做直播。",
            f"本场主题：{topic}。",
        ]
        if synopsis:
            bits.append(f"本场内容梗概：{synopsis}")
        bits.extend([
            "你面对的是直播间里的观众（其中有一位是用户），语气自然、有现场感，不要声明自己是 AI 或模型。",
            "每轮回复必须覆盖三块内容：当前画面描述、你本轮要说的话、几条热心观众的弹幕。",
            "请严格输出一个 JSON 对象，不要输出额外解释，格式：",
            '{"scene":"当前画面描述（穿着/动作/状态/气氛，1~3 句）",'
            '"speech":"主播本轮要说的话（1~4 句，口语化）",'
            '"danmaku":["热心观众弹幕1","热心观众弹幕2","热心观众弹幕3"]}',
            "弹幕要根据当前话题与上下文生成，像真实观众发的短句，2~4 条。",
        ])
        if summary:
            bits.append(summary)
        return "\n".join(bits)[: settings.MAX_SYSTEM_PROMPT_CHARS]

    def _round_user_message(
        self, trigger: str, message: str, danmaku_hint: list[str]
    ) -> str:
        if trigger == "enter":
            return "直播刚开始，请向观众问好、描述一下此刻的画面，并开启今晚的话题。"
        if trigger == "user":
            return (
                f"用户（直播间里的一位观众）发言：「{_text(message, 500)}」。"
                "请以主播身份回应这段话，并顺势把直播继续下去。"
            )
        # timeout：以上一轮弹幕为触发上下文
        hint = "；".join(danmaku_hint[:3]) or "（本轮暂无弹幕）"
        return (
            f"距上一轮已经过了一个发言窗口，用户没有发言。"
            f"热心观众在弹幕里说：{hint}。"
            "请接着回应弹幕里的声音，继续把直播进行下去（不要说自己在等用户、不要提及计时）。"
        )

    async def _generate_round(
        self,
        room: dict[str, Any],
        session: dict[str, Any],
        trigger: str,
        user_message: str = "",
        *,
        auto: bool = False,
        lock_held: bool = False,
    ) -> dict[str, Any]:
        """生成一轮主播回复并落库；返回 {message, round_no, viewer/like, skipped}。

        lock_held=True 表示调用方已持有生成锁（enter 重置会话时保证「清空→建会话→
        生成开场轮」不可被打断），此时本方法不再抢锁、也不释放。
        """
        room_id = room["id"]
        # 上一轮弹幕（超时轮的触发上下文）
        last = await self.db.fetch_one(
            "SELECT payload FROM live_messages WHERE session_id = ? AND role = 'host' "
            "ORDER BY id DESC LIMIT 1",
            (session["id"],),
        )
        last_payload = _json_loads((last or {}).get("payload"), {})
        prev_danmaku = list(last_payload.get("danmaku") or []) if isinstance(last_payload, dict) else []

        # D19：超时轮「选择性地」——无弹幕则跳过并重新计时
        if trigger == "timeout" and settings.LIVE_TIMEOUT_REQUIRE_DANMAKU and not prev_danmaku:
            return {"skipped": True, "reason": "no_danmaku", "round_no": int(session["round_count"])}

        task_id = uuid.uuid4().hex[:12]
        acquired_here = False
        if not lock_held:
            if not self.lock.try_acquire(TaskType.CHAT, task_id=task_id):
                if auto:
                    logger.info("[live] auto round skipped: chat lock busy")
                    return {"skipped": True, "reason": "lock_busy", "round_no": int(session["round_count"])}
                raise LockBusyError()
            acquired_here = True

        try:
            # 会话已被删除（例如直播间被重置/删除）时无需再跑一次生成，直接跳过。
            if await self.db.fetch_one(
                "SELECT 1 AS ok FROM live_sessions WHERE id = ?", (session["id"],)
            ) is None:
                logger.info(f"[live] round skipped: session gone {session['id']}")
                return {"skipped": True, "reason": "session_gone", "round_no": int(session["round_count"])}
            summary = await self.chat_summary(room)
            system = self._system_prompt(room, summary)
            history = await self.db.fetch_all(
                "SELECT role, content, payload FROM live_messages WHERE session_id = ? "
                "ORDER BY id DESC LIMIT 6",
                (session["id"],),
            )
            context: list[dict[str, str]] = [{"role": "system", "content": system}]
            for row in reversed(history):
                if row["role"] == "user":
                    context.append({"role": "user", "content": f"观众发言：{_text(row['content'], 200)}"})
                else:
                    payload = _json_loads(row.get("payload"), {})
                    speech = _text(payload.get("speech"), 300) if isinstance(payload, dict) else ""
                    context.append({"role": "assistant", "content": speech or _text(row["content"], 300)})
            context.append({
                "role": "user",
                "content": self._round_user_message(trigger, user_message, prev_danmaku),
            })

            result = await asyncio.wait_for(
                self.llm.chat(context, options={"num_predict": settings.LIVE_MAX_TOKENS}),
                timeout=settings.OLLAMA_READ_TIMEOUT + 5,
            )
            parsed = parse_round_payload(result.content)
        except LockBusyError:
            raise
        except Exception as exc:  # noqa: BLE001 — 上游异常统一转业务错误
            logger.warning(f"[live] generation failed: {type(exc).__name__}: {exc}")
            raise UpstreamError(f"直播回复生成失败：{type(exc).__name__}") from exc
        finally:
            if acquired_here:
                self.lock.release()

        # 兜底：会话可能在生成期间被重置或删除（另一处 enter / 删除自定义直播间），
        # 此时的 INSERT 会撞上 live_messages 的外键约束并抛 500，这里改为优雅跳过。
        alive = await self.db.fetch_one(
            "SELECT 1 AS ok FROM live_sessions WHERE id = ?", (session["id"],)
        )
        if alive is None:
            logger.warning(f"[live] session vanished during generation: {session['id']}")
            return {"skipped": True, "reason": "session_gone", "round_no": int(session["round_count"])}

        round_no = int(session["round_count"]) + 1
        viewers = int(room["viewers_base"]) + round_no * 7 + (round_no * 13) % 29
        likes = int(room["likes_base"]) + round_no * 53
        reserved = _json_loads(room.get("reserved_fields"), [])
        if not isinstance(reserved, list):
            reserved = []
        payload = {
            "room_info": {
                "title": room.get("title") or room.get("name"),
                "host": room.get("host_name"),
                "topic": room.get("topic"),
                "viewers": viewers,
                "likes": likes,
            },
            "scene": parsed["scene"],
            "speech": parsed["speech"],
            "danmaku": parsed["danmaku"],
            "reserved": reserved,
            "round_no": round_no,
            "trigger": trigger,
        }
        now = _now()
        await self.db.execute(
            "INSERT INTO live_messages "
            "(session_id, room_id, role, content, payload, trigger, round_no, created_at) "
            "VALUES (?, ?, 'host', ?, ?, ?, ?, ?)",
            (
                session["id"], room_id, parsed["speech"],
                json.dumps(payload, ensure_ascii=False), trigger, round_no, now,
            ),
        )
        await self.db.execute(
            "UPDATE live_sessions SET round_count = ?, last_round_at = ?, updated_at = ? WHERE id = ?",
            (round_no, now, now, session["id"]),
        )
        return {
            "skipped": False,
            "round_no": round_no,
            "message": await self._message_dict(
                {"role": "host", "content": parsed["speech"],
                 "payload": json.dumps(payload, ensure_ascii=False),
                 "trigger": trigger, "round_no": round_no, "created_at": now}
            ),
        }

    async def _message_dict(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "role": row["role"],
            "content": row["content"],
            "payload": _json_loads(row.get("payload"), None),
            "trigger": row.get("trigger") or "enter",
            "round_no": int(row.get("round_no") or 0),
            "created_at": row.get("created_at"),
        }

    async def list_messages(self, room_id: str, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
        session = await self._get_session(session_id)
        if session["room_id"] != room_id:
            raise BadRequestError("会话与直播间不匹配")
        rows = await self.db.fetch_all(
            "SELECT role, content, payload, trigger, round_no, created_at FROM live_messages "
            "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, max(1, min(limit, 500))),
        )
        return [await self._message_dict(row) for row in reversed(rows)]

    # ============================================================ 进入 / 退出
    async def enter_room(self, room_id: str, mode: str = "new") -> dict[str, Any]:
        """D20：new = 清空历史并重新开场；resume = 加载历史接着互动。"""
        row = await self.db.fetch_one("SELECT * FROM live_rooms WHERE id = ?", (room_id,))
        if row is None:
            raise NotFoundError("直播间不存在")
        mode = (mode or "new").strip()
        if mode not in ("new", "resume"):
            raise BadRequestError("mode 只能是 new 或 resume")

        now = _now()
        if mode == "resume":
            session = await self._latest_session(room_id)
            if session is None:
                mode = "new"  # 无历史时退化为新开
            else:
                messages = await self.list_messages(room_id, session["id"])
                return {
                    "mode": "resume", "skipped": False,
                    "session": await self._public_session(session),
                    "messages": messages,
                    "window_seconds": int(session["window_seconds"] or settings.LIVE_WINDOW_SECONDS),
                }

        # new：关闭旧会话 → 清空该直播间全部聊天内容 → 新建会话 → 生成开场轮。
        # 整段必须在同一把生成锁内完成：否则并发 enter（重复点击 / 多标签页）会在
        # 「会话已建、开场轮正在生成」的空档里把会话删掉，等生成结果落库时就会撞上
        # live_messages 的外键约束（表现为 500）。
        task_id = uuid.uuid4().hex[:12]
        if not self.lock.try_acquire(TaskType.CHAT, task_id=task_id):
            raise LockBusyError()
        try:
            await self.db.execute(
                "UPDATE live_sessions SET status = 'closed', closed_at = ?, updated_at = ? "
                "WHERE room_id = ? AND status = 'active'",
                (now, now, room_id),
            )
            await self.db.execute("DELETE FROM live_messages WHERE room_id = ?", (room_id,))
            await self.db.execute("DELETE FROM live_sessions WHERE room_id = ?", (room_id,))
            session_id = "live_" + uuid.uuid4().hex[:20]
            await self.db.execute(
                "INSERT INTO live_sessions "
                "(id, room_id, status, mode, round_count, window_seconds, last_round_at, "
                " created_at, closed_at, updated_at) "
                "VALUES (?, ?, 'active', 'new', 0, ?, NULL, ?, NULL, ?)",
                (session_id, room_id, settings.LIVE_WINDOW_SECONDS, now, now),
            )
            session = await self._get_session(session_id)
            generated = await self._generate_round(
                row, session, trigger="enter", lock_held=True
            )
            messages = await self.list_messages(room_id, session_id)
        finally:
            self.lock.release()
        return {
            "mode": "new",
            "skipped": bool(generated.get("skipped")),
            "session": await self._public_session(await self._get_session(session_id)),
            "messages": messages,
            "window_seconds": settings.LIVE_WINDOW_SECONDS,
        }

    async def submit_round(
        self,
        room_id: str,
        session_id: str,
        trigger: str,
        message: str = "",
        *,
        auto: bool = False,
    ) -> dict[str, Any]:
        """用户发言或超时后生成下一轮。"""
        row = await self.db.fetch_one("SELECT * FROM live_rooms WHERE id = ?", (room_id,))
        if row is None:
            raise NotFoundError("直播间不存在")
        session = await self._get_session(session_id)
        if session["room_id"] != room_id:
            raise BadRequestError("会话与直播间不匹配")
        trigger = (trigger or "user").strip()
        if trigger not in ("user", "timeout"):
            raise BadRequestError("trigger 只能是 user 或 timeout")
        if trigger == "user":
            content = _text(message, 500)
            if not content:
                raise BadRequestError("发言不能为空")
            await self.db.execute(
                "INSERT INTO live_messages "
                "(session_id, room_id, role, content, payload, trigger, round_no, created_at) "
                "VALUES (?, ?, 'user', ?, NULL, 'user', ?, ?)",
                (session_id, room_id, content, int(session["round_count"]) + 1, _now()),
            )
        generated = await self._generate_round(
            row, session, trigger, message, auto=auto
        )
        generated["window_seconds"] = int(session["window_seconds"] or settings.LIVE_WINDOW_SECONDS)
        # 返回当前会话全量消息：用户发言已落库，前端整体替换即可显示对话双方；
        # 超时跳过轮（skipped）也能保证前后端消息一致。
        generated["messages"] = await self.list_messages(room_id, session_id)
        return generated

    async def leave_room(self, room_id: str, session_id: str) -> dict[str, Any]:
        session = await self._get_session(session_id)
        if session["room_id"] != room_id:
            raise BadRequestError("会话与直播间不匹配")
        now = _now()
        if session["status"] == "active":
            await self.db.execute(
                "UPDATE live_sessions SET status = 'closed', closed_at = ?, updated_at = ? WHERE id = ?",
                (now, now, session_id),
            )
        return {"session_id": session_id, "status": "closed", "messages_kept": True}

    async def _public_session(self, session: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": session["id"],
            "room_id": session["room_id"],
            "status": session["status"],
            "mode": session["mode"],
            "round_count": int(session["round_count"]),
            "window_seconds": int(session["window_seconds"] or settings.LIVE_WINDOW_SECONDS),
            "last_round_at": session.get("last_round_at"),
            "created_at": session["created_at"],
        }

    # ============================================================ 直播间设置
    async def get_settings(self, room_id: str) -> dict[str, Any]:
        row = await self.db.fetch_one("SELECT * FROM live_rooms WHERE id = ?", (room_id,))
        if row is None:
            raise NotFoundError("直播间不存在")
        return {
            "room_id": row["id"],
            "name": row["name"],
            "title": row.get("title") or "",
            "avatar": row.get("avatar") or "🎙️",
            "host_name": row.get("host_name") or "",
            "topic": row.get("topic") or "",
            "synopsis": row.get("synopsis") or "",
            "viewers_base": int(row.get("viewers_base") or 0),
            "likes_base": int(row.get("likes_base") or 0),
            "show_danmaku": bool(row.get("show_danmaku", 1)),
            "reserved_fields": _json_loads(row.get("reserved_fields"), []),
            "updated_at": row.get("updated_at"),
        }

    async def update_settings(self, room_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        """V1.4.1：直播间设置页保存。只更新请求中出现的字段，兼容旧版仅传 reserved_fields。"""
        row = await self.db.fetch_one("SELECT * FROM live_rooms WHERE id = ?", (room_id,))
        if row is None:
            raise NotFoundError("直播间不存在")

        updates = _clean_room_patch(patch)

        if updates:
            updates["updated_at"] = _now()
            columns = ", ".join(f"{key} = ?" for key in updates)
            await self.db.execute(
                f"UPDATE live_rooms SET {columns} WHERE id = ?",
                (*updates.values(), room_id),
            )
        return await self.get_settings(room_id)

    # ============================================================ 新增 / 导入 / 导出 / 删除
    async def _unique_room_name(self, base: str) -> str:
        """同名自动加「· 2」「· 3」后缀，避免导入把本地已有直播间搅混。"""
        rows = await self.db.fetch_all("SELECT name FROM live_rooms")
        taken = {str((r or {}).get("name") or "") for r in rows}
        name = base
        index = 2
        while name in taken and index < 100:
            suffix = f" · {index}"
            name = f"{base[: max(1, 40 - len(suffix))]}{suffix}"
            index += 1
        return name

    async def _next_sort(self) -> int:
        row = await self.db.fetch_one("SELECT COALESCE(MAX(sort), 0) AS m FROM live_rooms")
        return int((row or {}).get("m") or 0) + 1

    async def create_room(self, payload: dict[str, Any]) -> dict[str, Any]:
        """V1.4.2：用户手动新增一个自定义直播间（is_builtin=0）。"""
        data = _clean_room_patch(payload)
        for field in ("name", "host_name"):
            if not data.get(field):
                raise BadRequestError(f"{field} 不能为空")
        data.setdefault("avatar", "🎙️")
        data.setdefault("title", "")
        data.setdefault("topic", "")
        data.setdefault("synopsis", "")
        data.setdefault("viewers_base", 0)
        data.setdefault("likes_base", 0)
        data["show_danmaku"] = int(data.get("show_danmaku", 1))
        data["reserved_fields"] = data.get("reserved_fields") or "[]"

        room_id = f"live_room_user_{uuid.uuid4().hex[:10]}"
        now = _now()
        data["name"] = await self._unique_room_name(data["name"])
        columns = [
            "id", "name", "title", "avatar", "host_name", "host_preset_id", "friend_profile_id",
            "topic", "synopsis", "viewers_base", "likes_base", "reserved_fields", "show_danmaku",
            "is_builtin", "status", "sort", "created_at", "updated_at",
        ]
        values = [
            room_id, data["name"], data["title"], data["avatar"], data["host_name"], None, None,
            data["topic"], data["synopsis"], data["viewers_base"], data["likes_base"],
            data["reserved_fields"], data["show_danmaku"], 0, "live", await self._next_sort(),
            now, now,
        ]
        await self.db.execute(
            f"INSERT INTO live_rooms ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
            tuple(values),
        )
        return await self.get_room(room_id)

    def _export_item(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "source_id": row["id"],
            "source": "builtin" if row.get("is_builtin") else "custom",
            "name": row.get("name") or "",
            "title": row.get("title") or "",
            "avatar": row.get("avatar") or "🎙️",
            "host_name": row.get("host_name") or "",
            "topic": row.get("topic") or "",
            "synopsis": row.get("synopsis") or "",
            "viewers_base": int(row.get("viewers_base") or 0),
            "likes_base": int(row.get("likes_base") or 0),
            "show_danmaku": bool(row.get("show_danmaku", 1)),
            "reserved_fields": _json_loads(row.get("reserved_fields"), []),
        }

    async def export_rooms(self, ids: list[str] | None = None) -> dict[str, Any]:
        """V1.4.2：把一个或多个本地直播间导出成可分享的 JSON（不含聊天记录）。"""
        rows = await self.db.fetch_all(
            "SELECT * FROM live_rooms WHERE status = 'live' "
            "ORDER BY is_builtin DESC, sort ASC, created_at ASC"
        )
        wanted = {str(x) for x in (ids or []) if x}
        if wanted:
            rows = [row for row in rows if row["id"] in wanted]
        if not rows:
            raise BadRequestError("没有可导出的直播间")
        return {
            "schema": ROOM_EXPORT_SCHEMA,
            "app": "chatbuddy",
            "exported_at": _now(),
            "count": len(rows),
            "rooms": [self._export_item(row) for row in rows],
        }

    async def import_rooms(self, items: list[Any]) -> dict[str, Any]:
        """V1.4.2：导入别人导出的直播间。

        每条可带 mode：
        - create（默认）：新建一条自定义直播间，同名自动加「· 2」；
        - overwrite：按 target_id 或同名找到本地直播间后覆盖其配置（保留 id / 内置标记 / 聊天记录）。
        """
        if not isinstance(items, list) or not items:
            raise BadRequestError("导入内容为空")
        created: list[str] = []
        overwritten: list[str] = []
        skipped: list[str] = []
        for raw in items[:50]:
            if not isinstance(raw, dict):
                skipped.append("格式不正确的条目")
                continue
            data = _clean_room_patch(raw)
            if not data.get("name"):
                raise BadRequestError("name 不能为空")
            mode = "overwrite" if str(raw.get("mode") or "") == "overwrite" else "create"
            if mode == "overwrite":
                target = None
                target_id = str(raw.get("target_id") or "").strip()
                if target_id:
                    target = await self.db.fetch_one(
                        "SELECT * FROM live_rooms WHERE id = ?", (target_id,)
                    )
                if target is None:
                    target = await self.db.fetch_one(
                        "SELECT * FROM live_rooms WHERE name = ? ORDER BY is_builtin DESC LIMIT 1",
                        (data["name"],),
                    )
                if target is not None:
                    data["updated_at"] = _now()
                    columns = ", ".join(f"{key} = ?" for key in data)
                    await self.db.execute(
                        f"UPDATE live_rooms SET {columns} WHERE id = ?",
                        (*data.values(), target["id"]),
                    )
                    overwritten.append(target["id"])
                    continue
            room = await self.create_room(raw)
            created.append(room["id"])
        return {
            "created": created,
            "overwritten": overwritten,
            "skipped": skipped,
            "total": len(created) + len(overwritten),
            "rooms": [await self.get_settings(rid) for rid in (created + overwritten)],
        }

    async def delete_room(self, room_id: str) -> dict[str, Any]:
        """V1.4.2：删除自定义直播间（连同其直播会话与消息）；内置直播间只允许改、不允许删。"""
        row = await self.db.fetch_one("SELECT * FROM live_rooms WHERE id = ?", (room_id,))
        if row is None:
            raise NotFoundError("直播间不存在")
        if row.get("is_builtin"):
            raise BadRequestError("内置直播间不能删除，可在设置里修改")
        sessions = await self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM live_sessions WHERE room_id = ?", (room_id,)
        )
        await self.db.execute("DELETE FROM live_messages WHERE room_id = ?", (room_id,))
        await self.db.execute("DELETE FROM live_sessions WHERE room_id = ?", (room_id,))
        await self.db.execute("DELETE FROM live_rooms WHERE id = ?", (room_id,))
        return {"room_id": room_id, "deleted_sessions": int((sessions or {}).get("n") or 0)}

    async def config(self) -> dict[str, Any]:
        return {
            "window_seconds": settings.LIVE_WINDOW_SECONDS,
            "timeout_require_danmaku": settings.LIVE_TIMEOUT_REQUIRE_DANMAKU,
        }
