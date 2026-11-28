"""统一响应结构与错误码。

对应 T0.3：schemas.py（统一响应 + 错误码）；Q2 定义锁冲突 HTTP 状态 423。
"""
from __future__ import annotations

from enum import IntEnum
from typing import Any

from pydantic import BaseModel, Field


class ErrorCode(IntEnum):
    """业务码（与 HTTP 状态解耦，HTTP 状态另由异常/响应指定）。"""

    OK = 0
    INVALID_PARAM = 1001
    NOT_FOUND = 1004
    TASK_LOCKED = 2001          # 锁忙，立即拒绝（Q2）
    NOT_INITIALIZED = 2002      # 前端尚未构建 / 依赖未就绪
    UPSTREAM_ERROR = 5001       # Ollama / ComfyUI / TTS 上游异常
    INTERNAL_ERROR = 5000


class ApiResponse(BaseModel):
    """所有 /api/v1 接口的统一响应外壳。"""

    code: int = Field(default=int(ErrorCode.OK), description="业务码，0 表示成功")
    message: str = "ok"
    data: Any = None


class StatusData(BaseModel):
    """GET /api/v1/status 的 data。"""

    status: str = "idle"
    app: str = "chatbuddy"
    version: str = "0.1.0"
    lock: dict[str, Any] = Field(default_factory=dict)
    database: str = "unknown"


def ok(data: Any = None, message: str = "ok") -> ApiResponse:
    return ApiResponse(code=int(ErrorCode.OK), message=message, data=data)


def fail(code: ErrorCode, message: str, data: Any = None) -> ApiResponse:
    return ApiResponse(code=int(code), message=message, data=data)
