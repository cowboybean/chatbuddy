"""V1.7 发现 · 剧本杀接口（T1.75 / D49 / D50）。

前缀 /api/v1/script，统一响应外壳 code/message/data，沿用既有错误码（Q12），
不新增错误码与 HTTP 状态码；既有接口只增不改。

- GET    /script/config                    格式说明与数量 / 长度上限
- GET    /script/scripts                   剧本列表（内置标记 / 存档标记 / 会话概要）
- POST   /script/scripts                   新建自定义剧本
- GET    /script/scripts/export            导出（?ids=a,b 留空导出全部）
- POST   /script/scripts/import            导入（逐条 mode=create|overwrite）
- GET    /script/scripts/{id}              剧本详情（完整定义 + 存档 + 会话概要）
- PUT    /script/scripts/{id}              编辑自定义剧本（内置拒绝 1002）
- DELETE /script/scripts/{id}              删除自定义剧本（内置拒绝 1002）
- POST   /script/scripts/{id}/enter        进入：new | resume
- POST   /script/scripts/{id}/round        下一轮：option_a | option_b | free
- POST   /script/scripts/{id}/system       V1.7.1 场外系统提问（括号问法，不推进剧情）
- GET    /script/scripts/{id}/messages     当前会话历史消息
- POST   /script/scripts/{id}/leave        退出（关闭会话、保留消息）
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Body, Query, Request
from pydantic import BaseModel, Field

from app.config import settings
from app.schemas import ApiResponse, ok
from app.utils.exceptions import BadRequestError

router = APIRouter(tags=["script"])


def _svc(request: Request):
    return request.app.state.script


class EnterPayload(BaseModel):
    mode: str = Field(default="new", max_length=10)


class RoundPayload(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=100)
    trigger: str = Field(default="free", max_length=10)
    message: str = Field(default="", max_length=2000)


class SystemPayload(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=100)
    message: str = Field(..., min_length=1, max_length=500)


class LeavePayload(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=100)


@router.get("/script/config", response_model=ApiResponse, summary="剧本杀配置与格式说明")
async def script_config(request: Request) -> ApiResponse:
    return ok(_svc(request).config())


@router.get("/script/scripts", response_model=ApiResponse, summary="剧本列表")
async def list_scripts(request: Request) -> ApiResponse:
    scripts = await _svc(request).list_scripts()
    return ok({"scripts": scripts, "total": len(scripts)})


@router.post("/script/scripts", response_model=ApiResponse, summary="新建自定义剧本")
async def create_script(request: Request, payload: dict = Body(...)) -> ApiResponse:
    return ok(await _svc(request).create_script(payload))


@router.get("/script/scripts/export", response_model=ApiResponse, summary="导出剧本（chatbuddy.script/v1）")
async def export_scripts(request: Request, ids: str = Query("", max_length=2000)) -> ApiResponse:
    wanted = [item.strip() for item in (ids or "").split(",") if item.strip()]
    return ok(await _svc(request).export_scripts(wanted))


@router.post("/script/scripts/import", response_model=ApiResponse, summary="导入剧本（create / overwrite）")
async def import_scripts(request: Request) -> ApiResponse:
    raw = await request.body()
    if len(raw) > settings.SCRIPT_MAX_IMPORT_BYTES:
        raise BadRequestError("导入文件超过大小上限")
    try:
        payload = json.loads(raw or b"{}")
    except ValueError as exc:
        raise BadRequestError("导入文件不是有效的 JSON") from exc
    return ok(await _svc(request).import_scripts(payload, size_bytes=len(raw)))


@router.get("/script/scripts/{script_id}", response_model=ApiResponse, summary="剧本详情")
async def get_script(script_id: str, request: Request) -> ApiResponse:
    return ok(await _svc(request).get_script(script_id))


@router.put("/script/scripts/{script_id}", response_model=ApiResponse, summary="编辑自定义剧本")
async def update_script(script_id: str, request: Request, payload: dict = Body(...)) -> ApiResponse:
    return ok(await _svc(request).update_script(script_id, payload))


@router.delete("/script/scripts/{script_id}", response_model=ApiResponse, summary="删除自定义剧本")
async def delete_script(script_id: str, request: Request) -> ApiResponse:
    return ok(await _svc(request).delete_script(script_id))


@router.post("/script/scripts/{script_id}/enter", response_model=ApiResponse, summary="进入剧本（新开 / 续玩）")
async def enter_script(script_id: str, payload: EnterPayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).enter_script(script_id, payload.mode))


@router.post("/script/scripts/{script_id}/round", response_model=ApiResponse, summary="下一轮（A/B 选项或自由输入）")
async def script_round(script_id: str, payload: RoundPayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).submit_round(
        script_id, payload.session_id, payload.trigger, payload.message,
    ))


@router.post("/script/scripts/{script_id}/system", response_model=ApiResponse, summary="场外系统提问（V1.7.1）")
async def system_hint(script_id: str, payload: SystemPayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).answer_system(script_id, payload.session_id, payload.message))


@router.get("/script/scripts/{script_id}/messages", response_model=ApiResponse, summary="剧本会话历史消息")
async def script_messages(
    script_id: str,
    request: Request,
    session_id: str = Query(..., min_length=1, max_length=100),
    limit: int = Query(200, ge=1, le=500),
) -> ApiResponse:
    messages = await _svc(request).list_messages(script_id, session_id, limit)
    return ok({"session_id": session_id, "messages": messages, "total": len(messages)})


@router.post("/script/scripts/{script_id}/leave", response_model=ApiResponse, summary="退出剧本")
async def leave_script(script_id: str, payload: LeavePayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).leave_script(script_id, payload.session_id))
