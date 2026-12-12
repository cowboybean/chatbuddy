"""V1.2 验收脚本（T1.33，配合 m1_smoke.py / v11_smoke.py 使用）。

用法：
  python v12_smoke.py --out ../../docs/V1.2_验收结果.json
  python v12_smoke.py --verify-restart <profile_id>
  python v12_smoke.py --verify-migration <expected_nickname>

覆盖 V1.2 七条 DoD 的后端可验证部分：
- 用户档案：GET/PUT /user/profile 六字段、/status 增 user、校验与错误码
- 昵称迁移与 system_prompt：用户昵称编译进会话 prompt，为空不写入；profiles.my_nickname 弃用
- 伴侣生日与年龄：birthday / age 字段、格式与未来日期校验
- 会话与伴侣一对一：重复 create 返回同一会话（reused=true）、每伴侣恒 1 条
- 删除伴侣时会话并入默认伴侣会话，消息不丢
界面相关条目（顶栏无「+」、左上角用户头像、设置页用户信息区、移动端）由前端构建 + 截图补充。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import date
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


def expected_age(birthday: str, today: date | None = None) -> int | None:
    try:
        y, m, d = (int(part) for part in birthday.split("-"))
    except ValueError:
        return None
    today = today or date.today()
    age = today.year - y - ((today.month, today.day) < (m, d))
    return age if age >= 0 else None


async def verify_restart(client: httpx.AsyncClient, profile_id: str, rec: Recorder) -> None:
    user = (await client.get("/user/profile")).json().get("data", {})
    rec.check(
        "重启后用户档案六字段不丢（DoD ④）",
        user.get("name") == "小明" and user.get("nickname") == "阿明"
        and user.get("gender") == "男" and user.get("avatar") == "🐻"
        and user.get("birthday") == "1996-08-20" and user.get("signature") == "本地优先",
        f"name={user.get('name')} nickname={user.get('nickname')} birthday={user.get('birthday')}",
    )
    sessions = (await client.get("/sessions")).json().get("data", {}).get("sessions", [])
    counts: dict[str, int] = {}
    for item in sessions:
        counts[item.get("profile_id") or ""] = counts.get(item.get("profile_id") or "", 0) + 1
    rec.check(
        "重启后每伴侣仍恒 1 条会话（DoD ②）",
        all(count <= 1 for count in counts.values()),
        f"sessions={len(sessions)} max_per_profile={max(counts.values()) if counts else 0}",
    )
    if profile_id:
        again = (await client.post("/session/create", json={"profile_id": profile_id})).json()
        rec.check(
            "重启后重复发起仍返回现有会话 reused=true（DoD ②）",
            again.get("code") == 0 and again.get("data", {}).get("reused") is True,
            f"reused={again.get('data', {}).get('reused')}",
        )
    profile = (await client.get(f"/profiles/{profile_id}")).json().get("data", {}) if profile_id else {}
    rec.check(
        "重启后伴侣生日与自动年龄不丢（DoD ⑤）",
        bool(profile_id) and profile.get("birthday") == "1990-03-15"
        and profile.get("age") == expected_age("1990-03-15"),
        f"birthday={profile.get('birthday')} age={profile.get('age')}",
    )


async def verify_migration(client: httpx.AsyncClient, expected_nickname: str, rec: Recorder) -> None:
    user = (await client.get("/user/profile")).json().get("data", {})
    rec.check(
        "旧 profiles.my_nickname 迁移到 user_profile.nickname（D7）",
        user.get("nickname") == expected_nickname,
        f"nickname={user.get('nickname')} expected={expected_nickname}",
    )
    status = (await client.get("/status")).json().get("data", {})
    sessions = (await client.get("/sessions")).json().get("data", {}).get("sessions", [])
    prompts = [
        (await client.get(f"/session/{s['id']}/history")).json().get("data", {}).get("system_prompt", "")
        for s in sessions
    ]
    rec.check(
        "迁移后昵称已编译进全部会话 system_prompt（D7 / DoD ⑤）",
        bool(prompts) and all(f"昵称是「{expected_nickname}」" in p for p in prompts),
        f"sessions={len(prompts)} hits={sum(f'昵称是「{expected_nickname}」' in p for p in prompts)}",
    )
    rec.check(
        "/status 返回 user 简要信息（D7）",
        (status.get("user") or {}).get("nickname") == expected_nickname
        and bool((status.get("user") or {}).get("avatar")),
        f"user={status.get('user')}",
    )


async def run(base: str, out: str) -> int:
    rec = Recorder()
    summary: dict = {"base": base, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}
    created_profile_id = ""
    kept_profile_id = ""

    async with httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(30.0, read=180.0)) as client:
        # 1. /status 扩展 user + 版本
        status = (await client.get("/status")).json().get("data", {})
        version_ok = tuple(
            int(part) for part in str(status.get("version", "0")).split(".")[:3]
        ) >= (1, 2, 0)
        rec.check(
            "GET /status 版本 >= 1.2.0 且含 user 简要信息（DoD ③ / D7）",
            version_ok
            and all(k in (status.get("user") or {}) for k in ("name", "avatar", "nickname")),
            f"version={status.get('version')} user={status.get('user')}",
        )

        # 2. 用户档案读取
        user = (await client.get("/user/profile")).json()
        u = user.get("data", {})
        rec.check(
            "GET /user/profile 六字段齐全且 age 自动推导（D7）",
            user.get("code") == 0
            and all(k in u for k in ("name", "nickname", "gender", "avatar", "birthday", "signature"))
            and "age" in u and u.get("gender") in ("女", "男", "保密"),
            f"name={u.get('name')} gender={u.get('gender')} age={u.get('age')}",
        )

        # 3. 生日校验（用户档案）
        bad_format = (await client.put("/user/profile", json={"birthday": "2020-13-01"})).json()
        future = (await client.put("/user/profile", json={"birthday": "2999-01-01"})).json()
        empty_name = (await client.put("/user/profile", json={"name": ""})).json()
        no_field = (await client.put("/user/profile", json={})).json()
        rec.check(
            "用户生日格式 / 未来日期 / 空名称 / 空字段均返回 1002",
            all(r.get("code") == 1002 for r in (bad_format, future, empty_name, no_field)),
            f"format={bad_format.get('code')} future={future.get('code')} "
            f"name={empty_name.get('code')} empty={no_field.get('code')}",
        )

        # 4. 用户档案全字段保存
        saved = (await client.put("/user/profile", json={
            "name": "小明", "nickname": "阿明", "gender": "男", "avatar": "🐻",
            "birthday": "1996-08-20", "signature": "本地优先",
        })).json().get("data", {})
        rec.check(
            "PUT /user/profile 六字段保存并回读（DoD ④）",
            saved.get("name") == "小明" and saved.get("nickname") == "阿明"
            and saved.get("gender") == "男" and saved.get("avatar") == "🐻"
            and saved.get("birthday") == "1996-08-20" and saved.get("signature") == "本地优先"
            and saved.get("age") == expected_age("1996-08-20"),
            f"name={saved.get('name')} age={saved.get('age')}",
        )
        status2 = (await client.get("/status")).json().get("data", {})
        rec.check(
            "保存后 /status.user 即时反映用户头像与昵称",
            (status2.get("user") or {}).get("avatar") == "🐻"
            and (status2.get("user") or {}).get("nickname") == "阿明",
            f"user={status2.get('user')}",
        )

        # 5. 昵称编译进 system_prompt；清空后不写入
        default_id = (status2.get("default_profile") or {}).get("id")
        default_detail = (await client.get(f"/profiles/{default_id}")).json().get("data", {})
        rec.check(
            "用户昵称编译进伴侣 system_prompt（D7 / DoD ⑤）",
            "昵称是「阿明」" in (default_detail.get("system_prompt") or ""),
            f"prompt_len={len(default_detail.get('system_prompt') or '')}",
        )
        rec.check(
            "伴侣档案不再返回 my_nickname 且含 birthday / age（D7 / D8）",
            "my_nickname" not in default_detail and "birthday" in default_detail and "age" in default_detail,
            f"birthday={default_detail.get('birthday')} age={default_detail.get('age')}",
        )
        await client.put("/user/profile", json={"nickname": ""})
        cleared = (await client.get(f"/profiles/{default_id}")).json().get("data", {})
        rec.check(
            "昵称为空时 system_prompt 不写入昵称句（D7）",
            "昵称是" not in (cleared.get("system_prompt") or ""),
            f"has_call_me={'称呼用户为' in (cleared.get('system_prompt') or '')}",
        )

        # 6. profiles.my_nickname 弃用：写入被忽略（仅含该字段的载荷视为无可更新字段 → 1002）、不编译
        ignored = (await client.put(f"/profiles/{default_id}", json={"my_nickname": "不该出现"})).json()
        with_other = (await client.put(f"/profiles/{default_id}", json={"my_nickname": "不该出现", "alias": "小伴"})).json()
        rec.check(
            "PUT /profiles 的 my_nickname 被忽略（列弃用，不读不写不编译）",
            ignored.get("code") == 1002 and with_other.get("code") == 0
            and "不该出现" not in json.dumps(with_other.get("data") or {}, ensure_ascii=False),
            f"only_field={ignored.get('code')} with_other={with_other.get('code')}",
        )

        # 7. 会话与伴侣一对一：新建伴侣 → 两次 create
        created = (await client.post("/profiles", json={
            "name": "小满", "avatar": "🌸", "birthday": "2000-05-20",
        })).json().get("data", {})
        created_profile_id = created.get("id", "")
        rec.check(
            "POST /profiles 带 birthday 且自动推导 age（D8 / DoD ⑤）",
            bool(created_profile_id) and created.get("birthday") == "2000-05-20"
            and created.get("age") == expected_age("2000-05-20"),
            f"id={created_profile_id} birthday={created.get('birthday')} age={created.get('age')}",
        )
        first = (await client.post("/session/create", json={"profile_id": created_profile_id})).json()
        second = (await client.post("/session/create", json={"profile_id": created_profile_id})).json()
        rec.check(
            "同伴侣重复发起返回同一会话且 reused=true（DoD ② / D9）",
            first.get("data", {}).get("reused") is False
            and second.get("data", {}).get("session_id") == first.get("data", {}).get("session_id")
            and second.get("data", {}).get("reused") is True,
            f"first={first.get('data', {}).get('session_id')} reused={second.get('data', {}).get('reused')}",
        )
        implicit = (await client.post("/session/create", json={})).json()
        implicit2 = (await client.post("/session/create", json={})).json()
        # 干净库首次隐式创建 reused=false，第二次复用 reused=true；重启后已有会话则两次均 true
        rec.check(
            "不传 profile_id 按默认伴侣同样幂等（D9）",
            implicit.get("data", {}).get("profile_id") == default_id
            and implicit2.get("data", {}).get("profile_id") == default_id
            and implicit2.get("data", {}).get("session_id") == implicit.get("data", {}).get("session_id")
            and implicit2.get("data", {}).get("reused") is True,
            f"profile={implicit.get('data', {}).get('profile_id')} reused={implicit.get('data', {}).get('reused')}/{implicit2.get('data', {}).get('reused')}",
        )
        sessions = (await client.get("/sessions")).json().get("data", {}).get("sessions", [])
        counts: dict[str, int] = {}
        for item in sessions:
            counts[item.get("profile_id") or ""] = counts.get(item.get("profile_id") or "", 0) + 1
        rec.check(
            "会话列表每伴侣恒 1 条（DoD ②）",
            all(count <= 1 for count in counts.values()) and counts.get(created_profile_id) == 1,
            f"sessions={len(sessions)} counts={counts}",
        )

        # 8. 伴侣生日校验
        bad = (await client.put(f"/profiles/{created_profile_id}", json={"birthday": "2001-02-30"})).json()
        fut = (await client.put(f"/profiles/{created_profile_id}", json={"birthday": "2999-01-01"})).json()
        cleared_bd = (await client.put(f"/profiles/{created_profile_id}", json={"birthday": ""})).json().get("data", {})
        rec.check(
            "伴侣生日非法格式 / 未来日期返回 1002，清空后 age=null（D8）",
            bad.get("code") == 1002 and fut.get("code") == 1002
            and cleared_bd.get("birthday") == "" and cleared_bd.get("age") is None,
            f"bad={bad.get('code')} future={fut.get('code')} age={cleared_bd.get('age')}",
        )
        await client.put(f"/profiles/{created_profile_id}", json={"birthday": "2000-05-20"})

        # 9. V1.0 兼容：显式 persona 不额外建会话
        compat = (await client.post("/session/create", json={"persona_id": "witty"})).json()
        compat_hist = (await client.get(
            f"/session/{compat.get('data', {}).get('session_id')}/history"
        )).json().get("data", {})
        rec.check(
            "V1.0 显式 persona 路径复用默认伴侣会话并应用人设（D9 / 只增不改）",
            compat.get("data", {}).get("reused") is True
            and compat.get("data", {}).get("profile_id") == default_id
            and compat_hist.get("persona_id") == "witty",
            f"persona={compat_hist.get('persona_id')} reused={compat.get('data', {}).get('reused')}",
        )

        # 10. 删除伴侣：会话与聊天记录一并删除（2026-11-30 口径，不再并入默认伴侣）
        await client.post("/chat", json={"session_id": first.get("data", {}).get("session_id"), "message": "并入前的一条消息"})
        default_sessions_before = [s for s in sessions if s.get("profile_id") == default_id]
        default_session_id = default_sessions_before[0]["id"] if default_sessions_before else ""
        before_count = len((await client.get(f"/session/{default_session_id}/history")).json().get("data", {}).get("messages", [])) if default_session_id else 0
        deleted = (await client.delete(f"/profiles/{created_profile_id}")).json()
        del_data = deleted.get("data", {})
        after_messages = (await client.get(f"/session/{default_session_id}/history")).json().get("data", {}).get("messages", []) if default_session_id else []
        sessions_after = (await client.get("/sessions")).json().get("data", {}).get("sessions", [])
        old_session = (await client.get(f"/session/{first.get('data', {}).get('session_id')}/history")).json()
        rec.check(
            "删除伴侣后其会话消失且每伴侣仍恒 1 条（2026-11-30 口径）",
            deleted.get("code") == 0
            and del_data.get("merged_into") is None
            and del_data.get("deleted_sessions", 0) >= 1
            and not any(s.get("profile_id") == created_profile_id for s in sessions_after)
            and old_session.get("code") == 1004,
            f"deleted_sessions={del_data.get('deleted_sessions')} deleted_messages={del_data.get('deleted_messages')} old_code={old_session.get('code')}",
        )
        rec.check(
            "被删伴侣消息不进入默认伴侣会话（消息随会话删除）",
            len(after_messages) == before_count
            and not any("并入前的一条消息" in m.get("content", "") for m in after_messages),
            f"before={before_count} after={len(after_messages)}",
        )
        pairs_ok = len(after_messages) % 2 == 0 and all(
            after_messages[i]["role"] == "user" and after_messages[i + 1]["role"] == "assistant"
            for i in range(0, len(after_messages), 2)
        )
        rec.check("默认伴侣历史 user/assistant 仍成对", pairs_ok, f"messages={len(after_messages)}")

        birthday = "1990-03-15"
        await client.put(f"/profiles/{default_id}", json={"birthday": birthday})

        # 11. 复原用户昵称供重启验证
        await client.put("/user/profile", json={"nickname": "阿明"})
        kept_profile_id = default_id

    summary["results"] = rec.items
    summary["passed"] = rec.passed
    summary["total"] = rec.total
    summary["all_pass"] = rec.passed == rec.total
    summary["sample_profile_id"] = kept_profile_id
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
    parser.add_argument("--verify-migration", default="")
    args = parser.parse_args()

    rec = Recorder()
    if args.verify_restart or args.verify_migration:
        async with httpx.AsyncClient(base_url=args.base, timeout=30.0) as client:
            if args.verify_migration:
                await verify_migration(client, args.verify_migration, rec)
            if args.verify_restart:
                await verify_restart(client, args.verify_restart, rec)
        print(json.dumps({"passed": rec.passed, "total": rec.total}, ensure_ascii=False))
        return 0 if rec.passed == rec.total else 1
    return await run(args.base, args.out)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
