"""Unit tests for repeated digest article selection."""

from datetime import datetime, timezone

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
