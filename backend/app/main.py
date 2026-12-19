"""FastAPI 入口：生命周期、静态挂载、SPA fallback、开发期 CORS。

M0（T0.3 / T0.6）基线 + M1（T1.1~T1.6）装配：
llm / session / vram_baseline 单例、启动时后台预加载模型、路由注册。
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger

from app.api.v1 import chat as chat_api
from app.api.v1 import companions as companions_api
from app.api.v1 import live as live_api
from app.api.v1 import models as models_api
from app.api.v1 import script as script_api
from app.api.v1 import status as status_api
from app.api.v1 import tools as tools_api
from app.api.v1 import user as user_api
from app.config import settings
from app.database import Database
from app.live.service import LiveService
from app.llm.ollama_client import OllamaClient
from app.llm.vram import VramBaseline
from app.model_service import ModelService
from app.profile.service import CompanionService
from app.profile.user_service import UserService
from app.schemas import ErrorCode, fail
from app.script.service import ScriptService
from app.session.manager import SessionManager
from app.state import TaskLock
from app.tools import build_orchestrator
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

    app.state.llm = OllamaClient()
    # 2026-11-30：设置页动态模型选择，启动时恢复上次保存的选择（优先于 .env）
    app.state.models = ModelService(db, app.state.llm)
    await app.state.models.restore()
    # V1.1：伴侣 / 预设 / 预置库 / 两层配置服务（共享同一 db 连接）
    app.state.companions = CompanionService(db)
    # V1.2：用户档案服务（单行，共享同一 db 连接）
    app.state.users = UserService(db)
    app.state.sessions = SessionManager(db)
    # V1.4：发现 · 直播（共享 db / llm / 全局任务锁）
    app.state.live = LiveService(db, app.state.llm, app.state.task_lock)
    # V1.6：工具层编排器（共享 db / llm，锁由 chat.py 全程持有）
    app.state.tools = build_orchestrator(db, app.state.llm)
    # V1.7：发现 · 剧本杀（共享 db / llm / 全局任务锁）
    app.state.script = ScriptService(db, app.state.llm, app.state.task_lock)
    app.state.vram_baseline = VramBaseline(lambda: app.state.llm.current_model)
    app.state.turn_counter = 0

    # T1.1：keep_alive 预加载，后台执行，不阻塞服务启动；Ollama 未就绪时仅告警
    warmup_task = asyncio.create_task(app.state.llm.warmup(), name="ollama-warmup")

    logger.info(
        f"{settings.APP_NAME} v{settings.APP_VERSION} ready | "
        f"http://{settings.HOST}:{settings.PORT}{settings.API_PREFIX}/status | db={db.db_path}"
    )
    try:
        yield
    finally:
        if not warmup_task.done():
            warmup_task.cancel()
        await app.state.llm.close()
        await app.state.task_lock.stop_watchdog()
        await db.close()
        logger.info("shutdown complete")


app = FastAPI(
    title="chatbuddy API",
    description="本地 AI 伴侣 H5 应用 · V1.7 发现 · 剧本杀：预设体验 / 导入 / 自定义创作（默认零联网）",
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
app.include_router(chat_api.router, prefix=settings.API_PREFIX)
app.include_router(models_api.router, prefix=settings.API_PREFIX)
app.include_router(companions_api.router, prefix=settings.API_PREFIX)
app.include_router(user_api.router, prefix=settings.API_PREFIX)
app.include_router(live_api.router, prefix=settings.API_PREFIX)
app.include_router(tools_api.router, prefix=settings.API_PREFIX)
app.include_router(script_api.router, prefix=settings.API_PREFIX)

# ---- 静态托管（Vite outDir = ../backend/static） ----
static_dir = settings.STATIC_DIR
assets_dir = static_dir / "assets"
if assets_dir.is_dir():
    app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")


@app.get("/{full_path:path}", include_in_schema=False, response_model=None)
async def spa_fallback(full_path: str):
    # 未知 API 路径返回统一 JSON 错误，不能回退成 index.html
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse(
            status_code=200,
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
        status_code=200,
        content=fail(
            ErrorCode.NOT_INITIALIZED,
            "前端尚未构建，请先执行 build_web.bat",
        ).model_dump(),
    )
