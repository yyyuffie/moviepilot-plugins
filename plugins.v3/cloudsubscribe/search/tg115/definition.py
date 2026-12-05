"""TG115 搜索渠道自描述规范与表单声明。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .client import Tg115Client
from .provider import create_tg115_provider
from .service import Tg115SearchService
from ...core.definitions import FieldSpec, GroupSpec, SearchSourceDefinition
from ...utils.cache import create_platform_ttl_cache

#: 已知可用的公开 115 频道（PS2115/CloudSaver 同源名单 + STRM 助手已配置频道）
DEFAULT_CHANNELS = [
    "QukanMovie",
    "dianying4k",
    "yingshiziyuanpindao",
    "oneonefivewpfx",
    "gimy115",
    "vip115hot",
    "Lsp115",
]

_KNOWN_CACHE: Dict[str, Any] = {}


def _parse_channels(raw: Any) -> List[Dict[str, str]]:
    """支持 JSON 数组或「频道ID 名称」逐行文本两种写法。"""
    channels: List[Dict[str, str]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                channel_id = str(item.get("id") or item.get("channel") or "").strip()
                name = str(item.get("name") or item.get("alias") or "").strip()
            else:
                text = str(item or "").strip()
                channel_id, name = (text.split(None, 1) + [""])[:2] if text else ("", "")
            if channel_id:
                channels.append({"id": channel_id.lstrip("@"), "name": name or channel_id})
        return channels
    for line in str(raw or "").splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        parts = text.split(None, 1)
        channel_id = parts[0].lstrip("@")
        channels.append({
            "id": channel_id,
            "name": (parts[1].strip() if len(parts) > 1 else channel_id),
        })
    # 去重保序
    deduped: List[Dict[str, str]] = []
    seen = set()
    for channel in channels:
        if channel["id"] in seen:
            continue
        seen.add(channel["id"])
        deduped.append(channel)
    return deduped


def _known_channel_cache(owner: Any):
    """持久化「探测过且出过 115 链接」的频道，作为自动发现面。"""
    key = str(getattr(owner, "plugin_config_prefix", "") or "cloudsubscribe")
    cache = _KNOWN_CACHE.get(key)
    if cache is None:
        cache = create_platform_ttl_cache(
            "search:tg115_known_channels", key, maxsize=4, ttl=24 * 3600
        )
        _KNOWN_CACHE[key] = cache
    return cache


def remember_known_channels(owner: Any, channel_ids: List[str]) -> None:
    if not owner or not channel_ids:
        return
    try:
        cache = _known_channel_cache(owner)
        current = list(cache.get("ids") or [])
        merged = list(dict.fromkeys(current + [c for c in channel_ids if c]))
        if merged != current:
            cache.set("ids", merged)
    except Exception:  # noqa: BLE001
        pass


def known_channels(owner: Any) -> List[str]:
    try:
        return list(_known_channel_cache(owner).get("ids") or [])
    except Exception:  # noqa: BLE001
        return []


class Tg115SourceDefinition(SearchSourceDefinition):
    """Telegram 公开频道 115 资源搜索渠道规范。"""

    id = "tg115"
    name = "TG频道115"
    icon = "mdi-send-outline"
    color = "light-blue"
    order = 15

    @classmethod
    def configure_owner(cls, owner: Any, config: Dict[str, Any]) -> None:
        value = lambda key, default=None: cls.config_value(owner.__dict__, key, default)
        owner._tg115_channels = _parse_channels(value("tg115_channels", []))
        owner._tg115_auto_discovery = bool(value("tg115_auto_discovery", True))
        owner._tg115_result_limit = max(
            1, min(int(value("tg115_result_limit", 20) or 20), 80)
        )
        owner._tg115_timeout = max(5, min(int(value("tg115_timeout", 30) or 30), 120))

    @classmethod
    def merge_known_channels(cls, owner: Any, raw: Any) -> List[Dict[str, str]]:
        """把配置的频道与自动发现到的频道合并，优先保留用户命名。"""
        channels = _parse_channels(raw)
        known = known_channels(owner) if getattr(owner, "_tg115_auto_discovery", False) else []
        by_id = {c["id"]: c for c in channels}
        for channel_id in known:
            if channel_id not in by_id:
                by_id[channel_id] = {"id": channel_id, "name": channel_id}
        ordered: List[Dict[str, str]] = []
        for channel_id in DEFAULT_CHANNELS:
            if channel_id in by_id:
                ordered.append(by_id.pop(channel_id))
        ordered.extend(by_id.values())
        return ordered

    @classmethod
    def create_client(cls, config: Dict[str, Any], context: Optional[Any] = None) -> Any:
        ctx = context or {}
        owner = ctx.get("storage_owner") or ctx.get("owner")
        auto_discovery = bool(
            cls.config_value(config, "tg115_auto_discovery", True)
        ) if owner is not None else False
        if auto_discovery:
            channels = cls.merge_known_channels(
                owner, cls.config_value(config, "tg115_channels", [])
            )
        else:
            channels = _parse_channels(cls.config_value(config, "tg115_channels", []))
        if not channels:
            return None
        return Tg115Client(
            channels=channels,
            proxy=ctx.get("proxy"),
            request_timeout=int(cls.config_value(config, "tg115_timeout", 30) or 30),
        )

    @classmethod
    def get_config_groups(cls, context: Optional[Dict[str, Any]] = None) -> List[GroupSpec]:
        channels_text = "\n".join(DEFAULT_CHANNELS)
        return [
            GroupSpec(
                tab="tg115",
                title="TG 频道搜索",
                icon="mdi-send-outline",
                hint="抓取 telegram.me/s/<频道ID>?q=关键词 的公开网页，只收带 115 分享链接的消息。"
                     "国内网络直连 telegraph 域名会把 IPv6 打给不可用地址，需要在「请求代理」里配好出口。",
                fields=[
                    FieldSpec(
                        key="tg115_channels",
                        label="频道列表",
                        type="textarea",
                        default=channels_text,
                        placeholder="QukanMovie 115影视资源分享频道",
                        cols=12,
                        lines=["每行一个：频道ID 显示名（显示名可省略）", "建议直接勾选下方自动发现"],
                    ),
                    FieldSpec(
                        key="tg115_auto_discovery",
                        label="自动发现频道",
                        type="switch",
                        default=True,
                        hint="自动合并内置常用频道、STRM 助手已配置的频道、以及搜索中真实出过 115 链接的频道",
                        cols=12,
                    ),
                    FieldSpec(
                        key="tg115_result_limit",
                        label="候选上限",
                        type="number",
                        default=20,
                        min=1,
                        max=80,
                        cols=6,
                    ),
                    FieldSpec(
                        key="tg115_timeout",
                        label="请求超时",
                        type="number",
                        default=30,
                        min=5,
                        max=120,
                        suffix="秒",
                        cols=6,
                    ),
                ],
            ),
        ]

    @classmethod
    def create_provider(
            cls, service: Any, client: Any, config: Dict[str, Any], context: Optional[Any] = None
    ) -> Any:
        if not client:
            return None
        limit = max(1, min(int(cls.config_value(config, "tg115_result_limit", 20) or 20), 80))
        return create_tg115_provider(
            Tg115SearchService(client, limit),
            {"channels": client.channels, "result_limit": limit},
        )
