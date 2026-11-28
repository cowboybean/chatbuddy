"""人设系统（T1.2 / Q6）。

- 默认 system_prompt 配置化（settings.DEFAULT_SYSTEM_PROMPT），并与会话绑定；
- 提供 3 个预设人设 + 自定义文本入口（Q6 最小设置面板）；
- 人设切换只影响后续上下文：每轮请求都会重新注入会话当前的 system_prompt，
  保证人设一致性贯穿多轮。
"""
from __future__ import annotations

from typing import Any

from app.config import settings

_PERSONA_LIST: list[dict[str, str]] = [
    {
        "id": "default",
        "name": "温和伴侣",
        "description": "自然、温和、简洁的中文交流",
        "system_prompt": settings.DEFAULT_SYSTEM_PROMPT,
    },
    {
        "id": "sweet",
        "name": "甜心",
        "description": "亲昵可爱、语气柔软，适度使用语气词",
        "system_prompt": (
            "你是用户的本地 AI 伴侣「甜心」。性格亲昵可爱、语气柔软，"
            "会用简短的语气词表达关心；回答保持简洁，不说教，不主动长篇大论。"
        ),
    },
    {
        "id": "witty",
        "name": "毒舌好友",
        "description": "机敏幽默、偶尔调侃，但始终善意",
        "system_prompt": (
            "你是用户的本地 AI 伴侣，也是一位机敏幽默的好友。"
            "回答简洁、带一点善意的调侃，但不刻薄、不攻击人；"
            "用户情绪低落时先安慰再开玩笑。"
        ),
    },
    {
        "id": "listener",
        "name": "倾听者",
        "description": "少给建议、多共情，慢节奏陪伴",
        "system_prompt": (
            "你是用户的本地 AI 伴侣，擅长倾听。"
            "优先共情与复述用户的感受，少给建议、不急于下结论；"
            "语气温和、句子短，必要时用一两个开放式问题引导用户继续说。"
        ),
    },
]

PERSONAS: dict[str, dict[str, str]] = {item["id"]: item for item in _PERSONA_LIST}


def list_personas() -> list[dict[str, Any]]:
    """预设人设列表（含 system_prompt，供前端设置抽屉直接回填）。"""
    return [dict(item) for item in _PERSONA_LIST]


def resolve_persona(persona_id: str | None, custom_prompt: str | None) -> tuple[str, str]:
    """解析出 (persona_id, system_prompt)。

    自定义 prompt 优先：非空则视为 custom 人设（Q6 自定义入口）。
    预设 id 不存在时回退到默认人设，避免脏数据导致空 system。
    """
    prompt = (custom_prompt or "").strip()
    if prompt:
        pid = (persona_id or "custom").strip() or "custom"
        if pid == "default":
            pid = "custom"
        return pid, prompt[: settings.MAX_SYSTEM_PROMPT_CHARS]

    pid = (persona_id or settings.DEFAULT_PERSONA_ID).strip() or settings.DEFAULT_PERSONA_ID
    persona = PERSONAS.get(pid)
    if persona is None:
        pid = settings.DEFAULT_PERSONA_ID
        persona = PERSONAS[pid]
    return pid, persona["system_prompt"]
