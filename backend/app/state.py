"""全局任务锁状态机：idle / chat / image / tts。

对应 T0.4：state.py（全局任务锁 + 超时自动释放）。
Q2 拍板：一期只做「互斥 + 立即拒绝」——不排队、不重试、无优先级；
锁忙由调用方返回 409/423，超时自动释放仅作为异常路径的兜底保护。
"""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any

from loguru import logger

from app.config import settings


class TaskType(str, Enum):
    IDLE = "idle"
    CHAT = "chat"
    IMAGE = "image"
    TTS = "tts"


@dataclass(frozen=True)
class LockSnapshot:
    state: TaskType
    task_id: str | None
    held_seconds: float
    timeout_seconds: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "task_id": self.task_id,
            "held_seconds": round(self.held_seconds, 2),
            "timeout_seconds": self.timeout_seconds,
        }


class TaskLock:
    """互斥锁：非阻塞获取，拿不到就立即返回 False。"""

    def __init__(
        self,
        timeout_seconds: int | None = None,
        watchdog_interval: float = 5.0,
    ) -> None:
        self._guard = threading.Lock()
        self._state = TaskType.IDLE
        self._task_id: str | None = None
        self._since: float | None = None
        self._timeout = (
            settings.TASK_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
        )
        self._watchdog_interval = watchdog_interval
        self._watchdog: asyncio.Task | None = None

    @property
    def state(self) -> TaskType:
        return self._state

    @property
    def busy(self) -> bool:
        return self._state is not TaskType.IDLE

    def try_acquire(self, task_type: TaskType | str, task_id: str | None = None) -> bool:
        """立即尝试占用；失败立即返回 False，绝不等待、不排队（Q2）。"""
        state = TaskType(task_type)
        if state is TaskType.IDLE:
            raise ValueError("cannot acquire the lock with state 'idle'")
        if not self._guard.acquire(blocking=False):
            logger.debug(f"[lock] rejected: busy on {self._state.value}")
            return False
        self._state = state
        self._task_id = task_id
        self._since = time.monotonic()
        logger.info(f"[lock] acquired: {state.value} (task_id={task_id})")
        return True

    def release(self) -> None:
        """释放锁；未持有时静默忽略，保证幂等。"""
        if not self._guard.locked():
            return
        previous = self._state
        self._state = TaskType.IDLE
        self._task_id = None
        self._since = None
        self._guard.release()
        logger.info(f"[lock] released: {previous.value} -> idle")

    def snapshot(self) -> LockSnapshot:
        held = 0.0 if self._since is None else time.monotonic() - self._since
        return LockSnapshot(
            state=self._state,
            task_id=self._task_id,
            held_seconds=held,
            timeout_seconds=self._timeout,
        )

    def expire_if_timeout(self) -> bool:
        """超时自动释放（兜底，防止异常退出导致永久占锁）。"""
        if self._state is TaskType.IDLE or self._since is None:
            return False
        if time.monotonic() - self._since < self._timeout:
            return False
        logger.warning(
            f"[lock] timeout after {self._timeout}s, force releasing {self._state.value}"
        )
        self.release()
        return True

    async def _watch_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._watchdog_interval)
                self.expire_if_timeout()
        except asyncio.CancelledError:
            logger.debug("[lock] watchdog stopped")

    async def start_watchdog(self) -> None:
        if self._watchdog is None or self._watchdog.done():
            self._watchdog = asyncio.create_task(self._watch_loop(), name="task-lock-watchdog")
            logger.debug("[lock] watchdog started")

    async def stop_watchdog(self) -> None:
        if self._watchdog is not None and not self._watchdog.done():
            self._watchdog.cancel()
            try:
                await self._watchdog
            except asyncio.CancelledError:
                pass
        self._watchdog = None
