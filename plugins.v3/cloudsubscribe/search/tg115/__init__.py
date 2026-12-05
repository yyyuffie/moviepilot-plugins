"""TG115 — Telegram 公开频道 115 资源搜索渠道。

移植自 115网盘STRM助手（p115strmhelper）的 TgSearcher：
抓取 telegram.me/s/<频道>?q=<关键词> 的公开网页，解析带 115 分享链接的消息，
（顺带跟进消息按钮里的 telegra.ph 页面）映射为 CloudSubscribe 标准候选。
依赖：httpx、beautifulsoup4（MoviePilot 镜像已内置）。
"""

from .client import Tg115Client, Tg115Error
from .definition import Tg115SourceDefinition
from .provider import create_tg115_provider
from .service import Tg115SearchService

__all__ = [
    "Tg115Client",
    "Tg115Error",
    "Tg115SearchService",
    "Tg115SourceDefinition",
    "create_tg115_provider",
]
