"""V1 接口（T1.4 / T1.6）：会话、对话、人设、状态。

- Q1：/chat/stream（SSE）为主路径，/chat 非流式兜底；
- Q2：全局任务锁「互斥 + 立即拒绝」，锁忙返回 code 1001 / HTTP 423；
- Q6：预设人设列表与会话人设读写（最小设置面板）；
- Q12：业务错误 200 + code，仅 5000 用 HTTP 500；
- 健壮性：锁超时自动释放（M0 watchdog）、SSE 断开 finally 释放锁、
  推理超时终止、上游异常不导致服务宕机。
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from loguru import logger
from starlette.background import BackgroundTask

from app.config import settings
from app.llm.ollama_client import OllamaClient
from app.llm.vram import VramBaseline
from app.schemas import (
    ApiResponse,
    ChatData,
    ChatRequest,
    CreateSessionRequest,
    PersonaUpdateRequest,
    fail,
    ok,
)
from app.profile.service import CompanionService
from app.session.manager import SessionManager, estimate_tokens
from app.state import TaskLock, TaskType
from app.tools.orchestrator import ToolOrchestrator
from app.tools.protocol import strip_tool_markers
from app.utils.exceptions import BadRequestError, LockBusyError, UpstreamError

router = APIRouter(tags=["chat"])


def _mgr(request: Request) -> SessionManager:
    return request.app.state.sessions


def _llm(request: Request) -> OllamaClient:
    return request.app.state.llm


def _lock(request: Request) -> TaskLock:
    return request.app.state.task_lock


def _baseline(request: Request) -> VramBaseline:
    return request.app.state.vram_baseline


def _tools(request: Request) -> ToolOrchestrator:
    """V1.6：工具编排器单例（锁由本模块全程持有，编排器不抢锁）。"""
    return request.app.state.tools


def _svc(request: Request) -> CompanionService:
    return request.app.state.companions


def _options(cfg: dict[str, Any]) -> dict[str, Any]:
    """两层配置 -> Ollama options；未配置的项不传，保证 V1.0 默认路径不变。"""
    result: dict[str, Any] = {}
    if cfg.get("temperature") is not None:
        result["temperature"] = float(cfg["temperature"])
    if cfg.get("top_p") is not None:
        result["top_p"] = float(cfg["top_p"])
    if cfg.get("max_tokens") is not None:
        result["num_predict"] = int(cfg["max_tokens"])
    return result


def _next_turn(request: Request) -> int:
    request.app.state.turn_counter += 1
    return request.app.state.turn_counter


def _validate_message(text: str) -> str:
    text = text.strip()
    if not text:
        raise BadRequestError("消息不能为空")
    if len(text) > settings.MAX_MESSAGE_CHARS:
        raise BadRequestError(f"消息过长（上限 {settings.MAX_MESSAGE_CHARS} 字符）")
    return text


def _acquire_lock(lock: TaskLock) -> str:
    task_id = uuid.uuid4().hex[:12]
    if not lock.try_acquire(TaskType.CHAT, task_id=task_id):
        raise LockBusyError()
    return task_id


def _sse(event: str, data: dict[str, Any]) -> str:
    """标准 SSE 帧：event + data（JSON）。事件类型：meta / token / done / error。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _as_upstream(exc: Exception) -> UpstreamError:
    if isinstance(exc, UpstreamError):
        return exc
    if isinstance(exc, asyncio.TimeoutError):
        return UpstreamError("Ollama 推理超时，已终止本次请求")
    return UpstreamError(f"对话过程异常：{type(exc).__name__}")


# ---------------------------------------------------------------- 会话 / 人设

@router.post("/session/create", response_model=ApiResponse, summary="创建会话")
async def create_session(payload: CreateSessionRequest, request: Request) -> ApiResponse:
    data = await _mgr(request).create_session(
        title=payload.title,
        persona_id=payload.persona_id,
        system_prompt=payload.system_prompt,
        profile_id=payload.profile_id,
    )
    return ok(data)


@router.get(
    "/session/{session_id}/history",
    response_model=ApiResponse,
    summary="查询会话历史（Q5 / Q7 回填）",
)
async def get_history(session_id: str, request: Request, limit: int = 200) -> ApiResponse:
    mgr = _mgr(request)
    session = await mgr.get_session(session_id)
    messages = await mgr.get_history(session_id, limit)
    profile = None
    if session.get("profile_id"):
        try:
            found = await _svc(request).get_profile(session["profile_id"])
            profile = {"id": found["id"], "name": found["name"], "avatar": found["avatar"]}
        except Exception:  # noqa: BLE001 — 档案缺失不阻断历史回填
            profile = None
    data = {
        "session_id": session_id,
        "title": session["title"],
        "persona_id": session["persona_id"],
        "system_prompt": session["system_prompt"],
        "profile_id": session.get("profile_id"),
        "profile": profile,
        "messages": messages,
        "context": {
            "max_turns": settings.CONTEXT_MAX_TURNS,
            "max_chars": settings.CONTEXT_MAX_CHARS,
            "num_ctx": settings.OLLAMA_NUM_CTX,
            "history_count": len(messages),
            "estimated_chars": sum(len(m["content"]) for m in messages),
        },
    }
    return ok(data)


@router.get("/personas", response_model=ApiResponse, summary="预设人设列表（Q6，V1.1 由表驱动）")
async def get_personas(request: Request) -> ApiResponse:
    return ok({
        "personas": await _svc(request).personas_compat(),
        "default_persona_id": settings.DEFAULT_PERSONA_ID,
    })


@router.post(
    "/session/{session_id}/persona",
    response_model=ApiResponse,
    summary="更新会话人设 / system_prompt（Q6）",
)
async def update_persona(
    session_id: str, payload: PersonaUpdateRequest, request: Request
) -> ApiResponse:
    data = await _mgr(request).update_persona(
        session_id,
        persona_id=payload.persona_id,
        system_prompt=payload.system_prompt,
    )
    keys = ("session_id", "title", "persona_id", "system_prompt", "created_at", "updated_at")
    return ok({key: data.get(key) for key in keys})


# ---------------------------------------------------------------- 非流式兜底

@router.post("/chat", response_model=ApiResponse, summary="对话（非流式兜底通道）")
async def chat(payload: ChatRequest, request: Request) -> ApiResponse:
    mgr, llm, lock = _mgr(request), _llm(request), _lock(request)
    session_id = payload.session_id
    await mgr.get_session(session_id)
    message = _validate_message(payload.message)
    cfg = await _svc(request).resolve(session_id)
    context = await mgr.build_context(
        session_id, message,
        max_turns=cfg["context_rounds"], max_chars=cfg["max_chars"],
    )
    options = _options(cfg)

    _acquire_lock(lock)
    turn = _next_turn(request)
    baseline = _baseline(request)
    started = time.perf_counter()
    reply = ""
    await baseline.begin(turn)
    try:
        # V1.6（D35 / D38）：注入锚点 → 判定 → 工具执行 → 回注，全程同一把锁；
        # 工具阶段任何异常都降级为 V1.0 原始上下文，保证默认路径零回退。
        final_messages = context.messages
        try:
            tools = _tools(request)
            prepared, specs, _ = await tools.prepare(context.messages, session_id)
            outcome = await tools.detect_and_run(
                prepared, specs, options, await tools.context(session_id)
            )
            final_messages = outcome.messages
            if outcome.calls:
                logger.info(
                    f"[chat] tools used: {[item['name'] for item in outcome.calls]} "
                    f"rounds={outcome.rounds} degraded={outcome.degraded}"
                )
        except Exception as exc:  # noqa: BLE001 — 工具层失败绝不打断对话
            logger.info(f"[chat] tool phase degraded: {type(exc).__name__}: {exc}")
            final_messages = context.messages
        result = await asyncio.wait_for(
            llm.chat(final_messages, options=options),
            timeout=settings.OLLAMA_READ_TIMEOUT + 5,
        )
        reply = strip_tool_markers(result.content)
        elapsed = (time.perf_counter() - started) * 1000
        await mgr.append_turn(session_id, message, reply, usage=result.usage)
        await baseline.end(
            turn,
            tokens=int(result.usage.get("eval_count") or 0),
            elapsed_ms=elapsed,
            ok=True,
        )
        data = ChatData(
            session_id=session_id,
            reply=reply,
            usage=result.usage,
            elapsed_ms=round(elapsed, 2),
            turn=turn,
        )
        return ok(data.model_dump())
    except Exception as exc:  # noqa: BLE001 — 兜底：任何异常都不让服务宕机
        error = _as_upstream(exc)
        elapsed = (time.perf_counter() - started) * 1000
        try:
            if reply:
                await mgr.append_turn(session_id, message, reply)
            await baseline.end(turn, elapsed_ms=elapsed, ok=False, error=error.message)
        except Exception as inner:  # noqa: BLE001
            logger.warning(f"[chat] cleanup failed: {inner}")
        logger.warning(f"[chat] failed: {error.message}")
        raise error
    finally:
        lock.release()


# ---------------------------------------------------------------- 流式主路径

@router.post("/chat/stream", summary="对话（SSE 流式主路径，Q1）")
async def chat_stream(payload: ChatRequest, request: Request):
    mgr, llm, lock = _mgr(request), _llm(request), _lock(request)
    session_id = payload.session_id
    await mgr.get_session(session_id)
    message = _validate_message(payload.message)
    cfg = await _svc(request).resolve(session_id)
    context = await mgr.build_context(
        session_id, message,
        max_turns=cfg["context_rounds"], max_chars=cfg["max_chars"],
    )
    options = _options(cfg)

    task_id = _acquire_lock(lock)
    turn = _next_turn(request)
    baseline = _baseline(request)
    cancel_event = asyncio.Event()

    async def event_stream() -> AsyncIterator[str]:
        parts: list[str] = []
        usage: dict[str, Any] = {}
        first_token_ms: float | None = None
        started = time.perf_counter()
        phase_task: asyncio.Task | None = None
        await baseline.begin(turn)
        try:
            yield _sse("meta", {
                "session_id": session_id,
                "turn": turn,
                "model": llm.current_model,
                "context": context.as_dict(),
            })
            # ---- V1.6 两阶段（T1.71 / D37 / D38）----
            # 阶段一：小 num_predict 判定 + 工具执行（整段在同一把 TaskLock 内）；
            # 阶段二：回注后重新发起流式生成。工具阶段失败一律降级为 V1.0 原始路径，
            # 中间产物只作本轮临时上下文，最终仍一次完整轮原子落库。
            final_messages = context.messages
            try:
                tools = _tools(request)
                prepared, specs, _ = await tools.prepare(context.messages, session_id)
                ctx = await tools.context(session_id)
                queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

                async def emit(phase: str, detail: dict[str, Any]) -> None:
                    # status 事件实时推送「正在查询…」，前端复用 busy/streaming 状态机
                    await queue.put(("frame", _sse("status", {"phase": phase, **detail})))

                async def collect() -> None:
                    try:
                        outcome = await tools.detect_and_run(
                            prepared, specs, options, ctx, emit
                        )
                        await queue.put(("done", outcome))
                    except Exception as exc:  # noqa: BLE001
                        await queue.put(("error", exc))

                phase_task = asyncio.create_task(collect(), name="v16-tool-phase")
                while True:
                    kind, payload = await queue.get()
                    if kind == "frame":
                        yield payload
                    elif kind == "error":
                        raise payload
                    else:
                        outcome = payload
                        break
                final_messages = outcome.messages
                if outcome.calls:
                    logger.info(
                        f"[stream] tools used: {[item['name'] for item in outcome.calls]} "
                        f"rounds={outcome.rounds} degraded={outcome.degraded}"
                    )
                yield _sse("status", {"phase": "generating"})
            except Exception as exc:  # noqa: BLE001 — 工具层失败零回退
                logger.info(f"[stream] tool phase degraded: {type(exc).__name__}: {exc}")
                final_messages = context.messages
                yield _sse("status", {"phase": "generating"})
            async for chunk in llm.chat_stream(
                final_messages, cancel_event=cancel_event, options=options
            ):
                if chunk.text:
                    parts.append(chunk.text)
                    if first_token_ms is None:
                        first_token_ms = chunk.first_token_ms
                    yield _sse("token", {"text": chunk.text})
                if chunk.done:
                    usage = chunk.usage
                    break
            reply = strip_tool_markers("".join(parts))
            elapsed = (time.perf_counter() - started) * 1000
            await mgr.append_turn(session_id, message, reply, usage=usage)
            await baseline.end(
                turn,
                tokens=int(usage.get("eval_count") or estimate_tokens(reply)),
                elapsed_ms=elapsed,
                first_token_ms=first_token_ms,
                ok=True,
            )
            yield _sse("done", {
                "session_id": session_id,
                "turn": turn,
                "reply": reply,
                "usage": usage,
                "elapsed_ms": round(elapsed, 2),
                "first_token_ms": round(first_token_ms, 2) if first_token_ms else None,
            })
        except asyncio.CancelledError:
            # 客户端断开 / 点击「停止生成」：落库已生成部分 + 释放锁
            cancel_event.set()
            if phase_task is not None and not phase_task.done():
                phase_task.cancel()
            partial = "".join(parts)
            try:
                if partial:
                    await mgr.append_turn(session_id, message, partial, usage={"partial": True})
                await baseline.end(
                    turn,
                    elapsed_ms=(time.perf_counter() - started) * 1000,
                    first_token_ms=first_token_ms,
                    ok=False,
                    error="client disconnected",
                )
            except Exception as inner:  # noqa: BLE001
                logger.warning(f"[stream] cancel cleanup failed: {inner}")
            logger.info(f"[stream] client disconnected, turn={turn}, kept {len(partial)} chars")
            raise
        except Exception as exc:  # noqa: BLE001
            cancel_event.set()
            if phase_task is not None and not phase_task.done():
                phase_task.cancel()
            error = _as_upstream(exc)
            try:
                await baseline.end(
                    turn,
                    elapsed_ms=(time.perf_counter() - started) * 1000,
                    first_token_ms=first_token_ms,
                    ok=False,
                    error=error.message,
                )
            except Exception as inner:  # noqa: BLE001
                logger.warning(f"[stream] error cleanup failed: {inner}")
            logger.warning(f"[stream] failed: {error.message}")
            yield _sse("error", {"code": int(error.code), "message": error.message})
        finally:
            # Q2 / T1.6：任何路径都必须释放锁（正常 / 异常 / 断开）
            lock.release()

    # 双保险：generator 未启动时客户端就断开，由 background 兜底释放（release 幂等）
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
        background=BackgroundTask(lock.release),
    )
