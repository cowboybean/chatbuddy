"""V1.6 联网能力占位（T1.70 / D41）。

本版只做注册项、开关、Key 存储结构与设置页风险提示：
TOOL_NETWORK_ENABLED=false（默认）时 handler 返回「能力未启用」，
绝不发起任何真实网络请求。启用联网即改变「零联网 / 数据不出本机」承诺，
须由用户在设置页显式开启并自填 API Key。
"""
from __future__ import annotations

from typing import Any

from app.tools.registry import ParamSpec, ToolContext, ToolSpec

NOT_ENABLED = "联网能力未启用：本版仅提供开关占位，不会发起任何网络请求。请基于已有信息回答。"


async def _placeholder(args: dict[str, Any], ctx: ToolContext) -> str:
    return NOT_ENABLED


NETWORK_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="web_search", label="网页搜索", group="network",
        description="联网检索实时信息（本版为占位，默认关闭）",
        parameters={"query": ParamSpec("query", "str", required=True, max_length=120)},
        handler=_placeholder, enabled=False, requires_network=True,
        risk_level="network", aliases=("上网查", "搜索一下"),
    ),
    ToolSpec(
        name="get_weather", label="天气查询", group="network",
        description="联网查询天气（本版为占位，默认关闭）",
        parameters={"city": ParamSpec("city", "str", max_length=40)},
        handler=_placeholder, enabled=False, requires_network=True,
        risk_level="network", aliases=("天气", "今天天气"),
    ),
    ToolSpec(
        name="get_news", label="新闻检索", group="network",
        description="联网检索新闻（本版为占位，默认关闭）",
        parameters={"topic": ParamSpec("topic", "str", max_length=60)},
        handler=_placeholder, enabled=False, requires_network=True,
        risk_level="network", aliases=("新闻", "最新消息"),
    ),
    # 零联网折中项：检索用户自放 backend/data/notes/ 下的 txt / md。
    # 本版仅登记为后续可选项，不注册进清单、不实现（D41 / 3.3 节）。
]
