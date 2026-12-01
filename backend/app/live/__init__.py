"""V1.4 发现 · 直播（M1.4）服务包。

- service.py：直播间卡片、会话（新开 / 续播）、每轮 5 项结构化回复、
  好友聊天摘要、3 分钟窗口与超时循环、保留字段设置。
"""
from app.live.service import LiveService

__all__ = ["LiveService"]
