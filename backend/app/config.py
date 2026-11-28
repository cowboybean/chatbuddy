"""集中配置：所有可调项从 .env / 环境变量读取，业务代码不散落硬编码。

对应 T0.3：config.py（配置集中 + .env）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env", override=False)


def _env(key: str, default: str) -> str:
    value = os.getenv(key)
    return default if value is None or value.strip() == "" else value.strip()


def _bool(key: str, default: bool) -> bool:
    return _env(key, str(default)).lower() in {"1", "true", "yes", "on"}


def _int(key: str, default: int) -> int:
    try:
        return int(_env(key, str(default)))
    except ValueError:
        return default


def _path(key: str, default: Path) -> Path:
    raw = Path(_env(key, str(default)))
    return raw.resolve() if raw.is_absolute() else (BACKEND_DIR / raw).resolve()


@dataclass(frozen=True)
class Settings:
    APP_NAME: str = "chatbuddy"
    APP_VERSION: str = "0.1.0"
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    DEBUG: bool = True
    API_PREFIX: str = "/api/v1"

    STATIC_DIR: Path = field(default_factory=lambda: BACKEND_DIR / "static")
    DATA_DIR: Path = field(default_factory=lambda: BACKEND_DIR / "data")
    DB_PATH: Path = field(default_factory=lambda: BACKEND_DIR / "data" / "chatbuddy.db")
    LOG_DIR: Path = field(default_factory=lambda: BACKEND_DIR / "logs")

    CORS_ORIGINS: tuple[str, ...] = (
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    )

    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b-instruct-q4_K_M"
    OLLAMA_NUM_CTX: int = 4096

    # Q2：互斥 + 立即拒绝；超时自动释放兜底，防止异常路径永久占锁
    TASK_TIMEOUT_SECONDS: int = 300
    LOCK_BUSY_HTTP_STATUS: int = 423

    # Q6：默认人设收归后端配置，前端提供最小设置面板
    DEFAULT_PERSONA_ID: str = "default"
    DEFAULT_SYSTEM_PROMPT: str = "你是用户的本地 AI 伴侣，用自然、温和、简洁的中文交流。"

    LOG_LEVEL: str = "INFO"

    def __post_init__(self) -> None:
        set_ = object.__setattr__
        set_(self, "HOST", _env("APP_HOST", self.HOST))
        set_(self, "PORT", _int("APP_PORT", self.PORT))
        set_(self, "DEBUG", _bool("APP_DEBUG", self.DEBUG))
        set_(self, "API_PREFIX", _env("API_PREFIX", self.API_PREFIX).rstrip("/"))
        set_(self, "STATIC_DIR", _path("STATIC_DIR", self.STATIC_DIR))
        set_(self, "DATA_DIR", _path("DATA_DIR", self.DATA_DIR))
        set_(self, "DB_PATH", _path("DB_PATH", self.DB_PATH))
        set_(self, "LOG_DIR", _path("LOG_DIR", self.LOG_DIR))
        set_(self, "CORS_ORIGINS", tuple(
            item.strip() for item in _env("CORS_ORIGINS", ",".join(self.CORS_ORIGINS)).split(",")
            if item.strip()
        ))
        set_(self, "OLLAMA_BASE_URL", _env("OLLAMA_BASE_URL", self.OLLAMA_BASE_URL).rstrip("/"))
        set_(self, "OLLAMA_MODEL", _env("OLLAMA_MODEL", self.OLLAMA_MODEL))
        set_(self, "OLLAMA_NUM_CTX", _int("OLLAMA_NUM_CTX", self.OLLAMA_NUM_CTX))
        set_(self, "TASK_TIMEOUT_SECONDS", _int("TASK_TIMEOUT_SECONDS", self.TASK_TIMEOUT_SECONDS))
        set_(self, "LOCK_BUSY_HTTP_STATUS", _int("LOCK_BUSY_HTTP_STATUS", self.LOCK_BUSY_HTTP_STATUS))
        set_(self, "DEFAULT_PERSONA_ID", _env("DEFAULT_PERSONA_ID", self.DEFAULT_PERSONA_ID))
        set_(self, "DEFAULT_SYSTEM_PROMPT", _env("DEFAULT_SYSTEM_PROMPT", self.DEFAULT_SYSTEM_PROMPT))
        set_(self, "LOG_LEVEL", _env("LOG_LEVEL", self.LOG_LEVEL).upper())

    def ensure_dirs(self) -> None:
        for directory in (self.DATA_DIR, self.LOG_DIR, self.STATIC_DIR):
            directory.mkdir(parents=True, exist_ok=True)


settings = Settings()
