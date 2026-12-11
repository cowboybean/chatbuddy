"""V1.6 工具层（M1.6）：注册表 / 协议 / 执行器 / 编排器 / 内置实现。

对外统一入口：
    from app.tools import build_orchestrator
"""
from __future__ import annotations

from typing import Any

from app.tools.orchestrator import ToolOrchestrator, ToolOutcome
from app.tools.registry import ToolRegistry, build_registry


def build_orchestrator(db: Any, llm: Any) -> ToolOrchestrator:
    return ToolOrchestrator(db, llm, build_registry())


__all__ = ["ToolOrchestrator", "ToolOutcome", "ToolRegistry",
           "build_registry", "build_orchestrator"]
