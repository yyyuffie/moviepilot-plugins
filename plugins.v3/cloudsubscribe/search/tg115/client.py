"""TG115 频道抓取客户端（移植自 115网盘STRM助手 TgSearcher）。"""

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from app.log import logger

# 115 / 阿里云盘分享链接识别（同 p115strmhelper.utils.share_url_patterns）
_CLOUD_LINK_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("u115", r"(https?://(?:[a-zA-Z0-9-]+\.)*115[^/\s#]*\.[a-zA-Z]{2,}[^\s#]*)"),
    ("aliyun", r"(https?://(?:[a-zA-Z0-9-]+\.)?(?:alipan|aliyundrive)\.[a-zA-Z]{2,}[^\s#]*)"),
)
_TRAILING_JUNK = frozenset(".,;，。；、）)」』\"'")
_PUNCT_GAP_RE = re.compile(r"[\s\u3000:：·•.,，。!！?？（）【】\[\]/／\\＼-]+")


def _normalize_url(raw: str) -> str:
    s = str(raw or "").strip()
    while s and s[-1] in _TRAILING_JUNK:
        s = s[:-1].rstrip()
    return s


def extract_cloud_links(text: str) -> Tuple[List[str], str]:
    """从文本/HTML 中提取 115 与阿里云分享链接，返回 (链接列表, 首个云类型)。"""
    if not text or not isinstance(text, str):
        return [], ""
    links: List[str] = []
    cloud_type = ""
    for cloud_name, pattern in _CLOUD_LINK_PATTERNS:
        for raw in re.findall(pattern, text):
            url = _normalize_url(raw)
            if url and url not in links:
                links.append(url)
        if links and not cloud_type:
            cloud_type = cloud_name
    return links, cloud_type


class Tg115Error(Exception):
    """TG115 渠道异常。"""


class Tg115Client:
    """抓取 Telegram 公开频道网页，提取 115 分享链接。"""

    def __init__(
            self,
            channels: List[Dict[str, Any]],
            proxy: Optional[str] = None,
            request_timeout: int = 30,
            user_agent: str = "",
    ):
        self.channels = channels or []
        self.probed_channels: List[str] = []
        self.request_timeout = max(5, min(int(request_timeout or 30), 120))
        headers = {
            "User-Agent": user_agent
            or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        }
        kwargs: Dict[str, Any] = {"headers": headers, "follow_redirects": True}
        if proxy:
            kwargs["proxy"] = proxy
        self._session = httpx.Client(**kwargs)

    # ------------------------------------------------------------------ 内部
    def _get(self, url: str) -> Optional[str]:
        try:
            response = self._session.get(url, timeout=self.request_timeout)
            response.raise_for_status()
            return response.text
        except httpx.RequestError as error:
            logger.warning(f"【TG115】请求失败：{url}，错误：{error}")
            return None

    @staticmethod
    def _find_telegra_link(message_element) -> Optional[str]:
        try:
            button = message_element.select_one(
                ".tgme_widget_message_inline_button.url_button"
            )
            if button:
                href = button.get("href")
                if href and "telegra.ph" in href:
                    return href
        except Exception as error:  # noqa: BLE001
            logger.debug(f"【TG115】查找按钮链接出错：{error}")
        return None

    def _links_from_telegra(self, telegra_url: str) -> Tuple[List[str], str]:
        html = self._get(telegra_url)
        if not html:
            return [], ""
        return extract_cloud_links(html)

    def _parse_channel(
            self, html: str, channel_id: str, channel_name: str
    ) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        items: List[Dict[str, Any]] = []
        for message in soup.select(".tgme_widget_message_wrap"):
            message_element = message.select_one(".tgme_widget_message")
            message_id = (
                message_element.get("data-post", "").split("/")[-1]
                if message_element
                else None
            )
            text_element = message.select_one(".js-message_text")
            if not text_element:
                continue
            html_content = str(text_element)
            title_match = re.split("<br.*?>", html_content, 1)
            title = BeautifulSoup(title_match[0], "html.parser").get_text(
                " ", strip=True
            )
            content = ""
            if len(title_match) > 1:
                content = BeautifulSoup(
                    title_match[1], "html.parser"
                ).get_text("\n", strip=True)

            time_element = message.select_one("time")
            pub_date = str(time_element.get("datetime")) if time_element else ""

            tags: List[str] = []
            found_hrefs: List[str] = []
            for anchor in text_element.select("a"):
                href = anchor.get("href")
                text = anchor.get_text(strip=True)
                if href:
                    found_hrefs.append(href)
                if text and text.startswith("#"):
                    clean = text.lstrip("#")
                    if clean:
                        tags.append(clean)

            cloud_links, cloud_type = extract_cloud_links(" ".join(found_hrefs))
            if not cloud_links:
                telegra_link = self._find_telegra_link(message)
                if telegra_link:
                    cloud_links, cloud_type = self._links_from_telegra(telegra_link)
            if not cloud_links:
                continue

            # 只保留 115 链接（CloudSubscribe 该渠道只声明 115 资源）
            u115_links = [link for link in cloud_links if "115" in link]
            if not u115_links:
                continue

            items.append({
                "message_id": message_id,
                "title": title,
                "content": content,
                "pub_date": pub_date,
                "cloud_links": u115_links,
                "tags": tags,
                "cloud_type": cloud_type or "u115",
                "channel_id": channel_id,
                "channel_name": channel_name,
            })
        return items

    @staticmethod
    def _normalize_for_match(text: str) -> str:
        if not text:
            return ""
        t = unicodedata.normalize("NFKC", text)
        for old, new in (
            ("：", ":"), ("，", ","), ("（", "("), ("）", ")"),
            ("【", "["), ("】", "]"), ("！", "!"), ("？", "?"),
            ("–", "-"), ("—", "-"), ("…", "..."),
        ):
            t = t.replace(old, new)
        return re.sub(r"[\s\u3000]+", " ", t).strip().casefold()

    @classmethod
    def _compact_for_match(cls, text: str) -> str:
        return _PUNCT_GAP_RE.sub("", cls._normalize_for_match(text))

    @classmethod
    def title_matches(cls, key: str, title: str) -> bool:
        if not key:
            return True
        title = title or ""
        if key in title:
            return True
        nk, nt = cls._normalize_for_match(key), cls._normalize_for_match(title)
        if nk and nk in nt:
            return True
        ck, ct = cls._compact_for_match(key), cls._compact_for_match(title)
        if len(ck) < 2:
            return False
        return ck in ct

    # ------------------------------------------------------------------ 对外
    def search(self, key: str) -> List[Dict[str, Any]]:
        """按关键词搜索所有配置频道，返回带 115 链接的条目。"""
        results: List[Dict[str, Any]] = []
        seen_links = set()
        for channel in self.channels:
            if not isinstance(channel, dict):
                continue
            channel_id = str(channel.get("id") or "").strip()
            channel_name = str(channel.get("name") or "").strip() or channel_id
            if not channel_id:
                continue
            if channel_id not in self.probed_channels:
                self.probed_channels.append(channel_id)
            url = (
                "https://telegram.me/s/"
                + quote(channel_id, safe="")
                + "?q=" + quote(str(key or ""), safe="")
            )
            html = self._get(url)
            if not html:
                continue
            for item in self._parse_channel(html, channel_id, channel_name):
                if not self.title_matches(key, item.get("title", "")):
                    continue
                main_link = item["cloud_links"][-1]
                if main_link in seen_links:
                    continue
                seen_links.add(main_link)
                item["cloud_links"] = [main_link]
                results.append(item)
        return results

    def close(self) -> None:
        try:
            self._session.close()
        except Exception:  # noqa: BLE001
            pass
