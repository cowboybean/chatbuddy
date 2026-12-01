"""V1.4 发现 · 直播接口（T1.44）。

前缀 /api/v1/live，统一响应外壳 code/message/data，沿用既有错误码（Q12），
不新增错误码与 HTTP 状态码。所有接口只增不改，V1.0~V1.3 既有接口不受影响。

- GET    /live/rooms                    直播间卡片列表（含好友标记）
- GET    /live/rooms/{id}              直播间详情（含 has_history / 当前会话）
- POST   /live/rooms/{id}/enter        进入：new（清空重开）| resume（续播）
- POST   /live/rooms/{id}/round        下一轮：user（发言）| timeout（超时自动）
- GET    /live/rooms/{id}/messages     当前会话历史
- POST   /live/rooms/{id}/leave        退出（关闭会话、保留消息）
- PUT    /live/rooms/{id}/settings     直播间设置（保留字段）
- GET    /live/config                  窗口秒数等前端计时配置
"""
from __future__ import annotations

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.schemas import ApiResponse, ok

router = APIRouter(tags=["live"])


def _svc(request: Request):
    return request.app.state.live


class EnterPayload(BaseModel):
    mode: str = Field(default="new", max_length=10)


class RoundPayload(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=100)
    trigger: str = Field(default="user", max_length=10)
    message: str = Field(default="", max_length=2000)


class LeavePayload(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=100)


class SettingsPayload(BaseModel):
    reserved_fields: list = Field(default_factory=list)


@router.get("/live/config", response_model=ApiResponse, summary="直播计时配置")
async def live_config(request: Request) -> ApiResponse:
    return ok(await _svc(request).config())


@router.get("/live/rooms", response_model=ApiResponse, summary="直播节目 / 直播间卡片列表")
async def list_rooms(request: Request) -> ApiResponse:
    rooms = await _svc(request).list_rooms()
    return ok({"rooms": rooms, "total": len(rooms)})


@router.get("/live/rooms/{room_id}", response_model=ApiResponse, summary="直播间详情")
async def get_room(room_id: str, request: Request) -> ApiResponse:
    return ok(await _svc(request).get_room(room_id))


@router.post("/live/rooms/{room_id}/enter", response_model=ApiResponse, summary="进入直播间（新开 / 续播）")
async def enter_room(room_id: str, payload: EnterPayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).enter_room(room_id, payload.mode))


@router.post("/live/rooms/{room_id}/round", response_model=ApiResponse, summary="用户发言 / 超时自动回复")
async def submit_round(room_id: str, payload: RoundPayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).submit_round(
        room_id, payload.session_id, payload.trigger, payload.message,
        auto=payload.trigger == "timeout",
    ))


@router.get("/live/rooms/{room_id}/messages", response_model=ApiResponse, summary="直播间历史消息")
async def list_messages(
    room_id: str,
    request: Request,
    session_id: str = Query(..., min_length=1, max_length=100),
    limit: int = Query(200, ge=1, le=500),
) -> ApiResponse:
    messages = await _svc(request).list_messages(room_id, session_id, limit)
    return ok({"session_id": session_id, "messages": messages, "total": len(messages)})


@router.post("/live/rooms/{room_id}/leave", response_model=ApiResponse, summary="退出直播间")
async def leave_room(room_id: str, payload: LeavePayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).leave_room(room_id, payload.session_id))


@router.put("/live/rooms/{room_id}/settings", response_model=ApiResponse, summary="直播间设置（保留字段）")
async def update_settings(room_id: str, payload: SettingsPayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).update_settings(room_id, payload.reserved_fields))
