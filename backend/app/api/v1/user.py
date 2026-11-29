"""V1.2 用户档案接口（T1.28 / D7）。

前缀 /api/v1，统一响应外壳 code/message/data，沿用既有错误码（Q12）：
- GET /user/profile   读取用户档案（name / nickname / gender / avatar / birthday / age / signature）
- PUT /user/profile   部分更新；昵称变更会触发全部伴侣会话 system_prompt 重编译

user_profile 为全局单行，不做账号 / 登录 / 云同步（D11）。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.schemas import ApiResponse, ok

router = APIRouter(tags=["user"])


class UserProfilePayload(BaseModel):
    name: str | None = Field(default=None, max_length=30)
    nickname: str | None = Field(default=None, max_length=30)
    gender: str | None = Field(default=None, max_length=8)
    avatar: str | None = Field(default=None, max_length=8)
    birthday: str | None = Field(default=None, max_length=10)
    signature: str | None = Field(default=None, max_length=100)


@router.get("/user/profile", response_model=ApiResponse, summary="读取用户档案（V1.2）")
async def get_user_profile(request: Request) -> ApiResponse:
    return ok(await request.app.state.users.get())


@router.put("/user/profile", response_model=ApiResponse, summary="更新用户档案（V1.2）")
async def update_user_profile(payload: UserProfilePayload, request: Request) -> ApiResponse:
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)
    result = await request.app.state.users.update(data)
    # 昵称参与 compile_system_prompt：变更后同步全部伴侣会话，保证多轮一致
    synced = await request.app.state.companions.sync_all_sessions()
    return ok({**result, "synced_sessions_profiles": synced})
