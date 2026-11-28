"""GET /api/v1/status —— M0 冒烟基准接口。"""
from __future__ import annotations

from fastapi import APIRouter, Request

from app.config import settings
from app.schemas import ApiResponse, StatusData, ok

router = APIRouter(tags=["status"])


@router.get("/status", response_model=ApiResponse, summary="服务状态与全局任务锁状态")
async def get_status(request: Request) -> ApiResponse:
    lock = request.app.state.task_lock
    db = request.app.state.db
    data = StatusData(
        status=lock.state.value,
        app=settings.APP_NAME,
        version=settings.APP_VERSION,
        lock=lock.snapshot().as_dict(),
        database="connected" if db.connected else "unavailable",
    )
    return ok(data.model_dump())
