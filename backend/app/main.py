"""FastAPI 入口：生命周期、静态挂载、SPA fallback、开发期 CORS（T0.3 / T0.6）。"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger

from app.api.v1 import status as status_api
from app.config import settings
from app.database import Database
from app.schemas import ErrorCode, fail
from app.state import TaskLock
from app.utils.exceptions import register_exception_handlers
from app.utils.logger import configure_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings.ensure_dirs()

    db = Database()
    await db.connect()
    await db.init_schema()
    app.state.db = db

    app.state.task_lock = TaskLock()
    await app.state.task_lock.start_watchdog()

    logger.info(
        f"{settings.APP_NAME} v{settings.APP_VERSION} ready | "
        f"http://{settings.HOST}:{settings.PORT}{settings.API_PREFIX}/status | db={db.db_path}"
    )
    try:
        yield
    finally:
        await app.state.task_lock.stop_watchdog()
        await db.close()
        logger.info("shutdown complete")


app = FastAPI(
    title="chatbuddy API",
    description="本地 AI 伴侣 H5 应用 · M0 脚手架",
    version=settings.APP_VERSION,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
)

# 开发期 CORS：允许 5173 Vite dev server 直连 8000
if settings.DEBUG:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.CORS_ORIGINS),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

register_exception_handlers(app)
app.include_router(status_api.router, prefix=settings.API_PREFIX)

# ---- 静态托管（Vite outDir = ../backend/static） ----
# 构建产物在 assets/ 下用 StaticFiles 挂载；SPA fallback 同时兜底其它静态文件，
# 这样「先后端启动、后 build_web.bat」的顺序也不会 404。
static_dir = settings.STATIC_DIR
assets_dir = static_dir / "assets"
if assets_dir.is_dir():
    app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")


@app.get("/{full_path:path}", include_in_schema=False, response_model=None)
async def spa_fallback(full_path: str):
    # 未知 API 路径返回统一 JSON 错误，不能回退成 index.html
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse(
            status_code=404,
            content=fail(ErrorCode.NOT_FOUND, "API not found").model_dump(),
        )

    if full_path:
        candidate = (static_dir / full_path).resolve()
        # 目录穿越防护：只允许 static_dir 之内的文件
        if static_dir.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(candidate)

    index = static_dir / "index.html"
    if index.is_file():
        return FileResponse(index)  # SPA fallback

    return JSONResponse(
        status_code=503,
        content=fail(
            ErrorCode.NOT_INITIALIZED,
            "前端尚未构建，请先执行 build_web.bat",
        ).model_dump(),
    )
