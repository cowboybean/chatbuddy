"""异常定义与全局异常处理器：保证错误也走统一响应结构。"""
from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from loguru import logger

from app.config import settings
from app.schemas import ApiResponse, ErrorCode, fail


class AppError(Exception):
    """业务异常基类。"""

    code: ErrorCode = ErrorCode.INTERNAL_ERROR
    http_status: int = 500
    message: str = "服务内部错误"

    def __init__(self, message: str | None = None, data: Any = None) -> None:
        self.message = message or self.message
        self.data = data
        super().__init__(self.message)


class LockBusyError(AppError):
    """Q2：锁忙立即拒绝，不做排队。"""

    code = ErrorCode.TASK_LOCKED
    http_status = settings.LOCK_BUSY_HTTP_STATUS
    message = "正在生成中，请稍后再试"


class NotFoundError(AppError):
    code = ErrorCode.NOT_FOUND
    http_status = 404
    message = "资源不存在"


class NotInitializedError(AppError):
    code = ErrorCode.NOT_INITIALIZED
    http_status = 503
    message = "前端尚未构建，请先执行 build_web.bat"


class UpstreamError(AppError):
    code = ErrorCode.UPSTREAM_ERROR
    http_status = 502
    message = "上游推理服务异常"


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        logger.warning(f"[AppError] {request.url.path}: {exc.message}")
        body: ApiResponse = fail(exc.code, exc.message, exc.data)
        return JSONResponse(status_code=exc.http_status, content=body.model_dump())

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(f"[Unhandled] {request.url.path}: {exc}")
        body: ApiResponse = fail(ErrorCode.INTERNAL_ERROR, "服务内部错误")
        return JSONResponse(status_code=500, content=body.model_dump())
