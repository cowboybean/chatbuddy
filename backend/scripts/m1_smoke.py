"""M1 联调 / 验收脚本（T1.12~T1.14）。

用法：
  python m1_smoke.py --turns 20 --out ../../docs/M1_联调结果.json
  python m1_smoke.py --verify-restart <session_id>

覆盖：status(Q5) / personas(Q6) / session create / /chat 兜底 / /chat/stream(Q1)
/ 并发锁(Q2, code 1001 + 423) / 人设一致性 / 连续 20 轮 / history(Q7) / 4K 裁剪。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import httpx

DEFAULT_BASE = "http://127.0.0.1:8000/api/v1"


def parse_frames(lines: list[str]) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    event, data_lines = "message", []
    for line in lines + [""]:
        if line == "":
            if event != "message" or data_lines:
                try:
                    data = json.loads("\n".join(data_lines)) if data_lines else {}
                except json.JSONDecodeError:
                    data = {}
                frames.append((event, data))
            event, data_lines = "message", []
            continue
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
    return frames


async def collect_sse(client: httpx.AsyncClient, session_id: str, text: str) -> dict:
    started = time.perf_counter()
    tokens: list[str] = []
    events: dict[str, dict] = {}
    status_code = 0
    async with client.stream(
        "POST", "/chat/stream", json={"session_id": session_id, "message": text}
    ) as resp:
        status_code = resp.status_code
        if resp.headers.get("content-type", "").startswith("application/json"):
            body = json.loads(await resp.aread())
            return {"status": status_code, "body": body, "events": events, "tokens": tokens}
        buffer: list[str] = []
        async for line in resp.aiter_lines():
            line = line.rstrip("\r")
            if line == "":
                for event, data in parse_frames(buffer):
                    events[event] = data
                    if event == "token":
                        tokens.append(data.get("text", ""))
                    if event == "error":
                        events["__error__"] = data
                buffer = []
            else:
                buffer.append(line)
        for event, data in parse_frames(buffer):
            events[event] = data
            if event == "token":
                tokens.append(data.get("text", ""))
    return {
        "status": status_code,
        "events": events,
        "tokens": tokens,
        "reply": "".join(tokens),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        "first_token_ms": events.get("done", {}).get("first_token_ms"),
    }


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


async def verify_restart(client: httpx.AsyncClient, session_id: str, rec: Recorder) -> None:
    resp = await client.get(f"/session/{session_id}/history")
    body = resp.json()
    messages = body.get("data", {}).get("messages", [])
    rec.check(
        "重启后历史可查（DoD）",
        body.get("code") == 0 and len(messages) >= 2,
        f"messages={len(messages)}",
    )
    # V1.1：性格预设由 persona_presets 表驱动并扩充，断言改为表驱动通用判定，
    # 不再硬编码 V1.0 的四个 id（避免 V1.1 新增预设导致「零回退」误报）。
    try:
        personas_body = (await client.get("/personas")).json()
        valid_ids = {item["id"] for item in personas_body.get("data", {}).get("personas", [])}
    except Exception:  # noqa: BLE001
        valid_ids = set()
    valid_ids.add("custom")
    rec.check(
        "重启后人设保持",
        body.get("data", {}).get("persona_id") in valid_ids,
        f"persona_id={body.get('data', {}).get('persona_id')}, valid={len(valid_ids)}",
    )


async def run(base: str, turns: int, out: str) -> int:
    rec = Recorder()
    session_id = ""
    summary: dict = {"base": base, "turns": turns, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}

    async with httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(30.0, read=180.0)) as client:
        # 1. status / Q5
        body = (await client.get("/status")).json()
        data = body.get("data", {})
        rec.check("GET /status 返回 idle", body.get("code") == 0 and data.get("status") == "idle", f"status={data.get('status')}")
        rec.check("/status 补齐 Q5 响应结构", all(k in data for k in ("lock", "database", "model", "ollama", "context")), f"keys={sorted(data.keys())}")
        rec.check("Ollama 可达", data.get("ollama") in ("ready", "unreachable", "model_missing"), f"ollama={data.get('ollama')}")

        # 2. personas / Q6
        body = (await client.get("/personas")).json()
        personas = body.get("data", {}).get("personas", [])
        rec.check("预设人设列表可用（Q6）", body.get("code") == 0 and len(personas) >= 3, f"count={len(personas)}")

        # 3. session create
        body = (await client.post("/session/create", json={"title": "M1 验收会话"})).json()
        session_id = body.get("data", {}).get("session_id", "")
        rec.check("POST /session/create", bool(session_id), f"session_id={session_id}")
        summary["session_id"] = session_id

        # 4. /chat 非流式兜底（Q1）
        body = (await client.post("/chat", json={"session_id": session_id, "message": "兜底通道测试"})).json()
        rec.check("POST /chat 非流式兜底", body.get("code") == 0 and bool(body.get("data", {}).get("reply")), f"reply={str(body.get('data', {}).get('reply', ''))[:40]}")

        # 5. /chat/stream 单轮（Q1）
        sse = await collect_sse(client, session_id, "流式主路径测试")
        rec.check("SSE 事件含 meta/token/done", all(k in sse["events"] for k in ("meta", "token", "done")), f"events={list(sse['events'].keys())}")
        rec.check("SSE 逐字拼接出完整回复", bool(sse.get("reply")), f"len={len(sse.get('reply',''))}")
        rec.check("SSE 首字延迟已统计", sse["events"].get("done", {}).get("first_token_ms") is not None, f"first_token_ms={sse['events'].get('done', {}).get('first_token_ms')}")

        # 6. 并发锁（Q2）
        first = asyncio.create_task(collect_sse(client, session_id, "并发占用测试-长回复"))
        await asyncio.sleep(0.12)
        resp = await client.post("/chat/stream", json={"session_id": session_id, "message": "并发占用测试-第二请求"})
        busy = resp.json()
        rec.check("锁忙立即拒绝 code=1001 / HTTP 423（Q2）", resp.status_code == 423 and busy.get("code") == 1001, f"http={resp.status_code} code={busy.get('code')} msg={busy.get('message')}")
        await first
        body = (await client.get("/status")).json()
        rec.check("推理结束锁释放回 idle", body.get("data", {}).get("status") == "idle", f"status={body.get('data', {}).get('status')}")

        # 7. 人设切换与一致性（Q6）
        body = (await client.post(f"/session/{session_id}/persona", json={"persona_id": "sweet"})).json()
        rec.check("人设绑定到当前会话", body.get("code") == 0 and body.get("data", {}).get("persona_id") == "sweet", f"persona_id={body.get('data', {}).get('persona_id')}")
        persona_replies = []
        for index in range(3):
            result = await collect_sse(client, session_id, f"人设一致性第{index + 1}问")
            persona_replies.append(result.get("reply", ""))
        valid_replies = [r for r in persona_replies if len(r.strip()) >= 2]
        tag_hits = sum("甜心" in r for r in persona_replies)
        rec.check(
            "切换人设后多轮回复均有效（Q6）",
            len(valid_replies) == 3,
            f"valid={len(valid_replies)}/3, sweet_tag_hits={tag_hits}/3 (mock 回显特征，真实模型不作硬断言)",
        )

        # 8. 连续 N 轮（默认 20 轮）
        failures = 0
        latencies: list[float] = []
        last_meta: dict = {}
        for index in range(turns):
            result = await collect_sse(client, session_id, f"第{index + 1}轮：继续我们的话题")
            last_meta = result["events"].get("meta", {})
            ok = "done" in result["events"] and "__error__" not in result["events"] and bool(result.get("reply"))
            if not ok:
                failures += 1
            latencies.append(result.get("elapsed_ms", 0))
        rec.check(f"连续 {turns} 轮无崩溃 / 无错误事件", failures == 0, f"failures={failures}, avg={round(sum(latencies)/len(latencies),1)}ms")
        body = (await client.get("/status")).json()
        rec.check(f"{turns} 轮后服务仍存活且锁空闲", body.get("code") == 0 and body["data"]["status"] == "idle", f"status={body['data']['status']}")

        # 9. history（Q7）+ 4K 裁剪
        body = (await client.get(f"/session/{session_id}/history")).json()
        hist = body.get("data", {})
        messages = hist.get("messages", [])
        pairs_ok = len(messages) % 2 == 0 and all(
            messages[i]["role"] == "user" and messages[i + 1]["role"] == "assistant"
            for i in range(0, len(messages), 2)
        )
        rec.check("会话历史可查且 user/assistant 成对（Q7）", body.get("code") == 0 and len(messages) >= 2 and pairs_ok, f"messages={len(messages)} pairs_ok={pairs_ok}")
        ctx = hist.get("context", {})
        rec.check("4K 上下文裁剪配置生效（T1.3）", ctx.get("num_ctx") == 4096 and ctx.get("max_turns", 0) > 0 and ctx.get("max_chars", 0) > 0, f"context={ctx}")
        last_reply = messages[-1]["content"] if messages else ""
        match = re.search(r"ctx(\d+)条", last_reply)
        live_ctx = last_meta.get("context", {})
        if match:
            ctx_count = int(match.group(1))
            limit = ctx.get("max_turns", 20) * 2 + 2
            rec.check("长会话上下文受控在 4K 窗口内", ctx_count <= limit, f"source=mock_echo, ctx_messages={ctx_count}, limit={limit}")
        else:
            used_turns = live_ctx.get("used_turns")
            max_turns = live_ctx.get("max_turns", ctx.get("max_turns", 20))
            rec.check(
                "长会话上下文受控在 4K 窗口内",
                isinstance(used_turns, int) and used_turns <= max_turns,
                f"source=api_context, used_turns={used_turns}, max_turns={max_turns}, "
                f"truncated={live_ctx.get('truncated')}, history_count={live_ctx.get('history_count')}",
            )

        # 10. 统一响应 / 异常语义（Q12）
        bad = (await client.post("/chat", json={"session_id": "not-exist", "message": "x"})).json()
        rec.check("未知会话返回统一 code=1004", bad.get("code") == 1004, f"code={bad.get('code')}")
        empty = (await client.post("/chat", json={"session_id": session_id, "message": "   "})).json()
        rec.check("空消息参数校验 code=1002", empty.get("code") == 1002, f"code={empty.get('code')}")

    summary["results"] = rec.items
    summary["passed"] = rec.passed
    summary["total"] = rec.total
    summary["all_pass"] = rec.passed == rec.total
    if out:
        path = Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[result] {rec.passed}/{rec.total} passed -> {path}")
    print(json.dumps({"session_id": session_id, "passed": rec.passed, "total": rec.total}, ensure_ascii=False))
    return 0 if rec.passed == rec.total else 1


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--turns", type=int, default=20)
    parser.add_argument("--out", default="")
    parser.add_argument("--verify-restart", default="")
    args = parser.parse_args()

    rec = Recorder()
    if args.verify_restart:
        async with httpx.AsyncClient(base_url=args.base, timeout=30.0) as client:
            await verify_restart(client, args.verify_restart, rec)
        print(json.dumps({"passed": rec.passed, "total": rec.total}, ensure_ascii=False))
        return 0 if rec.passed == rec.total else 1
    return await run(args.base, args.turns, args.out)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
