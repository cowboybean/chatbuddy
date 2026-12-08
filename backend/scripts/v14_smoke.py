"""V1.4「发现 · 直播」验收脚本（T1.48，配合 m1/v11/v12_smoke.py 使用）。

用法：
  python v14_smoke.py --base http://127.0.0.1:8123/api/v1 --out ../../docs/V1.4_验收结果.json

覆盖 V1.4 后端可验证的 DoD（D17~D21）：
- 计时配置 / 内置唯一直播节目 / 卡片好友标记
- 进入直播间：new 开场轮、5 项结构化 payload
- 用户发言：对话双方消息都可见、按发言生成下一轮
- 超时自动轮：以上一轮弹幕为上下文、继续生成完整 5 项
- 直播间设置：保留字段配置后成为第 5 项
- 退出重进：leave 保留消息、resume 续播、new 清空重开
- 错误路径与既有接口不受影响

前端界面（卡片列表、5 项渲染、倒计时、新开/续播弹层、移动端）另由 CDP 截图补充。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

DEFAULT_BASE = "http://127.0.0.1:8123/api/v1"

FIVE_KEYS = ("room_info", "scene", "speech", "danmaku", "reserved")
ROOM_INFO_KEYS = ("title", "host", "topic", "viewers", "likes")


class Recorder:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def check(self, name: str, condition: bool, detail: str = "") -> bool:
        self.items.append({"item": name, "pass": bool(condition), "detail": detail})
        print(f"{'PASS' if condition else 'FAIL'} | {name} | {detail}", flush=True)
        return bool(condition)

    @property
    def passed(self) -> int:
        return sum(1 for item in self.items if item["pass"])

    @property
    def total(self) -> int:
        return len(self.items)


def body(resp: httpx.Response) -> dict:
    try:
        return resp.json()
    except ValueError:
        return {}


def data_of(resp: httpx.Response) -> dict:
    return body(resp).get("data") or {}


def code_of(resp: httpx.Response) -> int:
    return int(body(resp).get("code", -1))


def payload_ok(message: dict) -> bool:
    """D18：每轮主播消息始终含 5 项结构化 payload。"""
    payload = message.get("payload")
    if not isinstance(payload, dict) or any(key not in payload for key in FIVE_KEYS):
        return False
    info = payload.get("room_info")
    if not isinstance(info, dict) or any(key not in info for key in ROOM_INFO_KEYS):
        return False
    if not payload.get("scene") or not payload.get("speech"):
        return False
    if not isinstance(payload.get("danmaku"), list) or not payload["danmaku"]:
        return False
    return isinstance(payload.get("reserved"), list)


def shape_ok(message: dict) -> bool:
    return all(key in message for key in ("role", "content", "payload", "trigger", "round_no", "created_at"))


async def run(base: str, out: str) -> int:
    rec = Recorder()
    timeout = httpx.Timeout(90.0, connect=10.0)
    async with httpx.AsyncClient(base_url=base, timeout=timeout) as client:
        # ------------------------------------------------ 1. 配置 / 列表 / 卡片
        cfg_resp = await client.get("/live/config")
        cfg = data_of(cfg_resp)
        rec.check(
            "① /live/config 返回计时配置",
            code_of(cfg_resp) == 0 and isinstance(cfg.get("window_seconds"), int)
            and cfg["window_seconds"] >= 2 and isinstance(cfg.get("timeout_require_danmaku"), bool),
            f"window_seconds={cfg.get('window_seconds')} require_danmaku={cfg.get('timeout_require_danmaku')}",
        )
        window = cfg.get("window_seconds") or 180

        rooms_resp = await client.get("/live/rooms")
        rooms = data_of(rooms_resp).get("rooms") or []
        builtin = [r for r in rooms if r.get("is_builtin")]
        # V1.4.1 起内置扩到 10 个；V1.4 语义「至少 1 个内置 + 深夜电台仍在」保持
        rec.check(
            "② 内置直播节目存在且「深夜电台」保留（D17 / V1.4.1 兼容）",
            code_of(rooms_resp) == 0 and len(rooms) >= 1 and len(builtin) >= 1
            and any(r.get("id") == "live_room_builtin_suwan" for r in builtin),
            f"rooms={len(rooms)} builtin={len(builtin)} names={[r.get('name') for r in builtin]}",
        )
        room = next((r for r in builtin if r.get("id") == "live_room_builtin_suwan"), None) \
            or (builtin[0] if builtin else (rooms[0] if rooms else {}))
        room_id = room.get("id") or ""

        rec.check(
            "③ 内置直播间字段完整且状态为 live",
            all(room.get(k) for k in ("id", "name", "title", "avatar", "host_name", "topic"))
            and room.get("host_preset_id") == "pc_02" and room.get("status") == "live"
            and isinstance(room.get("viewers"), int) and isinstance(room.get("likes"), int),
            f"name={room.get('name')} host={room.get('host_name')} viewers={room.get('viewers')}",
        )
        friend = room.get("friend") or {}
        rec.check(
            "④ 卡片带好友标记结构（D17 好友上下文判定入口）",
            all(k in friend for k in ("is_friend", "friend_profile_id", "has_chat_summary"))
            and isinstance(friend.get("is_friend"), bool),
            f"friend={friend}",
        )

        detail_resp = await client.get(f"/live/rooms/{room_id}")
        detail = data_of(detail_resp)
        rec.check(
            "⑤ 详情返回 has_history / window_seconds",
            code_of(detail_resp) == 0 and isinstance(detail.get("has_history"), bool)
            and detail.get("window_seconds") == window,
            f"has_history={detail.get('has_history')} window={detail.get('window_seconds')}",
        )
        initial_history = bool(detail.get("has_history"))

        # ------------------------------------------------ 2. 进入（new 开场）
        enter_resp = await client.post(f"/live/rooms/{room_id}/enter", json={"mode": "new"})
        enter = data_of(enter_resp)
        session = enter.get("session") or {}
        sid = session.get("id") or ""
        opening = enter.get("messages") or []
        rec.check(
            "⑥ enter(new) 建立 active 会话并生成开场轮",
            code_of(enter_resp) == 0 and enter.get("mode") == "new"
            and session.get("status") == "active" and bool(sid)
            and len(opening) == 1 and opening[0].get("role") == "host"
            and opening[0].get("trigger") == "enter",
            f"sid={sid[:16]} messages={len(opening)} trigger={opening[0].get('trigger') if opening else '-'}",
        )
        rec.check(
            "⑦ 开场轮消息结构完整",
            bool(opening) and shape_ok(opening[0]) and opening[0].get("round_no") == 1,
            f"round_no={opening[0].get('round_no') if opening else '-'}",
        )
        rec.check(
            "⑧ 每轮固定 5 项结构化内容（D18）",
            bool(opening) and payload_ok(opening[0]),
            f"payload_keys={list((opening[0].get('payload') or {}).keys()) if opening else []}",
        )
        rec.check(
            "⑨ 窗口秒数与配置一致",
            enter.get("window_seconds") == window,
            f"enter={enter.get('window_seconds')} config={window}",
        )

        # ------------------------------------------------ 3. 用户发言
        speech_text = "今晚能不能聊聊没说出口的话？"
        user_resp = await client.post(
            f"/live/rooms/{room_id}/round",
            json={"session_id": sid, "trigger": "user", "message": speech_text},
        )
        user_data = data_of(user_resp)
        user_messages = user_data.get("messages") or []
        rec.check(
            "⑩ 发言后返回会话全量消息（含用户自己的话）",
            code_of(user_resp) == 0 and len(user_messages) >= 3
            and any(m.get("role") == "user" and m.get("content") == speech_text for m in user_messages),
            f"messages={len(user_messages)} roles={[m.get('role') for m in user_messages]}",
        )
        last_host = next((m for m in reversed(user_messages) if m.get("role") == "host"), {})
        rec.check(
            "⑪ 主播按用户发言生成下一轮（trigger=user）",
            last_host.get("trigger") == "user" and int(last_host.get("round_no") or 0) == 2
            and payload_ok(last_host),
            f"round_no={last_host.get('round_no')} trigger={last_host.get('trigger')}",
        )
        rec.check(
            "⑫ 用户消息 payload 为空、主播消息 5 项齐全",
            all((m.get("payload") in (None, {})) for m in user_messages if m.get("role") == "user")
            and payload_ok(last_host),
            "user payload=empty, host payload=5 keys",
        )

        # ------------------------------------------------ 4. 超时自动轮
        timeout_resp = await client.post(
            f"/live/rooms/{room_id}/round",
            json={"session_id": sid, "trigger": "timeout", "message": ""},
        )
        timeout_data = data_of(timeout_resp)
        timeout_messages = timeout_data.get("messages") or []
        auto_host = next(
            (m for m in reversed(timeout_messages) if m.get("role") == "host" and m.get("trigger") == "timeout"),
            {},
        )
        rec.check(
            "⑬ 超时轮依据上一轮弹幕生成新回复（D19）",
            code_of(timeout_resp) == 0 and not timeout_data.get("skipped")
            and bool(auto_host) and int(auto_host.get("round_no") or 0) == 3,
            f"skipped={timeout_data.get('skipped')} round_no={auto_host.get('round_no')}",
        )
        rec.check(
            "⑭ 超时轮仍返回完整 5 项（保证循环可继续）",
            payload_ok(auto_host) and len(auto_host.get("payload", {}).get("danmaku") or []) > 0,
            f"danmaku={len(auto_host.get('payload', {}).get('danmaku') or [])}",
        )

        # ------------------------------------------------ 5. 直播间设置 / 保留字段
        fields = [{"key": "mood", "label": "今日氛围", "value": "安静、微醺"}]
        settings_resp = await client.put(f"/live/rooms/{room_id}/settings", json={"reserved_fields": fields})
        cleaned = data_of(settings_resp).get("reserved_fields") or []
        detail2 = data_of(await client.get(f"/live/rooms/{room_id}"))
        rec.check(
            "⑮ 保留字段配置可保存并回读（D21）",
            code_of(settings_resp) == 0 and len(cleaned) == 1
            and cleaned[0].get("label") == "今日氛围" and cleaned[0].get("value") == "安静、微醺"
            and (detail2.get("reserved_fields") or []) == cleaned,
            f"cleaned={cleaned}",
        )
        after_settings = await client.post(
            f"/live/rooms/{room_id}/round",
            json={"session_id": sid, "trigger": "user", "message": "氛围不错，继续吧"},
        )
        settings_messages = data_of(after_settings).get("messages") or []
        reserved_host = next((m for m in reversed(settings_messages) if m.get("role") == "host"), {})
        reserved = (reserved_host.get("payload") or {}).get("reserved") or []
        rec.check(
            "⑯ 保留字段成为每轮回复第 5 项",
            bool(reserved) and any(f.get("label") == "今日氛围" and f.get("value") == "安静、微醺" for f in reserved),
            f"reserved={reserved}",
        )

        # ------------------------------------------------ 6. 消息接口 / 退出重进
        list_resp = await client.get(
            f"/live/rooms/{room_id}/messages", params={"session_id": sid, "limit": 200}
        )
        listed = data_of(list_resp).get("messages") or []
        rec.check(
            "⑰ /messages 与 round 返回的消息一致",
            code_of(list_resp) == 0 and len(listed) == len(settings_messages)
            and [m.get("role") for m in listed] == [m.get("role") for m in settings_messages],
            f"listed={len(listed)} round={len(settings_messages)}",
        )
        before_leave = len(listed)

        leave_resp = await client.post(f"/live/rooms/{room_id}/leave", json={"session_id": sid})
        leave = data_of(leave_resp)
        rec.check(
            "⑱ leave 关闭会话但保留聊天内容",
            code_of(leave_resp) == 0 and leave.get("status") == "closed"
            and leave.get("messages_kept") is True,
            f"status={leave.get('status')} kept={leave.get('messages_kept')}",
        )
        detail3 = data_of(await client.get(f"/live/rooms/{room_id}"))
        rec.check(
            "⑲ 退出后详情页 has_history=true（触发新开/续播选择）",
            detail3.get("has_history") is True,
            f"has_history={detail3.get('has_history')} initial={initial_history}",
        )

        resume_resp = await client.post(f"/live/rooms/{room_id}/enter", json={"mode": "resume"})
        resume = data_of(resume_resp)
        resume_messages = resume.get("messages") or []
        rec.check(
            "⑳ resume 续播：保留历史、会话沿用、轮数不重置",
            code_of(resume_resp) == 0 and resume.get("mode") == "resume"
            and (resume.get("session") or {}).get("id") == sid
            and len(resume_messages) == before_leave
            and int((resume.get("session") or {}).get("round_count") or 0) >= 4
            and resume_messages[0].get("trigger") == "enter",
            f"messages={len(resume_messages)}/{before_leave} round_count={(resume.get('session') or {}).get('round_count')}",
        )

        restart_resp = await client.post(f"/live/rooms/{room_id}/enter", json={"mode": "new"})
        restart = data_of(restart_resp)
        restart_messages = restart.get("messages") or []
        rec.check(
            "㉑ new 重开：清空旧聊天内容、只留新开场轮",
            code_of(restart_resp) == 0 and restart.get("mode") == "new"
            and (restart.get("session") or {}).get("id") != sid
            and len(restart_messages) == 1 and restart_messages[0].get("trigger") == "enter"
            and not any(m.get("content") == speech_text for m in restart_messages),
            f"messages={len(restart_messages)} new_sid={(restart.get('session') or {}).get('id', '')[:16]}",
        )

        # ------------------------------------------------ 7. 错误路径 / 既有接口
        miss = await client.get("/live/rooms/live_room_not_exist")
        rec.check("㉒ 不存在的直播间返回业务错误码", code_of(miss) != 0, f"code={code_of(miss)}")
        bad_mode = await client.post(f"/live/rooms/{room_id}/enter", json={"mode": "wrong"})
        rec.check("㉓ 非法 mode 被拒绝", code_of(bad_mode) != 0, f"code={code_of(bad_mode)}")
        empty = await client.post(
            f"/live/rooms/{room_id}/round",
            json={"session_id": sid, "trigger": "user", "message": ""},
        )
        rec.check("㉔ 空发言被拒绝", code_of(empty) != 0, f"code={code_of(empty)}")
        bad_session = await client.post(
            f"/live/rooms/{room_id}/round",
            json={"session_id": "live_missing_session", "trigger": "user", "message": "hi"},
        )
        rec.check("㉕ 无效会话被拒绝", code_of(bad_session) != 0, f"code={code_of(bad_session)}")

        status_resp = await client.get("/status")
        profiles_resp = await client.get("/profiles")
        rec.check(
            "㉖ 既有接口 /status 与 /profiles 不受 V1.4 影响",
            code_of(status_resp) == 0 and code_of(profiles_resp) == 0,
            f"status={code_of(status_resp)} profiles={code_of(profiles_resp)}",
        )

    summary = {
        "version": "V1.4",
        "base": base,
        "results": rec.items,
        "passed": rec.passed,
        "total": rec.total,
        "all_pass": rec.passed == rec.total,
    }
    if out:
        path = Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[result] {rec.passed}/{rec.total} passed -> {path}")
    print(json.dumps({"passed": rec.passed, "total": rec.total}, ensure_ascii=False))
    return 0 if rec.passed == rec.total else 1


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    return await run(args.base, args.out)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
