"""V1.6 工具能力接口（T1.70 / D41）：清单、逐个开关、联网总闸与记忆 / 提醒入口。

沿用统一响应外壳与既有错误码，既有接口一律只增不改：
- GET  /tools                 清单（含 enabled / requires_network / risk_level）
- PUT  /tools/network         联网总闸与 API Key（Key 不回显明文）
- PUT  /tools/{name}          单个工具开关
- DELETE /tools/memories/{id} / DELETE /tools/reminders/{id}  设置页查看 / 删除入口
"""
from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.config import settings
from app.schemas import ApiResponse, ok
from app.tools.builtin.memory import (
    delete_memory_row,
    delete_reminder_row,
    list_memory_rows,
    list_reminder_rows,
)
from app.tools.registry import ToolRegistry
from app.utils.exceptions import BadRequestError, LockBusyError, NotFoundError

router = APIRouter(tags=["tools"])


def _registry(request: Request) -> ToolRegistry:
    return request.app.state.tools.registry


def _guard_lock(request: Request) -> None:
    """切换开关时若有生成任务在跑则立即拒绝（423 + 1001，与 Q2 一致）。"""
    if request.app.state.task_lock.busy:
        raise LockBusyError()


class ToolSwitchRequest(BaseModel):
    enabled: bool


class NetworkConfigRequest(BaseModel):
    enabled: bool | None = None
    api_key: str | None = Field(default=None, max_length=500)


def _tool_dict(spec) -> dict:
    return {
        "name": spec.name,
        "label": spec.label,
        "description": spec.description,
        "group": spec.group,
        "enabled": spec.enabled,
        "requires_network": spec.requires_network,
        "risk_level": spec.risk_level,
        "parameters": spec.param_hint(),
    }


@router.get("/tools", response_model=ApiResponse, summary="工具能力清单与开关状态")
async def list_tools(request: Request) -> ApiResponse:
    registry = _registry(request)
    db = request.app.state.db
    tools_on, _ = await registry.globals(db)
    effective = await registry.effective(db)
    return ok({
        "tools_enabled": tools_on,
        "tools": [_tool_dict(spec) for spec in effective],
        "network": await registry.network_config(db),
        "memories": await list_memory_rows(db),
        "reminders": await list_reminder_rows(db),
        "limits": {
            "max_rounds": settings.TOOL_MAX_ROUNDS,
            "prompt_max_chars": settings.TOOL_PROMPT_MAX_CHARS,
            "timeout_seconds": settings.TOOL_TIMEOUT_SECONDS,
            "result_max_chars": settings.TOOL_RESULT_MAX_CHARS,
        },
    })


# 注意：PUT /tools/network 必须先于 PUT /tools/{name} 注册，避免被路径参数吞掉
@router.put("/tools/network", response_model=ApiResponse,
            summary="联网能力总闸与 API Key（默认关闭，不回显明文）")
async def update_network(payload: NetworkConfigRequest, request: Request) -> ApiResponse:
    _guard_lock(request)
    if payload.enabled is None and payload.api_key is None:
        raise BadRequestError("enabled / api_key 至少提供一个")
    config = await _registry(request).set_network(
        request.app.state.db, enabled=payload.enabled, api_key=payload.api_key
    )
    return ok({"network": config})


@router.put("/tools/{name}", response_model=ApiResponse, summary="切换单个工具开关")
async def update_tool(name: str, payload: ToolSwitchRequest, request: Request) -> ApiResponse:
    _guard_lock(request)
    registry = _registry(request)
    if registry.get(name) is None:
        raise NotFoundError(f"未知工具：{name}")
    spec = await registry.set_tool_enabled(request.app.state.db, name, payload.enabled)
    return ok({"tool": _tool_dict(spec)})


@router.delete("/tools/memories/{row_id}", response_model=ApiResponse,
               summary="删除一条长期记忆")
async def remove_memory(row_id: int, request: Request) -> ApiResponse:
    _guard_lock(request)
    if not await delete_memory_row(request.app.state.db, row_id):
        raise NotFoundError("记忆不存在")
    return ok({"deleted": row_id})


@router.delete("/tools/reminders/{row_id}", response_model=ApiResponse,
               summary="删除一条本地提醒")
async def remove_reminder(row_id: int, request: Request) -> ApiResponse:
    _guard_lock(request)
    if not await delete_reminder_row(request.app.state.db, row_id):
        raise NotFoundError("提醒不存在")
    return ok({"deleted": row_id})
