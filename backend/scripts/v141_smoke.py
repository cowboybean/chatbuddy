"""V1.4.1「直播升级」验收脚本（T1.55，配合 m1/v11/v12/v14_smoke.py 使用）。

用法：
  python v141_smoke.py --base http://127.0.0.1:8123/api/v1 --out ../../docs/V1.4.1_验收结果.json

覆盖 V1.4.1 后端可验证的 DoD：
- 10 个内置直播间（原「深夜电台」保留为 sort=1，主播不重复，新字段 synopsis / show_danmaku 就位）
- 推荐接口：每次 3 个、同批不重复、换一批排除上一批、count 边界、batch_id 每次不同
- GET /live/rooms 全量列表保持兼容（v14_smoke 依赖）
- 直播间设置读 / 部分写 / 全字段写 / 校验拒绝 / 旧载荷兼容
- 保留字段仍是每轮第 5 项（设置页改动不影响 5 项结构）
- 既有接口 /status /profiles 不受影响

前端界面（设置页、3 张推荐卡片、换一批、390x844）另由 CDP 截图补充。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

DEFAULT_BASE = "http://127.0.0.1:8123/api/v1"

SETTING_KEYS = (
    "room_id", "name", "title", "avatar", "host_name", "topic",
    "synopsis", "viewers_base", "likes_base", "show_danmaku", "reserved_fields",
)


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


async def run(base: str, out: str) -> int:
    rec = Recorder()
    timeout = httpx.Timeout(120.0, connect=10.0)
    async with httpx.AsyncClient(base_url=base, timeout=timeout) as client:
        # ------------------------------------------------ 1. 10 个内置直播间
        rooms_resp = await client.get("/live/rooms")
        rooms = data_of(rooms_resp).get("rooms") or []
        builtin = [r for r in rooms if r.get("is_builtin")]
        rec.check(
            "① 内置直播间扩到 10 个（V1.4.1）",
            code_of(rooms_resp) == 0 and len(builtin) == 10,
            f"builtin={len(builtin)} names={[r.get('name') for r in builtin]}",
        )
        rec.check(
            "② 内置直播间 sort 为 1~10 且 id 唯一",
            [r.get("sort") for r in builtin] == list(range(1, 11))
            and len({r.get("id") for r in builtin}) == 10,
            f"sorts={[r.get('sort') for r in builtin]}",
        )
        hosts = [r.get("host_preset_id") for r in builtin]
        rec.check(
            "③ 10 个主播取自预置库且互不重复",
            all(hosts) and len(set(hosts)) == 10,
            f"hosts={hosts}",
        )
        rec.check(
            "④ 每个直播间都有主题与内容梗概",
            all((r.get("topic") or "").strip() and (r.get("synopsis") or "").strip() for r in builtin),
            f"empty_synopsis={[r.get('name') for r in builtin if not (r.get('synopsis') or '').strip()]}",
        )
        rec.check(
            "⑤ 卡片刻度字段（viewers/likes）+ 弹幕开关就位",
            all(isinstance(r.get("viewers"), int) and isinstance(r.get("likes"), int)
                and isinstance(r.get("show_danmaku"), bool) for r in builtin),
            f"sample={ {k: builtin[0].get(k) for k in ('viewers', 'likes', 'show_danmaku')} if builtin else {}}",
        )

        suwan = next((r for r in builtin if r.get("id") == "live_room_builtin_suwan"), {})
        rec.check(
            "⑥ 原「深夜电台」保留为 sort=1、主播仍为苏晚 pc_02",
            suwan.get("name") == "深夜电台" and suwan.get("sort") == 1
            and suwan.get("host_preset_id") == "pc_02" and suwan.get("host_name") == "苏晚",
            f"name={suwan.get('name')} sort={suwan.get('sort')} host={suwan.get('host_name')}",
        )

        # ------------------------------------------------ 2. 推荐接口
        rec_resp = await client.get("/live/recommendations", params={"count": 3})
        rec_data = data_of(rec_resp)
        batch1 = rec_data.get("rooms") or []
        rec.check(
            "⑦ 推荐接口默认返回 3 个直播间",
            code_of(rec_resp) == 0 and len(batch1) == 3 and rec_data.get("total") == 3,
            f"n={len(batch1)} ids={[r.get('id') for r in batch1]}",
        )
        rec.check(
            "⑧ 同一批内不重复",
            len({r.get("id") for r in batch1}) == len(batch1),
            f"ids={[r.get('id') for r in batch1]}",
        )
        rec.check(
            "⑨ 推荐卡片字段与全量列表一致（可直接渲染）",
            all(all(r.get(k) for k in ("id", "name", "title", "avatar", "host_name"))
                and isinstance(r.get("viewers"), int) for r in batch1),
            f"fields={sorted(batch1[0].keys()) if batch1 else []}",
        )

        exclude = ",".join(str(r.get("id")) for r in batch1)
        rec2_resp = await client.get("/live/recommendations", params={"count": 3, "exclude": exclude})
        batch2 = data_of(rec2_resp).get("rooms") or []
        rec.check(
            "⑩ 换一批（exclude 上一批）不与上一批重复",
            code_of(rec2_resp) == 0 and len(batch2) == 3
            and not ({r.get("id") for r in batch2} & {r.get("id") for r in batch1}),
            f"batch1={[r.get('id') for r in batch1]} batch2={[r.get('id') for r in batch2]}",
        )
        rec.check(
            "⑪ batch_id 每次生成且不同（前端据此刷新）",
            bool(rec_data.get("batch_id")) and bool(data_of(rec2_resp).get("batch_id"))
            and rec_data.get("batch_id") != data_of(rec2_resp).get("batch_id"),
            f"b1={rec_data.get('batch_id')} b2={data_of(rec2_resp).get('batch_id')}",
        )

        full_resp = await client.get("/live/recommendations", params={"count": 10})
        full = data_of(full_resp).get("rooms") or []
        rec.check(
            "⑫ count=10 时按池上限返回且不重复",
            code_of(full_resp) == 0 and len(full) == min(10, len(builtin))
            and len({r.get("id") for r in full}) == len(full),
            f"n={len(full)}",
        )
        over = await client.get("/live/recommendations", params={"count": 11})
        rec.check(
            "⑬ count 越界被参数校验拒绝（不新增错误码）",
            code_of(over) != 0,
            f"code={code_of(over)} status={over.status_code}",
        )
        wrong_exclude = await client.get(
            "/live/recommendations", params={"count": 3, "exclude": "live_room_not_exist"}
        )
        rec.check(
            "⑭ exclude 含不存在 id 时忽略并正常返回",
            code_of(wrong_exclude) == 0 and len(data_of(wrong_exclude).get("rooms") or []) == 3,
            f"code={code_of(wrong_exclude)}",
        )

        # ------------------------------------------------ 3. 设置读取
        room_id = suwan.get("id") or ""
        st_resp = await client.get(f"/live/rooms/{room_id}/settings")
        st = data_of(st_resp)
        rec.check(
            "⑮ 设置读取返回全部设置字段",
            code_of(st_resp) == 0 and all(k in st for k in SETTING_KEYS),
            f"keys={sorted(st.keys())}",
        )
        origin = dict(st)

        # ------------------------------------------------ 4. 部分更新
        part = await client.put(
            f"/live/rooms/{room_id}/settings", json={"title": "苏晚 · 今晚只聊一件事"}
        )
        part_data = data_of(part)
        rec.check(
            "⑯ 部分更新只改目标字段，其余保持不变",
            code_of(part) == 0 and part_data.get("title") == "苏晚 · 今晚只聊一件事"
            and part_data.get("name") == origin.get("name")
            and part_data.get("synopsis") == origin.get("synopsis")
            and part_data.get("viewers_base") == origin.get("viewers_base"),
            f"title={part_data.get('title')} name={part_data.get('name')}",
        )

        # ------------------------------------------------ 5. 全字段更新
        payload = {
            "name": origin.get("name"),
            "title": "苏晚 · 今晚只聊一件事",
            "topic": "深夜电台 / 听众来信 / 慢聊",
            "avatar": origin.get("avatar"),
            "host_name": origin.get("host_name"),
            "synopsis": "苏晚把灯光调暗，读三封听众来信，中间留很长时间的空白。",
            "viewers_base": 1500,
            "likes_base": 52000,
            "show_danmaku": False,
            "reserved_fields": [{"key": "mood", "label": "今日氛围", "value": "安静、微醺"}],
        }
        full_put = await client.put(f"/live/rooms/{room_id}/settings", json=payload)
        full_data = data_of(full_put)
        rec.check(
            "⑰ 全字段保存并可回读（含梗概与弹幕开关）",
            code_of(full_put) == 0
            and full_data.get("viewers_base") == 1500 and full_data.get("likes_base") == 52000
            and full_data.get("show_danmaku") is False
            and full_data.get("synopsis") == payload["synopsis"]
            and (full_data.get("reserved_fields") or []) == payload["reserved_fields"],
            f"viewers={full_data.get('viewers_base')} danmaku={full_data.get('show_danmaku')}",
        )
        detail = data_of(await client.get(f"/live/rooms/{room_id}"))
        rec.check(
            "⑱ 保存后详情页与列表同步生效（设置不再只写弹层）",
            detail.get("title") == "苏晚 · 今晚只聊一件事"
            and detail.get("show_danmaku") is False
            and (detail.get("reserved_fields") or [{}])[0].get("label") == "今日氛围",
            f"title={detail.get('title')} danmaku={detail.get('show_danmaku')}",
        )

        # ------------------------------------------------ 6. 校验拒绝
        bad_name = await client.put(f"/live/rooms/{room_id}/settings", json={"name": "   "})
        rec.check("⑲ 空名称被拒绝", code_of(bad_name) != 0, f"code={code_of(bad_name)}")
        bad_base = await client.put(f"/live/rooms/{room_id}/settings", json={"viewers_base": -1})
        rec.check("⑳ 负观众数被拒绝", code_of(bad_base) != 0, f"code={code_of(bad_base)}")
        bad_reserved = await client.put(
            f"/live/rooms/{room_id}/settings", json={"reserved_fields": "not-a-list"}
        )
        rec.check(
            "㉑ reserved_fields 非数组被拒绝（沿用 1002 参数错误）",
            code_of(bad_reserved) != 0,
            f"code={code_of(bad_reserved)}",
        )
        miss = await client.get("/live/rooms/live_room_not_exist/settings")
        rec.check(
            "㉒ 不存在直播间的设置返回业务错误（1004）",
            code_of(miss) != 0,
            f"code={code_of(miss)}",
        )

        # ------------------------------------------------ 7. 旧载荷兼容
        legacy = await client.put(
            f"/live/rooms/{room_id}/settings",
            json={"reserved_fields": [{"key": "bgm", "label": "背景音乐", "value": "雨声"}]},
        )
        legacy_data = data_of(legacy)
        rec.check(
            "㉓ 仅传 reserved_fields 的旧载荷仍可用且不动其它字段",
            code_of(legacy) == 0
            and (legacy_data.get("reserved_fields") or [])[0].get("label") == "背景音乐"
            and legacy_data.get("title") == "苏晚 · 今晚只聊一件事"
            and legacy_data.get("viewers_base") == 1500,
            f"reserved={legacy_data.get('reserved_fields')}",
        )

        # ------------------------------------------------ 8. 5 项结构不回退
        enter_resp = await client.post(f"/live/rooms/{room_id}/enter", json={"mode": "new"})
        enter = data_of(enter_resp)
        sid = (enter.get("session") or {}).get("id") or ""
        opening = (enter.get("messages") or [{}])[0]
        payload_of_msg = opening.get("payload") or {}
        rec.check(
            "㉔ 设置改动后每轮仍固定 5 项结构化内容",
            code_of(enter_resp) == 0 and sid
            and all(k in payload_of_msg for k in ("room_info", "scene", "speech", "danmaku", "reserved"))
            and bool(payload_of_msg.get("speech")),
            f"keys={sorted(payload_of_msg.keys())}",
        )
        reserved_out = payload_of_msg.get("reserved") or []
        rec.check(
            "㉕ 保留字段仍是每轮第 5 项（设置页数据贯通到生成）",
            any(f.get("label") == "背景音乐" and f.get("value") == "雨声" for f in reserved_out),
            f"reserved={reserved_out}",
        )
        if sid:
            await client.post(f"/live/rooms/{room_id}/leave", json={"session_id": sid})

        # 还原设置，避免污染本地库
        await client.put(f"/live/rooms/{room_id}/settings", json={
            "name": origin.get("name"),
            "title": origin.get("title"),
            "topic": origin.get("topic"),
            "avatar": origin.get("avatar"),
            "host_name": origin.get("host_name"),
            "synopsis": origin.get("synopsis"),
            "viewers_base": origin.get("viewers_base"),
            "likes_base": origin.get("likes_base"),
            "show_danmaku": origin.get("show_danmaku"),
            "reserved_fields": origin.get("reserved_fields") or [],
        })

        # ------------------------------------------------ 9. 既有接口
        status_resp = await client.get("/status")
        profiles_resp = await client.get("/profiles")
        cfg_resp = await client.get("/live/config")
        rec.check(
            "㉖ 既有接口 /status /profiles /live/config 不受影响",
            code_of(status_resp) == 0 and code_of(profiles_resp) == 0
            and code_of(cfg_resp) == 0
            and data_of(status_resp).get("version") == "1.3.1",
            f"version={data_of(status_resp).get('version')} window={data_of(cfg_resp).get('window_seconds')}",
        )

    summary = {
        "version": "V1.4.1",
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
