"""运行时模型选择服务（2026-11-30 临时增强）。

职责：
- 启动时从 app_state 恢复用户在设置页选中的模型（优先于 .env 默认值）；
- 列出 Ollama 已导入模型（/api/tags 为唯一动态数据源）；
- 切换当前模型：校验 tag 存在 → 落库 → 更新 OllamaClient 运行时值 → 卸载旧模型。

约束：不改 config.py / .env、不重启后端；旧 tag 随时可一键回退。
settings 两层配置表与 V1.0~V1.2 既有接口均不改动。
"""
from __future__ import annotations

import time
from typing import Any

from loguru import logger

from app.config import settings
from app.utils.exceptions import BadRequestError, UpstreamError

_KEY = "current_model"


class ModelService:
    def __init__(self, db: Any, llm: Any) -> None:
        self.db = db
        self.llm = llm
        self.source = "env"  # env | app_state，供 /status 展示

    async def restore(self) -> str:
        """启动恢复：DB 中的用户选择 > .env 默认；DB 无记录时沿用现状。"""
        row = await self.db.fetch_one("SELECT value FROM app_state WHERE key = ?", (_KEY,))
        saved = ((row or {}).get("value") or "").strip()
        name = saved or settings.OLLAMA_MODEL
        self.llm.set_model(name)
        self.source = "app_state" if saved else "env"
        source = "app_state（设置页选择）" if saved else ".env 默认"
        logger.info(f"[models] restored active model: {name} | source={source}")
        return name

    async def snapshot(self) -> dict[str, Any]:
        tags = await self.llm.list_models()
        return {
            "current": self.llm.current_model,
            "default": settings.OLLAMA_MODEL,
            "ollama_reachable": tags["reachable"],
            "models": tags["models"],
        }

    async def switch(self, name: str) -> dict[str, Any]:
        target = (name or "").strip()
        if not target or len(target) > 200:
            raise BadRequestError("模型名称不合法")

        tags = await self.llm.list_models()
        if not tags["reachable"]:
            raise UpstreamError("无法连接 Ollama，请先运行 start_ollama.bat")
        names = [item["name"] for item in tags["models"]]
        if target not in names:
            raise BadRequestError("该模型不在 Ollama 已导入列表中，请先用 pull_model.bat 导入")

        previous = self.llm.current_model
        await self.db.execute(
            "INSERT INTO app_state (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (_KEY, target, time.strftime("%Y-%m-%d %H:%M:%S")),
        )
        self.llm.set_model(target)
        self.source = "app_state"

        # 8GB 显存无法同时常驻两个大模型，切换后主动卸载旧模型释放显存
        unloaded = False
        if previous and previous != target:
            unloaded = await self.llm.unload(previous)

        logger.info(f"[models] switched: {previous} -> {target} | old_unloaded={unloaded}")
        return {
            "current": target,
            "previous": previous,
            "old_unloaded": unloaded,
            "default": settings.OLLAMA_MODEL,
            "models": tags["models"],
        }
