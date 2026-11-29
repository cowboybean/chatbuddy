"""Ollama 客户端封装（T1.1）。

职责：
- httpx 调用 /api/chat，同时提供流式生成器与非流式调用；
- 流式开关、连接/读取超时、keep_alive 启动时预加载；
- 上游异常 → 统一错误码 5001（UpstreamError）；
- 流式支持中途取消（cancel_event / generator 关闭即断开连接）；
- 首字延迟、token 用量、耗时统计，供 T1.5 显存基线消费。
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx
from loguru import logger

from app.config import settings
from app.utils.exceptions import UpstreamError


@dataclass
class ChatResult:
    content: str
    usage: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0
    first_token_ms: float | None = None


@dataclass
class StreamChunk:
    text: str = ""
    done: bool = False
    first_token: bool = False
    usage: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0
    first_token_ms: float | None = None


def _usage(data: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "prompt_eval_count", "eval_count", "total_duration",
        "load_duration", "prompt_eval_duration", "eval_duration",
    )
    return {key: data.get(key) for key in keys if data.get(key) is not None}


def _map_upstream_error(exc: Exception) -> UpstreamError:
    """httpx / 解析异常 → 统一上游错误（不把原始异常泄漏到前端）。"""
    if isinstance(exc, httpx.ConnectError):
        return UpstreamError("无法连接 Ollama，请先运行 start_ollama.bat")
    if isinstance(exc, (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)):
        return UpstreamError("Ollama 推理超时，已终止本次请求")
    if isinstance(exc, httpx.TimeoutException):
        return UpstreamError("Ollama 请求超时")
    if isinstance(exc, httpx.HTTPStatusError):
        return UpstreamError(f"Ollama 返回异常状态 {exc.response.status_code}")
    if isinstance(exc, (json.JSONDecodeError, ValueError, KeyError)):
        return UpstreamError("Ollama 返回数据格式异常")
    return UpstreamError(f"Ollama 调用失败：{type(exc).__name__}")


class OllamaClient:
    """单实例 AsyncClient，应用生命周期内复用连接池。"""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        num_ctx: int | None = None,
    ) -> None:
        self.base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
        self.model = model or settings.OLLAMA_MODEL
        self.num_ctx = num_ctx or settings.OLLAMA_NUM_CTX
        self.keep_alive = settings.OLLAMA_KEEP_ALIVE
        self._client: httpx.AsyncClient | None = None

    def _timeout(self, read: float | None = None) -> httpx.Timeout:
        return httpx.Timeout(
            read or settings.OLLAMA_READ_TIMEOUT,
            connect=settings.OLLAMA_CONNECT_TIMEOUT,
            write=10.0,
            pool=10.0,
        )

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self._timeout(),
                limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
            )
        return self._client

    def _payload(self, messages: list[dict[str, str]], stream: bool, **extra: Any) -> dict[str, Any]:
        options: dict[str, Any] = {"num_ctx": self.num_ctx}
        options.update(extra.pop("options", {}))
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "keep_alive": self.keep_alive,
            "options": options,
        }
        payload.update(extra)
        return payload

    async def health(self) -> dict[str, Any]:
        """GET /api/tags：探测可达性与模型是否就绪（/status 消费）。"""
        try:
            client = await self._get_client()
            resp = await client.get("/api/tags", timeout=self._timeout(read=5.0))
            resp.raise_for_status()
            names = [item.get("name", "") for item in resp.json().get("models", [])]
            ready = any(name == self.model or name.split(":")[0] == self.model.split(":")[0] for name in names)
            return {"reachable": True, "models": names, "model_ready": ready}
        except Exception as exc:  # noqa: BLE001 — 健康探测失败不抛业务异常
            logger.debug(f"[ollama] health check failed: {exc}")
            return {"reachable": False, "models": [], "model_ready": False}

    async def warmup(self) -> bool:
        """启动时预加载模型（keep_alive），失败不阻塞服务启动。"""
        if not settings.OLLAMA_PRELOAD_ON_STARTUP:
            return False
        try:
            client = await self._get_client()
            payload = self._payload(
                [{"role": "user", "content": "你好"}],
                stream=False,
                options={"num_predict": 1},
            )
            started = time.perf_counter()
            resp = await client.post("/api/chat", json=payload, timeout=self._timeout(read=180.0))
            resp.raise_for_status()
            elapsed = (time.perf_counter() - started) * 1000
            logger.info(f"[ollama] warmup ok: {self.model} in {elapsed:.0f} ms (keep_alive={self.keep_alive})")
            return True
        except Exception as exc:  # noqa: BLE001 — 未安装 Ollama 时服务仍可用
            logger.warning(f"[ollama] warmup skipped: {_map_upstream_error(exc).message}")
            return False

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        cancel_event: asyncio.Event | None = None,
        options: dict[str, Any] | None = None,
    ) -> ChatResult:
        """非流式对话（/chat 兜底通道）。

        V1.1：options 由两层配置透传 Ollama（temperature / top_p / num_predict）；
        不传时与 V1.0 完全一致（仅 num_ctx）。
        """
        payload = self._payload(messages, stream=False, options=options or {})
        started = time.perf_counter()
        try:
            client = await self._get_client()
            if cancel_event is not None and cancel_event.is_set():
                raise UpstreamError("请求已取消")
            resp = await client.post("/api/chat", json=payload, timeout=self._timeout())
            resp.raise_for_status()
            data = resp.json()
            if data.get("error"):
                raise UpstreamError(f"Ollama: {data['error']}")
            content = (data.get("message") or {}).get("content", "")
            elapsed = (time.perf_counter() - started) * 1000
            result = ChatResult(content=content, usage=_usage(data), elapsed_ms=elapsed)
            logger.info(
                f"[ollama] chat done: {len(content)} chars, {elapsed:.0f} ms, "
                f"eval={result.usage.get('eval_count')}"
            )
            return result
        except UpstreamError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _map_upstream_error(exc) from exc

    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        *,
        cancel_event: asyncio.Event | None = None,
        options: dict[str, Any] | None = None,
    ) -> AsyncIterator[StreamChunk]:
        """流式对话（/chat/stream 主路径）：逐块 yield token，末尾 yield done。

        取消方式：cancel_event 置位、或调用方关闭生成器（async with 自动断开连接）。
        V1.1：options 由两层配置透传，默认不传时与 V1.0 一致。
        """
        payload = self._payload(messages, stream=True, options=options or {})
        started = time.perf_counter()
        first_token_ms: float | None = None
        usage: dict[str, Any] = {}
        try:
            client = await self._get_client()
            async with client.stream(
                "POST", "/api/chat", json=payload, timeout=self._timeout()
            ) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode("utf-8", errors="replace")[:300]
                    raise UpstreamError(f"Ollama 返回异常状态 {resp.status_code}: {body}")
                async for raw_line in resp.aiter_lines():
                    if cancel_event is not None and cancel_event.is_set():
                        logger.info("[ollama] stream cancelled by client")
                        return
                    line = raw_line.strip()
                    if not line:
                        continue
                    data = json.loads(line)
                    if data.get("error"):
                        raise UpstreamError(f"Ollama: {data['error']}")
                    token = (data.get("message") or {}).get("content", "")
                    done = bool(data.get("done"))
                    if done:
                        usage = _usage(data)
                    if first_token_ms is None and token:
                        first_token_ms = (time.perf_counter() - started) * 1000
                    if token or done:
                        yield StreamChunk(
                            text=token,
                            done=done,
                            first_token=bool(token) and first_token_ms is not None and not done,
                            usage=usage if done else {},
                            elapsed_ms=(time.perf_counter() - started) * 1000,
                            first_token_ms=first_token_ms,
                        )
                    if done:
                        return
        except asyncio.CancelledError:
            logger.info("[ollama] stream generator cancelled")
            raise
        except UpstreamError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _map_upstream_error(exc) from exc

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
