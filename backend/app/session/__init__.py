"""session/ —— 会话管理、人设系统与 4K 上下文裁剪（T1.2 / T1.3）。"""
from app.session.manager import ContextResult, SessionManager, estimate_tokens
from app.session.personas import PERSONAS, list_personas, resolve_persona

__all__ = [
    "SessionManager",
    "ContextResult",
    "estimate_tokens",
    "PERSONAS",
    "list_personas",
    "resolve_persona",
]
