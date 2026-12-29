"""Digest generation service."""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional

from database.connection import get_session
from database.repositories.topic import TopicRepository
from database.repositories.user import UserRepository
from services.news_api import ArticleDTO, NewsApiService, news_api_service, RateLimitError
from utils.cache import digest_cache, shown_articles_cache

logger = logging.getLogger(__name__)

# English topic names searched with lang=ru often match only stale articles.
# Russian aliases keep the digest on the same topics and in the bot language.
TOPIC_ALIASES_RU = {
    "plant": "растения",
    "plants": "растения",
    "technology": "технологии",
    "tech": "технологии",
    "science": "наука",
    "health": "здоровье",
    "sport": "спорт",
    "sports": "спорт",
    "business": "бизнес",
    "politics": "политика",
    "entertainment": "развлечения",
    "world": "мир",
    "ai": "искусственный интеллект",
    "space": "космос",
    "climate": "климат",
}


@dataclass
class DigestResult:
    """Result of digest generation."""

    articles: List[ArticleDTO]
    topics: List[str]
    from_cache: bool = False
    error: Optional[str] = None


class DigestService:
    """Service for generating personalized news digests."""

    def __init__(self, news_api: NewsApiService):
        self.news_api = news_api

    async def generate_digest(
        self,
        telegram_id: int,
        max_articles: int = 10,
        max_per_topic: int = 5,
    ) -> DigestResult:
        """
        Generate a personalized digest for user.

        Args:
            telegram_id: User's Telegram ID
            max_articles: Maximum total articles to return
            max_per_topic: Maximum articles per topic

        Returns:
            DigestResult with articles and metadata
        """
        # Keep the last digest only as a rate-limit fallback.
        # Returning it on every repeat would freeze the same articles.
        cache_key = f"digest:{telegram_id}"
        shown_key = f"shown:{telegram_id}"
        cached = digest_cache.get(cache_key)
        previously_shown = set(shown_articles_cache.get(shown_key) or [])

        # Get user's topics from database
        topics = []
        try:
            async with get_session() as session:
                topic_repo = TopicRepository(session)
                db_topics = await topic_repo.list_by_telegram_id(telegram_id)
                topics = [t.name for t in db_topics]
        except Exception as e:
            logger.error(f"Error loading topics for user {telegram_id}: {e}")
            return DigestResult(
                articles=[],
                topics=[],
                error="database_error"
            )

        if not topics:
            logger.info(f"No topics configured for user {telegram_id}")
            return DigestResult(
                articles=[],
                topics=[],
                error="no_topics"
            )

        # Fetch news for all topics
        try:
            articles = await self._collect_digest_articles(
                topics=topics,
                previously_shown=previously_shown,
                max_articles=max_articles,
                max_per_topic=max_per_topic,
            )

            result = DigestResult(
                articles=articles,
                topics=topics,
            )

            # Cache the result
            digest_cache.set(cache_key, result)
            shown_ids = list(
                previously_shown | {article.external_id for article in articles}
            )
            shown_articles_cache.set(shown_key, shown_ids[-80:])

            logger.info(
                f"Generated digest with {len(articles)} articles "
                f"for user {telegram_id} (topics: {topics})"
            )

            return result

        except RateLimitError:
            logger.warning(f"Rate limit reached for user {telegram_id}")
            # Try to return cached result even if expired
            if cached:
                cached.from_cache = True
                return cached
            return DigestResult(
                articles=[],
                topics=topics,
                error="rate_limit"
            )
        except Exception as e:
            logger.error(f"Error fetching news for user {telegram_id}: {e}")
            return DigestResult(
                articles=[],
                topics=topics,
                error="api_error"
            )

    async def _collect_digest_articles(
        self,
        topics: List[str],
        previously_shown: set[str],
        max_articles: int,
        max_per_topic: int,
    ) -> List[ArticleDTO]:
        """Pick digest articles, preferring ones not shown in the last digest."""
        pool_size = max_per_topic
        if previously_shown:
            pool_size = max(max_per_topic, self.news_api.max_results)

        queries = self._expand_topic_queries(topics)
        articles = await self.news_api.search_multiple(
            queries=queries,
            max_per_query=pool_size,
            page=1,
            use_cache=not previously_shown,
        )
        if previously_shown and not articles:
            articles = await self.news_api.search_multiple(
                queries=queries,
                max_per_query=pool_size,
                page=1,
                use_cache=True,
            )
        selected = self._select_articles(articles, previously_shown, max_articles)

        if len(selected) < max_articles:
            articles = await self._add_language_fallback(
                articles=articles,
                topics=topics,
                max_per_query=pool_size,
                page=1,
                use_cache=not previously_shown,
            )
            selected = self._select_articles(articles, previously_shown, max_articles)

        if previously_shown and len(selected) < max_articles:
            next_page = await self.news_api.search_multiple(
                queries=queries,
                max_per_query=pool_size,
                page=2,
                use_cache=False,
            )
            articles = self._merge_articles(articles, next_page)
            selected = self._select_articles(articles, previously_shown, max_articles)
            if len(selected) < max_articles:
                articles = await self._add_language_fallback(
                    articles=articles,
                    topics=topics,
                    max_per_query=pool_size,
                    page=2,
                    use_cache=False,
                )
                selected = self._select_articles(articles, previously_shown, max_articles)

        logger.info(
            "Digest pool=%s unseen=%s shown_before=%s queries=%s",
            len(articles),
            len(selected),
            len(previously_shown),
            queries,
        )

        if selected:
            return selected
        return articles[:max_articles]

    def _expand_topic_queries(self, topics: List[str]) -> List[str]:
        """Add same-topic aliases when the default news language needs them."""
        expanded: List[str] = []
        seen: set[str] = set()
        default_lang = getattr(self.news_api, "default_lang", "ru")

        for topic in topics:
            candidates = [topic]
            if default_lang == "ru":
                alias = TOPIC_ALIASES_RU.get(topic.strip().lower())
                if alias:
                    candidates.append(alias)
            for query in candidates:
                key = query.strip().lower()
                if not key or key in seen:
                    continue
                seen.add(key)
                expanded.append(query)
        return expanded

    async def _add_language_fallback(
        self,
        articles: List[ArticleDTO],
        topics: List[str],
        max_per_query: int,
        page: int,
        use_cache: bool,
    ) -> List[ArticleDTO]:
        """Search the original topics in English when default-language results are short."""
        default_lang = getattr(self.news_api, "default_lang", "ru")
        if default_lang == "en":
            return articles

        fallback = await self.news_api.search_multiple(
            queries=topics,
            lang="en",
            max_per_query=max_per_query,
            page=page,
            use_cache=use_cache,
        )
        return self._merge_articles(articles, fallback)

    @staticmethod
    def _merge_articles(
        primary: List[ArticleDTO],
        extra: List[ArticleDTO],
    ) -> List[ArticleDTO]:
        """Merge article lists and keep the first occurrence of each ID."""
        merged: List[ArticleDTO] = []
        seen_ids: set[str] = set()
        for article in [*primary, *extra]:
            if article.external_id in seen_ids:
                continue
            seen_ids.add(article.external_id)
            merged.append(article)
        merged.sort(key=lambda a: a.published_at, reverse=True)
        return merged

    @staticmethod
    def _select_articles(
        articles: List[ArticleDTO],
        previously_shown: set[str],
        max_articles: int,
    ) -> List[ArticleDTO]:
        """Return unseen articles first; keep ranking by publication date."""
        unseen = [
            article for article in articles
            if article.external_id not in previously_shown
        ]
        return unseen[:max_articles]

    def format_time_ago(self, dt: datetime) -> str:
        """Format datetime as 'time ago' string."""
        now = datetime.now(timezone.utc)

        # Make dt timezone-aware if it isn't
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

        diff = now - dt
        seconds = int(diff.total_seconds())

        if seconds < 60:
            return "только что"
        elif seconds < 3600:
            minutes = seconds // 60
            return f"{minutes} мин. назад"
        elif seconds < 86400:
            hours = seconds // 3600
            return f"{hours} ч. назад"
        elif seconds < 604800:
            days = seconds // 86400
            return f"{days} дн. назад"
        else:
            return dt.strftime("%d.%m.%Y")

    def format_digest_message(
        self,
        result: DigestResult,
        show_descriptions: bool = True,
    ) -> str:
        """
        Format digest result as a Telegram message.

        Args:
            result: DigestResult from generate_digest
            show_descriptions: Whether to show article descriptions

        Returns:
            Formatted message string
        """
        from texts.digest import (
            DIGEST_HEADER,
            DIGEST_TOPICS_HEADER,
            ARTICLE_FORMAT,
            ARTICLE_FORMAT_SHORT,
            ARTICLE_SEPARATOR,
            DIGEST_FOOTER,
        )

        if not result.articles:
            return ""

        parts = [DIGEST_HEADER]

        # Add topics
        if result.topics:
            topics_str = ", ".join(result.topics[:5])
            if len(result.topics) > 5:
                topics_str += f" (+{len(result.topics) - 5})"
            parts.append(DIGEST_TOPICS_HEADER.format(topics=topics_str))

        # Add articles
        for i, article in enumerate(result.articles):
            time_ago = self.format_time_ago(article.published_at)
            source = article.source_name or "Источник"

            # Escape special characters for Markdown
            title = self._escape_markdown(article.title)
            description = ""
            if show_descriptions and article.description:
                description = self._escape_markdown(article.description[:200])
                if len(article.description) > 200:
                    description += "..."

            if show_descriptions and description:
                article_text = ARTICLE_FORMAT.format(
                    title=title,
                    description=description,
                    source=source,
                    time_ago=time_ago,
                    url=article.url,
                )
            else:
                article_text = ARTICLE_FORMAT_SHORT.format(
                    title=title,
                    source=source,
                    time_ago=time_ago,
                    url=article.url,
                )

            parts.append(f"{i + 1}. {article_text}")

            if i < len(result.articles) - 1:
                parts.append(ARTICLE_SEPARATOR)

        parts.append(DIGEST_FOOTER)

        return "".join(parts)

    def _escape_markdown(self, text: str) -> str:
        """Escape special Markdown characters."""
        # Characters that need escaping in Markdown
        special_chars = ['*', '_', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']
        for char in special_chars:
            text = text.replace(char, f"\\{char}")
        return text


# Singleton instance
digest_service = DigestService(news_api_service)
