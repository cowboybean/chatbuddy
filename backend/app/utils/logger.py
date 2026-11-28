"""日志配置（loguru）：控制台 + 滚动文件。"""
from __future__ import annotations

import sys

from loguru import logger

from app.config import settings

_CONFIGURED = False

LOG_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}:{line}</cyan> - <level>{message}</level>"
)


def configure_logging() -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    settings.LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger.remove()
    logger.add(sys.stderr, level=settings.LOG_LEVEL, format=LOG_FORMAT)
    logger.add(
        settings.LOG_DIR / "app.log",
        level="DEBUG",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{line} - {message}",
        rotation="10 MB",
        retention=7,
        encoding="utf-8",
        enqueue=True,
    )
    _CONFIGURED = True
    logger.info(f"[logging] initialized, level={settings.LOG_LEVEL}")
