"""集中配置：所有可调项从 .env / 环境变量读取，业务代码不散落硬编码。

对应 T0.3（M0 基线）与 T1.1~T1.3（M1 扩展）。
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


def _float(key: str, default: float) -> float:
    try:
        return float(_env(key, str(default)))
    except ValueError:
        return default


def _path(key: str, default: Path) -> Path:
    raw = Path(_env(key, str(default)))
    return raw.resolve() if raw.is_absolute() else (BACKEND_DIR / raw).resolve()


@dataclass(frozen=True)
class Settings:
    APP_NAME: str = "chatbuddy"
    # V1.6（D42）：结束自 V1.4 起多版不改版本号的惯例，与 tag 对齐
    # V1.7（D50）：APP_VERSION 1.6.0 -> 1.7.0 全链路同步
    APP_VERSION: str = "1.7.0"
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

    # ---- Ollama（T1.1）----
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "qwen3.6:35b-a3b-iq2m"
    OLLAMA_NUM_CTX: int = 4096
    OLLAMA_KEEP_ALIVE: str = "5m"
    OLLAMA_CONNECT_TIMEOUT: float = 5.0
    OLLAMA_READ_TIMEOUT: float = 300.0
    OLLAMA_PRELOAD_ON_STARTUP: bool = True
    # V1.4.1：思考型模型（qwen3 等）默认会把 num_predict 全用在 reasoning 上，
    # 导致 content 为空、直播只能走兜底文案。默认关闭思考，需要时可置 1 打开。
    OLLAMA_THINK: bool = False

    # ---- 上下文裁剪（T1.3）：4K 窗口，按轮数 + 长度双阈值 ----
    CONTEXT_MAX_TURNS: int = 20
    CONTEXT_MAX_CHARS: int = 12000
    MAX_MESSAGE_CHARS: int = 2000
    MAX_SYSTEM_PROMPT_CHARS: int = 2000

    # Q2：互斥 + 立即拒绝；超时自动释放兜底，防止异常路径永久占锁
    TASK_TIMEOUT_SECONDS: int = 300
    LOCK_BUSY_HTTP_STATUS: int = 423

    # Q6：默认人设收归后端配置，前端提供最小设置面板
    DEFAULT_PERSONA_ID: str = "default"
    DEFAULT_SYSTEM_PROMPT: str = "你是用户的本地 AI 伴侣，用自然、温和、简洁的中文交流。"

    # ---- 显存基线（T1.5）----
    VRAM_SAMPLE_ENABLED: bool = True
    VRAM_SAMPLE_INTERVAL: float = 1.0

    # ---- V1.4 发现 · 直播（T1.42）----
    # 伴侣每轮回复后的用户发言窗口秒数（默认 3 分钟；验收可配短窗口）
    LIVE_WINDOW_SECONDS: int = 180
    # 超时自动回复：上一轮无弹幕时是否跳过该轮
    LIVE_TIMEOUT_REQUIRE_DANMAKU: bool = True
    # 直播回复的最大生成 token 数（结构化 5 项，控制在合理长度）
    LIVE_MAX_TOKENS: int = 700
    # 好友聊天记录摘要取最近 N 条消息
    LIVE_SUMMARY_MESSAGES: int = 12

    # ---- V1.6 工具层（T1.70 / D37 / D41）----
    TOOLS_ENABLED: bool = True            # 工具总开关（app_state 可覆盖）
    TOOL_MAX_ROUNDS: int = 2              # 单轮最多工具执行轮次
    TOOL_TIMEOUT_SECONDS: int = 5         # 单工具超时
    TOOL_RESULT_MAX_CHARS: int = 500      # 工具结果截断
    TOOL_PROMPT_MAX_CHARS: int = 800      # 注入 system_prompt 的锚点 + 清单总长上限
    TOOL_NETWORK_ENABLED: bool = False    # 联网总闸，默认关闭（D41）

    # ---- V1.7 发现 · 剧本杀（T1.75 / D45 / D47 / D49）----
    SCRIPT_MAX_TOKENS: int = 900          # 每轮 6 项结构化输出的最大生成 token 数
    SCRIPT_SUMMARY_MESSAGES: int = 12     # 上下文压缩取最近 N 条消息
    SCRIPT_MAX_STAGE_ROUNDS: int = 8      # 单阶段超轮次强制收敛
    SCRIPT_MAX_STAGES: int = 8
    SCRIPT_MAX_ROLES: int = 8
    SCRIPT_MAX_CLUES: int = 24
    SCRIPT_MAX_ENDINGS: int = 6
    SCRIPT_OPTION_COUNT: int = 2          # A / B 固定两项（D44）
    SCRIPT_MAX_IMPORT_BYTES: int = 262144 # 单个导入文件大小上限 256 KB
    FALLBACK_NARRATION: str = "场面安静了一瞬，所有人都在等你的下一步。"
    FALLBACK_OPTION_A: str = "继续追问眼前这个人"
    FALLBACK_OPTION_B: str = "换个方向，看看别处"

    LOG_LEVEL: str = "INFO"

    def __post_init__(self) -> None:
        set_ = object.__setattr__
        set_(self, "APP_VERSION", _env("APP_VERSION", self.APP_VERSION))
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
        set_(self, "OLLAMA_KEEP_ALIVE", _env("OLLAMA_KEEP_ALIVE", self.OLLAMA_KEEP_ALIVE))
        set_(self, "OLLAMA_CONNECT_TIMEOUT", _float("OLLAMA_CONNECT_TIMEOUT", self.OLLAMA_CONNECT_TIMEOUT))
        set_(self, "OLLAMA_READ_TIMEOUT", _float("OLLAMA_READ_TIMEOUT", self.OLLAMA_READ_TIMEOUT))
        set_(self, "OLLAMA_PRELOAD_ON_STARTUP", _bool("OLLAMA_PRELOAD_ON_STARTUP", self.OLLAMA_PRELOAD_ON_STARTUP))
        set_(self, "OLLAMA_THINK", _bool("OLLAMA_THINK", self.OLLAMA_THINK))
        set_(self, "CONTEXT_MAX_TURNS", _int("CONTEXT_MAX_TURNS", self.CONTEXT_MAX_TURNS))
        set_(self, "CONTEXT_MAX_CHARS", _int("CONTEXT_MAX_CHARS", self.CONTEXT_MAX_CHARS))
        set_(self, "MAX_MESSAGE_CHARS", _int("MAX_MESSAGE_CHARS", self.MAX_MESSAGE_CHARS))
        set_(self, "MAX_SYSTEM_PROMPT_CHARS", _int("MAX_SYSTEM_PROMPT_CHARS", self.MAX_SYSTEM_PROMPT_CHARS))
        set_(self, "TASK_TIMEOUT_SECONDS", _int("TASK_TIMEOUT_SECONDS", self.TASK_TIMEOUT_SECONDS))
        set_(self, "LOCK_BUSY_HTTP_STATUS", _int("LOCK_BUSY_HTTP_STATUS", self.LOCK_BUSY_HTTP_STATUS))
        set_(self, "DEFAULT_PERSONA_ID", _env("DEFAULT_PERSONA_ID", self.DEFAULT_PERSONA_ID))
        set_(self, "DEFAULT_SYSTEM_PROMPT", _env("DEFAULT_SYSTEM_PROMPT", self.DEFAULT_SYSTEM_PROMPT))
        set_(self, "VRAM_SAMPLE_ENABLED", _bool("VRAM_SAMPLE_ENABLED", self.VRAM_SAMPLE_ENABLED))
        set_(self, "VRAM_SAMPLE_INTERVAL", _float("VRAM_SAMPLE_INTERVAL", self.VRAM_SAMPLE_INTERVAL))
        set_(self, "LIVE_WINDOW_SECONDS", max(2, _int("LIVE_WINDOW_SECONDS", self.LIVE_WINDOW_SECONDS)))
        set_(self, "LIVE_TIMEOUT_REQUIRE_DANMAKU", _bool("LIVE_TIMEOUT_REQUIRE_DANMAKU", self.LIVE_TIMEOUT_REQUIRE_DANMAKU))
        set_(self, "LIVE_MAX_TOKENS", _int("LIVE_MAX_TOKENS", self.LIVE_MAX_TOKENS))
        set_(self, "LIVE_SUMMARY_MESSAGES", _int("LIVE_SUMMARY_MESSAGES", self.LIVE_SUMMARY_MESSAGES))
        set_(self, "TOOLS_ENABLED", _bool("TOOLS_ENABLED", self.TOOLS_ENABLED))
        set_(self, "TOOL_MAX_ROUNDS", max(1, _int("TOOL_MAX_ROUNDS", self.TOOL_MAX_ROUNDS)))
        set_(self, "TOOL_TIMEOUT_SECONDS", max(1, _int("TOOL_TIMEOUT_SECONDS", self.TOOL_TIMEOUT_SECONDS)))
        set_(self, "TOOL_RESULT_MAX_CHARS", max(50, _int("TOOL_RESULT_MAX_CHARS", self.TOOL_RESULT_MAX_CHARS)))
        set_(self, "TOOL_PROMPT_MAX_CHARS", max(200, _int("TOOL_PROMPT_MAX_CHARS", self.TOOL_PROMPT_MAX_CHARS)))
        set_(self, "TOOL_NETWORK_ENABLED", _bool("TOOL_NETWORK_ENABLED", self.TOOL_NETWORK_ENABLED))
        set_(self, "SCRIPT_MAX_TOKENS", _int("SCRIPT_MAX_TOKENS", self.SCRIPT_MAX_TOKENS))
        set_(self, "SCRIPT_SUMMARY_MESSAGES", max(1, _int("SCRIPT_SUMMARY_MESSAGES", self.SCRIPT_SUMMARY_MESSAGES)))
        set_(self, "SCRIPT_MAX_STAGE_ROUNDS", max(1, _int("SCRIPT_MAX_STAGE_ROUNDS", self.SCRIPT_MAX_STAGE_ROUNDS)))
        set_(self, "SCRIPT_MAX_STAGES", max(1, _int("SCRIPT_MAX_STAGES", self.SCRIPT_MAX_STAGES)))
        set_(self, "SCRIPT_MAX_ROLES", max(1, _int("SCRIPT_MAX_ROLES", self.SCRIPT_MAX_ROLES)))
        set_(self, "SCRIPT_MAX_CLUES", max(1, _int("SCRIPT_MAX_CLUES", self.SCRIPT_MAX_CLUES)))
        set_(self, "SCRIPT_MAX_ENDINGS", max(1, _int("SCRIPT_MAX_ENDINGS", self.SCRIPT_MAX_ENDINGS)))
        set_(self, "SCRIPT_OPTION_COUNT", max(2, _int("SCRIPT_OPTION_COUNT", self.SCRIPT_OPTION_COUNT)))
        set_(self, "SCRIPT_MAX_IMPORT_BYTES", max(1024, _int("SCRIPT_MAX_IMPORT_BYTES", self.SCRIPT_MAX_IMPORT_BYTES)))
        set_(self, "FALLBACK_NARRATION", _env("FALLBACK_NARRATION", self.FALLBACK_NARRATION))
        set_(self, "FALLBACK_OPTION_A", _env("FALLBACK_OPTION_A", self.FALLBACK_OPTION_A))
        set_(self, "FALLBACK_OPTION_B", _env("FALLBACK_OPTION_B", self.FALLBACK_OPTION_B))
        set_(self, "LOG_LEVEL", _env("LOG_LEVEL", self.LOG_LEVEL).upper())

    def ensure_dirs(self) -> None:
        for directory in (self.DATA_DIR, self.LOG_DIR, self.STATIC_DIR):
            directory.mkdir(parents=True, exist_ok=True)


settings = Settings()
