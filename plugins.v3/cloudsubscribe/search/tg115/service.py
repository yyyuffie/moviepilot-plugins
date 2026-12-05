"""TG115 作品匹配与资源候选构造。"""

from typing import Any, Dict, List, Optional

from app.log import logger
from app.schemas.types import MediaType

from ..magnet import media_titles
from ..matching import extract_season, resource_title_matches
from ..types import resource_type_from_url
from ...core.search import SearchQuery


class Tg115SearchService:
    """把 TG 频道条目映射为 CloudSubscribe 标准候选。"""

    def __init__(self, client, result_limit: int = 20, owner: Any = None):
        self._client = client
        self._owner = owner
        self._result_limit = max(1, int(result_limit or 20))

    @staticmethod
    def _keywords(titles: List[str], year: Any, media_type: MediaType,
                  season: Optional[int]) -> List[str]:
        keywords: List[str] = []
        for title in titles:
            if not title:
                continue
            if media_type == MediaType.TV and season:
                keywords.append("%s S%02d" % (title, int(season)))
                keywords.append("%s 第%s季" % (title, season))
            if year:
                keywords.append("%s %s" % (title, year))
            keywords.append(title)
        deduped: List[str] = []
        for keyword in keywords:
            if keyword and keyword not in deduped:
                deduped.append(keyword)
        return deduped

    @staticmethod
    def _season_ok(title: str, season: Optional[int], media_type: MediaType) -> bool:
        if media_type != MediaType.TV or not season:
            return True
        found = extract_season(title)
        return found is None or int(found) == int(season)

    def _remember_channels(self, results: List[Dict[str, Any]],
                           probed: List[str]) -> None:
        """探测过的频道 + 真正出过 115 链接的频道都写回持久缓存。"""
        if not self._owner:
            return
        hits = {
            str((item.get("provider_data") or {}).get("channel_id") or "")
            for item in results
        }
        merged = [c for c in probed if c] + sorted(h for h in hits if h and h not in probed)
        if not merged:
            return
        try:
            from .definition import remember_known_channels
            remember_known_channels(self._owner, merged)
        except Exception:  # noqa: BLE001
            pass

    def search(self, query: SearchQuery) -> List[Dict[str, Any]]:
        mediainfo = query.mediainfo
        titles = [title for title in media_titles(mediainfo) if title]
        if not titles:
            return []
        year = getattr(mediainfo, "year", None)
        keywords = self._keywords(titles, year, query.media_type, query.season)
        limit = (
            max(1, int(query.result_limit or self._result_limit))
            if query.resource_list_mode else self._result_limit
        )

        entries: List[Dict[str, Any]] = []
        seen = set()
        for keyword in keywords:
            for item in self._client.search(keyword):
                for link in item.get("cloud_links") or []:
                    if link in seen:
                        continue
                    seen.add(link)
                    entry = dict(item)
                    entry["url"] = link
                    entries.append(entry)
                if len(entries) >= limit:
                    break
            if len(entries) >= limit:
                break

        premium: List[Dict[str, Any]] = []
        fallback: List[Dict[str, Any]] = []
        for entry in entries:
            title = str(entry.get("title") or "")
            if not resource_title_matches(title, titles, year):
                continue
            candidate = self._candidate(entry)
            if not candidate["resource_type"]:
                continue
            if self._season_ok(title, query.season, query.media_type):
                premium.append(candidate)
            else:
                fallback.append(candidate)

        results = (premium or fallback)[:limit]
        self._remember_channels(results, self._client.probed_channels)
        logger.info(
            "【TG115】关键词=%s，频道=%s，命中=%s"
            % (keywords[:1], len(self._client.probed_channels), len(results))
        )
        return results

    @staticmethod
    def _candidate(entry: Dict[str, Any]) -> Dict[str, Any]:
        url = str(entry.get("url") or "")
        channel_id = str(entry.get("channel_id") or "")
        message_id = str(entry.get("message_id") or "")
        return {
            "url": url,
            "title": str(entry.get("title") or "").strip(),
            "description": str(entry.get("content") or "").strip()[:500],
            "update_time": str(entry.get("pub_date") or ""),
            "resource_type": resource_type_from_url(url) or "115",
            "tags": [str(tag) for tag in (entry.get("tags") or [])],
            "source_url": (
                "https://t.me/%s/%s" % (channel_id, message_id)
                if channel_id and message_id else ""
            ),
            "provider_data": {
                "channel_id": channel_id,
                "message_id": message_id,
                "channel_name": str(entry.get("channel_name") or ""),
            },
        }

    def clear_cache(self) -> int:
        builder = getattr(self._client, "clear_cache", None)
        if callable(builder):
            try:
                return int(builder() or 0)
            except Exception:  # noqa: BLE001
                return 0
        return 0
