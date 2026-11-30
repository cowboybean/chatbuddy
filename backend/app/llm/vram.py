"""显存基线采样（T1.5）。

连续推理期间定时采样 nvidia-smi（显存占用 / GPU 利用率），
与首字延迟、整句耗时、token 数一起写入 logs/vram_baseline.jsonl，
为二期「生图前临时卸载 LLM」降级策略提供实测依据。
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Callable

from loguru import logger

from app.config import settings

GPU_QUERY = [
    "nvidia-smi",
    "--query-gpu=memory.used,memory.total,utilization.gpu",
    "--format=csv,noheader,nounits",
]


def sample_vram() -> dict[str, Any] | None:
    """同步采样一次；无 NVIDIA GPU / nvidia-smi 不可用时返回 None（不报错）。"""
    try:
        proc = __import__("subprocess").run(
            GPU_QUERY, capture_output=True, text=True, timeout=5, check=False
        )
        first = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else ""
        if not first:
            return None
        parts = [item.strip() for item in first.split(",")]
        return {
            "memory_used_mb": int(float(parts[0])),
            "memory_total_mb": int(float(parts[1])),
            "gpu_util_pct": float(parts[2]),
            "ts": round(time.time(), 3),
        }
    except Exception as exc:  # noqa: BLE001 — 采样失败不影响对话主链路
        logger.debug(f"[vram] sample skipped: {exc}")
        return None


async def sample_vram_async() -> dict[str, Any] | None:
    return await asyncio.to_thread(sample_vram)


class VramBaseline:
    """一次推理的显存/耗时记录器。

    用法：
        await baseline.begin(turn)
        ... 推理 ...
        await baseline.end(turn, tokens=..., elapsed_ms=..., first_token_ms=..., ok=True)
    """

    def __init__(self, model_provider: Callable[[], str] | None = None) -> None:
        # 2026-11-30：记录当前生效模型（设置页可动态切换），未注入时沿用 .env 默认
        self._model_provider = model_provider or (lambda: settings.OLLAMA_MODEL)
        self.records: list[dict[str, Any]] = []
        self._peak_used_mb = 0
        self._sampler: asyncio.Task | None = None
        self._turn = 0
        self._started = 0.0
        self._before: dict[str, Any] | None = None
        self._log_path: Path = settings.LOG_DIR / "vram_baseline.jsonl"

    async def begin(self, turn: int) -> dict[str, Any] | None:
        self._turn = turn
        self._started = time.perf_counter()
        self._before = await sample_vram_async()
        if self._before:
            self._peak_used_mb = max(self._peak_used_mb, self._before["memory_used_mb"])
        if settings.VRAM_SAMPLE_ENABLED and settings.VRAM_SAMPLE_INTERVAL > 0:
            self._sampler = asyncio.create_task(self._sample_loop(), name=f"vram-sampler-{turn}")
        return self._before

    async def _sample_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(settings.VRAM_SAMPLE_INTERVAL)
                snap = await sample_vram_async()
                if snap:
                    self._peak_used_mb = max(self._peak_used_mb, snap["memory_used_mb"])
        except asyncio.CancelledError:
            pass

    async def end(
        self,
        turn: int,
        *,
        tokens: int = 0,
        elapsed_ms: float = 0.0,
        first_token_ms: float | None = None,
        ok: bool = True,
        error: str = "",
    ) -> dict[str, Any]:
        if self._sampler is not None:
            self._sampler.cancel()
            try:
                await self._sampler
            except asyncio.CancelledError:
                pass
            self._sampler = None
        after = await sample_vram_async()
        if after:
            self._peak_used_mb = max(self._peak_used_mb, after["memory_used_mb"])
        record = {
            "turn": turn,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "model": self._model_provider(),
            "ok": ok,
            "error": error,
            "tokens": tokens,
            "elapsed_ms": round(elapsed_ms, 2),
            "first_token_ms": round(first_token_ms, 2) if first_token_ms is not None else None,
            "vram_before_mb": self._before["memory_used_mb"] if self._before else None,
            "vram_after_mb": after["memory_used_mb"] if after else None,
            "vram_peak_mb": self._peak_used_mb or None,
            "vram_total_mb": after["memory_total_mb"] if after else None,
            "gpu_util_pct": after["gpu_util_pct"] if after else None,
        }
        self.records.append(record)
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            with self._log_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[vram] write baseline failed: {exc}")
        logger.info(
            f"[vram] turn={turn} ok={ok} elapsed={record['elapsed_ms']}ms "
            f"first_token={record['first_token_ms']}ms peak={record['vram_peak_mb']}MB"
        )
        return record

    def summary(self) -> dict[str, Any]:
        if not self.records:
            return {"turns": 0}
        finished = [r for r in self.records if r["ok"]]
        latencies = [r["elapsed_ms"] for r in finished]
        firsts = [r["first_token_ms"] for r in finished if r["first_token_ms"] is not None]
        peaks = [r["vram_peak_mb"] for r in self.records if r["vram_peak_mb"]]
        return {
            "turns": len(self.records),
            "ok_turns": len(finished),
            "failed_turns": len(self.records) - len(finished),
            "avg_elapsed_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
            "max_elapsed_ms": round(max(latencies), 2) if latencies else None,
            "avg_first_token_ms": round(sum(firsts) / len(firsts), 2) if firsts else None,
            "max_first_token_ms": round(max(firsts), 2) if firsts else None,
            "peak_vram_mb": max(peaks) if peaks else None,
            "vram_total_mb": next((r["vram_total_mb"] for r in self.records if r["vram_total_mb"]), None),
        }
