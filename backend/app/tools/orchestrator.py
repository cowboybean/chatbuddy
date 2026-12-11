"""V1.6 编排循环（T1.67 / T1.71 / D35 / D37 / D38）：注入 → 判定 → 执行 → 回注 → 二次生成。

整段由 chat.py 在同一把 TaskLock 内调用，本模块不抢锁、不落库、不释放锁。
「判定」用小 num_predict 做一次非流式调用；无工具标记则照常走原流式路径，
命中工具才执行、回注后重新发起流式生成（SSE 两阶段，T1.71）。

任何解析失败 / 异常 / 超时 / 超轮次都降级为「无工具普通回复」，
保证 V1.0 默认路径零回退。
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from loguru import logger

from app.config import settings
from app.tools.executor import ToolExecutor
from app.tools.protocol import (
    DETECT_NUM_PREDICT,
    append_tool_context,
    build_injection,
    build_tools_prompt,
    format_tool_result,
    inject,
    parse_tool_call,
)
from app.tools.registry import ToolContext, ToolRegistry, ToolSpec, build_registry

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass
class ToolOutcome:
    messages: list[dict[str, str]]
    calls: list[dict[str, Any]] = field(default_factory=list)
    degraded: bool = False
    rounds: int = 0
    prepare_chars: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "degraded": self.degraded,
            "rounds": self.rounds,
            "prepare_chars": self.prepare_chars,
        }


class ToolOrchestrator:
    def __init__(self, db: Any, llm: Any, registry: ToolRegistry | None = None) -> None:
        self.db = db
        self.llm = llm
        self.registry = registry or build_registry()
        self.executor = ToolExecutor(self.registry)

    async def context(self, session_id: str, profile_id: str = "") -> ToolContext:
        _, network_on = await self.registry.globals(self.db)
        return ToolContext(db=self.db, session_id=session_id, profile_id=profile_id,
                           network_enabled=network_on)

    async def build_anchor(self, ctx: ToolContext) -> str:
        """被动注入锚点：时间 / 时段 / 档案 / 认识天数，模型不调用工具也知道。"""
        from app.tools.builtin.local import current_time_facts, relationship_facts

        time_text = current_time_facts().get("anchor", "")
        relation_text = ""
        try:
            relation_text = await relationship_facts(ctx, anchor_only=True)
        except Exception as exc:  # noqa: BLE001 — 锚点失败不影响主路径
            logger.debug(f"[tools] anchor skipped: {exc}")
        parts = [part for part in (time_text, relation_text) if part]
        return "；".join(parts)[:260]

    async def prepare(
        self, messages: list[dict[str, str]], session_id: str, profile_id: str = ""
    ) -> tuple[list[dict[str, str]], list[ToolSpec], ToolOutcome]:
        """注入锚点与工具清单；工具总开关关闭时只注入事实锚点。"""
        specs = await self.registry.effective(self.db)
        ctx = await self.context(session_id, profile_id)
        anchor = await self.build_anchor(ctx)
        block = build_injection(anchor, build_tools_prompt(specs))
        prepared = inject(messages, block)
        outcome = ToolOutcome(messages=prepared, prepare_chars=len(block))
        return prepared, specs, outcome

    async def _detect(self, messages: list[dict[str, str]], options: dict[str, Any]) -> str:
        detect_options = dict(options or {})
        detect_options["num_predict"] = DETECT_NUM_PREDICT
        result = await asyncio.wait_for(
            self.llm.chat(messages, options=detect_options),
            timeout=settings.OLLAMA_READ_TIMEOUT + 5,
        )
        return result.content or ""

    async def detect_and_run(
        self,
        prepared: list[dict[str, str]],
        specs: list[ToolSpec],
        options: dict[str, Any],
        ctx: ToolContext,
        emit: Emit | None = None,
    ) -> ToolOutcome:
        """判定 → 最多 TOOL_MAX_ROUNDS 轮工具执行 → 回注；失败降级普通回复。"""
        outcome = ToolOutcome(messages=prepared)
        enabled = [spec for spec in specs if spec.enabled]
        if not await self.registry.global_enabled(self.db) or not enabled:
            return outcome

        try:
            raw = await self._detect(prepared, options)
        except Exception as exc:  # noqa: BLE001 — 判定失败按无工具处理
            logger.info(f"[tools] detect degraded: {type(exc).__name__}")
            return outcome

        call = parse_tool_call(raw, enabled)
        if call is None:
            return outcome

        current = prepared
        for round_no in range(1, max(1, settings.TOOL_MAX_ROUNDS) + 1):
            if emit:
                await emit("querying", {"tool": call.name, "round": round_no})
            run = await self.executor.run(call, ctx)
            outcome.rounds = round_no
            outcome.calls.append(run.as_dict())
            if not run.ok:
                outcome.degraded = True
                outcome.messages = current
                logger.info(f"[tools] degraded at round {round_no}: {run.error}")
                return outcome
            current = append_tool_context(
                current, format_tool_result(call, run.result)
            )
            outcome.messages = current
            if round_no >= max(1, settings.TOOL_MAX_ROUNDS):
                break
            try:
                next_raw = await self._detect(current, options)
            except Exception as exc:  # noqa: BLE001
                logger.info(f"[tools] follow-up detect degraded: {type(exc).__name__}")
                break
            next_call = parse_tool_call(next_raw, enabled)
            if next_call is None or next_call.name == call.name:
                # 同一工具重复调用不再展开，避免低量化模型陷入循环
                break
            call = next_call
        return outcome
