"""统一响应结构与错误码（T0.3 基线 + T1.4 M1 扩展）。

HTTP 语义（Q12）：业务错误一律 200 + code；仅 5000 内部错误用 500。
Q2 特例：任务锁忙保留 423（规格书 V1.2 / 4.3「互斥 + 立即拒绝」），
前端按 code 判定，不依赖 HTTP 状态。
"""
from __future__ import annotations

from enum import IntEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class ErrorCode(IntEnum):
    """业务码（与 HTTP 状态解耦）。"""

    OK = 0
    TASK_LOCKED = 1001          # 锁忙立即拒绝（M1 任务约定「占用返回 1001」）
    INVALID_PARAM = 1002        # 参数错误（M0 的 1001 让位给锁忙）
    NOT_FOUND = 1004
    TASK_LOCKED_LEGACY = 2001   # 兼容 M0 基线码，前端同时识别 1001 / 2001
    NOT_INITIALIZED = 2002
    UPSTREAM_ERROR = 5001       # Ollama / ComfyUI / TTS 上游异常
    INTERNAL_ERROR = 5000


class ApiResponse(BaseModel):
    """所有 /api/v1 接口的统一响应外壳。"""

    code: int = Field(default=int(ErrorCode.OK), description="业务码，0 表示成功")
    message: str = "ok"
    data: Any = None


# ---- 请求模型 ----

class CreateSessionRequest(BaseModel):
    title: str | None = Field(default=None, max_length=100)
    persona_id: str | None = Field(default=None, max_length=50)
    system_prompt: str | None = Field(default=None, max_length=2000)
    # V1.1（T1.18）：可选绑定伴侣；不传则用默认伴侣
    profile_id: str | None = Field(default=None, max_length=50)


class PersonaUpdateRequest(BaseModel):
    persona_id: str | None = Field(default=None, max_length=50)
    system_prompt: str | None = Field(default=None, max_length=2000)


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=100)
    message: str = Field(..., min_length=1, max_length=2000)

    @field_validator("session_id", "message")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("不能为空")
        return value


# ---- 响应 data 模型 ----

class SessionData(BaseModel):
    session_id: str
    title: str
    persona_id: str
    system_prompt: str
    created_at: str
    updated_at: str


class MessageData(BaseModel):
    id: int
    role: str
    content: str
    created_at: str
    token_count: int | None = None


class HistoryData(BaseModel):
    session_id: str
    title: str
    persona_id: str
    system_prompt: str
    messages: list[MessageData] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)


class ChatData(BaseModel):
    session_id: str
    reply: str
    usage: dict[str, Any] = Field(default_factory=dict)
    elapsed_ms: float = 0.0
    first_token_ms: float | None = None
    turn: int = 0


class StatusData(BaseModel):
    """GET /api/v1/status（Q5 补齐响应结构）。"""

    status: str = "idle"
    app: str = "chatbuddy"
    version: str = "1.0.0"
    lock: dict[str, Any] = Field(default_factory=dict)
    database: str = "unknown"
    model: str = ""
    ollama: str = "unknown"
    context: dict[str, Any] = Field(default_factory=dict)
    # V1.6：工具总开关只读字段
    tools_enabled: bool = False


def ok(data: Any = None, message: str = "ok") -> ApiResponse:
    return ApiResponse(code=int(ErrorCode.OK), message=message, data=data)


def fail(code: ErrorCode, message: str, data: Any = None) -> ApiResponse:
    return ApiResponse(code=int(code), message=message, data=data)
