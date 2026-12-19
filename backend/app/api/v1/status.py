"""GET /api/v1/status —— 服务状态、全局锁、模型与上下文配置（Q5 补齐）。"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request

from app.config import settings
from app.schemas import ApiResponse, StatusData, ok

router = APIRouter(tags=["status"])


@router.get("/status", response_model=ApiResponse, summary="服务状态与全局任务锁状态")
async def get_status(request: Request) -> ApiResponse:
    lock = request.app.state.task_lock
    db = request.app.state.db
    llm = request.app.state.llm

    try:
        health = await asyncio.wait_for(llm.health(), timeout=2.0)
    except Exception:  # noqa: BLE001
        health = {"reachable": False, "model_ready": False}

    if not health.get("reachable"):
        ollama_state = "unreachable"
    elif health.get("model_ready"):
        ollama_state = "ready"
    else:
        ollama_state = "model_missing"

    data = StatusData(
        status=lock.state.value,
        app=settings.APP_NAME,
        version=settings.APP_VERSION,
        lock=lock.snapshot().as_dict(),
        database="connected" if db.connected else "unavailable",
        model=llm.current_model,
        ollama=ollama_state,
        context={
            "max_turns": settings.CONTEXT_MAX_TURNS,
            "max_chars": settings.CONTEXT_MAX_CHARS,
            "num_ctx": settings.OLLAMA_NUM_CTX,
            "turns": request.app.state.turn_counter,
        },
    )
    payload = data.model_dump()
    # 2026-11-30 扩展：.env 默认模型（只读，供设置页展示与一键回退）
    payload["model_default"] = settings.OLLAMA_MODEL
    payload["model_source"] = request.app.state.models.source
    # V1.6：工具总开关只读字段；联网能力默认关闭、不在此暴露 Key
    try:
        tools_on, _ = await request.app.state.tools.registry.globals(db)
        payload["tools_enabled"] = tools_on
    except Exception:  # noqa: BLE001 — 状态接口不因工具层异常失败
        payload["tools_enabled"] = False
    # V1.7：剧本杀入口可用标记（只读，不暴露剧本内容）
    try:
        payload["script_enabled"] = hasattr(request.app.state, "script")
    except Exception:  # noqa: BLE001 — 状态接口不因扩展读取失败
        payload["script_enabled"] = False
    # V1.1 扩展：返回当前默认伴侣信息（V1.0 字段全部保留）
    try:
        default = await request.app.state.companions.get_default_profile()
        payload["default_profile"] = {
            "id": default["id"], "name": default["name"], "avatar": default["avatar"],
        }
        profiles = await request.app.state.companions.list_profiles()
        payload["profile_count"] = len(profiles)
    except Exception:  # noqa: BLE001 — 状态接口不因档案异常失败
        payload["default_profile"] = None
        payload["profile_count"] = 0
    # V1.2 扩展：返回当前用户简要信息（左上角头像 / 名称 / 昵称）
    try:
        user = await request.app.state.users.get()
        payload["user"] = {
            "name": user["name"], "avatar": user["avatar"], "nickname": user["nickname"],
        }
    except Exception:  # noqa: BLE001
        payload["user"] = None
    return ok(payload)
