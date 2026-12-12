"""V1.1 验收脚本（T1.25 / T1.26，配合 m1_smoke.py 使用）。

用法：
  python v11_smoke.py --out ../../docs/V1.1_验收结果.json
  python v11_smoke.py --verify-restart <profile_id>

覆盖 V1.1 九条 DoD 的后端可验证部分：
- 默认伴侣与迁移、档案 CRUD 全字段、system_prompt 编译与会话绑定
- 性格预设 CRUD/reset、附近的人随机 3 个、一键添加与去重
- 两层配置（global / session 覆盖）、参数透传、会话列表
- 删除伴侣时会话改挂默认伴侣、默认伴侣不可删
- 梦境字段（impression）只预留不自动产出
- V1.1.1 性别字段：枚举、预置带出、system_prompt 锚点、保密不写入、重启持久化
- V1.0 接口兼容（/personas 由表驱动、/chat 兜底、统一错误码）
- V1.2 修订（T1.33）：版本断言通用化为 >= 1.1.1；伴侣档案不再提交 my_nickname；
  删除伴侣后会话并入默认伴侣的现有会话（消息保留、每伴侣恒 1 条）
界面相关条目（三栏 / 移动端 / 空态 / 重启不丢）由前端构建 + 人工验收补充。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

DEFAULT_BASE = "http://127.0.0.1:8000/api/v1"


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


async def verify_restart(client: httpx.AsyncClient, profile_id: str, rec: Recorder) -> None:
    body = (await client.get(f"/profiles/{profile_id}")).json()
    profile = body.get("data") or {}
    rec.check(
        "重启后伴侣档案不丢（DoD ⑥）",
        body.get("code") == 0 and profile.get("id") == profile_id,
        f"name={profile.get('name')} affinity={profile.get('affinity')}",
    )
    sessions = (await client.get("/sessions")).json().get("data", {}).get("sessions", [])
    profiles = (await client.get("/profiles")).json().get("data", {}).get("profiles", [])
    known_ids = {p.get("id") for p in profiles}
    # 不依赖某个样本伴侣恰好被会话绑定：校验所有会话的绑定都指向现存伴侣
    # （删除伴侣后会话改挂默认伴侣，该不变量同样成立）
    rec.check(
        "重启后会话列表与绑定伴侣不丢（DoD ①）",
        bool(sessions) and all(s.get("profile_id") in known_ids for s in sessions),
        f"sessions={len(sessions)} profiles={len(profiles)}",
    )
    cfg = (await client.get("/settings", params={"scope": "global"})).json().get("data", {})
    rec.check(
        "重启后全局配置不丢（DoD ⑦）",
        isinstance(cfg.get("effective"), dict)
        and cfg.get("effective", {}).get("context_rounds", 0) > 0,
        f"effective={cfg.get('effective')}",
    )
    rec.check(
        "重启后性别字段不丢（V1.1.1）",
        profile.get("gender") in ("女", "男", "保密"),
        f"gender={profile.get('gender')}",
    )


async def run(base: str, out: str) -> int:
    rec = Recorder()
    summary: dict = {"base": base, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}
    created_profile_id = ""
    test_session_id = ""

    async with httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(30.0, read=180.0)) as client:
        # 1. status 扩展默认伴侣信息
        status = (await client.get("/status")).json().get("data", {})
        # V1.2：断言通用化为「版本 >= 1.1.1」，避免版本推进造成「零回退」误报
        version_ok = tuple(
            int(part) for part in str(status.get("version", "0")).split(".")[:3]
        ) >= (1, 1, 1)
        rec.check(
            "GET /status 返回默认伴侣信息（V1.1 扩展）",
            bool(status.get("default_profile", {}).get("id")) and version_ok,
            f"version={status.get('version')} default={status.get('default_profile', {}).get('name')}",
        )

        # 2. 迁移：默认伴侣 + 内置预设 + 预置库
        profiles = (await client.get("/profiles")).json().get("data", {}).get("profiles", [])
        rec.check(
            "V1.0 旧库迁移出默认伴侣（DoD ⑧）",
            any(p.get("is_default") for p in profiles),
            f"count={len(profiles)}",
        )
        presets = (await client.get("/persona-presets")).json().get("data", {}).get("presets", [])
        builtin_ids = {p["id"] for p in presets if p.get("is_builtin")}
        rec.check(
            "内置性格预设 8 个且保留 V1.0 四个 id",
            len(presets) >= 8 and {"default", "sweet", "witty", "listener"} <= builtin_ids,
            f"count={len(presets)} builtin={len(builtin_ids)}",
        )
        compat = (await client.get("/personas")).json().get("data", {}).get("personas", [])
        rec.check(
            "V1.0 GET /personas 由表驱动且兼容",
            len(compat) >= 4 and any(p["id"] == "default" for p in compat),
            f"count={len(compat)}",
        )
        default_detail = (await client.get(
            f"/profiles/{status.get('default_profile', {}).get('id')}"
        )).json().get("data", {})
        rec.check(
            "默认伴侣性别为保密且 prompt 不含性别锚点（V1.1.1）",
            default_detail.get("gender") == "保密"
            and "女性伴侣" not in (default_detail.get("system_prompt") or "")
            and "男性伴侣" not in (default_detail.get("system_prompt") or ""),
            f"gender={default_detail.get('gender')}",
        )

        # 3. 附近的人随机 3 个（同批不重复）
        nearby = (await client.get("/preset-companions/nearby", params={"count": 3})).json()
        companions = nearby.get("data", {}).get("companions", [])
        rec.check(
            "附近的人每次随机 3 个且同批不重复（DoD ⑤ / D3）",
            nearby.get("code") == 0 and len(companions) == 3
            and len({c["id"] for c in companions}) == 3,
            f"ids={[c['id'] for c in companions]}",
        )
        again = (await client.get("/preset-companions/nearby", params={"count": 3})).json()
        rec.check(
            "附近的人二次请求仍返回 3 个",
            len(again.get("data", {}).get("companions", [])) == 3,
            f"ids={[c['id'] for c in again.get('data', {}).get('companions', [])]}",
        )
        rec.check(
            "附近的人卡片带合法性别枚举（V1.1.1）",
            all(c.get("gender") in ("女", "男", "保密") for c in companions),
            f"genders={[c.get('gender') for c in companions]}",
        )

        # 4. 一键添加预置伴侣 + 幂等去重
        add = (await client.post(f"/preset-companions/{companions[0]['id']}/add")).json()
        preset_profile = add.get("data", {}).get("profile", {})
        rec.check(
            "一键添加预置伴侣（source=preset / preset_id）",
            add.get("code") == 0 and preset_profile.get("source") == "preset"
            and preset_profile.get("preset_id") == companions[0]["id"],
            f"id={preset_profile.get('id')} name={preset_profile.get('name')}",
        )
        add2 = (await client.post(f"/preset-companions/{companions[0]['id']}/add")).json()
        rec.check(
            "重复添加同一预置伴侣幂等去重",
            add2.get("data", {}).get("already_added") is True
            and add2.get("data", {}).get("profile", {}).get("id") == preset_profile.get("id"),
            f"already_added={add2.get('data', {}).get('already_added')}",
        )
        rec.check(
            "一键添加预置伴侣带出种子性别（V1.1.1）",
            preset_profile.get("gender") == companions[0].get("gender")
            and preset_profile.get("gender") in ("女", "男", "保密"),
            f"gender={preset_profile.get('gender')} seed={companions[0].get('gender')}",
        )

        # 5. 手动添加伴侣（全字段）
        # V1.2：my_nickname 已迁至用户档案，不再随伴侣档案提交（后端忽略该字段）
        payload = {
            "name": "阿澈", "alias": "小澈", "avatar": "🌊",
            "tagline": "一个爱聊天的验收用伴侣", "call_me": "小明",
            "relations": ["朋友", "同学"], "impression": "喜欢把话说清楚",
            "affinity": 72, "gender": "女", "personality_id": "sweet", "source": "manual",
        }
        created = (await client.post("/profiles", json=payload)).json()
        profile = created.get("data", {})
        created_profile_id = profile.get("id", "")
        rec.check(
            "POST /profiles 全字段创建（DoD ④ / D4）",
            created.get("code") == 0 and profile.get("name") == "阿澈"
            and profile.get("relations") == ["朋友", "同学"] and profile.get("affinity") == 72,
            f"id={created_profile_id} relations={profile.get('relations')}",
        )
        rec.check(
            "档案编译进 system_prompt（D4）",
            "阿澈" in (profile.get("system_prompt") or "")
            and "甜心" in (profile.get("system_prompt") or ""),
            f"prompt_len={len(profile.get('system_prompt') or '')}",
        )
        rec.check(
            "性别写入档案且编译进 system_prompt（V1.1.1 D4）",
            profile.get("gender") == "女"
            and "你是女性伴侣" in (profile.get("system_prompt") or ""),
            f"gender={profile.get('gender')}",
        )
        rec.check(
            "梦境字段 impression 已预留（DoD ⑨）",
            "impression" in profile and profile.get("impression") == "喜欢把话说清楚",
            f"impression={profile.get('impression')}",
        )

        # 6. 会话绑定伴侣
        sess = (await client.post("/session/create", json={"profile_id": created_profile_id})).json()
        test_session_id = sess.get("data", {}).get("session_id", "")
        hist = (await client.get(f"/session/{test_session_id}/history")).json().get("data", {})
        rec.check(
            "POST /session/create 绑定 profile_id（DoD ⑦）",
            bool(test_session_id) and hist.get("profile_id") == created_profile_id
            and "阿澈" in (hist.get("system_prompt") or ""),
            f"session={test_session_id} profile={hist.get('profile')}",
        )

        # 7. 两层配置：global + session 覆盖
        await client.put("/settings", json={
            "scope": "global", "temperature": 0.7, "top_p": 0.9,
            "context_rounds": 20, "max_chars": 12000, "max_tokens": 512,
        })
        glob = (await client.get("/settings", params={"scope": "global"})).json().get("data", {})
        await client.put("/settings", json={
            "scope": "session", "session_id": test_session_id,
            "temperature": 0.3, "context_rounds": 8,
        })
        scfg = (await client.get("/settings", params={
            "scope": "session", "session_id": test_session_id
        })).json().get("data", {})
        eff = scfg.get("effective", {})
        rec.check(
            "全局默认配置读写生效（DoD ⑦）",
            glob.get("effective", {}).get("temperature") == 0.7
            and glob.get("effective", {}).get("max_tokens") == 512,
            f"effective={glob.get('effective')}",
        )
        rec.check(
            "会话覆盖优先于全局默认（DoD ⑦ / F）",
            eff.get("temperature") == 0.3 and eff.get("top_p") == 0.9
            and eff.get("context_rounds") == 8 and eff.get("max_chars") == 12000,
            f"effective={eff}",
        )

        # 8. 参数透传 + 4K 裁剪仍生效（SSE meta.context）
        async with client.stream(
            "POST", "/chat/stream",
            json={"session_id": test_session_id, "message": "两层配置与档案一致性验证"},
        ) as resp:
            frames: list[dict] = []
            buffer: list[str] = []
            async for line in resp.aiter_lines():
                line = line.rstrip("\r")
                if line.startswith("data:"):
                    try:
                        frames.append(json.loads(line[5:].strip()))
                    except json.JSONDecodeError:
                        pass
        meta = next((f for f in frames if "context" in f), {})
        ctx = meta.get("context", {})
        rec.check(
            "对话参数透传后 SSE 主路径仍正常（Q1 / D6）",
            ctx.get("max_turns") == 8 and ctx.get("num_ctx") == 4096
            and ctx.get("used_turns", 99) <= 8,
            f"context={ctx}",
        )
        # 梦境字段不自动产出
        after = (await client.get(f"/profiles/{created_profile_id}")).json().get("data", {})
        rec.check(
            "对话后 impression 不被自动改写（DoD ⑨ 边界）",
            after.get("impression") == "喜欢把话说清楚",
            f"impression={after.get('impression')}",
        )

        # 9. 编辑档案 + 同步会话 system_prompt
        updated = (await client.put(f"/profiles/{created_profile_id}", json={
            "alias": "澈澈", "affinity": 88, "relations": ["情侣", "朋友"],
            "gender": "保密",
        })).json().get("data", {})
        hist2 = (await client.get(f"/session/{test_session_id}/history")).json().get("data", {})
        rec.check(
            "PUT /profiles 全字段可编辑且重启前可查（DoD ⑥）",
            updated.get("alias") == "澈澈" and updated.get("affinity") == 88
            and updated.get("relations") == ["情侣", "朋友"],
            f"alias={updated.get('alias')} affinity={updated.get('affinity')}",
        )
        rec.check(
            "档案编辑即时同步到绑定会话（D4 多轮一致）",
            "澈澈" in (hist2.get("system_prompt") or ""),
            f"prompt_tail={(hist2.get('system_prompt') or '')[-60:]}",
        )
        rec.check(
            "性别改为保密后会话 prompt 移除性别锚点（V1.1.1）",
            updated.get("gender") == "保密"
            and "女性伴侣" not in (hist2.get("system_prompt") or "")
            and "澈澈" in (hist2.get("system_prompt") or ""),
            f"gender={updated.get('gender')}",
        )

        # 10. 会话列表含伴侣信息
        sessions = (await client.get("/sessions")).json().get("data", {}).get("sessions", [])
        rec.check(
            "GET /sessions 三栏会话列表含伴侣信息",
            any(s.get("id") == test_session_id and s.get("profile_name") == "阿澈"
                and s.get("last_message") for s in sessions),
            f"count={len(sessions)}",
        )

        # 11. 性格预设 CRUD / reset
        preset = (await client.post("/persona-presets", json={
            "name": "验收自定义", "description": "临时", "system_prompt": "你是验收用伴侣，说话极简。",
        })).json().get("data", {})
        pid = preset.get("id", "")
        up = (await client.put(f"/persona-presets/{pid}", json={"name": "验收自定义2"})).json()
        rec.check(
            "性格预设新增与编辑",
            bool(pid) and up.get("data", {}).get("name") == "验收自定义2",
            f"id={pid}",
        )
        dele = (await client.delete(f"/persona-presets/{pid}")).json()
        rec.check("自定义预设可删除", dele.get("code") == 0, f"code={dele.get('code')}")
        builtin_delete = (await client.delete("/persona-presets/default")).json()
        rec.check(
            "内置预设禁止删除",
            builtin_delete.get("code") == 1002,
            f"code={builtin_delete.get('code')}",
        )
        reset = (await client.post("/persona-presets/reset")).json()
        rec.check(
            "恢复默认预设",
            reset.get("code") == 0 and len(reset.get("data", {}).get("presets", [])) >= 8,
            f"count={len(reset.get('data', {}).get('presets', []))}",
        )

        # 12. 删除伴侣：2026-11-30 起关联会话与聊天记录一并删除（不再并入默认伴侣）；默认伴侣不可删
        default_id = status.get("default_profile", {}).get("id")
        del_default = (await client.delete(f"/profiles/{default_id}")).json()
        rec.check(
            "默认伴侣不可删除",
            del_default.get("code") == 1002,
            f"code={del_default.get('code')}",
        )
        sessions_before = (await client.get("/sessions")).json().get("data", {}).get("sessions", [])
        default_sessions = [s for s in sessions_before if s.get("profile_id") == default_id]
        default_session_id = default_sessions[0]["id"] if default_sessions else ""
        deleted = (await client.delete(f"/profiles/{created_profile_id}")).json()
        del_data = deleted.get("data", {})
        sessions_after = (await client.get("/sessions")).json().get("data", {}).get("sessions", [])
        old_session_after = (await client.get(f"/session/{test_session_id}/history")).json()
        rec.check(
            "删除伴侣后其会话与消息一并删除（2026-11-30 口径，消息不保留）",
            deleted.get("code") == 0
            and del_data.get("merged_into") is None
            and del_data.get("deleted_sessions", 0) >= 1
            and del_data.get("deleted_messages", 0) >= 1
            and not any(s.get("profile_id") == created_profile_id for s in sessions_after)
            and old_session_after.get("code") == 1004,
            f"deleted_sessions={del_data.get('deleted_sessions')} deleted_messages={del_data.get('deleted_messages')} old_code={old_session_after.get('code')}",
        )
        if default_session_id:
            rebound = (await client.get(f"/session/{default_session_id}/history")).json().get("data", {})
            rec.check(
                "被删伴侣的消息不再出现在默认伴侣会话",
                not any(m.get("content") == "两层配置与档案一致性验证" for m in rebound.get("messages", [])),
                f"messages={len(rebound.get('messages', []))}",
            )
        # 2026-11-30：删除伴侣后其会话已一并清除；若默认伴侣无会话则新建一个供后续兜底测试
        if not default_session_id:
            fresh = (await client.post("/session/create", json={"profile_id": default_id})).json()
            default_session_id = fresh.get("data", {}).get("session_id", "")
        test_session_id = default_session_id

        # 13. V1.0 接口兼容（/chat 兜底 + 统一错误码）
        fallback = (await client.post("/chat", json={
            "session_id": test_session_id, "message": "兜底通道回归"
        })).json()
        bad = (await client.post("/profiles", json={"name": ""})).json()
        rec.check(
            "V1.0 /chat 兜底与统一错误码保持（D6）",
            fallback.get("code") == 0 and bool(fallback.get("data", {}).get("reply"))
            and bad.get("code") == 1002,
            f"chat={fallback.get('code')} invalid={bad.get('code')}",
        )

    summary["results"] = rec.items
    summary["passed"] = rec.passed
    summary["total"] = rec.total
    summary["all_pass"] = rec.passed == rec.total
    summary["sample_profile_id"] = preset_profile.get("id", "")
    # V1.2：被删伴侣的会话已并入默认伴侣会话，重启验证改为校验承接会话
    summary["sample_session_id"] = test_session_id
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
    parser.add_argument("--verify-restart", default="")
    args = parser.parse_args()

    rec = Recorder()
    if args.verify_restart:
        async with httpx.AsyncClient(base_url=args.base, timeout=30.0) as client:
            await verify_restart(client, args.verify_restart, rec)
        print(json.dumps({"passed": rec.passed, "total": rec.total}, ensure_ascii=False))
        return 0 if rec.passed == rec.total else 1
    return await run(args.base, args.out)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
