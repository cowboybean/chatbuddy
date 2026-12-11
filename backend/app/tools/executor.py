"""V1.6 工具执行器（T1.67 / D37）：白名单校验、超时、截断、异常兜底、审计。

硬约束：
- 参数白名单：未知参数丢弃、长度 / 类型 / 枚举受限，绝不允许任意表达式求值入口；
- 单工具 TOOL_TIMEOUT_SECONDS=5，结果 TOOL_RESULT_MAX_CHARS=500；
- 任何异常 / 超时 / 未启用都返回可解释文本，不向上抛业务异常（失败一律降级）；
- 联网类在网络总闸关闭时直接返回「能力未启用」，本版不发起真实网络请求（D41）。
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from loguru import logger

from app.config import settings
from app.tools.registry import ParamSpec, ToolContext, ToolRegistry, ToolSpec
from app.tools.protocol import ToolCall


@dataclass
class ToolRun:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    result: str = ""
    ok: bool = True
    elapsed_ms: float = 0.0
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "arguments": dict(self.arguments),
            "result": self.result,
            "ok": self.ok,
            "elapsed_ms": round(self.elapsed_ms, 2),
            "error": self.error,
        }


class ToolParamError(Exception):
    """参数不合法（内部使用，不映射为业务错误码）。"""


def _coerce(spec: ParamSpec, raw: Any) -> Any:
    kind = spec.type
    if kind == "str":
        value = str(raw)
        if len(value) > spec.max_length:
            value = value[: spec.max_length]
        if spec.choices and value not in spec.choices:
            raise ToolParamError(f"{spec.name} 只能取 {list(spec.choices)}")
        return value
    if kind == "int":
        try:
            value = int(raw)
        except (TypeError, ValueError) as exc:
            raise ToolParamError(f"{spec.name} 必须是整数") from exc
        return value
    if kind == "float":
        try:
            return float(raw)
        except (TypeError, ValueError) as exc:
            raise ToolParamError(f"{spec.name} 必须是数字") from exc
    if kind == "bool":
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in {"1", "true", "yes", "on", "是"}
    if kind == "list":
        items = raw if isinstance(raw, list) else [raw]
        return [str(item)[: spec.max_length] for item in items[:20]]
    if kind == "date":
        text = str(raw).strip()[:10]
        try:
            date.fromisoformat(text)
        except ValueError as exc:
            raise ToolParamError(f"{spec.name} 需为 YYYY-MM-DD") from exc
        return text
    raise ToolParamError(f"不支持的参数类型 {kind}")


def validate_arguments(spec: ToolSpec, raw: dict[str, Any]) -> dict[str, Any]:
    """白名单校验：只保留注册表声明的键，缺失必填直接判失败。"""
    result: dict[str, Any] = {}
    for name, param in spec.parameters.items():
        if name in raw and raw[name] is not None:
            result[name] = _coerce(param, raw[name])
        elif param.required:
            if param.default is not None:
                result[name] = param.default
            else:
                raise ToolParamError(f"缺少必填参数 {name}")
        elif param.default is not None:
            result[name] = param.default
    return result


class ToolExecutor:
    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    async def run(self, call: ToolCall, ctx: ToolContext) -> ToolRun:
        started = time.perf_counter()
        spec = self.registry.get(call.name)
        if spec is None or spec.handler is None:
            return ToolRun(name=call.name, ok=False, error="工具未注册",
                           result="该能力当前不可用，请直接回答。")

        try:
            arguments = validate_arguments(spec, call.arguments)
        except ToolParamError as exc:
            return ToolRun(name=call.name, arguments=call.arguments, ok=False,
                           error=str(exc), result=f"参数不合法：{exc}。请直接回答用户。")

        effective = await self.registry.effective(ctx.db)
        matched = next((item for item in effective if item.name == call.name), None)
        if matched is None or not matched.enabled:
            return ToolRun(name=call.name, arguments=arguments, ok=False,
                           error="disabled", result="该能力当前未启用，请直接回答用户。")
        if spec.requires_network and not ctx.network_enabled:
            return ToolRun(name=call.name, arguments=arguments, ok=False,
                           error="network_off", result="联网能力未启用，请直接回答用户。")

        try:
            raw = await asyncio.wait_for(
                spec.handler(arguments, ctx), timeout=settings.TOOL_TIMEOUT_SECONDS
            )
            text = str(raw or "")
            if len(text) > settings.TOOL_RESULT_MAX_CHARS:
                text = text[: settings.TOOL_RESULT_MAX_CHARS] + "…（结果已截断）"
            elapsed = (time.perf_counter() - started) * 1000
            logger.info(
                f"[tools] run {call.name} level={call.level} ok in {elapsed:.0f}ms "
                f"args={arguments} result_len={len(text)}"
            )
            return ToolRun(name=call.name, arguments=arguments, result=text,
                           ok=True, elapsed_ms=elapsed)
        except asyncio.TimeoutError:
            logger.warning(f"[tools] timeout: {call.name}")
            return ToolRun(name=call.name, arguments=arguments, ok=False,
                           error="timeout", elapsed_ms=(time.perf_counter() - started) * 1000,
                           result="查询超时，请直接回答用户。")
        except Exception as exc:  # noqa: BLE001 — 工具异常绝不打断对话
            logger.warning(f"[tools] failed: {call.name} -> {type(exc).__name__}: {exc}")
            return ToolRun(name=call.name, arguments=arguments, ok=False,
                           error=type(exc).__name__,
                           elapsed_ms=(time.perf_counter() - started) * 1000,
                           result="查询未成功，请直接回答用户。")
