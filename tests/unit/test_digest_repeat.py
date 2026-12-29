"""Unit tests for repeated digest article selection."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from services.digest import DigestService
from services.news_api import ArticleDTO


def _article(article_id: str, day: int) -> ArticleDTO:
    return ArticleDTO(
        external_id=article_id,
        title=article_id,
        description=None,
        url=f"https://example.com/{article_id}",
        source_name=None,
        image_url=None,
        published_at=datetime(2026, 12, day, tzinfo=timezone.utc),
    )


def test_select_articles_skips_previously_shown():
    articles = [_article("new", 3), _article("old", 2), _article("older", 1)]
    selected = DigestService._select_articles(articles, {"old"}, max_articles=10)

    assert [article.external_id for article in selected] == ["new", "older"]


def test_select_articles_keeps_first_digest_order():
    articles = [_article("new", 3), _article("old", 2)]
    selected = DigestService._select_articles(articles, set(), max_articles=10)

    assert [article.external_id for article in selected] == ["new", "old"]


def test_merge_articles_deduplicates_and_sorts():
    first = [_article("a", 1), _article("b", 3)]
    second = [_article("b", 3), _article("c", 2)]
    merged = DigestService._merge_articles(first, second)

    assert [article.external_id for article in merged] == ["b", "c", "a"]


def test_expand_topic_queries_adds_russian_aliases():
    news_api = AsyncMock()
    news_api.default_lang = "ru"
    service = DigestService(news_api)

    assert service._expand_topic_queries(["plants", "technology"]) == [
        "plants",
        "растения",
        "technology",
        "технологии",
    ]


@pytest.mark.asyncio
async def test_repeat_digest_uses_alias_and_next_page_for_unseen_articles():
    first_page = [_article(f"old{i}", 10) for i in range(4)]
    next_page = [_article(f"new{i}", 9) for i in range(4)]

    async def fake_search(queries, lang=None, max_per_query=5, page=1, use_cache=True):
        if page == 2:
            return next_page
        if "растения" in queries or "технологии" in queries:
            return first_page
        return first_page[:2]

    news_api = AsyncMock()
    news_api.default_lang = "ru"
    news_api.max_results = 10
    news_api.search_multiple = AsyncMock(side_effect=fake_search)
    service = DigestService(news_api)

    selected = await service._collect_digest_articles(
        topics=["plants", "technology"],
        previously_shown={article.external_id for article in first_page},
        max_articles=4,
        max_per_topic=5,
    )

    assert [article.external_id for article in selected] == [
        "new0",
        "new1",
        "new2",
        "new3",
    ]
    assert news_api.search_multiple.await_count >= 2
