"""V1.7 发现 · 剧本杀服务层（T1.74 / D43~D47）。

职责：
- 剧本 CRUD 与导入导出，统一走 chatbuddy.script/v1 单一 schema（format.py）；
- 每轮固定 6 项结构化输出：narration / dialogues / options / clue_updates /
  stage_advance / ending；四级兜底解析（JSON → fenced JSON → 中文标签 → 整段）；
- A/B/C 三种 trigger（option_a / option_b / free）统一进入 submit_round，落库可回放；
- 阶段状态机：stay / next / ending:<id> 后端校验不越级，超轮次强制收敛，结局落 finished；
- enter(new/resume)、leave、消息历史；全程复用全局 TaskLock，与聊天 / 直播互斥；
- V1.7.1「系统」互动：括号问法走 answer_system，只给场外建议、不推进剧情轮次；
  剧本级 system 设定（启用 / 称呼 / 功能 / 限制 / 补充设定）驱动提示词，旧剧本自动取默认值。

不新增错误码与 HTTP 状态码；业务异常沿用 BadRequestError / NotFoundError /
LockBusyError / UpstreamError。
"""
from __future__ import annotations

import ast
import asyncio
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from loguru import logger

from app.config import settings
from app.llm.ollama_client import OllamaClient
from app.script.format import (
    SCRIPT_EXPORT_SCHEMA,
    clean_script_definition,
    content_of,
    default_system_config,
    definition_from_row,
    export_payload,
    new_script_id,
    new_session_id,
    normalize_system_config,
    parse_import_payload,
    script_columns,
)
from app.state import TaskLock, TaskType
from app.utils.exceptions import BadRequestError, LockBusyError, NotFoundError, UpstreamError

TRIGGERS = ("enter", "option_a", "option_b", "free", "stage", "ending", "system")

# 中文标签兜底（模型不按 JSON 输出时仍能抽出结构）
_LABELS = {
    "narration": ("本轮旁白", "旁白", "场景旁白", "叙述"),
    "dialogues": ("NPC对白", "角色对白", "对白"),
    "options": ("A/B选项", "候选行动", "选项"),
    "clue_updates": ("本轮线索", "新获线索", "线索"),
    "stage_advance": ("阶段推进", "推进"),
    "ending": ("结局块", "结局"),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _text(value: Any, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _json_loads(raw: Any, fallback: Any) -> Any:
    try:
        return json.loads(raw) if raw else fallback
    except (TypeError, ValueError):
        return fallback


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """尽力从模型输出里抽出一个 JSON 对象（允许 fenced 代码块 / 前后噪声）。"""
    cleaned = (text or "").strip()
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


# V1.7.0 补丁：模型（IQ2_M 量化）偶发在 JSON 写到一半就 EOS，输出形如
# '{\n  "narration": "林砚秋用袖口…周叙'，旧兜底会把这段含 JSON 语法的原文
# 直接当旁白落库 / 展示。以下三个函数负责识别、清洗与尽力还原这类截断输出。
_JSON_KEY_NAMES = (
    "narration|dialogues|options|clue_updates|stage_advance|ending|"
    "speaker|avatar|content|text|option_id|id|title|name|"
    "旁白|本轮旁白|对白|选项|线索|推进|结局"
)
_JSON_KEY_RE = re.compile(rf'"(?:{_JSON_KEY_NAMES})"\s*:\s*')
_JSON_FIELD_RE = re.compile(rf'"(?:{_JSON_KEY_NAMES})"\s*:')


def _looks_like_json_noise(text: str) -> bool:
    """文本是否含 JSON 语法噪声（键名 / fenced / 以 { 开头）。"""
    s = (text or "").strip()
    return s.startswith("{") or "```" in s or bool(_JSON_FIELD_RE.search(s))


def _strip_json_noise(text: str) -> str:
    """剥掉 JSON 外壳与键名，只留可读正文；仅在兜底 / 历史消息展示时使用。"""
    s = (text or "").strip()
    s = re.sub(r"```(?:json)?", "", s, flags=re.I)
    s = re.sub(r"【[^】]+】", "", s)
    s = _JSON_KEY_RE.sub("", s)
    s = s.replace('\\"', '"').replace("\\n", "\n").replace("\\t", " ").replace("\\\\", "\\")
    # 行首 / 行尾的游离结构字符（不碰正文中间的中文引号「」与标点）；
    # 迭代几轮：去掉键名后才会暴露出值开头 / 结尾的孤立引号
    for _ in range(3):
        before = s
        s = re.sub(r"(?m)^\s*[\{\}\[\],:\"']+\s*", "", s)
        s = re.sub(r"[\{\}\[\],:\"']+\s*$", "", s)
        if s == before:
            break
    # 原文确属 JSON 输出时，再清掉正文里残留的结构字符与孤立 ASCII 引号
    if _looks_like_json_noise(text or ""):
        s = re.sub(r"[\{\}\[\],]", "", s).replace('"', "").replace("'", "")
    return s.strip()


def _normalize_display_text(text: str, limit: int = 0) -> str:
    """展示层标点规范：还原列表字面量、剥 JSON 外壳、删除全部引号、归一化括号。

    模型偶发把 dialogues[].content 写成字符串数组，早期 `_text` 用 str() 会留下
    `['对白一', '对白二']` 这类 Python 字面量；这里从根上还原成可读文本。按用户
    约定：NPC 说的话不带任何引号（ASCII 单双引号、中文「」『』与弯引号“”‘’一律删符号留内容），
    动作 / 表情 / 内心描写用中文全角括号（）括起来。
    """
    s = (text or "").strip()
    # 1) 整体是 [ ... ] 字面量：先安全解析再按行拼接，绝不保留引号与方括号
    if re.fullmatch(r"\[.*\]", s, re.S):
        items = None
        try:
            items = ast.literal_eval(s)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            try:
                items = json.loads(s)
            except (ValueError, TypeError):
                items = None
        if isinstance(items, list):
            s = "\n".join(
                _flatten_display_value(item) for item in items if item is not None
            )
    # 2) 括号归一化：模型常用 *…* / (…) / [短描写] 表示动作，统一成中文全角（）。
    #    必须在 JSON 噪声清洗之前，否则行首游离结构字符规则会吃掉 [ 而丢失括号。
    s = re.sub(r"\*([^*\n]{1,60})\*", r"（\1）", s)
    s = re.sub(r"\(([^()\n]{1,60})\)", r"（\1）", s)

    def _bracket_short(match: re.Match[str]) -> str:
        inner = match.group(1)
        # 含引号 / 括号的是列表字面量或 JSON 片段，不是动作描写，交给后续清洗
        if len(inner) > 40 or re.search(r"['\"（()\[\]]", inner):
            return match.group(0)
        return f"（{inner}）"

    s = re.sub(r"\[([^\[\]\n]{1,60})\]", _bracket_short, s)
    # 3) 复用已有 JSON 噪声清洗（fenced / 键名 / 结构字符）
    s = _strip_json_noise(s)
    # 4) 删除全部引号符号（ASCII 单双引号、反引号、中文「」『』、弯引号“”‘’），保留引号内文字
    s = s.replace("'", "").replace('"', "").replace("`", "")
    s = s.replace("「", "").replace("」", "").replace("『", "").replace("』", "")
    s = s.replace("“", "").replace("”", "").replace("‘", "").replace("’", "")
    s = re.sub(r"[\[\]{}]", "", s)
    # 5) 轻度标点收敛：重复标点、行首孤立标点、行尾空白
    s = re.sub(r"([，。！？；：、])\1+", r"\1", s)
    s = re.sub(r"，\s*。", "。", s)
    s = re.sub(r"(?m)^\s*[，。！？；：、,.:;]+\s*", "", s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    s = s.strip()
    return s[:limit] if limit else s


# V1.7.1：用户在 C 输入框用括号向「系统」提问，如（系统，下一步我该做什么）。
# 称呼取自剧本 system.name（可自定义），只识别整条消息被括号包裹且以其开头的
# 形式；普通剧情输入不受影响。
_SYSTEM_DEFAULT_QUESTION = "下一步我该做什么"
_SYSTEM_QUESTION_TAIL = r"\s*[，,：:、\s]+\s*(.*?)\s*[）)]$"


def parse_system_question(message: str, name: str = "系统") -> str:
    """识别括号系统问法并返回问题正文；不是系统问法则返回空串。"""
    s = (message or "").strip()
    key = re.escape((name or "系统").strip() or "系统")
    matched = re.match(rf"^[（(]\s*{key}{_SYSTEM_QUESTION_TAIL}", s, re.S)
    if matched:
        return _normalize_display_text(matched.group(1), 500) or _SYSTEM_DEFAULT_QUESTION
    if re.match(rf"^[（(]\s*{key}\s*[）)]$", s):
        return _SYSTEM_DEFAULT_QUESTION
    return ""


# V1.7.0 补丁：把模型偶发写出的「描写短语：台词」规整成「（描写短语）台词」。
# 词表只用于识别前缀是否为动作 / 表情 / 内心 / 语气描写，避免误伤台词正文。
_STAGE_DIRECTION_WORDS = (
    r"低头|抬眼|抬头|抬手|转身|皱眉|蹙眉|微笑|苦笑|冷笑|沉默|迟疑|犹豫|"
    r"顿了顿|停顿|握紧|攥|摩挲|抚摸|瞥|看向|望向|盯着|注视|目光|眼神|神色|脸色|"
    r"声音|语气|轻声|低声|缓缓|慢慢|心想|暗自|心里|心中|叹|指尖|袖口|手指|掌心|"
    r"点头|摇头|垂下|抿|颤|发白|微白|一僵|一怔|一愣|掠过|收起|压低|避开|"
    r"扶了扶|整了整|抱紧|起身|站起|走近|退后|合上|放下|搁|指节|喉结|呼吸|"
    r"说|道|问|答|反问|补了一句|又道|开口|接话|沉吟|略一|微微|不由得|看了一眼"
)
_STAGE_DIRECTION_RE = re.compile(_STAGE_DIRECTION_WORDS)


def _bracket_stage_directions(text: str) -> str:
    """把未包裹的动作 / 表情 / 内心描写规整到（）内；已有（）不重复包裹。"""
    s = (text or "").strip()
    if not s:
        return s

    def _fix(line: str) -> str:
        m = re.match(r"^([^：:（）()]{2,40})[：:]\s*(.+)$", line, re.S)
        if not m:
            return line
        head, tail = m.group(1).strip(), m.group(2).strip()
        if not tail or not _STAGE_DIRECTION_RE.search(head):
            return line
        # 含第一 / 二人称时多半是台词，不括号化，避免误伤
        if re.search(r"[我你]", head):
            return line
        return f"（{head}）{tail}"

    return "\n".join(_fix(line) for line in s.split("\n"))


def _flatten_display_value(value: Any, limit: int = 0) -> str:
    """把任意模型输出值转成可读文本；list / dict 不落 str() 字面量。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        parts = [_flatten_display_value(item) for item in value]
        return _normalize_display_text("\n".join(p for p in parts if p), limit)
    if isinstance(value, dict):
        for key in ("content", "text", "narration", "对白", "文案"):
            if key in value:
                return _flatten_display_value(value[key], limit)
        return ""
    return _normalize_display_text(str(value), limit)


def _clean_message_payload(payload: Any, roles: Any = None) -> Any:
    """读取历史 payload 时清洗所有展示字段（content / 对白 / 选项 / 结局 / 头像）。"""
    if not isinstance(payload, dict):
        return payload
    out = dict(payload)
    if isinstance(out.get("narration"), str):
        out["narration"] = _bracket_stage_directions(
            _normalize_display_text(out["narration"], 1200)
        )
    if isinstance(out.get("dialogues"), list):
        dialogues = []
        for item in out["dialogues"]:
            if not isinstance(item, dict):
                continue
            one = dict(item)
            if "speaker" in one:
                one["speaker"] = _flatten_display_value(one["speaker"], 40)
            if "avatar" in one:
                one["avatar"] = _normalize_avatar(
                    one["avatar"], roles, _text(one.get("speaker"), 40)
                )
            if "content" in one:
                one["content"] = _bracket_stage_directions(
                    _flatten_display_value(one["content"], 500)
                )
            dialogues.append(one)
        out["dialogues"] = dialogues
    if isinstance(out.get("options"), list):
        options = []
        for item in out["options"]:
            if isinstance(item, dict):
                one = dict(item)
                if "text" in one:
                    one["text"] = _flatten_display_value(one["text"], 120)
                options.append(one)
            else:
                text = _flatten_display_value(item, 120)
                if text:
                    options.append({"text": text})
        out["options"] = options
    if isinstance(out.get("ending"), dict):
        ending = dict(out["ending"])
        if "title" in ending:
            ending["title"] = _flatten_display_value(ending["title"], 60)
        if "narration" in ending:
            ending["narration"] = _bracket_stage_directions(
                _flatten_display_value(ending["narration"], 1200)
            )
        out["ending"] = ending
    return out


def _salvage_truncated_json(text: str) -> dict[str, Any] | None:
    """截断 JSON 里抽出已写完的字段（narration / options / stage_advance / clue_updates）。"""
    s = (text or "").strip()
    if "{" not in s[:16]:
        return None
    out: dict[str, Any] = {}
    # 已闭合引号优先；未闭合（截断）时取到末尾
    m = re.search(r'"(?:narration|旁白|本轮旁白)"\s*:\s*"((?:\\.|[^"\\])*)"', s, re.S)
    if not m:
        m = re.search(r'"(?:narration|旁白|本轮旁白)"\s*:\s*"((?:\\.|[^"\\])*)\s*$', s, re.S)
    if m:
        val = m.group(1).replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\").strip()
        if val:
            out["narration"] = val
    texts = re.findall(r'"text"\s*:\s*"((?:\\.|[^"\\])*)"', s)
    if texts:
        out["options"] = [
            {"option_id": key, "text": t.strip()}
            for key, t in zip(("a", "b"), texts[:2])
        ]
    adv = re.search(r'"stage_advance"\s*:\s*"([^"]*)"', s)
    if adv:
        out["stage_advance"] = adv.group(1)
    clues = re.search(r'"clue_updates"\s*:\s*\[([^\]]*)\]', s)
    if clues:
        out["clue_updates"] = re.findall(r'"([^"]+)"', clues.group(1))
    return out or None


def _split_by_labels(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, aliases in _LABELS.items():
        for alias in aliases:
            match = re.search(rf"【{re.escape(alias)}】\s*(.+?)(?=【|$|```)", text, re.S)
            if match:
                result[key] = match.group(1).strip()
                break
    return result


# V1.7.0 补丁：模型（IQ2_M 量化）偶发给 dialogues[].avatar 编出路径 / 文件名，
# 例如 /c/avatars/lin.png 被截成 /c/avata 落库，前端头像位就显示一串字符而不是 emoji。
# 头像只接受短 emoji / 符号；非法值按 speaker 从剧本 roles 恢复自带 emoji，再兜底 🎭。
_AVATAR_BAD_CHARS = re.compile(r"[A-Za-z0-9/\\._:{}\[\]\"'`#<>=&\-]")


def _normalize_avatar(value: Any, roles: Any = None, speaker: str = "") -> str:
    """把任意 avatar 值收敛成合法 emoji；拒绝路径、URL、JSON 片段等文本。"""
    s = _text(value, 16).strip()

    def _valid(candidate: str) -> bool:
        return bool(
            candidate and len(candidate) <= 8
            and not _AVATAR_BAD_CHARS.search(candidate)
            and any(ord(ch) > 127 for ch in candidate)
        )

    if _valid(s):
        return s
    if speaker:
        for role in roles or []:
            if not isinstance(role, dict):
                continue
            if role.get("name") == speaker or role.get("id") == speaker:
                own = _text(role.get("avatar"), 16).strip()
                if _valid(own):
                    return own
    return "🎭"


def _clean_dialogues(raw: Any, roles: Any = None) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    for item in raw[:4]:
        if not isinstance(item, dict):
            continue
        speaker = _normalize_display_text(
            _text(item.get("speaker") or item.get("name"), 40), 40
        ) or "NPC"
        avatar = _normalize_avatar(item.get("avatar"), roles, speaker)
        value = item.get("content") or item.get("text") or item.get("对白")
        # 模型偶发把 content 写成字符串数组：展开成同一角色的多条对白，
        # 不再用 str(list) 留下 ['...'] 字面量。
        values = value if isinstance(value, (list, tuple)) else [value]
        for one in list(values)[:4]:
            content = _bracket_stage_directions(_flatten_display_value(one, 500))
            if content:
                out.append({"speaker": speaker, "avatar": avatar, "content": content})
            if len(out) >= 4:
                return out
    return out


def _clean_options(raw: Any) -> list[dict[str, str]]:
    """固定 2 项 A/B；不足用 FALLBACK_* 补齐，保证 A/B 恒有内容（D44 / D45）。"""
    items = raw if isinstance(raw, list) else []
    cleaned: list[dict[str, str]] = []
    for item in items[:settings.SCRIPT_OPTION_COUNT]:
        if isinstance(item, dict):
            text = _flatten_display_value(
                item.get("text") or item.get("content") or item.get("文案"), 120
            )
        else:
            text = _flatten_display_value(item, 120)
        if text:
            cleaned.append(text)
    defaults = [settings.FALLBACK_OPTION_A, settings.FALLBACK_OPTION_B]
    for index in range(settings.SCRIPT_OPTION_COUNT):
        if index >= len(cleaned):
            cleaned.append(defaults[index] if index < len(defaults) else f"继续行动 {index + 1}")
    return [
        {"option_id": key, "text": cleaned[index]}
        for index, key in enumerate(("a", "b")[:settings.SCRIPT_OPTION_COUNT])
    ]


def _clean_ending(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {
        "id": _text(raw.get("id"), 40),
        "title": _flatten_display_value(raw.get("title"), 60),
        "narration": _bracket_stage_directions(
            _flatten_display_value(raw.get("narration") or raw.get("content"), 1200)
        ),
    }


def parse_script_round_payload(raw: str, roles: Any = None) -> dict[str, Any]:
    """把模型原始输出解析成 6 项；任何情况都返回完整结构（四级兜底，D45）。

    优先级：JSON 对象 → fenced JSON → 中文标签 → 整段兜底。
    """
    text = (raw or "").strip()
    obj = _extract_json_object(text)
    # V1.7.0 补丁：JSON 未闭合时不再放弃整段，尽力还原已写完的字段
    data: dict[str, Any] = obj if isinstance(obj, dict) else (_salvage_truncated_json(text) or {})
    narration, dialogues, options_raw, clue_raw, advance, ending = "", [], None, [], "stay", {}

    if data:
        narration = _flatten_display_value(
            data.get("narration") or data.get("旁白") or data.get("本轮旁白"), 600
        )
        dialogues = _clean_dialogues(data.get("dialogues") or data.get("对白"), roles)
        options_raw = data.get("options") or data.get("选项")
        clue_raw = data.get("clue_updates") or data.get("线索") or []
        advance = _text(data.get("stage_advance") or data.get("推进"), 60) or "stay"
        ending = _clean_ending(data.get("ending") or data.get("结局"))

    labeled = _split_by_labels(text)
    if not narration:
        narration = _flatten_display_value(labeled.get("narration"), 600)
    if not dialogues and labeled.get("dialogues"):
        dialogues = [
            {"speaker": "NPC", "avatar": "🎭",
             "content": _bracket_stage_directions(
                 _normalize_display_text(line.strip(" -·•\t"), 500)
             )}
            for line in re.split(r"[\n；;]", labeled["dialogues"])
            if _normalize_display_text(line.strip(" -·•\t"), 500)
        ][:4]
    if options_raw is None and labeled.get("options"):
        options_raw = [
            _normalize_display_text(line.strip(" -·•\t"), 120)
            for line in re.split(r"[\n；;]", labeled["options"])
            if _normalize_display_text(line.strip(" -·•\t"), 120)
        ][:2]
    if not clue_raw and labeled.get("clue_updates"):
        clue_raw = [x.strip() for x in re.split(r"[、,，\s]+", labeled["clue_updates"]) if x.strip()]
    if advance == "stay" and labeled.get("stage_advance"):
        advance = labeled["stage_advance"].strip().split()[0]
    if not ending and labeled.get("ending"):
        ending = {"id": "", "title": "",
                  "narration": _flatten_display_value(labeled["ending"], 1200)}

    # 最后兜底：清洗掉 JSON 外壳 / fenced / 键名后的整段文本作为旁白
    if not narration:
        narration = _strip_json_noise(text)
    if not narration:
        narration = settings.FALLBACK_NARRATION
    # 无论走哪条路径，最终旁白都不允许带 JSON 语法噪声 / 引号；动作描写用（）括起
    narration = (_bracket_stage_directions(_normalize_display_text(narration, 600))
                 or settings.FALLBACK_NARRATION)

    if isinstance(clue_raw, str):
        clue_raw = [clue_raw]
    clue_updates = [_text(x, 40) for x in (clue_raw if isinstance(clue_raw, list) else [])
                    if _text(x, 40)][:settings.SCRIPT_MAX_CLUES]
    if advance not in ("stay", "next") and not advance.startswith("ending:"):
        advance = "stay"
    return {
        "narration": narration,
        "dialogues": dialogues,
        "options": _clean_options(options_raw),
        "clue_updates": clue_updates,
        "stage_advance": advance,
        "ending": ending,
    }


class ScriptService:
    def __init__(self, db: Any, llm: OllamaClient, lock: TaskLock) -> None:
        self.db = db
        self.llm = llm
        self.lock = lock

    # ============================================================ 配置
    def config(self) -> dict[str, Any]:
        return {
            "schema": SCRIPT_EXPORT_SCHEMA,
            "option_count": settings.SCRIPT_OPTION_COUNT,
            "max_stages": settings.SCRIPT_MAX_STAGES,
            "max_roles": settings.SCRIPT_MAX_ROLES,
            "max_clues": settings.SCRIPT_MAX_CLUES,
            "max_endings": settings.SCRIPT_MAX_ENDINGS,
            "max_stage_rounds": settings.SCRIPT_MAX_STAGE_ROUNDS,
            "max_import_bytes": settings.SCRIPT_MAX_IMPORT_BYTES,
            "max_text_chars": 2000,
            "max_tokens": settings.SCRIPT_MAX_TOKENS,
            "system_default": default_system_config(),
            "system_limits": {"name": 20, "description": 300,
                               "capabilities": 1000, "restrictions": 1000, "prompt": 1000},
        }

    # ============================================================ 剧本 CRUD
    async def _get_script_row(self, script_id: str) -> dict[str, Any]:
        row = await self.db.fetch_one(
            "SELECT * FROM script_scripts WHERE id = ?", (script_id,)
        )
        if row is None:
            raise NotFoundError("剧本不存在")
        return row

    async def has_history(self, script_id: str) -> bool:
        row = await self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM script_messages WHERE script_id = ? AND role != 'user'",
            (script_id,),
        )
        return int((row or {}).get("n") or 0) > 0

    async def _latest_session(self, script_id: str) -> dict[str, Any] | None:
        return await self.db.fetch_one(
            "SELECT * FROM script_sessions WHERE script_id = ? "
            "ORDER BY (status = 'active') DESC, created_at DESC LIMIT 1",
            (script_id,),
        )

    def _script_meta(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row.get("title") or "",
            "genre": row.get("genre") or "",
            "cover": row.get("cover") or "🎭",
            "summary": row.get("summary") or "",
            "author": row.get("author") or "",
            "difficulty": row.get("difficulty") or "",
            "player_role": row.get("player_role") or "",
            "is_builtin": bool(row.get("is_builtin")),
            "sort": int(row.get("sort") or 0),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }

    async def list_scripts(self) -> list[dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM script_scripts WHERE status = 'active' "
            "ORDER BY is_builtin DESC, sort ASC, created_at ASC"
        )
        out = []
        for row in rows:
            item = self._script_meta(row)
            item["has_history"] = await self.has_history(row["id"])
            session = await self._latest_session(row["id"])
            item["session"] = self._public_session(session, content_of(row)) if session else None
            out.append(item)
        return out

    async def get_script(self, script_id: str) -> dict[str, Any]:
        row = await self._get_script_row(script_id)
        item = self._script_meta(row)
        item.update(definition_from_row(row))
        item["has_history"] = await self.has_history(script_id)
        session = await self._latest_session(script_id)
        item["session"] = self._public_session(session, content_of(row)) if session else None
        return item

    async def _unique_title(self, base: str, exclude_id: str = "") -> str:
        rows = await self.db.fetch_all("SELECT id, title FROM script_scripts")
        taken = {str(r["title"]) for r in rows if r["id"] != exclude_id}
        name, index = base, 2
        while name in taken and index < 100:
            suffix = f" · {index}"
            name = f"{base[: max(1, 60 - len(suffix))]}{suffix}"
            index += 1
        return name

    async def _next_sort(self) -> int:
        row = await self.db.fetch_one("SELECT COALESCE(MAX(sort), 0) AS m FROM script_scripts")
        return int((row or {}).get("m") or 0) + 1

    async def create_script(self, raw: Any, *, builtin: bool = False,
                            script_id: str | None = None) -> dict[str, Any]:
        definition = clean_script_definition(raw)
        columns = script_columns(definition)
        sid = script_id or new_script_id()
        now = _now()
        columns["title"] = await self._unique_title(columns["title"])
        if not builtin and columns["sort"] == 0:
            columns["sort"] = await self._next_sort()
        await self.db.execute(
            "INSERT INTO script_scripts "
            "(id, title, genre, cover, summary, author, difficulty, player_role, content, "
            " is_builtin, status, sort, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)",
            (
                sid, columns["title"], columns["genre"], columns["cover"], columns["summary"],
                columns["author"], columns["difficulty"], columns["player_role"],
                columns["content"], 1 if builtin else 0, columns["sort"], now, now,
            ),
        )
        return await self.get_script(sid)

    async def update_script(self, script_id: str, raw: Any) -> dict[str, Any]:
        row = await self._get_script_row(script_id)
        if row.get("is_builtin"):
            raise BadRequestError("内置剧本不可编辑，可导出后新建副本")
        definition = clean_script_definition(raw)
        columns = script_columns(definition)
        columns["title"] = await self._unique_title(columns["title"], exclude_id=script_id)
        columns["updated_at"] = _now()
        columns["sort"] = int(row.get("sort") or 0)
        assignments = ", ".join(f"{key} = ?" for key in columns)
        await self.db.execute(
            f"UPDATE script_scripts SET {assignments} WHERE id = ?",
            (*columns.values(), script_id),
        )
        # 定义变更后清掉该剧本的游玩记录，避免旧会话状态与新阶段不匹配
        await self.db.execute("DELETE FROM script_messages WHERE script_id = ?", (script_id,))
        await self.db.execute("DELETE FROM script_sessions WHERE script_id = ?", (script_id,))
        return await self.get_script(script_id)

    async def delete_script(self, script_id: str) -> dict[str, Any]:
        row = await self._get_script_row(script_id)
        if row.get("is_builtin"):
            raise BadRequestError("内置剧本不可删除")
        sessions = await self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM script_sessions WHERE script_id = ?", (script_id,)
        )
        await self.db.execute("DELETE FROM script_messages WHERE script_id = ?", (script_id,))
        await self.db.execute("DELETE FROM script_sessions WHERE script_id = ?", (script_id,))
        await self.db.execute("DELETE FROM script_scripts WHERE id = ?", (script_id,))
        return {"script_id": script_id, "deleted_sessions": int((sessions or {}).get("n") or 0)}

    async def export_scripts(self, ids: list[str] | None = None) -> dict[str, Any]:
        rows = await self.db.fetch_all(
            "SELECT * FROM script_scripts WHERE status = 'active' "
            "ORDER BY is_builtin DESC, sort ASC, created_at ASC"
        )
        wanted = {str(x) for x in (ids or []) if x}
        if wanted:
            rows = [row for row in rows if row["id"] in wanted]
        if not rows:
            raise BadRequestError("没有可导出的剧本")
        return export_payload(rows)

    async def import_scripts(self, payload: Any, *, size_bytes: int | None = None) -> dict[str, Any]:
        items = parse_import_payload(payload, size_bytes=size_bytes)
        created: list[str] = []
        overwritten: list[str] = []
        skipped: list[dict[str, str]] = []
        for item in items:
            definition = item["definition"]
            if item["mode"] == "overwrite":
                target = None
                if item["target_id"]:
                    target = await self.db.fetch_one(
                        "SELECT * FROM script_scripts WHERE id = ?", (item["target_id"],)
                    )
                if target is None:
                    target = await self.db.fetch_one(
                        "SELECT * FROM script_scripts WHERE title = ? AND is_builtin = 0 "
                        "ORDER BY created_at ASC LIMIT 1",
                        (definition["title"],),
                    )
                if target is not None:
                    if target.get("is_builtin"):
                        skipped.append({"title": definition["title"], "reason": "内置剧本不可覆盖"})
                        continue
                    columns = script_columns(definition)
                    columns["updated_at"] = _now()
                    assignments = ", ".join(f"{key} = ?" for key in columns)
                    await self.db.execute(
                        f"UPDATE script_scripts SET {assignments} WHERE id = ?",
                        (*columns.values(), target["id"]),
                    )
                    await self.db.execute("DELETE FROM script_messages WHERE script_id = ?", (target["id"],))
                    await self.db.execute("DELETE FROM script_sessions WHERE script_id = ?", (target["id"],))
                    overwritten.append(target["id"])
                    continue
            script = await self.create_script(definition)
            created.append(script["id"])
        return {
            "created": created,
            "overwritten": overwritten,
            "skipped": skipped,
            "total": len(created) + len(overwritten),
            "scripts": await self.list_scripts(),
        }

    # ============================================================ 会话 / 消息
    async def _get_session(self, session_id: str) -> dict[str, Any]:
        row = await self.db.fetch_one(
            "SELECT * FROM script_sessions WHERE id = ?", (session_id,)
        )
        if row is None:
            raise NotFoundError("剧本会话不存在")
        return row

    def _public_session(self, session: dict[str, Any], content: dict[str, Any]) -> dict[str, Any]:
        stages = content.get("stages") or []
        clues = content.get("clues") or []
        endings = content.get("endings") or []
        stage_id = session.get("current_stage_id") or ""
        index = next((i for i, s in enumerate(stages) if isinstance(s, dict) and s.get("id") == stage_id), 0)
        found = _json_loads(session.get("clues_found"), [])
        if not isinstance(found, list):
            found = []
        return {
            "id": session["id"],
            "script_id": session["script_id"],
            "status": session["status"],
            "mode": session["mode"],
            "current_stage_id": stages[index].get("id") if stages and isinstance(stages[index], dict) else "",
            "stage_no": index + 1,
            "stage_count": len(stages),
            "stage_round": int(session.get("stage_round") or 0),
            "round_count": int(session.get("round_count") or 0),
            "clues_found": found,
            "clues": [
                {"id": c.get("id"), "name": c.get("name"), "description": c.get("description"),
                 "stage_id": c.get("stage_id")}
                for c in clues if isinstance(c, dict) and c.get("id") in set(found)
            ],
            "clue_total": len(clues),
            "ending_id": session.get("ending_id") or "",
            "endings": [{"id": e.get("id"), "title": e.get("title")}
                        for e in endings if isinstance(e, dict)],
            "last_round_at": session.get("last_round_at"),
            "created_at": session.get("created_at"),
        }

    async def _message_dict(self, row: dict[str, Any], roles: Any = None) -> dict[str, Any]:
        content = row.get("content") or ""
        payload = _json_loads(row.get("payload"), None)
        # V1.7.0 补丁：历史消息统一走展示层规范（JSON 噪声 / 列表字面量 / 英文引号），
        # 前端无需改动即可拿到干净文本；用户自己输入的内容不做清洗。
        # V1.7.1：场外系统提示不是剧本台词，跳过「描写短语：台词」括号化规整，
        # 否则模型答案里的时间 / 比例（如 20:15）会被误改成（…20）15…。
        is_hint = (row["role"] == "system" and isinstance(payload, dict)
                   and payload.get("type") == "hint")
        if row["role"] != "user":
            cleaned = _normalize_display_text(content, 1200)
            content = cleaned if is_hint else _bracket_stage_directions(cleaned)
        payload = _clean_message_payload(payload, roles)
        # NPC 头像按角色表归一化，历史脏值（路径 / 文件名）自动恢复成自带 emoji。
        avatar = row.get("avatar") or ""
        if row["role"] == "npc":
            avatar = _normalize_avatar(avatar, roles, row.get("speaker") or "")
        return {
            "id": row.get("id"),
            "role": row["role"],
            "speaker": row.get("speaker") or "",
            "avatar": avatar,
            "content": content,
            "payload": payload,
            "trigger": row.get("trigger") or "enter",
            "stage_no": int(row.get("stage_no") or 0),
            "round_no": int(row.get("round_no") or 0),
            "created_at": row.get("created_at"),
        }

    async def list_messages(self, script_id: str, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
        session = await self._get_session(session_id)
        if session["script_id"] != script_id:
            raise BadRequestError("会话与剧本不匹配")
        rows = await self.db.fetch_all(
            "SELECT * FROM script_messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, max(1, min(limit, 500))),
        )
        script = await self._get_script_row(script_id)
        roles = content_of(script).get("roles") or []
        return [await self._message_dict(row, roles) for row in reversed(rows)]

    # ============================================================ 进入 / 退出
    async def enter_script(self, script_id: str, mode: str = "new") -> dict[str, Any]:
        row = await self._get_script_row(script_id)
        mode = (mode or "new").strip()
        if mode not in ("new", "resume"):
            raise BadRequestError("mode 只能是 new 或 resume")
        content = content_of(row)
        now = _now()
        if mode == "resume":
            session = await self._latest_session(script_id)
            if session is None:
                mode = "new"
            else:
                return {
                    "mode": "resume", "skipped": False,
                    "session": self._public_session(session, content),
                    "messages": await self.list_messages(script_id, session["id"]),
                }

        # new：关旧会话 → 清历史 → 建会话 → 落开场旁白 → 生成第一轮，整段持同一把锁
        task_id = uuid.uuid4().hex[:12]
        if not self.lock.try_acquire(TaskType.CHAT, task_id=task_id):
            raise LockBusyError()
        try:
            await self.db.execute(
                "UPDATE script_sessions SET status = 'closed', closed_at = ?, updated_at = ? "
                "WHERE script_id = ? AND status = 'active'",
                (now, now, script_id),
            )
            await self.db.execute("DELETE FROM script_messages WHERE script_id = ?", (script_id,))
            await self.db.execute("DELETE FROM script_sessions WHERE script_id = ?", (script_id,))
            session_id = new_session_id()
            stages = content.get("stages") or []
            first_stage = stages[0].get("id") if stages and isinstance(stages[0], dict) else ""
            await self.db.execute(
                "INSERT INTO script_sessions "
                "(id, script_id, status, mode, current_stage_id, stage_round, round_count, "
                " clues_found, flags, ending_id, last_round_at, created_at, closed_at, updated_at) "
                "VALUES (?, ?, 'active', 'new', ?, 0, 0, '[]', '{}', '', NULL, ?, NULL, ?)",
                (session_id, script_id, first_stage, now, now),
            )
            await self.db.execute(
                "INSERT INTO script_messages "
                "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
                " stage_no, round_no, created_at) "
                "VALUES (?, ?, 'narrator', '旁白', '', ?, NULL, 'enter', 1, 0, ?)",
                (session_id, script_id, _text(content.get("opening"), 4000), now),
            )
            session = await self._get_session(session_id)
            generated = await self._generate_round(
                row, content, session, trigger="enter", lock_held=True
            )
            messages = await self.list_messages(script_id, session_id)
        finally:
            self.lock.release()
        return {
            "mode": "new",
            "skipped": bool(generated.get("skipped")),
            "session": self._public_session(await self._get_session(session_id), content),
            "messages": messages,
        }

    async def leave_script(self, script_id: str, session_id: str) -> dict[str, Any]:
        session = await self._get_session(session_id)
        if session["script_id"] != script_id:
            raise BadRequestError("会话与剧本不匹配")
        now = _now()
        if session["status"] == "active":
            await self.db.execute(
                "UPDATE script_sessions SET status = 'closed', closed_at = ?, updated_at = ? WHERE id = ?",
                (now, now, session_id),
            )
        return {"session_id": session_id, "status": "closed", "messages_kept": True}

    # ============================================================ 每轮生成
    def _system_prompt(self, script: dict[str, Any], content: dict[str, Any]) -> str:
        bits = [
            _text(content.get("gm_prompt"), 4000),
            f"【剧本】{script.get('title') or ''}｜题材：{script.get('genre') or ''}｜"
            f"用户扮演：{script.get('player_role') or '在场者'}",
        ]
        roles = content.get("roles") or []
        if roles:
            bits.append("【角色】" + "；".join(
                f"{r.get('name')}({r.get('id')}) {r.get('avatar') or ''}：{_text(r.get('persona'), 160)}"
                for r in roles if isinstance(r, dict)
            ))
        stages = content.get("stages") or []
        if stages:
            bits.append("【阶段】" + "；".join(
                f"{s.get('id')} {s.get('title')}：目标 {_text(s.get('goal'), 160)}"
                for s in stages if isinstance(s, dict)
            ))
        clues = content.get("clues") or []
        if clues:
            bits.append("【线索】" + "；".join(
                f"{c.get('id')} {c.get('name')}（{c.get('stage_id')}）：{_text(c.get('description'), 120)}"
                for c in clues if isinstance(c, dict)
            ))
        endings = content.get("endings") or []
        if endings:
            bits.append("【结局】" + "；".join(
                f"{e.get('id')} {e.get('title')}：{_text(e.get('condition'), 120)}"
                for e in endings if isinstance(e, dict)
            ))
        bits.append(
            "每轮严格输出一个 JSON 对象，六个键：narration / dialogues / options / "
            "clue_updates / stage_advance / ending；options 固定 2 项（a、b），"
            "不要输出 JSON 之外的解释文字。"
            "dialogues 每项的 content 与 options 每项的 text 必须是单个字符串，不要用数组；"
            "【头像格式】dialogues 每项的 avatar 直接照抄【角色】里该角色自带的单个 emoji，"
            "不要编造路径、文件名、URL 或任何文字；不确定就省略 avatar 字段，由系统补全；"
            "【台词格式】NPC 说的话不加任何引号（不要用「」『』或英文引号），台词正文直接写；"
            "若要描写 NPC 的内心、表情、动作或语气变化，必须用中文全角括号（）把该描写单独"
            "括起来，放在台词之前或独立成句，例如：（低头，指尖摩挲袖口）沈家宅邸，向来是"
            "客人先到了才点灯。narration 只写环境、氛围与剧情推进，不要把 NPC 台词写进旁白；"
            "NPC 的台词与动作一律放 dialogues。正文不要出现英文单引号或双引号、方括号、"
            "代码块、markdown 标记；标点统一用中文全角标点。"
        )
        return "\n".join(bits)[: max(2000, settings.CONTEXT_MAX_CHARS // 2)]

    def _round_user_message(
        self, trigger: str, message: str, content: dict[str, Any],
        session: dict[str, Any], clues_found: list[str],
    ) -> str:
        stages = content.get("stages") or []
        stage_id = session.get("current_stage_id") or ""
        stage = next((s for s in stages if isinstance(s, dict) and s.get("id") == stage_id), {})
        bits = [
            f"当前阶段 {stage.get('id') or stage_id}（{stage.get('title') or ''}）："
            f"{_text(stage.get('setting'), 300)} 目标：{_text(stage.get('goal'), 300)}",
            f"本阶段已进行 {int(session.get('stage_round') or 0)} 轮；"
            f"已获线索：{', '.join(clues_found) or '（暂无）'}",
        ]
        if trigger == "enter":
            bits.append("请开始第一轮：给出旁白、NPC 对白与两个 A/B 候选行动，等待用户选择。")
        else:
            label = {"option_a": "选择 A", "option_b": "选择 B", "free": "自由输入"}.get(trigger, "行动")
            bits.append(f"用户本轮{label}：{_text(message, 500)}。请据此推进剧情并给出新一轮 6 项输出。")
        bits.append("不要替用户做决定；结局轮不输出 options（由前端结局页接管）。")
        return "\n".join(bits)

    async def _build_context(
        self, script: dict[str, Any], content: dict[str, Any],
        session: dict[str, Any], trigger: str, user_message: str,
    ) -> list[dict[str, str]]:
        """上下文组装：gm_prompt + 剧本设定 + 当前阶段 + 线索 + 最近 N 轮消息压缩。

        沿用 4K 双阈值裁剪语义：轮数按 SCRIPT_SUMMARY_MESSAGES，总字符按 CONTEXT_MAX_CHARS。
        """
        clues_found = _json_loads(session.get("clues_found"), [])
        if not isinstance(clues_found, list):
            clues_found = []
        context: list[dict[str, str]] = [
            {"role": "system", "content": self._system_prompt(script, content)}
        ]
        rows = await self.db.fetch_all(
            "SELECT role, speaker, content, payload FROM script_messages "
            "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session["id"], max(2, settings.SCRIPT_SUMMARY_MESSAGES * 3)),
        )
        budget = max(2000, settings.CONTEXT_MAX_CHARS // 2)
        used = 0
        picked: list[dict[str, str]] = []
        for row in reversed(rows):
            if len(picked) >= settings.SCRIPT_SUMMARY_MESSAGES:
                break
            if row["role"] == "user":
                text = f"用户：{_text(row.get('content'), 300)}"
                role = "user"
            elif row["role"] == "narrator":
                text = f"旁白：{_text(row.get('content'), 300)}"
                role = "assistant"
            elif row["role"] == "npc":
                text = f"{row.get('speaker') or 'NPC'}：{_text(row.get('content'), 300)}"
                role = "assistant"
            else:
                text = f"结局：{_text(row.get('content'), 300)}"
                role = "assistant"
            if used + len(text) > budget:
                break
            used += len(text)
            picked.append({"role": role, "content": text})
        context.extend(picked)
        context.append({
            "role": "user",
            "content": self._round_user_message(trigger, user_message, content, session, clues_found),
        })
        return context

    def _state_machine(
        self, parsed: dict[str, Any], session: dict[str, Any], content: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        """校验 stage_advance / clue_updates，返回 (状态更新, 收敛原因)。

        不越级：next 只进到下一阶段；ending 只在最后阶段且 id 存在时允许；
        超 max_rounds / SCRIPT_MAX_STAGE_ROUNDS 时强制收敛，保证体验能走到结局。
        """
        stages = [s for s in (content.get("stages") or []) if isinstance(s, dict)]
        endings = [e for e in (content.get("endings") or []) if isinstance(e, dict)]
        ending_ids = {str(e.get("id")) for e in endings}
        stage_id = session.get("current_stage_id") or ""
        index = next((i for i, s in enumerate(stages) if s.get("id") == stage_id), 0)
        current = stages[index] if stages else {}
        last = index >= len(stages) - 1
        try:
            max_rounds = min(max(1, int(current.get("max_rounds") or settings.SCRIPT_MAX_STAGE_ROUNDS)),
                             settings.SCRIPT_MAX_STAGE_ROUNDS)
        except (TypeError, ValueError):
            max_rounds = settings.SCRIPT_MAX_STAGE_ROUNDS
        stage_round = int(session.get("stage_round") or 0) + 1
        found = _json_loads(session.get("clues_found"), [])
        if not isinstance(found, list):
            found = []
        found_set = {str(x) for x in found}
        allowed_clues = set(str(x) for x in (current.get("clue_ids") or []))
        new_clues = [c for c in parsed["clue_updates"]
                     if c in allowed_clues and c not in found_set][:settings.SCRIPT_MAX_CLUES]
        all_found = found + [c for c in new_clues if c not in found_set]

        advance = parsed["stage_advance"]
        forced = ""
        if advance.startswith("ending:"):
            eid = advance.split(":", 1)[1].strip()
            if not last or eid not in ending_ids:
                advance, forced = "stay", "ending_not_allowed"
        elif advance == "next":
            if last:
                # 最后阶段不能直接 next，按已获线索量收敛到结局
                eid = self._ending_by_clues(endings, all_found)
                advance = f"ending:{eid}" if eid else "stay"
                forced = "last_stage_next"
        if advance == "stay" and stage_round >= max_rounds:
            forced = forced or "max_rounds"
            if last:
                eid = self._ending_by_clues(endings, all_found)
                advance = f"ending:{eid}" if eid else "stay"
            else:
                advance = "next"

        ending_block: dict[str, str] = {}
        next_stage = stage_id
        next_stage_round = stage_round
        status = "active"
        ending_id = ""
        if advance == "next":
            next_stage = str(stages[index + 1].get("id") or stage_id) if index + 1 < len(stages) else stage_id
            next_stage_round = 0
        elif advance.startswith("ending:"):
            eid = advance.split(":", 1)[1].strip()
            target = next((e for e in endings if str(e.get("id")) == eid), None)
            if target:
                ending_block = {
                    "id": eid,
                    "title": _text(target.get("title"), 60),
                    "narration": _text(target.get("narration"), 1200)
                    or _text(parsed["ending"].get("narration"), 1200),
                }
            else:
                ending_block = _clean_ending(parsed["ending"]) or {
                    "id": eid, "title": "结局", "narration": _text(parsed["narration"], 1200),
                }
            status = "finished"
            ending_id = eid
            next_stage_round = stage_round
        return ({
            "clue_updates": new_clues,
            "clues_found": all_found,
            "stage_advance": advance,
            "current_stage_id": next_stage,
            "stage_round": next_stage_round,
            "status": status,
            "ending_id": ending_id,
            "ending": ending_block,
        }, forced)

    @staticmethod
    def _ending_by_clues(endings: list[dict[str, Any]], clues_found: list[str]) -> str:
        """超轮次 / 最后阶段 next 时的确定性收敛：线索少取最后一个结局（遗憾线）。"""
        if not endings:
            return ""
        if len(clues_found) < 3 and len(endings) > 1:
            return str(endings[-1].get("id") or "")
        return str(endings[0].get("id") or "")

    async def _generate_round(
        self,
        script: dict[str, Any],
        content: dict[str, Any],
        session: dict[str, Any],
        trigger: str,
        user_message: str = "",
        *,
        lock_held: bool = False,
    ) -> dict[str, Any]:
        """生成一轮 6 项结构化回复并落库；返回 {skipped, payload, ending, ...}。"""
        if session.get("status") == "finished":
            return {"skipped": True, "reason": "finished", "round_no": int(session["round_count"])}

        task_id = uuid.uuid4().hex[:12]
        acquired_here = False
        if not lock_held:
            if not self.lock.try_acquire(TaskType.CHAT, task_id=task_id):
                raise LockBusyError()
            acquired_here = True
        try:
            if await self.db.fetch_one(
                "SELECT 1 AS ok FROM script_sessions WHERE id = ?", (session["id"],)
            ) is None:
                logger.info(f"[script] round skipped: session gone {session['id']}")
                return {"skipped": True, "reason": "session_gone", "round_no": int(session["round_count"])}
            context = await self._build_context(script, content, session, trigger, user_message)
            call = lambda: self.llm.chat(  # noqa: E731 — 重试复用同一上下文
                context,
                options={"num_predict": settings.SCRIPT_MAX_TOKENS},
                json_format=True,
            )
            result = await asyncio.wait_for(
                call(), timeout=settings.OLLAMA_READ_TIMEOUT + 5,
            )
            raw = result.content
            # V1.7.0 补丁：模型偶发在 JSON 中途 EOS，重试一次争取完整结构化输出
            if _looks_like_json_noise(raw) and _extract_json_object(raw) is None:
                logger.info("[script] truncated round payload, retry once")
                retry = await asyncio.wait_for(
                    call(), timeout=settings.OLLAMA_READ_TIMEOUT + 5,
                )
                if _extract_json_object(retry.content) is not None or len(retry.content) > len(raw):
                    raw = retry.content
            parsed = parse_script_round_payload(raw, content.get("roles"))
        except LockBusyError:
            raise
        except Exception as exc:  # noqa: BLE001 — 上游异常统一转业务错误
            logger.warning(f"[script] generation failed: {type(exc).__name__}: {exc}")
            raise UpstreamError(f"剧本回复生成失败：{type(exc).__name__}") from exc
        finally:
            if acquired_here:
                self.lock.release()

        # 生成期间会话可能被另一处 enter / 删除清掉：优雅跳过而非撞外键 500
        alive = await self.db.fetch_one(
            "SELECT 1 AS ok FROM script_sessions WHERE id = ?", (session["id"],)
        )
        if alive is None:
            logger.warning(f"[script] session vanished during generation: {session['id']}")
            return {"skipped": True, "reason": "session_gone", "round_no": int(session["round_count"])}

        state, forced = self._state_machine(parsed, session, content)
        round_no = int(session["round_count"]) + 1
        stage_no = next((i + 1 for i, s in enumerate(content.get("stages") or [])
                         if isinstance(s, dict) and s.get("id") == session.get("current_stage_id")), 1)
        payload = {
            "narration": parsed["narration"],
            "dialogues": parsed["dialogues"],
            "options": [] if state["status"] == "finished" else parsed["options"],
            "clue_updates": state["clue_updates"],
            "stage_advance": state["stage_advance"],
            "ending": state["ending"],
            "round_no": round_no,
            "stage_no": stage_no,
            "trigger": trigger,
            "clues_found": state["clues_found"],
            "forced": forced,
        }
        now = _now()
        await self.db.execute(
            "INSERT INTO script_messages "
            "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
            " stage_no, round_no, created_at) "
            "VALUES (?, ?, 'narrator', '旁白', '', ?, ?, ?, ?, ?, ?)",
            (session["id"], script["id"], parsed["narration"],
             json.dumps(payload, ensure_ascii=False), trigger, stage_no, round_no, now),
        )
        for dialogue in parsed["dialogues"]:
            await self.db.execute(
                "INSERT INTO script_messages "
                "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
                " stage_no, round_no, created_at) "
                "VALUES (?, ?, 'npc', ?, ?, ?, NULL, ?, ?, ?, ?)",
                (session["id"], script["id"], dialogue["speaker"], dialogue["avatar"],
                 dialogue["content"], trigger, stage_no, round_no, now),
            )
        if state["ending"]:
            await self.db.execute(
                "INSERT INTO script_messages "
                "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
                " stage_no, round_no, created_at) "
                "VALUES (?, ?, 'system', '结局', '🏁', ?, ?, 'ending', ?, ?, ?)",
                (session["id"], script["id"], state["ending"].get("narration") or "",
                 json.dumps(state["ending"], ensure_ascii=False), stage_no, round_no, now),
            )
        flags = _json_loads(session.get("flags"), {})
        if not isinstance(flags, dict):
            flags = {}
        if forced:
            flags["last_forced"] = forced
        await self.db.execute(
            "UPDATE script_sessions SET current_stage_id = ?, stage_round = ?, round_count = ?, "
            "clues_found = ?, flags = ?, ending_id = ?, status = ?, last_round_at = ?, "
            "updated_at = ? WHERE id = ?",
            (
                state["current_stage_id"], state["stage_round"], round_no,
                json.dumps(state["clues_found"], ensure_ascii=False),
                json.dumps(flags, ensure_ascii=False), state["ending_id"], state["status"],
                now, now, session["id"],
            ),
        )
        return {
            "skipped": False,
            "round_no": round_no,
            "payload": payload,
            "ending": state["ending"],
            "message": await self._message_dict({
                "id": None, "role": "narrator", "speaker": "旁白", "avatar": "",
                "content": parsed["narration"], "payload": json.dumps(payload, ensure_ascii=False),
                "trigger": trigger, "stage_no": stage_no, "round_no": round_no, "created_at": now,
            }, content.get("roles")),
        }

    async def submit_round(
        self, script_id: str, session_id: str, trigger: str, message: str = "",
    ) -> dict[str, Any]:
        """A/B/C 三种 trigger 统一入口：先原子落库用户消息，再生成新一轮 6 项。"""
        row = await self._get_script_row(script_id)
        session = await self._get_session(session_id)
        if session["script_id"] != script_id:
            raise BadRequestError("会话与剧本不匹配")
        trigger = (trigger or "free").strip()
        if trigger not in ("option_a", "option_b", "free"):
            raise BadRequestError("trigger 只能是 option_a / option_b / free")
        if session.get("status") == "finished":
            raise BadRequestError("本次游玩已结束，可重新开始")
        user_text = _text(message, 500)
        if not user_text:
            raise BadRequestError("本轮内容不能为空")
        # V1.7.1：即便绕过前端直接调 /round，括号系统问法也转场外提示，不当剧情输入。
        sys_cfg = normalize_system_config(content_of(row).get("system"))
        if trigger == "free" and sys_cfg["enabled"] \
                and parse_system_question(user_text, sys_cfg["name"]):
            return await self.answer_system(script_id, session_id, user_text)
        round_no = int(session["round_count"]) + 1
        stage_no = next((i + 1 for i, s in enumerate(content_of(row).get("stages") or [])
                         if isinstance(s, dict) and s.get("id") == session.get("current_stage_id")), 1)
        await self.db.execute(
            "INSERT INTO script_messages "
            "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
            " stage_no, round_no, created_at) "
            "VALUES (?, ?, 'user', '我', '🙂', ?, NULL, ?, ?, ?, ?)",
            (session_id, script_id, user_text, trigger, stage_no, round_no, _now()),
        )
        generated = await self._generate_round(
            row, content_of(row), session, trigger, user_text
        )
        generated["messages"] = await self.list_messages(script_id, session_id)
        generated["session"] = self._public_session(
            await self._get_session(session_id), content_of(row)
        )
        generated["script_id"] = script_id
        return generated

    # ============================================================ V1.7.1 系统互动
    def _system_hint_prompt(
        self, script: dict[str, Any], content: dict[str, Any],
        session: dict[str, Any], question: str, recent: list[dict[str, Any]],
        sys_cfg: dict[str, Any],
    ) -> str:
        """场外提示词：只依据剧本进度给建议；剧本 system 设定决定功能与限制。"""
        stages = content.get("stages") or []
        stage_id = session.get("current_stage_id") or ""
        stage = next((s for s in stages if isinstance(s, dict) and s.get("id") == stage_id), {})
        clues = content.get("clues") or []
        found = _json_loads(session.get("clues_found"), [])
        found = found if isinstance(found, list) else []
        clue_names = [
            _text(c.get("name"), 40) for c in clues
            if isinstance(c, dict) and str(c.get("id")) in {str(x) for x in found}
        ]
        history_lines = []
        for row in recent:
            role = row.get("role")
            if role == "user":
                history_lines.append(f"用户：{_text(row.get('content'), 120)}")
            elif role == "npc":
                history_lines.append(
                    f"{_text(row.get('speaker'), 40)}：{_text(row.get('content'), 120)}"
                )
            elif role == "narrator":
                history_lines.append(f"旁白：{_text(row.get('content'), 120)}")
        name = sys_cfg["name"]
        lines = [
            f"你是剧本杀的场外「{name}」，只在用户主动提问时给出建议。",
            f"【系统设定】{sys_cfg['description']}" if sys_cfg["description"] else "",
            f"【你可以做的】{sys_cfg['capabilities']}" if sys_cfg["capabilities"] else "",
            f"【剧本作者追加的限制】{sys_cfg['restrictions']}" if sys_cfg["restrictions"] else "",
            f"【剧本作者追加的设定】{sys_cfg['prompt']}" if sys_cfg["prompt"] else "",
            f"剧本：{script.get('title') or ''}；用户扮演：{script.get('player_role') or '在场者'}。",
            f"当前阶段：{_text(stage.get('title'), 60) or stage_id}；"
            f"阶段目标：{_text(stage.get('goal'), 200)}；"
            f"场景：{_text(stage.get('setting'), 200)}。",
            f"本阶段第 {int(session.get('stage_round') or 0)} 轮，已获线索："
            + ("、".join(clue_names) if clue_names else "暂无"),
            "最近剧情：" + (" / ".join(history_lines[-8:]) if history_lines else "开场不久"),
            f"用户的问题：{_text(question, 500)}",
            # 以下为始终生效的硬底线，剧本配置只能收紧、不能放开
            "要求：用中文直接回答，不超过 200 字；只给可操作的下一步建议或解释当前局面，"
            "不写 JSON、不加引号、不用 markdown、不提模型与系统本身；"
            "绝不剧透任何角色的秘密与结局，不替用户做决定，不假装知道线索册之外的信息。",
        ]
        return "\n".join(line for line in lines if line)

    async def answer_system(
        self, script_id: str, session_id: str, message: str,
    ) -> dict[str, Any]:
        """V1.7.1：括号系统问法 => 场外建议；不推进剧情轮次与阶段状态机。"""
        row = await self._get_script_row(script_id)
        session = await self._get_session(session_id)
        if session["script_id"] != script_id:
            raise BadRequestError("会话与剧本不匹配")
        content = content_of(row)
        sys_cfg = normalize_system_config(content.get("system"))
        if not sys_cfg["enabled"]:
            raise BadRequestError("该剧本未启用系统功能")
        question = parse_system_question(message, sys_cfg["name"])
        if not question:
            raise BadRequestError(f"请用（{sys_cfg['name']}，你的问题）的形式提问")
        if session.get("status") == "finished":
            raise BadRequestError("本次游玩已结束，可重新开始")

        task_id = uuid.uuid4().hex[:12]
        if not self.lock.try_acquire(TaskType.CHAT, task_id=task_id):
            raise LockBusyError()
        try:
            recent = await self.db.fetch_all(
                "SELECT role, speaker, content FROM script_messages "
                "WHERE session_id = ? ORDER BY id DESC LIMIT 12",
                (session_id,),
            )
            recent = list(reversed(recent or []))
            prompt = self._system_hint_prompt(row, content, session, question, recent, sys_cfg)
            persona = "你是剧本杀的场外提示系统，只依据当前进度给建议。"
            if sys_cfg["description"]:
                persona += f" {sys_cfg['description']}"
            if sys_cfg["restrictions"]:
                persona += f" 必须遵守：{sys_cfg['restrictions']}"
            context = [
                {"role": "system", "content": persona},
                {"role": "user", "content": prompt},
            ]
            try:
                result = await asyncio.wait_for(
                    self.llm.chat(context, options={"num_predict": 400}),
                    timeout=settings.OLLAMA_READ_TIMEOUT + 5,
                )
                advice = _normalize_display_text(result.content, 500)
            except Exception as exc:  # noqa: BLE001 — 上游异常用确定性兜底，不打断游玩
                logger.warning(f"[script] system hint failed: {type(exc).__name__}: {exc}")
                advice = ""
            if not advice:
                stages = content.get("stages") or []
                stage_id = session.get("current_stage_id") or ""
                stage = next((s for s in stages if isinstance(s, dict) and s.get("id") == stage_id), {})
                goal = _text(stage.get("goal"), 200) or "继续收集线索、推进剧情"
                advice = (
                    f"当前阶段的目标是{goal}。你可以先回顾已获得的线索，"
                    "选择追问在场角色或查看场景中尚未留意的物件；"
                    "具体走向由你决定，这里不替你下结论。"
                )
        finally:
            self.lock.release()

        now = _now()
        stages = content.get("stages") or []
        stage_no = next((i + 1 for i, s in enumerate(stages)
                         if isinstance(s, dict) and s.get("id") == session.get("current_stage_id")), 1)
        async def _insert(role: str, speaker: str, avatar: str, text: str, payload: str | None) -> None:
            await self.db.execute(
                "INSERT INTO script_messages "
                "(session_id, script_id, role, speaker, avatar, content, payload, trigger, "
                " stage_no, round_no, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'system', ?, ?, ?)",
                (session_id, script_id, role, speaker, avatar, text, payload,
                 stage_no, int(session.get("round_count") or 0), now),
            )
        await _insert("user", "我", "🙂", _text(message, 500), None)
        hint_payload = json.dumps({
            "type": "hint", "question": question, "stage_no": stage_no,
            "name": sys_cfg["name"],
        }, ensure_ascii=False)
        await _insert("system", sys_cfg["name"], "🧭", advice, hint_payload)
        return {
            "hint": advice,
            "question": question,
            "system": sys_cfg,
            "messages": await self.list_messages(script_id, session_id),
            "session": self._public_session(await self._get_session(session_id), content),
            "script_id": script_id,
        }
