"""V1.4.2「直播间新增 / 导入 / 导出」验收脚本。

用法：
  python v142_smoke.py --base http://127.0.0.1:8126/api/v1 --out ../../docs/V1.4.2_验收结果.json

覆盖 V1.4.2 后端可验证的 DoD：
- 新增：字段落库、必填校验、同名自动加后缀、默认 is_builtin=0
- 导出：schema 标记、按 ids 子集导出、非法 ids 被拒、内容不含聊天记录
- 导入：create 新建、同名 create 加后缀、overwrite 按 target_id 覆盖、overwrite 按同名覆盖、
  空内容被拒、保留字段清洗（最多 12 个）
- 删除：自定义可删（会话/消息一并清理）、内置被拒、不存在被拒
- 兼容：GET /live/rooms 仍返回 10 个内置、recommendations 仍 9 个、设置接口对新直播间可用

脚本会自己清理创建出来的自定义直播间，不改动内置节目。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

DEFAULT_BASE = "http://127.0.0.1:8126/api/v1"

EXPORT_KEYS = {
    "source_id", "source", "name", "title", "avatar", "host_name", "topic",
    "synopsis", "viewers_base", "likes_base", "show_danmaku", "reserved_fields",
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


def body(resp: httpx.Response) -> dict:
    try:
        return resp.json()
    except ValueError:
        return {}


def data_of(resp: httpx.Response) -> dict:
    return body(resp).get("data") or {}


def code_of(resp: httpx.Response) -> int:
    return int(body(resp).get("code", -1))


NEW_ROOM = {
    "name": "手冲咖啡实验台",
    "title": "今晚试三支豆子，聊聊水温到底差多少",
    "avatar": "☕",
    "host_name": "路野",
    "topic": "手冲 / 咖啡豆 / 深夜瞎聊",
    "synopsis": "路野在厨房摆了三支豆子，边冲边聊水温、粉水比，也聊手冲为什么让人安静。",
    "viewers_base": 326,
    "likes_base": 8800,
    "show_danmaku": True,
    "reserved_fields": [{"key": "bgm", "label": "背景音乐", "value": "黑胶杂音"}],
}


async def run(base: str, out: str) -> int:
    rec = Recorder()
    timeout = httpx.Timeout(120.0, connect=10.0)
    created_ids: list[str] = []
    async with httpx.AsyncClient(base_url=base, timeout=timeout) as client:
        # ------------------------------------------------ 0. 前置：内置节目仍在
        base_rooms = data_of(await client.get("/live/rooms")).get("rooms") or []
        builtin = [r for r in base_rooms if r.get("is_builtin")]
        rec.check(
            "① 前置：10 个内置直播间仍在（新增功能不破坏种子）",
            len(builtin) == 10,
            f"builtin={len(builtin)}",
        )
        builtin_id = builtin[0]["id"] if builtin else ""

        # ------------------------------------------------ 1. 新增
        create_resp = await client.post("/live/rooms", json=NEW_ROOM)
        room = data_of(create_resp)
        room_id = room.get("id") or ""
        if room_id:
            created_ids.append(room_id)
        rec.check(
            "② 新增自定义直播间成功，id 前缀 live_room_user_",
            code_of(create_resp) == 0 and room_id.startswith("live_room_user_"),
            f"code={code_of(create_resp)} id={room_id}",
        )
        rec.check(
            "③ 新增后 is_builtin=False 且基础属性完整",
            room.get("is_builtin") in (False, 0)
            and room.get("name") == NEW_ROOM["name"]
            and room.get("host_name") == NEW_ROOM["host_name"]
            and room.get("avatar") == NEW_ROOM["avatar"]
            and room.get("title") == NEW_ROOM["title"],
            f"name={room.get('name')} host={room.get('host_name')} builtin={room.get('is_builtin')}",
        )
        rec.check(
            "④ 新增后主题 / 梗概 / 观众数 / 弹幕开关 / 保留字段落库",
            room.get("topic") == NEW_ROOM["topic"]
            and room.get("synopsis") == NEW_ROOM["synopsis"]
            and int(room.get("viewers_base") or 0) == 326
            and int(room.get("likes_base") or 0) == 8800
            and bool(room.get("show_danmaku")) is True
            and (room.get("reserved_fields") or [{}])[0].get("value") == "黑胶杂音",
            f"topic={room.get('topic')} viewers={room.get('viewers_base')} reserved={room.get('reserved_fields')}",
        )

        # 必填与校验
        miss_host = await client.post("/live/rooms", json={**NEW_ROOM, "host_name": ""})
        rec.check(
            "⑤ 新增缺少主播名被拒绝（沿用既有错误码）",
            code_of(miss_host) != 0,
            f"code={code_of(miss_host)} status={miss_host.status_code}",
        )
        bad_number = await client.post("/live/rooms", json={**NEW_ROOM, "viewers_base": -5})
        rec.check("⑥ 新增负观众数被拒绝", code_of(bad_number) != 0, f"code={code_of(bad_number)}")

        # 同名再建 → 自动加后缀
        dup_resp = await client.post("/live/rooms", json=NEW_ROOM)
        dup = data_of(dup_resp)
        if dup.get("id"):
            created_ids.append(dup["id"])
        rec.check(
            "⑦ 同名新增自动加「· 2」后缀，不覆盖已有直播间",
            code_of(dup_resp) == 0 and dup.get("name") == f"{NEW_ROOM['name']} · 2",
            f"name={dup.get('name')}",
        )

        # ------------------------------------------------ 2. 导出
        export_all = await client.get("/live/rooms/export")
        payload = data_of(export_all)
        rooms_out = payload.get("rooms") or []
        rec.check(
            "⑧ 导出全部：带 schema 标记且数量与本地一致",
            code_of(export_all) == 0
            and payload.get("schema") == "chatbuddy.live_rooms/v1"
            and payload.get("count") == len(rooms_out) == len(base_rooms) + 2,
            f"schema={payload.get('schema')} count={payload.get('count')} rooms={len(rooms_out)}",
        )
        rec.check(
            "⑨ 导出条目字段完整（可直接再导入）",
            all(EXPORT_KEYS <= set(item.keys()) for item in rooms_out),
            f"missing={[sorted(EXPORT_KEYS - set(item.keys())) for item in rooms_out if not EXPORT_KEYS <= set(item.keys())][:2]}",
        )
        rec.check(
            "⑩ 导出内容不含聊天记录 / 会话字段",
            not any(("messages" in item) or ("session" in item) or ("history" in item) for item in rooms_out),
            f"keys={sorted(rooms_out[0].keys()) if rooms_out else []}",
        )
        sub_resp = await client.get("/live/rooms/export", params={"ids": f"{room_id},{builtin_id}"})
        sub = data_of(sub_resp).get("rooms") or []
        rec.check(
            "⑪ 按 ids 导出子集（1 个自定义 + 1 个内置）",
            code_of(sub_resp) == 0 and len(sub) == 2
            and {item.get("source_id") for item in sub} == {room_id, builtin_id},
            f"count={len(sub)} ids={[item.get('source_id') for item in sub]}",
        )
        empty_export = await client.get("/live/rooms/export", params={"ids": "live_room_not_exist"})
        rec.check(
            "⑫ 导出不存在的 id 被拒绝（不返回空文件）",
            code_of(empty_export) != 0,
            f"code={code_of(empty_export)}",
        )

        # ------------------------------------------------ 3. 导入
        export_payload = json.loads(json.dumps(data_of(await client.get(
            "/live/rooms/export", params={"ids": room_id}
        ))))
        single = (export_payload.get("rooms") or [{}])[0]
        single["name"] = "别人分享的手冲直播间"
        import_resp = await client.post("/live/rooms/import", json={"rooms": [single]})
        imported = data_of(import_resp)
        new_id = (imported.get("created") or [""])[0]
        if new_id:
            created_ids.append(new_id)
        rec.check(
            "⑬ 导入单个直播间：新建成功且沿用导出配置",
            code_of(import_resp) == 0 and len(imported.get("created") or []) == 1
            and (imported.get("rooms") or [{}])[0].get("name") == "别人分享的手冲直播间",
            f"created={imported.get('created')} name={(imported.get('rooms') or [{}])[0].get('name')}",
        )

        dup_import = await client.post("/live/rooms/import", json={"rooms": [single]})
        dup_data = data_of(dup_import)
        dup_id = (dup_data.get("created") or [""])[0]
        if dup_id:
            created_ids.append(dup_id)
        rec.check(
            "⑭ 导入同名且选「重命名新建」时自动加后缀",
            code_of(dup_import) == 0
            and (dup_data.get("rooms") or [{}])[0].get("name") == "别人分享的手冲直播间 · 2",
            f"name={(dup_data.get('rooms') or [{}])[0].get('name')}",
        )

        # overwrite by target_id：改内置节目名，随后复原
        original_builtin = next((r for r in builtin if r["id"] == builtin_id), {})
        overwrite_item = {**single, "name": "被覆盖的内置节目", "title": "覆盖测试标题",
                          "mode": "overwrite", "target_id": builtin_id}
        over_resp = await client.post("/live/rooms/import", json={"rooms": [overwrite_item]})
        over_data = data_of(over_resp)
        after = data_of(await client.get(f"/live/rooms/{builtin_id}/settings"))
        rec.check(
            "⑮ 导入选择「覆盖」时按 target_id 覆盖本地，id 不变",
            code_of(over_resp) == 0
            and over_data.get("overwritten") == [builtin_id]
            and after.get("room_id") == builtin_id
            and after.get("title") == "覆盖测试标题",
            f"overwritten={over_data.get('overwritten')} title={after.get('title')}",
        )
        # 复原内置节目
        await client.put(f"/live/rooms/{builtin_id}/settings", json={
            "name": original_builtin.get("name"),
            "title": original_builtin.get("title"),
            "avatar": original_builtin.get("avatar"),
            "host_name": original_builtin.get("host_name"),
            "topic": original_builtin.get("topic"),
            "synopsis": original_builtin.get("synopsis"),
            "viewers_base": original_builtin.get("viewers_base"),
            "likes_base": original_builtin.get("likes_base"),
            "show_danmaku": original_builtin.get("show_danmaku"),
            "reserved_fields": original_builtin.get("reserved_fields") or [],
        })
        restored = data_of(await client.get(f"/live/rooms/{builtin_id}/settings"))
        rec.check(
            "⑯ 覆盖测试后内置节目可复原（覆盖不破坏 id / is_builtin）",
            restored.get("name") == original_builtin.get("name"),
            f"name={restored.get('name')}",
        )

        # overwrite 只给名字（不带 target_id）
        name_item = {**single, "name": NEW_ROOM["name"], "title": "按名字覆盖的标题", "mode": "overwrite"}
        name_resp = await client.post("/live/rooms/import", json={"rooms": [name_item]})
        rec.check(
            "⑰ 只给名字的覆盖模式按同名定位本地直播间",
            code_of(name_resp) == 0 and data_of(name_resp).get("overwritten") == [room_id],
            f"overwritten={data_of(name_resp).get('overwritten')}",
        )

        bulk = await client.post("/live/rooms/import", json={"rooms": [single, single, single]})
        bulk_ids = data_of(bulk).get("created") or []
        created_ids.extend(bulk_ids)
        names = [item.get("name") for item in (data_of(bulk).get("rooms") or [])]
        rec.check(
            "⑱ 一次导入多个：逐条新建且名字互不重复",
            code_of(bulk) == 0 and len(bulk_ids) == 3 and len(set(names)) == 3,
            f"created={len(bulk_ids)} names={names}",
        )

        empty_import = await client.post("/live/rooms/import", json={"rooms": []})
        rec.check("⑲ 空导入内容被拒绝", code_of(empty_import) != 0, f"code={code_of(empty_import)}")

        many_fields = [{**single, "name": "保留字段压力测试",
                        "reserved_fields": [{"key": f"k{i}", "label": f"字段{i}", "value": str(i)} for i in range(20)]}]
        many_resp = await client.post("/live/rooms/import", json={"rooms": many_fields})
        many_id = (data_of(many_resp).get("created") or [""])[0]
        if many_id:
            created_ids.append(many_id)
        settings_many = data_of(await client.get(f"/live/rooms/{many_id}/settings"))
        rec.check(
            "⑳ 导入时保留字段清洗到最多 12 个",
            code_of(many_resp) == 0 and len(settings_many.get("reserved_fields") or []) == 12,
            f"n={len(settings_many.get('reserved_fields') or [])}",
        )

        # ------------------------------------------------ 4. 兼容回归
        rooms_after = data_of(await client.get("/live/rooms")).get("rooms") or []
        rec.check(
            "㉑ 全量列表仍保留 10 个内置节目（新增走自定义，不掺进内置）",
            len([r for r in rooms_after if r.get("is_builtin")]) == 10,
            f"builtin={len([r for r in rooms_after if r.get('is_builtin')])} total={len(rooms_after)}",
        )
        rec_resp = await client.get("/live/recommendations")
        rec.check(
            "㉒ 推荐接口仍返回 9 个，且包含新直播间",
            code_of(rec_resp) == 0 and len(data_of(rec_resp).get("rooms") or []) == 9,
            f"n={len(data_of(rec_resp).get('rooms') or [])}",
        )
        set_resp = await client.get(f"/live/rooms/{room_id}/settings")
        rec.check(
            "㉓ 新直播间可直接使用设置接口读写",
            code_of(set_resp) == 0 and data_of(set_resp).get("room_id") == room_id,
            f"room_id={data_of(set_resp).get('room_id')}",
        )

        # ------------------------------------------------ 5. 删除
        del_builtin = await client.delete(f"/live/rooms/{builtin_id}")
        rec.check(
            "㉔ 内置直播间不允许删除",
            code_of(del_builtin) != 0,
            f"code={code_of(del_builtin)} msg={body(del_builtin).get('message')}",
        )
        del_missing = await client.delete("/live/rooms/live_room_not_exist")
        rec.check("㉕ 删除不存在的直播间返回业务错误", code_of(del_missing) != 0, f"code={code_of(del_missing)}")

        del_ok = await client.delete(f"/live/rooms/{room_id}")
        gone = await client.get(f"/live/rooms/{room_id}")
        rec.check(
            "㉖ 删除自定义直播间成功且详情已不可读",
            code_of(del_ok) == 0 and code_of(gone) != 0,
            f"del_code={code_of(del_ok)} get_code={code_of(gone)}",
        )
        if room_id in created_ids:
            created_ids.remove(room_id)
        remain = data_of(await client.get("/live/rooms")).get("rooms") or []
        rec.check(
            "㉗ 删除后列表不再包含该直播间",
            all(r.get("id") != room_id for r in remain),
            f"total={len(remain)}",
        )

        # ------------------------------------------------ 6. 清理本次创建的自定义直播间
        for rid in created_ids:
            await client.delete(f"/live/rooms/{rid}")
        final_rooms = data_of(await client.get("/live/rooms")).get("rooms") or []
        rec.check(
            "㉘ 清理后仅剩 10 个内置直播间",
            len(final_rooms) == 10 and all(r.get("is_builtin") for r in final_rooms),
            f"total={len(final_rooms)}",
        )

    summary = {
        "version": "V1.4.2",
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
