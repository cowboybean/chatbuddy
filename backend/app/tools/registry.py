"""V1.6 工具注册表（T1.66 / D35）。

设计口径：
- 工具清单是静态注册表，模型不能改写注册表（D42 边界）；
- 开关与 API Key 复用 V1.3 的 app_state 单行 KV 表，P0 不新增表；
- 联网类工具 requires_network=True，默认 enabled=False，
  且在网络总闸未开时强制视为关闭（D41）；
- 与 V1.4 直播「四级兜底解析」同源：不稳定模型不按格式输出时逐级降级。

本模块只定义数据结构与注册表，不执行工具、不发起网络请求。
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from loguru import logger

from app.config import settings

# ---- app_state 键（D40 / D41）----
STATE_TOOLS_ENABLED = "tools_enabled"
STATE_NETWORK_ENABLED = "tool.network.enabled"
STATE_NETWORK_API_KEY = "tool.network.api_key"

NETWORK_TOOLS = frozenset({"web_search", "get_weather", "get_news"})


def tool_state_key(name: str) -> str:
    return f"tool.{name}.enabled"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


async def state_get(db: Any, key: str, default: str | None = None) -> str | None:
    row = await db.fetch_one("SELECT value FROM app_state WHERE key = ?", (key,))
    return row["value"] if row else default


async def state_set(db: Any, key: str, value: str) -> None:
    await db.execute(
        "INSERT INTO app_state (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
        "updated_at = excluded.updated_at",
        (key, value, _now()),
    )


def _as_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class ToolContext:
    """工具执行时的只读上下文；不落库、不提供给模型任意写文件能力。"""

    db: Any
    session_id: str = ""
    profile_id: str = ""
    network_enabled: bool = False

    async def resolve_profile_id(self) -> str:
        """会话未带伴侣时按 session_id 反查，保证 P1 记忆与关系工具可用。"""
        if self.profile_id:
            return self.profile_id
        if not self.session_id:
            return ""
        row = await self.db.fetch_one(
            "SELECT profile_id FROM sessions WHERE id = ?", (self.session_id,)
        )
        self.profile_id = (row or {}).get("profile_id") or ""
        return self.profile_id


@dataclass(frozen=True)
class ParamSpec:
    name: str
    type: str = "str"           # str | int | float | bool | list | date
    required: bool = False
    default: Any = None
    max_length: int = 200
    choices: tuple[Any, ...] = ()
    hint: str = ""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    label: str                  # 中文名，供前端展示与解析第 4 级兜底
    description: str
    group: str                  # p0 | p1 | network
    parameters: dict[str, ParamSpec] = field(default_factory=dict)
    handler: Callable[[dict[str, Any], ToolContext], Awaitable[str]] | None = None
    enabled: bool = True        # 注册表静态默认值，可被 app_state 覆盖
    requires_network: bool = False
    risk_level: str = "local"   # local | network
    aliases: tuple[str, ...] = ()

    def param_hint(self) -> str:
        if not self.parameters:
            return "无参数"
        parts: list[str] = []
        for spec in self.parameters.values():
            flag = "必填" if spec.required else "可选"
            parts.append(f"{spec.name}({spec.type},{flag})")
        return "、".join(parts)


class ToolRegistry:
    """静态注册表 + app_state 覆盖层。"""

    def __init__(self, specs: list[ToolSpec]) -> None:
        self._specs: dict[str, ToolSpec] = {spec.name: spec for spec in specs}

    @property
    def names(self) -> list[str]:
        return list(self._specs)

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def all(self) -> list[ToolSpec]:
        return list(self._specs.values())

    async def globals(self, db: Any) -> tuple[bool, bool]:
        """返回 (工具总开关, 联网总闸)，未配置时取 config.py 默认值。"""
        tools_raw = await state_get(db, STATE_TOOLS_ENABLED)
        network_raw = await state_get(db, STATE_NETWORK_ENABLED)
        return (
            _as_bool(tools_raw, settings.TOOLS_ENABLED),
            _as_bool(network_raw, settings.TOOL_NETWORK_ENABLED),
        )

    async def global_enabled(self, db: Any) -> bool:
        return (await self.globals(db))[0]

    async def network_config(self, db: Any) -> dict[str, Any]:
        _, network_enabled = await self.globals(db)
        key = await state_get(db, STATE_NETWORK_API_KEY, "")
        return {
            "enabled": network_enabled,
            "api_key_set": bool((key or "").strip()),
        }

    async def effective(self, db: Any) -> list[ToolSpec]:
        """叠加 app_state 覆盖后的有效清单：关闭项不注入提示词、不执行。"""
        tools_on, network_on = await self.globals(db)
        result: list[ToolSpec] = []
        for spec in self.all():
            raw = await state_get(db, tool_state_key(spec.name))
            enabled = _as_bool(raw, spec.enabled)
            if not tools_on:
                enabled = False
            if spec.requires_network and not network_on:
                enabled = False
            result.append(replace(spec, enabled=enabled))
        return result

    async def enabled(self, db: Any) -> list[ToolSpec]:
        return [spec for spec in await self.effective(db) if spec.enabled]

    async def set_tool_enabled(self, db: Any, name: str, value: bool) -> ToolSpec:
        spec = self.get(name)
        if spec is None:
            raise KeyError(name)
        await state_set(db, tool_state_key(name), "true" if value else "false")
        logger.info(f"[tools] switch {name} -> {value}")
        for item in await self.effective(db):
            if item.name == name:
                return item
        return spec

    async def set_network(self, db: Any, *, enabled: bool | None = None,
                          api_key: str | None = None) -> dict[str, Any]:
        if enabled is not None:
            await state_set(db, STATE_NETWORK_ENABLED, "true" if enabled else "false")
        if api_key is not None:
            # Key 只存服务端 app_state，不写 .env 明文、不回显
            await state_set(db, STATE_NETWORK_API_KEY, api_key.strip())
        logger.info(f"[tools] network gate -> enabled={enabled}, key_updated={api_key is not None}")
        return await self.network_config(db)

    async def set_globals(self, db: Any, enabled: bool) -> None:
        await state_set(db, STATE_TOOLS_ENABLED, "true" if enabled else "false")


def build_registry() -> ToolRegistry:
    """延迟导入内置实现，避免 registry <-> builtin 循环依赖。"""
    from app.tools.builtin import all_specs

    return ToolRegistry(all_specs())
