"""V1.6 验收脚本（T1.72 / D35~D42），配合既有六套 smoke 使用。

用法：
  python v16_smoke.py --out ../../docs/V1.6_验收结果.json
  python v16_smoke.py --skip-http          # 只跑本地工具层用例

覆盖范围（DoD 1~5 的可自动化部分）：
- 注册表 / 开关 / 清单注入：14 个注册项、联网三项默认关闭、enabled 覆盖层
- P0 六个本地工具结果、P1 记忆写入检索 / 提醒 / 统计、migrate_v16 连续两次幂等
- 协议四级兜底解析、被动注入不新增消息条数、注入长度上限、标记清洗
- 执行器白名单 / 参数非法 / 降级、编排循环轮次上限与失败降级
- HTTP：GET /tools、PUT /tools/{name}、PUT /tools/network、/status version=1.6.0
  与 tools_enabled、/chat 兜底与 SSE 不重复落库、工具阶段 status 事件
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.database import Database  # noqa: E402
from app.tools import build_registry  # noqa: E402
from app.tools.executor import ToolExecutor  # noqa: E402
from app.tools.orchestrator import ToolOrchestrator  # noqa: E402
from app.tools.protocol import (  # noqa: E402
    build_injection,
    build_tools_prompt,
    inject,
    parse_tool_call,
    strip_tool_markers,
)
from app.tools.registry import ToolContext, state_get, tool_state_key  # noqa: E402

DEFAULT_BASE = "http://127.0.0.1:8000/api/v1"


class Recorder:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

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


class FakeLLM:
    """编排循环用：按序返回判定文本，不发起真实推理。"""

    def __init__(self, replies: list[str | Exception]) -> None:
        self.replies = list(replies)
        self.calls = 0

    @property
    def current_model(self) -> str:
        return "fake"

    async def chat(self, messages: list[dict[str, Any]], *, options: dict | None = None,
                   **_: Any) -> SimpleNamespace:
        self.calls += 1
        item = self.replies.pop(0) if self.replies else "普通回复"
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(content=item, usage={"eval_count": 1})


async def local_suite(rec: Recorder) -> None:
    db_path = Path(tempfile.gettempdir()) / "cb_v16_smoke.db"
    if db_path.exists():
        db_path.unlink()
    db = Database(db_path)
    await db.connect()
    await db.init_schema()
    await db.init_schema()  # 幂等：连续两次
    names = await db.table_names()
    rec.check("① migrate_v16 幂等建表（业务表 9 -> 11）",
              {"memories", "reminders"}.issubset(set(names)) and len(names) >= 15,
              f"tables={len(names)}")

    registry = build_registry()
    specs = await registry.effective(db)
    p0 = [s for s in specs if s.group == "p0"]
    p1 = [s for s in specs if s.group == "p1"]
    network = [s for s in specs if s.group == "network"]
    rec.check("② 注册表 14 项：P0 六 / P1 五 / 联网三",
              len(p0) == 6 and len(p1) == 5 and len(network) == 3,
              f"p0={len(p0)} p1={len(p1)} network={len(network)}")
    rec.check("③ 联网三项默认关闭且 requires_network",
              all(s.requires_network and not s.enabled and s.risk_level == "network"
                  for s in network),
              f"enabled={[s.enabled for s in network]}")

    tools_on, network_on = await registry.globals(db)
    rec.check("④ 工具总开关开 / 联网总闸关（D41 默认）",
              tools_on and not network_on, f"tools={tools_on} network={network_on}")

    # ---- 协议：四级兜底 / 注入 / 清洗 ----
    parse_cases = [
        ("[[tool:get_current_time]]", "get_current_time", 3),
        ('{"tool":"calculate","arguments":{"expression":"1+1"}}', "calculate", 1),
        ('```json\n{"name":"random_choice","arguments":{"kind":"coin"}}\n```', "random_choice", 2),
        ("工具:get_profile", "get_profile", 3),
        ("我需要调用 get_current_time 工具", "get_current_time", 4),
        ("今天天气真不错，一起散步吧", None, 0),
    ]
    parse_ok = True
    detail: list[str] = []
    for text, expect, level in parse_cases:
        call = parse_tool_call(text, specs)
        got = call.name if call else None
        got_level = call.level if call else 0
        parse_ok &= got == expect and (expect is None or got_level == level)
        detail.append(f"{got}/L{got_level}")
    rec.check("⑤ 四级兜底解析（L1 JSON / L2 fenced / L3 标记 / L4 整段）",
              parse_ok, ", ".join(detail))

    original = [{"role": "system", "content": "你是伴侣。"},
                {"role": "user", "content": "在吗"}]
    anchor = await ToolOrchestrator(db, FakeLLM([]), registry).build_anchor(
        ToolContext(db=db)
    )
    block = build_injection(anchor, build_tools_prompt(specs))
    injected = inject(original, block)
    rec.check("⑥ 被动注入锚点 + 清单：不新增消息条数、长度受限",
              len(injected) == len(original)
              and injected[0]["role"] == "system" and "此刻的事实" in injected[0]["content"]
              and len(block) <= settings.TOOL_PROMPT_MAX_CHARS
              and original[0]["content"] == "你是伴侣。",
              f"messages={len(injected)} block={len(block)} limit={settings.TOOL_PROMPT_MAX_CHARS}")
    rec.check("⑦ 工具标记清洗不影响正常文本",
              strip_tool_markers("你好呀 [[tool:get_current_time]] 今天不错") == "你好呀  今天不错",
              "strip ok")

    # ---- 执行器：P0 / P1 全部结果 ----
    executor = ToolExecutor(registry)
    ctx = ToolContext(db=db, network_enabled=False)
    cases: list[tuple[str, dict, str]] = [
        ("get_current_time", {}, "现在是"),
        ("get_relationship_timeline", {}, ""),
        ("search_chat_history", {"keyword": "火锅"}, "没有找到"),
        ("get_profile", {}, "用户档案"),
        ("calculate", {"expression": "(12+8)*3"}, "60"),
        ("calculate", {"date_from": "2026-12-01", "date_to": "2026-12-25"}, "24 天"),
        ("calculate", {"date": "2026-12-01", "days": 30}, "2026-12-31"),
        ("random_choice", {"kind": "coin"}, "抛出结果"),
        ("save_memory", {"key": "爱吃", "content": "喜欢吃火锅"}, "已记住"),
        ("recall_memory", {"keyword": "火锅"}, "长期记忆"),
        ("set_reminder", {"content": "吃药", "due_at": "2026-12-12 09:00"}, "已设置提醒"),
        ("list_reminders", {}, "提醒"),
        ("get_conversation_stats", {}, ""),
    ]
    ok_count = 0
    for name, args, expect in cases:
        run = await executor.run(_call(name, args), ctx)
        ok_count += int(run.ok and expect in run.result)
    rec.check("⑧ P0 六工具 + P1 记忆 / 提醒 / 统计结果正确",
              ok_count == len(cases), f"{ok_count}/{len(cases)}")

    bad = await executor.run(_call("calculate", {"expression": "os_system + 1"}), ctx)
    bad2 = await executor.run(_call("calculate", {"expression": "__import__('os')"}), ctx)
    rec.check("⑨ 白名单求值拒绝任意代码 / Name 节点",
              "无法计算" in bad.result and "非法字符" in bad2.result and bad.ok and bad2.ok,
              f"{bad.result[:36]} | {bad2.result[:36]}")
    unknown = await executor.run(_call("web_search", {"query": "x"}), ctx)
    rec.check("⑩ 联网占位不发起请求、返回未启用",
              not unknown.ok and ("未启用" in unknown.result), unknown.result[:60])

    # ---- 开关覆盖层 ----
    await registry.set_tool_enabled(db, "random_choice", False)
    overridden = next(s for s in await registry.effective(db) if s.name == "random_choice")
    raw = await state_get(db, tool_state_key("random_choice"))
    rec.check("⑪ app_state 开关覆盖生效且关闭项不注入",
              not overridden.enabled and raw == "false"
              and "[[tool:random_choice]]" not in build_tools_prompt(await registry.effective(db)),
              f"raw={raw}")
    await registry.set_tool_enabled(db, "random_choice", True)

    # ---- 编排循环 ----
    orch = ToolOrchestrator(db, FakeLLM(["[[tool:get_current_time]]", "普通回复"]), registry)
    prepared, eff, _ = await orch.prepare(original, "")
    outcome = await orch.detect_and_run(prepared, eff, {}, await orch.context(""))
    rec.check("⑫ 编排：工具标记被识别、执行并回注（中间产物不落库）",
              len(outcome.calls) == 1 and outcome.calls[0]["ok"]
              and "工具结果" in outcome.messages[-1]["content"]
              and len(await db.fetch_all("SELECT id FROM messages")) == 0,
              f"calls={len(outcome.calls)} rounds={outcome.rounds}")

    orch2 = ToolOrchestrator(db, FakeLLM(["今天天气不错"]), registry)
    out2 = await orch2.detect_and_run(prepared, eff, {}, await orch2.context(""))
    rec.check("⑬ 无标记走原路径，不产生工具调用", not out2.calls, f"calls={len(out2.calls)}")

    orch3 = ToolOrchestrator(db, FakeLLM([RuntimeError("upstream")]), registry)
    out3 = await orch3.detect_and_run(prepared, eff, {}, await orch3.context(""))
    rec.check("⑭ 判定异常降级为普通回复", not out3.calls and not out3.degraded,
              f"calls={len(out3.calls)}")

    orch4 = ToolOrchestrator(
        db, FakeLLM(["[[tool:get_current_time]]", "[[tool:get_profile]]",
                     "[[tool:calculate]]"]), registry
    )
    out4 = await orch4.detect_and_run(prepared, eff, {}, await orch4.context(""))
    rec.check("⑮ 轮次上限 TOOL_MAX_ROUNDS=2 生效",
              out4.rounds <= settings.TOOL_MAX_ROUNDS and len(out4.calls) <= 2,
              f"rounds={out4.rounds} calls={len(out4.calls)}")

    await db.close()


def _call(name: str, arguments: dict) -> Any:
    from app.tools.protocol import ToolCall

    return ToolCall(name=name, arguments=arguments)


def _sse_events(text: str) -> dict[str, list[dict]]:
    events: dict[str, list[dict]] = {}
    for frame in text.split("\n\n"):
        event, data = "", ""
        for line in frame.split("\n"):
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if event and data:
            try:
                events.setdefault(event, []).append(json.loads(data))
            except json.JSONDecodeError:
                pass
    return events


async def http_suite(rec: Recorder, base: str) -> None:
    async with httpx.AsyncClient(base_url=base, timeout=60.0) as client:
        try:
            resp = await client.get("/status")
        except Exception as exc:  # noqa: BLE001
            rec.check("⑯ HTTP 后端可达", False, str(exc)[:120])
            return
        status = resp.json().get("data", {})
        # V1.7（D50）：版本断言通用化为 >= 1.6.0，与 v11 / v12 / v141 同机制。
        # APP_VERSION 由 1.6.0 推进到 1.7.0 后，精确等值断言会造成「零回退」误报。
        try:
            version_tuple = tuple(
                int(part) for part in str(status.get("version", "0")).split(".")[:3]
            )
        except ValueError:
            version_tuple = (0,)
        rec.check("⑯ /status version>=1.6.0 且 tools_enabled 字段存在",
                  version_tuple >= (1, 6, 0) and "tools_enabled" in status,
                  f"version={status.get('version')} tools={status.get('tools_enabled')}")

        tools_resp = await client.get("/tools")
        data = tools_resp.json().get("data", {})
        tools = data.get("tools", [])
        rec.check("⑰ GET /tools 清单含 enabled / requires_network / risk_level",
                  len(tools) == 14 and all(
                      {"enabled", "requires_network", "risk_level"}.issubset(set(t)) for t in tools
                  ), f"count={len(tools)}")
        rec.check("⑱ 联网三项默认关闭（HTTP 侧）",
                  all(not t["enabled"] for t in tools if t["requires_network"]),
                  f"network={[t['enabled'] for t in tools if t['requires_network']]}")

        switched = await client.put("/tools/get_current_time", json={"enabled": False})
        after = (await client.get("/tools")).json().get("data", {}).get("tools", [])
        restored = await client.put("/tools/get_current_time", json={"enabled": True})
        rec.check("⑲ PUT /tools/{name} 开关可切换并即时反映",
                  switched.json().get("code") == 0
                  and next(t["enabled"] for t in after if t["name"] == "get_current_time") is False
                  and restored.json().get("code") == 0,
                  f"code={switched.json().get('code')}")

        missing = await client.put("/tools/not_exist", json={"enabled": True})
        invalid = await client.put("/tools/get_current_time", json={"enabled": "abc"})
        rec.check("⑳ 未知工具 1004 / 非法参数 1002（沿用既有错误码）",
                  missing.json().get("code") == 1004 and invalid.json().get("code") == 1002,
                  f"unknown={missing.json().get('code')} invalid={invalid.json().get('code')}")

        net = await client.put("/tools/network", json={"enabled": False})
        net_data = net.json().get("data", {}).get("network", {})
        rec.check("㉑ PUT /tools/network 保持默认关闭且不回显 Key",
                  net_data.get("enabled") is False and "api_key" not in net_data
                  and "api_key_set" in net_data, f"network={net_data}")

        session = (await client.post("/session/create", json={})).json().get("data", {})
        sid = session.get("session_id", "")
        # /session/create 对同一伴侣幂等，可能返回带历史的既有会话，故按增量断言
        before = len((await client.get(f"/session/{sid}/history")).json()
                     .get("data", {}).get("messages", []))
        chat_resp = await client.post("/chat", json={"session_id": sid, "message": "你好"})
        rec.check("㉒ /chat 兜底路径可用（工具两阶段零回退）",
                  chat_resp.json().get("code") == 0 and bool(chat_resp.json()["data"]["reply"]),
                  f"reply={str(chat_resp.json().get('data', {}).get('reply', ''))[:40]}")

        sse_resp = await client.post("/chat/stream", json={"session_id": sid, "message": "再聊一句"})
        events = _sse_events(sse_resp.text)
        rec.check("㉓ SSE 两阶段仍含 meta / token / done，且无 error",
                  all(k in events for k in ("meta", "token", "done")) and "error" not in events,
                  f"events={list(events)}")
        hist = (await client.get(f"/session/{sid}/history")).json().get("data", {}).get("messages", [])
        rec.check("㉔ 工具调用不产生重复落库（user/assistant 成对）",
                  len(hist) == before + 4
                  and [m["role"] for m in hist[-4:]] ==
                  ["user", "assistant", "user", "assistant"],
                  f"before={before} after={len(hist)} tail={[m['role'] for m in hist[-4:]]}")
        final_status = (await client.get("/status")).json().get("data", {})
        rec.check("㉕ 结束后锁释放回 idle（423 语义不变）",
                  final_status.get("status") == "idle", f"status={final_status.get('status')}")


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--out", default="")
    parser.add_argument("--skip-http", action="store_true")
    args = parser.parse_args()

    rec = Recorder()
    await local_suite(rec)
    if not args.skip_http:
        await http_suite(rec, args.base)

    summary = {
        "version": "V1.6", "base": args.base, "results": rec.items,
        "passed": rec.passed, "total": rec.total, "all_pass": rec.passed == rec.total,
    }
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[result] {rec.passed}/{rec.total} passed -> {path}")
    print(json.dumps({"passed": rec.passed, "total": rec.total}, ensure_ascii=False))
    return 0 if rec.passed == rec.total else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
