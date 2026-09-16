"""Ingestion package exports."""

from .dedup import Deduplicator
from .models import IngestionConfig, IngestionRun, TrendItem
from .pipeline import IngestionPipeline
from .sources import HackerNewsSource, RedditSource, RSSFeedSource, SSRFValidator, SourceAdapter

__all__ = [
    "TrendItem",
    "IngestionRun",
    "IngestionConfig",
    "SourceAdapter",
    "SSRFValidator",
    "HackerNewsSource",
    "RSSFeedSource",
    "RedditSource",
    "Deduplicator",
    "IngestionPipeline",
]
