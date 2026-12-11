"""V1.6 内置工具装配：P0 六个本地工具 + P1 记忆 / 提醒 / 统计 + 联网占位。"""
from __future__ import annotations

from app.tools.builtin.local import LOCAL_SPECS
from app.tools.builtin.memory import MEMORY_SPECS
from app.tools.builtin.network import NETWORK_SPECS
from app.tools.registry import ToolSpec


def all_specs() -> list[ToolSpec]:
    return [*LOCAL_SPECS, *MEMORY_SPECS, *NETWORK_SPECS]


__all__ = ["all_specs", "LOCAL_SPECS", "MEMORY_SPECS", "NETWORK_SPECS"]
