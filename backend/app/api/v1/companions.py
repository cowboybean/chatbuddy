"""V1.1 新增接口（T1.16 / T1.17 / T1.19）。

前缀 /api/v1，统一响应外壳 code/message/data，沿用 V1.0 错误码（Q12）：
- /profiles                     伴侣档案 CRUD（V1.2 增 birthday 与自动推导的 age）
- /persona-presets              性格预设 CRUD 与 reset
- /preset-companions/nearby     附近的人随机推荐
- /preset-companions/{id}/add   一键添加预置伴侣
- /settings                     全局默认 / 会话覆盖两层配置读写
- /sessions                     会话列表（三栏会话列表所需，V1.1 补充新增，V1.0 接口不改）

V1.0 既有 8 个接口全部保持原语义，只在 chat.py / status.py 内做「只增不改」扩展。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.schemas import ApiResponse, ok

router = APIRouter(tags=["companions"])


def _svc(request: Request):
    return request.app.state.companions


class ProfilePayload(BaseModel):
    name: str | None = None
    alias: str | None = None
    avatar: str | None = None
    tagline: str | None = None
    call_me: str | None = None
    my_nickname: str | None = None
    relations: list[str] | None = None
    impression: str | None = None
    affinity: int | None = None
    gender: str | None = None
    birthday: str | None = None
    personality_id: str | None = None
    source: str | None = None
    preset_id: str | None = None


class PresetPayload(BaseModel):
    name: str | None = None
    description: str | None = None
    system_prompt: str | None = None


class SettingsPayload(BaseModel):
    scope: str | None = Field(default=None, max_length=20)
    session_id: str | None = Field(default=None, max_length=100)
    profile_id: str | None = None
    context_rounds: int | None = None
    max_chars: int | None = None
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    stream_enabled: bool | int | None = None


def _clean(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(exclude_unset=True)


# ---------------------------------------------------------------- 伴侣档案
@router.get("/profiles", response_model=ApiResponse, summary="伴侣列表")
async def list_profiles(request: Request) -> ApiResponse:
    return ok({"profiles": await _svc(request).list_profiles()})


@router.post("/profiles", response_model=ApiResponse, summary="添加伴侣")
async def create_profile(payload: ProfilePayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).create_profile(_clean(payload)))


@router.get("/profiles/{profile_id}", response_model=ApiResponse, summary="伴侣详情")
async def get_profile(profile_id: str, request: Request) -> ApiResponse:
    return ok(await _svc(request).get_profile(profile_id))


@router.put("/profiles/{profile_id}", response_model=ApiResponse, summary="编辑伴侣档案")
async def update_profile(profile_id: str, payload: ProfilePayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).update_profile(profile_id, _clean(payload)))


@router.delete("/profiles/{profile_id}", response_model=ApiResponse, summary="删除伴侣")
async def delete_profile(profile_id: str, request: Request) -> ApiResponse:
    return ok(await _svc(request).delete_profile(profile_id))


# ---------------------------------------------------------------- 性格预设
@router.get("/persona-presets", response_model=ApiResponse, summary="性格预设列表")
async def list_presets(request: Request) -> ApiResponse:
    return ok({"presets": await _svc(request).list_presets()})


@router.post("/persona-presets", response_model=ApiResponse, summary="新增自定义性格预设")
async def create_preset(payload: PresetPayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).create_preset(_clean(payload)))


@router.post("/persona-presets/reset", response_model=ApiResponse, summary="恢复默认性格预设")
async def reset_presets(request: Request) -> ApiResponse:
    return ok({"presets": await _svc(request).reset_presets()})


@router.put("/persona-presets/{preset_id}", response_model=ApiResponse, summary="编辑性格预设")
async def update_preset(preset_id: str, payload: PresetPayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).update_preset(preset_id, _clean(payload)))


@router.delete("/persona-presets/{preset_id}", response_model=ApiResponse, summary="删除自定义性格预设")
async def delete_preset(preset_id: str, request: Request) -> ApiResponse:
    return ok(await _svc(request).delete_preset(preset_id))


# ---------------------------------------------------------------- 附近的人 / 预置库
@router.get(
    "/preset-companions/nearby",
    response_model=ApiResponse,
    summary="附近的人：随机推荐 3 个预置伴侣",
)
async def nearby_companions(
    request: Request, count: int = Query(default=3, ge=1, le=20)
) -> ApiResponse:
    return ok({"companions": await _svc(request).nearby(count)})


@router.post(
    "/preset-companions/{preset_id}/add",
    response_model=ApiResponse,
    summary="一键添加预置伴侣为自己的伴侣",
)
async def add_preset_companion(preset_id: str, request: Request) -> ApiResponse:
    profile, already_added = await _svc(request).add_preset_companion(preset_id)
    return ok({"profile": profile, "already_added": already_added})


# ---------------------------------------------------------------- 两层配置
@router.get("/settings", response_model=ApiResponse, summary="读取配置（全局默认 / 会话覆盖）")
async def get_settings(
    request: Request,
    scope: str = Query(default="global"),
    session_id: str = Query(default=""),
) -> ApiResponse:
    return ok(await _svc(request).get_settings(scope, session_id))


@router.put("/settings", response_model=ApiResponse, summary="写入配置（全局默认 / 会话覆盖）")
async def update_settings(payload: SettingsPayload, request: Request) -> ApiResponse:
    return ok(await _svc(request).update_settings(_clean(payload)))


# ---------------------------------------------------------------- 会话列表
@router.get("/sessions", response_model=ApiResponse, summary="会话列表（微信三栏中间栏）")
async def list_sessions(
    request: Request, limit: int = Query(default=50, ge=1, le=200)
) -> ApiResponse:
    return ok({"sessions": await request.app.state.sessions.list_sessions(limit)})
