"""V1.6 工具协议（T1.66 / D35 / D36）：提示词注入、被动锚点、四级兜底解析。

不采用 Ollama 原生 tool_calls：qwen3.6 35B IQ2_M + 关闭思考模式下严格 JSON
遵循率不可靠（V1.4 直播已需四级兜底解析）。本模块沿用同源思路：
  L1 整段严格 JSON 对象
  L2 ```json 围栏 / 文本中任意 JSON 对象片段
  L3 文本标记 [[tool:name {...}]] 或中文标签「工具:name」
  L4 整段兜底：出现工具语义关键词且含已注册名称 / 别名

同时负责「被动注入」（D35）：当前时间 / 时段 / 档案 / 认识天数等每轮必须
正确的事实，由后端直接写进 system_prompt，模型不调用工具也不会答错。
注入内容追加在既有 system 消息内，不新增消息条数（保护 4K 裁剪语义与
m1_smoke 的 ctx 条数断言）；工具结果同样只作本轮临时上下文，不落库。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.config import settings
from app.tools.registry import ToolSpec

# 判定阶段的小 num_predict：只求识别一行工具标记，压住两阶段耗时
DETECT_NUM_PREDICT = 48

# 工具结果逻辑上是 role=tool 的中间产物；物理上并入最后一条 user 消息，
# 以兼容 qwen3.6 的 chat 模板与上游 mock（避免未知 role 直接报错）。
TOOL_RESULT_ROLE = "user"

_MARK_RE = re.compile(r"\[\[tool[:：]\s*([a-z0-9_]+)\s*(.*?)\]\]", re.I | re.S)
_CN_TAG_RE = re.compile(r"(?:调用工具|使用工具|工具|tool)\s*[:：]\s*([a-z0-9_]+)", re.I)
_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.I)
_JSON_OBJ_RE = re.compile(r"\{[\s\S]*?\}")
_TOOL_WORDS = ("tool", "工具", "调用", "查询", "检索")


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    level: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "arguments": dict(self.arguments), "level": self.level}


def _name_map(specs: list[ToolSpec]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for spec in specs:
        if not spec.enabled:
            continue
        mapping[spec.name.lower()] = spec.name
        mapping[spec.label] = spec.name
        for alias in spec.aliases:
            mapping[str(alias).lower()] = spec.name
    return mapping


def _spec_of(specs: list[ToolSpec], name: str) -> ToolSpec | None:
    for spec in specs:
        if spec.name == name:
            return spec
    return None


def _coerce_arguments(payload: Any, spec: ToolSpec | None) -> dict[str, Any]:
    """参数白名单雏形：只保留注册表声明的键，未知参数一律丢弃。"""
    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            return {}
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            # 无参数名时映射到第一个声明参数（如 calculate 的 expression）
            if spec and spec.parameters:
                return {next(iter(spec.parameters)): text}
            return {}
    if not isinstance(payload, dict):
        return {}
    allowed = set(spec.parameters) if spec else set()
    return {str(k): v for k, v in payload.items() if not allowed or str(k) in allowed}


def _call_from_json(obj: dict[str, Any], mapping: dict[str, str],
                    specs: list[ToolSpec], level: int) -> ToolCall | None:
    raw_name = None
    for key in ("tool", "name", "tool_name", "function", "method", "工具"):
        if isinstance(obj.get(key), str):
            raw_name = obj[key]
            break
    if raw_name is None:
        return None
    name = mapping.get(raw_name.strip().lower()) or mapping.get(raw_name.strip())
    if not name:
        return None
    raw_args: Any = {}
    for key in ("arguments", "args", "parameters", "params", "参数"):
        if key in obj:
            raw_args = obj[key]
            break
    return ToolCall(name=name, arguments=_coerce_arguments(raw_args, _spec_of(specs, name)),
                    level=level)


def parse_tool_call(text: str, specs: list[ToolSpec]) -> ToolCall | None:
    """四级兜底解析；任一级命中即返回，全部失败返回 None（降级普通回复）。"""
    if not text or not text.strip():
        return None
    mapping = _name_map(specs)
    if not mapping:
        return None
    cleaned = text.strip()

    # ---- L1：整段严格 JSON 对象 ----
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            call = _call_from_json(obj, mapping, specs, 1)
            if call:
                return call
    except (json.JSONDecodeError, TypeError):
        pass

    # ---- L2：fenced JSON / 文本中任意 JSON 对象片段 ----
    candidates: list[str] = [m.group(1) for m in _FENCE_RE.finditer(cleaned)]
    candidates.extend(m.group(0) for m in _JSON_OBJ_RE.finditer(cleaned))
    for candidate in candidates:
        try:
            obj = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(obj, dict):
            call = _call_from_json(obj, mapping, specs, 2)
            if call:
                return call

    # ---- L3：[[tool:name {...}]] 与中文标签 ----
    match = _MARK_RE.search(cleaned)
    if match:
        name = mapping.get(match.group(1).strip().lower())
        if name:
            raw = match.group(2).strip()
            return ToolCall(name=name, arguments=_coerce_arguments(raw, _spec_of(specs, name)),
                            level=3)
    tag = _CN_TAG_RE.search(cleaned)
    if tag:
        name = mapping.get(tag.group(1).strip().lower())
        if name:
            return ToolCall(name=name, level=3)

    # ---- L4：整段兜底（必须带工具语义词，避免正常聊天误触发）----
    lowered = cleaned.lower()
    if any(word in lowered or word in cleaned for word in _TOOL_WORDS):
        for key, name in mapping.items():
            if key in lowered or key in cleaned:
                return ToolCall(name=name, level=4)
    return None


def strip_tool_markers(text: str) -> str:
    """二次生成后仍残留工具标记时清洗，保证落库与展示都是纯自然语言。"""
    if not text:
        return text
    cleaned = _MARK_RE.sub("", text)
    cleaned = _CN_TAG_RE.sub("", cleaned)
    cleaned = re.sub(r"```(?:json)?\s*\{[^{}]*\"(?:tool|name|tool_name)\"[^{}]*\}\s*```",
                     "", cleaned, flags=re.I)
    return cleaned.strip()


def build_tools_prompt(specs: list[ToolSpec]) -> str:
    """工具清单文本；只注入 enabled 项，整体受 TOOL_PROMPT_MAX_CHARS 约束。"""
    enabled = [spec for spec in specs if spec.enabled]
    header = (
        "\n【可用能力】需要查证时只输出一行 [[tool:名称]] 或 "
        "[[tool:名称 {\"参数\":\"值\"}]]，不要输出其它内容；"
        "不需要查证时正常回复，不要提及这些能力。"
    )
    if not enabled:
        return ""
    lines = [header]
    for spec in enabled:
        tail = "（需联网）" if spec.requires_network else ""
        lines.append(f"- [[tool:{spec.name}]] {spec.label}{tail}：{spec.description}")
    block = "\n".join(lines)
    budget = max(200, settings.TOOL_PROMPT_MAX_CHARS - 120)  # 给被动锚点留余额
    while len(block) > budget and len(lines) > 1:
        lines.pop()
        block = "\n".join(lines)
    return block


def build_injection(anchor: str, tools_prompt: str) -> str:
    """锚点 + 工具清单合并，总注入长度硬上限 TOOL_PROMPT_MAX_CHARS。"""
    parts: list[str] = []
    if anchor:
        parts.append("【此刻的事实】由系统直接提供，无需调用工具核实：" + anchor)
    if tools_prompt:
        parts.append(tools_prompt)
    block = "\n\n".join(parts)
    limit = settings.TOOL_PROMPT_MAX_CHARS
    if len(block) > limit:
        # 锚点保底：工具清单可退让，事实锚点不可丢
        keep = max(0, limit - (len(parts[0]) + 2 if parts else 0))
        parts = [parts[0], parts[1][:keep].rstrip()] if len(parts) > 1 else [parts[0][:limit]]
        block = "\n\n".join(part for part in parts if part)
    return block


def inject(messages: list[dict[str, str]], block: str) -> list[dict[str, str]]:
    """把注入块追加到既有 system 消息，不新增消息条数（4K 裁剪语义不变）。"""
    if not block:
        return messages
    result = [dict(item) for item in messages]
    for item in result:
        if item.get("role") == "system":
            item["content"] = (item.get("content") or "") + "\n\n" + block
            return result
    result.insert(0, {"role": "system", "content": block})
    return result


def format_tool_result(call: ToolCall, result: str) -> str:
    return f"[工具结果·{call.name}] {result}"


def append_tool_context(messages: list[dict[str, str]], text: str) -> list[dict[str, str]]:
    """工具结果回注为「本轮临时上下文」：并入最后一条 user 消息，不落库。

    物理角色保持 user 以兼容 qwen3.6 chat 模板；逻辑上等价于 role=tool 的
    中间产物，最终仍是一次完整轮（user + assistant）原子落库（D38）。
    """
    if not text:
        return messages
    result = [dict(item) for item in messages]
    suffix = f"\n\n{text}\n请基于以上结果自然地回答，不要再输出工具标记。"
    for item in reversed(result):
        if item.get("role") == "user":
            item["content"] = (item.get("content") or "") + suffix
            return result
    result.append({"role": TOOL_RESULT_ROLE, "content": text + suffix})
    return result
