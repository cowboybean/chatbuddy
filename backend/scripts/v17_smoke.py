"""V1.7 验收脚本（T1.80 / D43~D50），配合既有七套 smoke 使用。

用法：
  python v17_smoke.py --out ../../docs/V1.7_验收结果.json
  python v17_smoke.py --skip-http          # 只跑本地格式 / 引擎 / 状态机用例

覆盖范围（DoD 1~5、7、8 的可自动化部分）：
- migrate_v17 幂等（18 表）、内置《雨夜来信》种子完整性与引用一致性
- chatbuddy.script/v1 校验：schema / 必填 / 数量 / 长度 / 引用完整性 / 大小上限
- 导出只含定义；导入 create / overwrite / 内置不可覆盖
- parse_script_round_payload 四级兜底、A/B 恒 2 项、stage_advance 归一
- 阶段状态机不越级 / 超轮次收敛 / 线索过滤 / 结局判定
- enter(new/resume)、A/B/C trigger 落库、leave、锁与错误码沿用
- V1.7.1：剧本 system 设定（启用 / 称呼 / 功能 / 限制 / 补充设定）清洗与往返、
  括号系统问法识别（含自定义称呼）、answer_system 不推进剧情、
  enabled=false 拒绝、/round 括号问法自动转接、13 个 /script/* 接口闭环
- HTTP：/status version=1.7.1 与 script_enabled、13 个 /script/* 接口闭环
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.database import EXPECTED_TABLES, Database  # noqa: E402
from app.script.format import (  # noqa: E402
    SCRIPT_EXPORT_SCHEMA,
    clean_script_definition,
    content_of,
    default_system_config,
    definition_from_row,
    export_payload,
    normalize_system_config,
    parse_import_payload,
    script_columns,
)
from app.script.seeds import BUILTIN_SCRIPT, BUILTIN_SCRIPT_ID  # noqa: E402
from app.script.service import (  # noqa: E402
    ScriptService,
    _bracket_stage_directions,
    _looks_like_json_noise,
    _normalize_avatar,
    _normalize_display_text,
    parse_script_round_payload,
    parse_system_question,
)
from app.state import TaskLock  # noqa: E402
from app.utils.exceptions import BadRequestError  # noqa: E402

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
    """按序返回文本；耗尽后用 default。不发起真实推理。"""

    def __init__(self, replies: list[str] | None = None, default: str = "雨还在下，屋里安静了一瞬。") -> None:
        self.replies = list(replies or [])
        self.default = default
        self.calls = 0

    @property
    def current_model(self) -> str:
        return "fake"

    async def chat(self, messages: list[dict[str, Any]], *, options: dict | None = None,
                   **_: Any) -> SimpleNamespace:
        self.calls += 1
        text = self.replies.pop(0) if self.replies else self.default
        return SimpleNamespace(content=text, usage={"eval_count": 1})


def _export_file(scripts: list[dict] | None = None) -> dict[str, Any]:
    return {
        "schema": SCRIPT_EXPORT_SCHEMA,
        "app": "chatbuddy",
        "exported_at": "2026-12-19T10:00:00",
        "scripts": scripts if scripts is not None else [json.loads(json.dumps(BUILTIN_SCRIPT))],
    }


def _parsed(**overrides: Any) -> dict[str, Any]:
    base = {
        "narration": "旁白", "dialogues": [], "options": [],
        "clue_updates": [], "stage_advance": "stay", "ending": {},
    }
    base.update(overrides)
    return base


def _session(stage_id: str = "s1", stage_round: int = 0, found: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": "s", "script_id": "x", "status": "active", "mode": "new",
        "current_stage_id": stage_id, "stage_round": stage_round, "round_count": 0,
        "clues_found": json.dumps(found or [], ensure_ascii=False), "flags": "{}",
        "ending_id": "", "last_round_at": None,
    }


def _expect_bad_request(fn, *args, **kwargs) -> bool:
    try:
        fn(*args, **kwargs)
    except BadRequestError:
        return True
    except Exception:  # noqa: BLE001
        return False
    return False


async def local_suite(rec: Recorder) -> None:
    db_path = Path(tempfile.gettempdir()) / "cb_v17_smoke.db"
    if db_path.exists():
        db_path.unlink()
    db = Database(db_path)
    await db.connect()
    await db.init_schema()
    await db.init_schema()  # 幂等：连续两次
    names = await db.table_names()
    rec.check("① migrate_v17 幂等建表（EXPECTED_TABLES 15 -> 18）",
              len(names) == 18 and len(EXPECTED_TABLES) == 18
              and {"script_scripts", "script_sessions", "script_messages"}.issubset(set(names)),
              f"tables={len(names)}")

    rows = await db.fetch_all("SELECT * FROM script_scripts")
    rec.check("② 内置剧本恰好 1 个且 id / is_builtin 正确",
              len(rows) == 1 and rows[0]["id"] == BUILTIN_SCRIPT_ID
              and rows[0]["is_builtin"] == 1,
              f"id={rows[0]['id']}")
    d = definition_from_row(rows[0])
    rec.check("③ 《雨夜来信》内容完整（5 角色 / 4 阶段 / 6 线索 / 3 结局）",
              len(d["roles"]) == 5 and len(d["stages"]) == 4
              and len(d["clues"]) == 6 and len(d["endings"]) == 3
              and len(d["opening"]) > 300 and "A/B" in d["gm_prompt"],
              f"opening={len(d['opening'])} gm={len(d['gm_prompt'])}")
    clue_map = {c["id"]: c["stage_id"] for c in d["clues"]}
    bidirectional = all(
        cid in clue_map and clue_map[cid] == s["id"]
        for s in d["stages"] for cid in s["clue_ids"]
    )
    rec.check("④ 阶段与线索双向引用一致", bidirectional,
              f"stage_clue_ids={[s['clue_ids'] for s in d['stages']]}")

    # ---- 格式校验 ----
    cleaned = clean_script_definition(BUILTIN_SCRIPT)
    rec.check("⑤ chatbuddy.script/v1 定义清洗通过且字段齐全",
              cleaned["title"] == "雨夜来信" and all(
                  k in cleaned for k in ("opening", "gm_prompt", "roles", "stages",
                                         "clues", "endings", "sort", "system")
              ) and cleaned["system"]["enabled"] is True,
              f"title={cleaned['title']} system={cleaned['system']['name']}")
    columns = script_columns(cleaned)
    back = definition_from_row({**rows[0], **columns})
    rec.check("⑥ 定义 <-> 数据库行往返一致（content 含定义六项 + V1.7.1 system 设定）",
              back["title"] == cleaned["title"] and back["stages"] == cleaned["stages"]
              and back["system"] == cleaned["system"]
              and set(json.loads(columns["content"]).keys()) ==
              {"opening", "gm_prompt", "roles", "stages", "clues", "endings", "system"},
              f"content_keys={sorted(json.loads(columns['content']).keys())}")

    items = parse_import_payload(_export_file())
    rec.check("⑦ 导入文件 schema 精确匹配并逐条返回策略",
              len(items) == 1 and items[0]["mode"] == "create"
              and items[0]["definition"]["title"] == "雨夜来信",
              f"count={len(items)}")
    bad_cases = [
        ("schema 不匹配", {**_export_file(), "schema": "chatbuddy.live_rooms/v1"}),
        ("缺标题", _export_file([{**BUILTIN_SCRIPT, "title": ""}])),
        ("缺 opening", _export_file([{**BUILTIN_SCRIPT, "opening": ""}])),
        ("缺 gm_prompt", _export_file([{**BUILTIN_SCRIPT, "gm_prompt": ""}])),
        ("阶段引用不存在线索", _export_file([{**BUILTIN_SCRIPT, "stages": [
            {**BUILTIN_SCRIPT["stages"][0], "clue_ids": ["c999"]}]}])),
        ("线索引用不存在阶段", _export_file([{**BUILTIN_SCRIPT, "clues": [
            {**BUILTIN_SCRIPT["clues"][0], "stage_id": "s999"}]}])),
        ("结局 condition 引用不存在 id", _export_file([{**BUILTIN_SCRIPT, "endings": [
            {**BUILTIN_SCRIPT["endings"][0], "condition": "命中 c999 时"}]}])),
    ]
    rejected = sum(_expect_bad_request(parse_import_payload, payload) for _, payload in bad_cases)
    rec.check("⑧ 导入校验拒绝 7 类非法输入（schema / 必填 / 引用完整性）",
              rejected == len(bad_cases), f"{rejected}/{len(bad_cases)}")
    too_big = _expect_bad_request(
        parse_import_payload, _export_file(), size_bytes=settings.SCRIPT_MAX_IMPORT_BYTES + 1
    )
    over_count = _expect_bad_request(
        clean_script_definition,
        {**BUILTIN_SCRIPT, "roles": BUILTIN_SCRIPT["roles"] * 3},
    )
    rec.check("⑨ 文件大小与数量上限生效", too_big and over_count,
              f"size={too_big} count={over_count}")

    exported = export_payload(rows)
    forbidden = {"id", "is_builtin", "created_at", "updated_at", "status", "session", "has_history"}
    rec.check("⑩ 导出只含定义（不含 id / 内置标记 / 时间戳 / 游玩记录）",
              exported["schema"] == SCRIPT_EXPORT_SCHEMA and exported["count"] == 1
              and not (forbidden & set(exported["scripts"][0])),
              f"keys={sorted(exported['scripts'][0].keys())}")

    # ---- 四级兜底解析 ----
    parse_cases = [
        (json.dumps({"narration": "雨", "dialogues": [{"speaker": "林砚秋", "avatar": "🎩", "content": "请进"}],
                     "options": [{"option_id": "a", "text": "追问信封"}, {"option_id": "b", "text": "看座钟"}],
                     "clue_updates": ["c1"], "stage_advance": "stay", "ending": {}}), "雨", 2),
        ('```json\n{"narration":"灯灭了"}\n```', "灯灭了", 0),
        ("【旁白】门开了。【对白】周叙白：别急。【选项】追问他；看窗外", "门开了。", 2),
        ("整段普通文本回复，没有任何结构", "整段普通文本回复，没有任何结构", 0),
    ]
    ok = True
    details = []
    for raw, expect_narration, _ in parse_cases:
        p = parse_script_round_payload(raw)
        ok &= p["narration"].startswith(expect_narration[:6]) and len(p["options"]) == 2
        details.append(p["narration"][:8])
    rec.check("⑪ 四级兜底解析（JSON / fenced / 中文标签 / 整段）", ok, ", ".join(details))
    p = parse_script_round_payload('{"narration":"x","stage_advance":"ending:e1","ending":{"id":"e1","title":"终","narration":"雨停了"}}')
    rec.check("⑫ A/B 恒 2 项且 option_id 为 a / b，结局块可解析",
              [o["option_id"] for o in p["options"]] == ["a", "b"]
              and all(o["text"] for o in p["options"]) and p["ending"].get("title") == "终",
              f"options={[o['option_id'] for o in p['options']]}")
    rec.check("⑬ 非法 stage_advance 归一为 stay",
              parse_script_round_payload('{"stage_advance":"jump:s4"}')["stage_advance"] == "stay")

    # ---- V1.7.0 补丁：截断 JSON 不得把语法字符当旁白 ----
    truncated_cases = [
        '{\n  "narration": "林砚秋用袖口擦掉门框上的雨水，声音低沉而克制：「雨夜里，有人的脚步是比雨声更轻的。」周叙',
        '{\n  "narration": "你走向壁炉旁的书',
        '```json\n{"narration": "灯灭了，',
        '{"narration": "雨", "options": [{"option_id": "a", "text": "追问信封"}',
    ]
    ok = True
    details = []
    for raw in truncated_cases:
        p = parse_script_round_payload(raw)
        bad = re.search(r'["\'](?:narration|options|text|option_id)["\']\s*:|\{|\}|```', p["narration"])
        ok &= bad is None and bool(p["narration"]) and len(p["options"]) == 2
        details.append(p["narration"][:12])
    rec.check("⑬bis 截断 JSON 兜底不泄漏语法字符且 A/B 恒 2 项", ok, ", ".join(details))

    # 历史消息读取时清洗已落库的脏 content / payload.narration
    svc_clean = ScriptService(db, FakeLLM(), TaskLock())
    dirty = '{\n  "narration": "林砚秋用袖口擦掉门框上的雨水'
    msg = await svc_clean._message_dict({
        "id": 1, "role": "narrator", "speaker": "旁白", "avatar": "",
        "content": dirty, "payload": json.dumps({"narration": dirty, "options": []}),
        "trigger": "enter", "stage_no": 1, "round_no": 1, "created_at": "",
    })
    rec.check("⑬ter 历史脏消息读取时清洗 JSON 前缀",
              not _looks_like_json_noise(msg["content"])
              and not _looks_like_json_noise(msg["payload"]["narration"]),
              f"content={msg['content'][:16]}")

    # ---- V1.7.0 补丁：标点规范 / 英文单引号删除 / 对白数组展开 ----
    bad_chars = re.compile(r"['\"`\[\]{}]")
    array_raw = (
        '{"narration":"雨声回荡。","dialogues":['
        '{"speaker":"林砚秋","content":["这封不是今晚邮差送的。","邮戳印着明天。"]},'
        '{"speaker":"周叙白","content":["你准备先看信封，还是先看登记簿？"]}],'
        '"options":[{"option_id":"a","text":"打开门房登记簿"},'
        '{"option_id":"b","text":"先问温窈昨夜行踪"}],'
        '"clue_updates":["c1"],"stage_advance":"stay","ending":{}}'
    )
    ap = parse_script_round_payload(array_raw)
    texts = [ap["narration"]] + [d["content"] for d in ap["dialogues"]] \
        + [o["text"] for o in ap["options"]]
    rec.check("⑬quater 对白数组展开成多条且全部字段无英文引号 / 列表字面量",
              len(ap["dialogues"]) == 3 and all(t and not bad_chars.search(t) for t in texts),
              f"dialogues={[d['content'] for d in ap['dialogues']]}")
    norm = _normalize_display_text("['他说：\'别开门\'，又说\"快走\"。。']")
    rec.check("⑬quin 列表字面量还原、全部引号删除与重复标点规范",
              norm == "他说：别开门，又说快走。"
              and _normalize_display_text("林砚秋说：「信是今晚的题眼。」")
              == "林砚秋说：信是今晚的题眼。"
              and _normalize_display_text('重点追问陈九关于“查雨”的细节及‘那封信’')
              == "重点追问陈九关于查雨的细节及那封信",
              f"norm={norm}")

    # 历史 payload 内的对白 / 选项同样按展示层规范清洗
    dirty_payload = {
        "narration": "雨声回荡。",
        "dialogues": [{"speaker": "林砚秋", "content": "['旧对白一', '旧对白二']"}],
        "options": [{"option_id": "a", "text": "['追问信封']"}],
        "ending": {"title": "['终局']", "narration": "雨停了。"},
    }
    msg2 = await svc_clean._message_dict({
        "id": 2, "role": "narrator", "speaker": "旁白", "avatar": "",
        "content": "['旧旁白']",
        "payload": json.dumps(dirty_payload, ensure_ascii=False),
        "trigger": "enter", "stage_no": 1, "round_no": 1, "created_at": "",
    })
    pl = msg2["payload"]
    rec.check("⑬sex 历史 payload 对白 / 选项 / 结局读取时无引号与字面量",
              not bad_chars.search(msg2["content"])
              and not bad_chars.search(pl["dialogues"][0]["content"])
              and not bad_chars.search(pl["options"][0]["text"])
              and not bad_chars.search(pl["ending"]["title"]),
              f"dialogue={pl['dialogues'][0]['content']!r}")

    # ---- V1.7.0 补丁：台词不带引号 / 动作表情内心描写用（）括起 ----
    all_quotes = re.compile(r"['\"`\[\]{}「」『』]")
    no_quote = _normalize_display_text("「登记簿上多了一个名字。」『别开门』")
    rec.check("⑬sept 台词全部引号符号删除且文字保留",
              no_quote == "登记簿上多了一个名字。别开门" and not all_quotes.search(no_quote),
              f"no_quote={no_quote}")
    bracketed = [
        _bracket_stage_directions(_normalize_display_text(x))
        for x in ("(低头，指尖摩挲袖口)沈家宅邸，向来是客人先到了才点灯。",
                  "*皱眉，压低声音*你先别急着下结论。",
                  "[低头]别开门。",
                  "（低头）别开门。",
                  "他微微低头，声音平稳：沈家宅邸，向来是客人先到了才点灯。")
    ]
    rec.check("⑬oct 动作 / 表情 / 内心描写统一用（）且已有括号不重复",
              all(b.startswith("（") and "）" in b and b.count("（") == 1
                  and not all_quotes.search(b) for b in bracketed),
              f"bracketed={bracketed}")
    mixed = parse_script_round_payload(
        '{"narration":"他微微低头，声音平稳：「沈家宅邸，向来是客人先到了才点灯。」",'
        '"dialogues":[{"speaker":"林砚秋","content":"「登记簿上多了一个名字。」"},'
        '{"speaker":"周叙白","content":"(看了一眼)「巧了，我口袋里这支笔。」"}],'
        '"options":[{"option_id":"a","text":"「打开门房登记簿」"}],'
        '"clue_updates":["c1"],"stage_advance":"stay","ending":{}}'
    )
    fields = [mixed["narration"]] + [x["content"] for x in mixed["dialogues"]] \
        + [o["text"] for o in mixed["options"]]
    rec.check("⑬nov 六项解析后台词无引号、描写带括号、A/B 恒 2 项",
              len(mixed["options"]) == 2 and all(not all_quotes.search(f) for f in fields)
              and mixed["narration"].startswith("（")
              and mixed["dialogues"][1]["content"].startswith("（"),
              f"narration={mixed['narration']}")

    # ---- V1.7.0 补丁：NPC 头像只显示 emoji，拒绝模型编造的路径 / 文件名 ----
    roles = BUILTIN_SCRIPT["roles"]
    avatar_raw = (
        '{"narration":"雨声回荡。","dialogues":['
        '{"speaker":"林砚秋","avatar":"/c/avata","content":"（低头）门房登记簿还在。"},'
        '{"speaker":"周叙白","avatar":"https://x/avatar.png","content":"我八点四十五到的。"},'
        '{"speaker":"温窈","avatar":"🌂","content":"我去过休息室。"}],'
        '"options":[{"option_id":"a","text":"取登记簿"},{"option_id":"b","text":"追问周叙白"}],'
        '"stage_advance":"stay","ending":{}}'
    )
    av = parse_script_round_payload(avatar_raw, roles)
    avatars = [d["avatar"] for d in av["dialogues"]]
    rec.check("⑬dec 非法 avatar 按角色表恢复自带 emoji，无路径 / URL / 文本",
              avatars == ["🎩", "🕯️", "🌂"]
              and all(not re.search(r"[A-Za-z0-9/\\._:]", a) for a in avatars),
              f"avatars={avatars}")
    hist = await svc_clean._message_dict({
        "id": 3, "role": "npc", "speaker": "林砚秋", "avatar": "/c/avata",
        "content": "（低头）门房登记簿还在。",
        "payload": json.dumps({"dialogues": [{"speaker": "林砚秋", "avatar": "/c/avata",
                                              "content": "（低头）门房登记簿还在。"}]},
                              ensure_ascii=False),
        "trigger": "enter", "stage_no": 1, "round_no": 1, "created_at": "",
    }, roles)
    rec.check("⑬undec 历史脏头像读取时恢复角色 emoji",
              hist["avatar"] == "🎩" and hist["payload"]["dialogues"][0]["avatar"] == "🎩",
              f"avatar={hist['avatar']}")
    rec.check("⑬duodec 未知说话人的脏头像兜底为 🎭",
              _normalize_avatar("/c/avata", roles, "陌生人") == "🎭")

    script_blob = json.dumps(BUILTIN_SCRIPT, ensure_ascii=False)
    rec.check("⑬dec 内置剧本《雨夜来信》正文无任何引号",
              not re.search(r"[「」『』]", script_blob),
              f"opening={BUILTIN_SCRIPT['opening'][:24]}")
    sysp = svc_clean._system_prompt(
        {"title": "雨夜来信", "genre": "悬疑", "player_role": "记录人"},
        content_of(rows[0]),
    )
    rec.check("⑬undec system prompt 约束台词无引号、描写用括号",
              "不加任何引号" in sysp and "中文全角括号（）" in sysp
              and "台词一律用中文引号" not in sysp)

    # ---- 状态机 ----
    svc = ScriptService(db, FakeLLM(), TaskLock())
    content = content_of(rows[0])
    state, _ = svc._state_machine(_parsed(), _session("s1", 1), content)
    rec.check("⑭ stay 不越级且阶段轮次递增",
              state["stage_advance"] == "stay" and state["current_stage_id"] == "s1"
              and state["stage_round"] == 2, f"stage={state['current_stage_id']}")
    state, _ = svc._state_machine(_parsed(stage_advance="next"), _session("s1", 2), content)
    rec.check("⑮ next 只推进到相邻的下一阶段",
              state["stage_advance"] == "next" and state["current_stage_id"] == "s2"
              and state["stage_round"] == 0, f"stage={state['current_stage_id']}")
    state, _ = svc._state_machine(
        _parsed(stage_advance="ending:e1"), _session("s1", 1), content
    )
    rec.check("⑯ 非最后阶段不允许直接落结局",
              state["stage_advance"] == "stay" and state["status"] == "active")
    state, forced = svc._state_machine(
        _parsed(stage_advance="ending:e1"), _session("s4", 3, ["c1", "c2", "c3", "c4"]), content
    )
    rec.check("⑰ 最后阶段命中 ending 返回结局块并置 finished",
              state["stage_advance"] == "ending:e1" and state["status"] == "finished"
              and state["ending_id"] == "e1" and state["ending"]["title"] == "雨停之前",
              f"ending={state['ending']['title']}")
    state, forced = svc._state_machine(_parsed(), _session("s1", 5), content)
    rec.check("⑱ 单阶段超 max_rounds 强制收敛到 next",
              state["stage_advance"] == "next" and forced == "max_rounds", f"forced={forced}")
    state, forced = svc._state_machine(_parsed(), _session("s4", 5, ["c1", "c2"]), content)
    rec.check("⑲ 最后阶段超轮次按线索量收敛到结局",
              state["status"] == "finished" and state["ending_id"] == "e3", f"ending={state['ending_id']}")
    state, _ = svc._state_machine(
        _parsed(clue_updates=["c1", "c3", "c999"]), _session("s1", 0, ["c1"]), content
    )
    rec.check("⑳ 线索过滤：只接受当前阶段且未发放的线索",
              state["clue_updates"] == [] and state["clues_found"] == ["c1"],
              f"updates={state['clue_updates']}")
    state, _ = svc._state_machine(_parsed(clue_updates=["c2"]), _session("s1", 0, ["c1"]), content)
    rec.check("㉑ 本阶段新线索并入 clues_found", state["clues_found"] == ["c1", "c2"])

    # ---- CRUD / 导入导出 ----
    created = await svc.create_script(BUILTIN_SCRIPT)
    rec.check("㉒ 新建自定义剧本同名自动加「· N」后缀",
              created["id"].startswith("script_user_") and created["title"] == "雨夜来信 · 2",
              f"title={created['title']}")
    imp = await svc.import_scripts({
        **_export_file([{**BUILTIN_SCRIPT, "title": "导入剧本"}]),
    })
    rec.check("㉓ 导入 create 生成新剧本", len(imp["created"]) == 1 and imp["total"] == 1,
              f"created={imp['created']}")
    imp2 = await svc.import_scripts(_export_file([{
        **BUILTIN_SCRIPT, "title": "导入剧本 · 2", "mode": "overwrite", "target_id": imp["created"][0],
    }]))
    rec.check("㉔ 导入 overwrite 覆盖目标且清其游玩记录",
              imp2["overwritten"] == imp["created"], f"overwritten={imp2['overwritten']}")
    imp3 = await svc.import_scripts(_export_file([{
        **BUILTIN_SCRIPT, "mode": "overwrite", "target_id": BUILTIN_SCRIPT_ID,
    }]))
    rec.check("㉕ 内置剧本不可覆盖（跳过而非报错）",
              len(imp3["skipped"]) == 1 and imp3["skipped"][0]["reason"] == "内置剧本不可覆盖",
              f"skipped={imp3['skipped']}")
    try:
        await svc.update_script(BUILTIN_SCRIPT_ID, BUILTIN_SCRIPT)
        builtin_edit = False
    except BadRequestError as exc:
        builtin_edit = exc.code == 1002
    try:
        await svc.delete_script(BUILTIN_SCRIPT_ID)
        builtin_delete = False
    except BadRequestError as exc:
        builtin_delete = exc.code == 1002
    rec.check("㉖ 内置剧本不可编辑 / 不可删除（沿用 1002）",
              bool(builtin_edit) and builtin_delete,
              f"edit={builtin_edit} delete={builtin_delete}")

    # ---- 游玩链路（mock 文本 -> 四级兜底 -> 完整 6 项） ----
    engine = ScriptService(db, FakeLLM(), TaskLock())
    entered = await engine.enter_script(BUILTIN_SCRIPT_ID, "new")
    roles = [m["role"] for m in entered["messages"]]
    first_payload = next((m["payload"] for m in entered["messages"]
                          if m["role"] == "narrator" and m["payload"]), {})
    rec.check("㉗ enter(new) 开场旁白 + 首轮 6 项结构 + A/B 选项",
              roles[0] == "narrator" and len(entered["messages"]) >= 2
              and set(["narration", "dialogues", "options", "clue_updates", "stage_advance", "ending"])
              .issubset(set(first_payload)) and len(first_payload["options"]) == 2,
              f"messages={len(entered['messages'])} options={len(first_payload.get('options', []))}")
    sid = entered["session"]["id"]
    r1 = await engine.submit_round(BUILTIN_SCRIPT_ID, sid, "option_a", "追问那封信的来处")
    r2 = await engine.submit_round(BUILTIN_SCRIPT_ID, sid, "option_b", "先去看座钟")
    r3 = await engine.submit_round(BUILTIN_SCRIPT_ID, sid, "free", "我想翻一下记录本")
    triggers = [m["trigger"] for m in r3["messages"] if m["role"] == "user"]
    rec.check("㉘ A/B/C 三种 trigger 正确落库（option_a / option_b / free）",
              triggers == ["option_a", "option_b", "free"], f"triggers={triggers}")
    rec.check("㉙ 用户消息与旁白轮成对落库，trigger 可回放",
              len(r3["messages"]) == 8
              and r3["messages"][-2]["role"] == "user"
              and r3["messages"][-1]["role"] == "narrator",
              f"messages={len(r3['messages'])}")
    rec.check("㉚ 每轮 payload 均含完整 6 项且 A/B 恒有内容",
              all(set(["narration", "dialogues", "options", "clue_updates", "stage_advance", "ending"])
                  .issubset(set(m["payload"]))
                  and len(m["payload"]["options"]) == 2
                  for m in r3["messages"] if m["role"] == "narrator" and m["payload"]))
    resumed = await engine.enter_script(BUILTIN_SCRIPT_ID, "resume")
    rec.check("㉛ enter(resume) 沿用会话与全部历史",
              resumed["mode"] == "resume" and resumed["session"]["id"] == sid
              and len(resumed["messages"]) == len(r3["messages"]),
              f"messages={len(resumed['messages'])}")
    left = await engine.leave_script(BUILTIN_SCRIPT_ID, sid)
    rec.check("㉜ leave 关闭会话但保留消息",
              left["status"] == "closed" and left["messages_kept"]
              and len(await engine.list_messages(BUILTIN_SCRIPT_ID, sid)) == len(r3["messages"]))
    invalid = None
    try:
        await engine.submit_round(BUILTIN_SCRIPT_ID, sid, "unknown", "x")
        invalid = False
    except BadRequestError as exc:
        invalid = exc.code == 1002
    rec.check("㉝ 非法 trigger / 参数沿用 1002", bool(invalid))
    deleted = await svc.delete_script(created["id"])
    rec.check("㉞ 删除自定义剧本连带清 sessions / messages",
              deleted["script_id"] == created["id"]
              and not await db.fetch_all("SELECT id FROM script_sessions WHERE script_id = ?",
                                        (created["id"],)))

    # ---- V1.7.1 剧本 system 设定与场外系统互动 ----
    sys_default = default_system_config()
    sys_custom = normalize_system_config({
        "enabled": False, "name": "线索助手", "description": "只复盘记录本",
        "capabilities": "只提示下一句", "restrictions": "不许提座钟", "prompt": "X" * 1200,
    })
    rec.check("㉞bis system 设定缺省 / 自定义清洗与长度截断",
              sys_default["enabled"] and sys_default["name"] == "系统"
              and normalize_system_config(None) == sys_default
              and sys_custom["enabled"] is False and sys_custom["name"] == "线索助手"
              and sys_custom["description"] == "只复盘记录本"
              and len(sys_custom["prompt"]) == 1000,
              f"default={sys_default['name']} custom={sys_custom['name']}")
    rec.check("㉞ter 括号系统问法识别（自定义称呼 / 普通输入不受影响）",
              parse_system_question("（系统，下一步我该做什么）") == "下一步我该做什么"
              and parse_system_question("(系统：现在该问谁？)") == "现在该问谁？"
              and parse_system_question("（系统）") == "下一步我该做什么"
              and parse_system_question("我去看登记簿") == ""
              and parse_system_question("（线索助手，现在该问谁）", "线索助手") == "现在该问谁"
              and parse_system_question("（系统，下一步呢）", "线索助手") == "")

    custom_def = {**BUILTIN_SCRIPT, "title": "系统设定测试", "system": {
        "enabled": True, "name": "线索助手", "description": "只复盘记录本里的信息",
        "capabilities": "只提示下一步该问谁", "restrictions": "不许提座钟",
        "prompt": "语气克制",
    }}
    imp_sys = await svc.import_scripts(_export_file([custom_def]))
    sys_id = (imp_sys["created"] or [""])[0]
    sys_svc = ScriptService(db, FakeLLM(default="场外建议：先追问那封信。"), TaskLock())
    sys_row = await db.fetch_one("SELECT * FROM script_scripts WHERE id = ?", (sys_id,))
    prompt171 = sys_svc._system_hint_prompt(
        {"title": "系统设定测试", "player_role": "记录人"}, content_of(sys_row),
        _session("s1", 1), "下一步我该做什么", [],
        normalize_system_config(custom_def["system"]),
    )
    rec.check("㉞quater 提示词注入剧本设定的功能 / 限制 / 补充设定并保留硬底线",
              all(x in prompt171 for x in (
                  "线索助手", "只复盘记录本里的信息", "只提示下一步该问谁",
                  "不许提座钟", "语气克制", "绝不剧透任何角色的秘密与结局")),
              f"prompt_len={len(prompt171)}")

    entered171 = await sys_svc.enter_script(sys_id, "new")
    sid171 = entered171["session"]["id"]
    before_round = entered171["session"]["round_count"]
    ans171 = await sys_svc.answer_system(sys_id, sid171, "（线索助手，下一步我该做什么）")
    hints = [m for m in ans171["messages"] if m["role"] == "system"
             and isinstance(m.get("payload"), dict) and m["payload"].get("type") == "hint"]
    rec.check("㉞quin answer_system 落 payload.type=hint 且不推进剧情轮次",
              bool(ans171["hint"]) and len(hints) == 1
              and hints[0]["speaker"] == "线索助手"
              and hints[0]["payload"]["question"] == "下一步我该做什么"
              and ans171["system"]["name"] == "线索助手"
              and ans171["session"]["round_count"] == before_round,
              f"hint={ans171['hint'][:20]} round={ans171['session']['round_count']}")
    rec.check("㉞sex 系统提问的用户消息 trigger=system，与剧情轮区分",
              any(m["role"] == "user" and m["trigger"] == "system"
                  for m in ans171["messages"]))
    hint_clean = await sys_svc._message_dict({
        "id": 2, "role": "system", "speaker": "线索助手", "avatar": "🧭",
        "content": "询问周叙白为何要在20:15划掉名字。",
        "payload": json.dumps({"type": "hint", "question": "下一步我该做什么"}),
        "trigger": "system", "stage_no": 1, "round_no": 1, "created_at": "",
    })
    rec.check("㉞sex2 场外提示跳过台词括号化规整（20:15 不被误改成括号）",
              hint_clean["content"] == "询问周叙白为何要在20:15划掉名字。",
              f"content={hint_clean['content']}")
    forwarded = await sys_svc.submit_round(sys_id, sid171, "free", "（线索助手，现在该问谁）")
    rec.check("㉞sept /round 收到括号问法自动转接系统提示（不当剧情输入）",
              "hint" in forwarded and "payload" not in forwarded
              and forwarded["session"]["round_count"] == before_round,
              f"keys={sorted(forwarded.keys())}")
    # 只改 content 里的配置（update_script 会清空游玩记录，这里不测编辑流程）
    sys_content = content_of(sys_row)
    sys_content["system"] = {**sys_content["system"], "enabled": False}
    await db.execute("UPDATE script_scripts SET content = ? WHERE id = ?",
                     (json.dumps(sys_content, ensure_ascii=False), sys_id))
    refused = None
    try:
        await sys_svc.answer_system(sys_id, sid171, "（线索助手，下一步呢）")
        refused = False
    except BadRequestError as exc:
        refused = exc.code == 1002 and "未启用系统功能" in str(exc)
    rec.check("㉞oct system.enabled=false 拒绝系统提问（沿用 1002）", bool(refused))
    await db.close()


async def http_suite(rec: Recorder, base: str) -> None:
    async with httpx.AsyncClient(base_url=base, timeout=90.0) as client:
        try:
            resp = await client.get("/status")
        except Exception as exc:  # noqa: BLE001
            rec.check("㉟ HTTP 后端可达", False, str(exc)[:120])
            return
        status = resp.json().get("data", {})
        rec.check("㉟ /status version=1.7.1 且 script_enabled 只读字段存在",
                  status.get("version") == "1.7.1" and status.get("script_enabled") is True,
                  f"version={status.get('version')} script_enabled={status.get('script_enabled')}")

        cfg = (await client.get("/script/config")).json().get("data", {})
        rec.check("㊱ GET /script/config 返回 chatbuddy.script/v1、上限与 system_default",
                  cfg.get("schema") == SCRIPT_EXPORT_SCHEMA and cfg.get("option_count") == 2
                  and cfg.get("system_default", {}).get("enabled") is True
                  and cfg.get("system_default", {}).get("name") == "系统"
                  and cfg.get("system_limits", {}).get("capabilities") == 1000,
                  f"schema={cfg.get('schema')}")
        listing = (await client.get("/script/scripts")).json().get("data", {})
        scripts = listing.get("scripts", [])
        rec.check("㊲ GET /script/scripts 含内置剧本与存档 / 会话概要字段",
                  any(s["id"] == BUILTIN_SCRIPT_ID and s["is_builtin"] for s in scripts)
                  and all({"has_history", "session", "cover"}.issubset(set(s)) for s in scripts),
                  f"count={len(scripts)}")
        detail = (await client.get(f"/script/scripts/{BUILTIN_SCRIPT_ID}")).json().get("data", {})
        rec.check("㊳ GET /script/scripts/{id} 返回完整定义",
                  len(detail.get("roles", [])) == 5 and len(detail.get("stages", [])) == 4
                  and len(detail.get("clues", [])) == 6 and len(detail.get("endings", [])) == 3)

        exp = (await client.get("/script/scripts/export",
                                params={"ids": BUILTIN_SCRIPT_ID})).json().get("data", {})
        imp = (await client.post("/script/scripts/import", json=exp)).json().get("data", {})
        rec.check("㊴ 导出 -> 导入闭环（create 策略）",
                  exp.get("schema") == SCRIPT_EXPORT_SCHEMA and len(imp.get("created", [])) == 1,
                  f"created={imp.get('created')}")
        created_id = (imp.get("created") or [""])[0]
        entered = (await client.post(f"/script/scripts/{created_id}/enter", json={"mode": "new"})).json().get("data", {})
        sess = (entered.get("session") or {}).get("id", "")
        rec.check("㊵ POST enter 返回开场旁白与首轮 A/B",
                  entered.get("mode") == "new" and entered.get("skipped") is False
                  and any(m["payload"].get("options") for m in entered.get("messages", [])
                          if isinstance(m.get("payload"), dict)),
                  f"messages={len(entered.get('messages', []))}")
        round_a = (await client.post(f"/script/scripts/{created_id}/round", json={
            "session_id": sess, "trigger": "option_a", "message": "追问信封",
        })).json().get("data", {})
        round_c = (await client.post(f"/script/scripts/{created_id}/round", json={
            "session_id": sess, "trigger": "free", "message": "看看座钟",
        })).json().get("data", {})
        rec.check("㊶ POST round 的 A / C 两条链路与 trigger 落库",
                  [m["trigger"] for m in round_c.get("messages", []) if m["role"] == "user"]
                  == ["option_a", "free"]
                  and (round_a.get("payload") or {}).get("trigger") == "option_a",
                  f"messages={len(round_c.get('messages', []))}")
        msgs = (await client.get(f"/script/scripts/{created_id}/messages",
                                 params={"session_id": sess})).json().get("data", {})
        rec.check("㊷ GET messages 与 round 返回一致",
                  msgs.get("total") == len(round_c.get("messages", [])))

        # V1.7.1 场外系统提问：不推进剧情轮次，落 payload.type=hint 的 system 消息
        sys_res = (await client.post(f"/script/scripts/{created_id}/system", json={
            "session_id": sess, "message": "（系统，下一步我该做什么）",
        })).json()
        sys_data = sys_res.get("data", {})
        hint_msgs = [m for m in sys_data.get("messages", [])
                     if m["role"] == "system" and isinstance(m.get("payload"), dict)
                     and m["payload"].get("type") == "hint"]
        rec.check("㊷bis POST /system 场外提示闭环且不推进剧情轮次",
                  sys_res.get("code") == 0 and bool(sys_data.get("hint"))
                  and len(hint_msgs) == 1 and sys_data.get("question") == "下一步我该做什么"
                  and sys_data.get("session", {}).get("round_count")
                  == round_c.get("session", {}).get("round_count"),
                  f"hint={str(sys_data.get('hint', ''))[:24]}")
        rec.check("㊷ter /system 非括号问法返回 1002（沿用既有错误码）",
                  (await client.post(f"/script/scripts/{created_id}/system", json={
                      "session_id": sess, "message": "我去看登记簿",
                  })).json().get("code") == 1002)

        leave = (await client.post(f"/script/scripts/{created_id}/leave",
                                   json={"session_id": sess})).json().get("data", {})
        rec.check("㊸ POST leave 关闭会话保留消息", leave.get("status") == "closed"
                  and leave.get("messages_kept") is True)

        edited = (await client.put(f"/script/scripts/{created_id}",
                                   json=exp["scripts"][0])).json()
        rec.check("㊹ PUT 编辑自定义剧本可用", edited.get("code") == 0)
        rec.check("㊺ 内置编辑 / 删除返回 1002（沿用既有错误码）",
                  (await client.put(f"/script/scripts/{BUILTIN_SCRIPT_ID}", json=exp["scripts"][0])).json().get("code") == 1002
                  and (await client.delete(f"/script/scripts/{BUILTIN_SCRIPT_ID}")).json().get("code") == 1002)
        rec.check("㊻ DELETE 自定义剧本可用",
                  (await client.delete(f"/script/scripts/{created_id}")).json().get("code") == 0)
        rec.check("㊼ 既有 /status /live/config /chat 等接口不受影响",
                  (await client.get("/live/config")).json().get("code") == 0
                  and (await client.get("/profiles")).json().get("code") == 0)
        final = (await client.get("/status")).json().get("data", {})
        rec.check("㊽ 结束后全局锁释放回 idle（423 / 1001 语义不变）",
                  final.get("status") == "idle", f"status={final.get('status')}")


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
        "version": "V1.7.1", "base": args.base, "results": rec.items,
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
