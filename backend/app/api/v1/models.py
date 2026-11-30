"""设置页动态模型选择接口（2026-11-30 临时增强，V1.0~V1.2 既有接口只增不改）。

GET  /api/v1/models          列出 Ollama 已导入模型 + 当前生效模型 + .env 默认
PUT  /api/v1/models/current  切换当前模型（即时生效、落库、无需重启）
"""
from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.schemas import ApiResponse, ok
from app.utils.exceptions import LockBusyError

router = APIRouter(tags=["models"])


class SwitchModelPayload(BaseModel):
    model: str = Field(..., min_length=1, max_length=200)


@router.get("/models", response_model=ApiResponse, summary="列出 Ollama 已导入模型与当前生效模型")
async def list_models(request: Request) -> ApiResponse:
    return ok(await request.app.state.models.snapshot())


@router.put("/models/current", response_model=ApiResponse, summary="切换当前推理模型（即时生效、无需重启）")
async def switch_model(payload: SwitchModelPayload, request: Request) -> ApiResponse:
    lock = request.app.state.task_lock
    if lock.busy:
        raise LockBusyError("正在生成中，请等本轮结束后再切换模型")
    return ok(await request.app.state.models.switch(payload.model))
