"""工程内 Ollama 兼容 mock 服务 —— 仅用于 M1 接口级联调 / 回归，不参与生产推理。

真实模型因下载带宽受限时尚未就绪时，用本服务在 127.0.0.1:11434 模拟
/api/tags 与 /api/chat（流式 NDJSON + 非流式），从而验证：
SSE 主路径、非流式兜底、任务锁互斥、20 轮上下文、人设一致性、历史持久化。

生产环境请使用 start_ollama.bat + 真实 Ollama；本脚本不改动任何业务代码。
"""
from __future__ import annotations

import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = os.getenv("MOCK_MODEL", "qwen3.6:35b-a3b-iq2m")
TOKEN_DELAY = float(os.getenv("MOCK_TOKEN_DELAY", "0.08"))
HOST = os.getenv("MOCK_HOST", "127.0.0.1")
PORT = int(os.getenv("MOCK_PORT", "11434"))

CHUNK_SIZE = 2  # 每个流式块拆成 2 个字符，便于验证逐字渲染
# V1.6 验收：设置后，判定阶段（小 num_predict）返回工具标记，模拟模型主动调用工具。
# 默认空 = 与 V1.0 完全一致的普通回复，保证既有 smoke 零回退。
TOOL_MARKER = os.getenv("MOCK_TOOL_MARKER", "")


def persona_tag(system: str) -> str:
    if "甜心" in system:
        return "甜心"
    if "毒舌" in system:
        return "毒舌好友"
    if "倾听" in system:
        return "倾听者"
    if "本地 AI 伴侣" in system:
        return "温和伴侣"
    return "自定义"


def build_reply(messages: list[dict], payload: dict | None = None) -> str:
    # V1.6：判定阶段用小 num_predict 识别，返回一行工具标记供编排循环消费
    if TOOL_MARKER and payload:
        num_predict = int((payload.get("options") or {}).get("num_predict") or 0)
        if 0 < num_predict <= 48:
            return TOOL_MARKER
    system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
    user = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
    turns = sum(1 for m in messages if m.get("role") == "user")
    tag = persona_tag(system)
    return (
        f"[{tag}·第{turns}轮·ctx{len(messages)}条] "
        f"关于「{user[:40]}」，我记住了我们的设定，接着聊吧。"
    )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:  # 静默
        return

    def _json(self, obj: dict, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _chunk(self, data: bytes) -> None:
        self.wfile.write(f"{len(data):X}\r\n".encode("ascii") + data + b"\r\n")
        self.wfile.flush()

    def do_GET(self) -> None:
        if self.path.startswith("/api/tags"):
            self._json({"models": [{"name": MODEL, "size": 11_659_235_456, "digest": "mock"}]})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        if not self.path.startswith("/api/chat"):
            self._json({"error": "not found"}, 404)
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "invalid json"}, 400)
            return
        messages = payload.get("messages", [])
        reply = build_reply(messages, payload)
        chunks = [reply[i:i + CHUNK_SIZE] for i in range(0, len(reply), CHUNK_SIZE)] or ["。"]
        usage = {
            "prompt_eval_count": len(str(messages)),
            "eval_count": len(reply),
            "total_duration": int(len(chunks) * TOKEN_DELAY * 1e9),
        }

        if not payload.get("stream"):
            self._json({
                "model": MODEL,
                "message": {"role": "assistant", "content": reply},
                "done": True,
                **usage,
            })
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        for index, token in enumerate(chunks):
            line = json.dumps(
                {"model": MODEL, "message": {"role": "assistant", "content": token}, "done": False},
                ensure_ascii=False,
            ).encode("utf-8") + b"\n"
            self._chunk(line)
            time.sleep(TOKEN_DELAY if index == 0 else TOKEN_DELAY / 2)
        final = json.dumps(
            {"model": MODEL, "message": {"role": "assistant", "content": ""}, "done": True, **usage},
            ensure_ascii=False,
        ).encode("utf-8") + b"\n"
        self._chunk(final)
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"[mock-ollama] listening on http://{HOST}:{PORT} (model={MODEL})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
