"""TG115 搜索能力声明。"""

from typing import Any, Mapping

from ...core.search import (
    SearchCapability,
    SearchPolicy,
    SearchProvider,
)


def create_tg115_provider(
        service: Any,
        cache_context: Mapping[str, Any],
) -> SearchProvider:
    return SearchProvider(
        key="tg115",
        name="TG频道115",
        resource_types=frozenset({"115"}),
        services={
            SearchCapability.RESOURCE_SEARCH: service,
            SearchCapability.CACHE_MAINTENANCE: service,
        },
        policy=SearchPolicy(
            cacheable=True,
            cache_context=cache_context,
            max_concurrency=1,
        ),
    )
