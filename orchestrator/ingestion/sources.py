"""Provider-agnostic read-only ingestion source adapters."""

from __future__ import annotations

import email.utils
import hashlib
import ipaddress
import json
import logging
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from typing import Any, Callable, Mapping, Protocol
from uuid import uuid4

from orchestrator.security.capabilities import Capability
from .models import TrendItem

logger = logging.getLogger(__name__)


class SSRFValidator:
    """Validates URLs to prevent SSRF against loopback, RFC1918, and cloud metadata endpoints."""

    BLOCKED_HOSTNAMES = frozenset({
        "localhost",
        "127.0.0.1",
        "::1",
        "169.254.169.254",
        "metadata.google.internal",
        "instance-data",
    })

    @classmethod
    def is_safe_url(cls, url: str) -> bool:
        if not url or not isinstance(url, str):
            return False
        try:
            parsed = urllib.parse.urlparse(url.strip())
            if parsed.scheme not in ("http", "https"):
                return False
            host = (parsed.hostname or "").lower().strip()
            if not host:
                return False
            if host in cls.BLOCKED_HOSTNAMES:
                return False
            try:
                ip = ipaddress.ip_address(host)
                if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved:
                    return False
            except ValueError:
                pass
            return True
        except Exception:
            return False


class SourceAdapter(Protocol):
    """Protocol for external read-only ingestion adapters."""

    source_name: str
    capability: Capability | str

    def fetch_items(self, limit: int | None = None) -> tuple[TrendItem, ...]: ...


class HackerNewsSource:
    """Read-only adapter for Hacker News public top stories."""

    source_name = "hackernews"
    capability = Capability.HACKERNEWS_READ

    def __init__(
        self,
        endpoint: str = "https://hacker-news.firebaseio.com/v0",
        *,
        fetcher: Callable[[str], str | dict[str, Any]] | None = None,
        timeout_seconds: int = 10,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.fetcher = fetcher or self._default_fetcher
        self.timeout_seconds = timeout_seconds

    def _default_fetcher(self, url: str) -> str | dict[str, Any]:
        if not SSRFValidator.is_safe_url(url):
            raise PermissionError(f"SSRF safety check failed for URL: {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "TrendNotify-Ingestion/1.0"})
        with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
            data = resp.read().decode("utf-8")
            return json.loads(data)

    def fetch_items(self, limit: int | None = None) -> tuple[TrendItem, ...]:
        limit_val = limit or 25
        top_url = f"{self.endpoint}/topstories.json"
        raw_res = self.fetcher(top_url)

        if isinstance(raw_res, str):
            story_ids = json.loads(raw_res)
        elif isinstance(raw_res, list):
            story_ids = raw_res
        elif isinstance(raw_res, dict) and "hits" in raw_res:
            items = []
            for hit in raw_res["hits"][:limit_val]:
                item_id = str(hit.get("objectID", uuid4().hex[:8]))
                title = str(hit.get("title") or hit.get("story_title") or "Untitled")
                url = str(hit.get("url") or f"https://news.ycombinator.com/item?id={item_id}")
                author = hit.get("author")
                items.append(
                    TrendItem(
                        id=f"hn:{item_id}",
                        source=self.source_name,
                        title=title,
                        url=url,
                        author=author,
                        metadata={"points": hit.get("points", 0), "comments": hit.get("num_comments", 0)},
                    )
                )
            return tuple(items)
        else:
            story_ids = []

        items: list[TrendItem] = []
        for sid in story_ids[:limit_val]:
            item_url = f"{self.endpoint}/item/{sid}.json"
            try:
                story_data = self.fetcher(item_url)
                if isinstance(story_data, str):
                    story_data = json.loads(story_data)
                if not isinstance(story_data, dict) or story_data.get("type") != "story":
                    continue
                title = str(story_data.get("title") or "Untitled")
                url = str(story_data.get("url") or f"https://news.ycombinator.com/item?id={sid}")
                ts = None
                if "time" in story_data and isinstance(story_data["time"], (int, float)):
                    ts = datetime.fromtimestamp(story_data["time"], tz=UTC)
                items.append(
                    TrendItem(
                        id=f"hn:{sid}",
                        source=self.source_name,
                        title=title,
                        url=url,
                        author=story_data.get("by"),
                        timestamp=ts,
                        content=story_data.get("text"),
                        metadata={"score": story_data.get("score", 0)},
                    )
                )
            except Exception as exc:
                logger.warning("Failed to fetch HN story %s: %s", sid, exc)
                continue

        return tuple(items)


class RSSFeedSource:
    """Read-only RSS 2.0 and Atom XML feed adapter with zero third-party dependencies."""

    source_name = "rss"
    capability = Capability.RSS_READ

    def __init__(
        self,
        feed_url: str,
        *,
        feed_name: str = "general_rss",
        fetcher: Callable[[str], str] | None = None,
        timeout_seconds: int = 10,
    ) -> None:
        self.feed_url = feed_url
        self.feed_name = feed_name
        self.fetcher = fetcher or self._default_fetcher
        self.timeout_seconds = timeout_seconds

    def _default_fetcher(self, url: str) -> str:
        if not SSRFValidator.is_safe_url(url):
            raise PermissionError(f"SSRF safety check failed for URL: {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "TrendNotify-Ingestion/1.0"})
        with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
            return resp.read().decode("utf-8", errors="replace")

    def fetch_items(self, limit: int | None = None) -> tuple[TrendItem, ...]:
        limit_val = limit or 25
        raw_xml = self.fetcher(self.feed_url)
        if not raw_xml or not raw_xml.strip():
            return ()

        try:
            root = ET.fromstring(raw_xml)
        except ET.ParseError as err:
            logger.error("Failed to parse RSS XML from %s: %s", self.feed_url, err)
            raise ValueError(f"Malformed XML in RSS feed: {err}") from err

        items: list[TrendItem] = []
        channel = root.find("channel")
        raw_items = root.findall(".//item") if channel is not None else []
        if not raw_items:
            raw_items = root.findall(".//{http://www.w3.org/2005/Atom}entry") or root.findall(".//entry")

        for elem in raw_items[:limit_val]:
            title_elem = elem.find("title")
            if title_elem is None:
                title_elem = elem.find("{http://www.w3.org/2005/Atom}title")
            title = title_elem.text.strip() if (title_elem is not None and title_elem.text) else "Untitled"

            link_elem = elem.find("link")
            if link_elem is None:
                link_elem = elem.find("{http://www.w3.org/2005/Atom}link")
            link = ""
            if link_elem is not None:
                link = link_elem.attrib.get("href") or (link_elem.text or "").strip()

            desc_elem = elem.find("description")
            if desc_elem is None:
                desc_elem = elem.find("{http://www.w3.org/2005/Atom}summary")
            if desc_elem is None:
                desc_elem = elem.find("{http://www.w3.org/2005/Atom}content")
            content = desc_elem.text.strip() if (desc_elem is not None and desc_elem.text) else None

            author_elem = elem.find("author")
            if author_elem is None:
                author_elem = elem.find("{http://www.w3.org/2005/Atom}author")
            author = None
            if author_elem is not None:
                author_name = author_elem.find("{http://www.w3.org/2005/Atom}name")
                author = author_name.text if author_name is not None else (author_elem.text or None)

            date_elem = elem.find("pubDate")
            if date_elem is None:
                date_elem = elem.find("{http://www.w3.org/2005/Atom}published")
            if date_elem is None:
                date_elem = elem.find("{http://www.w3.org/2005/Atom}updated")
            pub_date = None
            if date_elem is not None and date_elem.text:
                try:
                    parsed_tuple = email.utils.parsedate_to_datetime(date_elem.text)
                    pub_date = parsed_tuple.astimezone(UTC)
                except Exception:
                    try:
                        pub_date = datetime.fromisoformat(date_elem.text.replace("Z", "+00:00"))
                    except Exception:
                        pub_date = None

            canon_key = f"{self.feed_name}:{link or title}"
            item_id = hashlib.sha256(canon_key.encode("utf-8")).hexdigest()[:16]

            items.append(
                TrendItem(
                    id=f"rss:{item_id}",
                    source=self.source_name,
                    title=title,
                    url=link,
                    author=author,
                    timestamp=pub_date,
                    content=content,
                    metadata={"feed_name": self.feed_name},
                )
            )

        return tuple(items)


class RedditSource:
    """Read-only adapter for public Reddit content via .json endpoint."""

    source_name = "reddit"
    capability = Capability.REDDIT_READ

    def __init__(
        self,
        subreddit: str,
        *,
        listing: str = "hot",
        fetcher: Callable[[str], str | dict[str, Any]] | None = None,
        timeout_seconds: int = 10,
    ) -> None:
        self.subreddit = subreddit.lstrip("r/").strip("/")
        self.listing = listing
        self.endpoint = f"https://www.reddit.com/r/{self.subreddit}/{self.listing}.json"
        self.fetcher = fetcher or self._default_fetcher
        self.timeout_seconds = timeout_seconds

    def _default_fetcher(self, url: str) -> str | dict[str, Any]:
        if not SSRFValidator.is_safe_url(url):
            raise PermissionError(f"SSRF safety check failed for URL: {url}")
        req = urllib.request.Request(
            url,
            headers={"User-Agent": f"TrendNotify-Reader/1.0 (read-only; r/{self.subreddit})"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def fetch_items(self, limit: int | None = None) -> tuple[TrendItem, ...]:
        limit_val = limit or 25
        url = f"{self.endpoint}?limit={limit_val}"
        raw_res = self.fetcher(url)
        if isinstance(raw_res, str):
            raw_res = json.loads(raw_res)

        if not isinstance(raw_res, dict) or "data" not in raw_res:
            return ()

        children = raw_res["data"].get("children", [])
        items: list[TrendItem] = []
        for child in children[:limit_val]:
            pdata = child.get("data", {})
            post_id = str(pdata.get("id", uuid4().hex[:8]))
            title = str(pdata.get("title") or "Untitled")
            permalink = pdata.get("permalink", "")
            post_url = f"https://www.reddit.com{permalink}" if permalink else pdata.get("url", "")
            author = pdata.get("author")
            created_utc = pdata.get("created_utc")
            ts = datetime.fromtimestamp(created_utc, tz=UTC) if isinstance(created_utc, (int, float)) else None
            selftext = pdata.get("selftext") or None
            ups = pdata.get("ups", 0)

            items.append(
                TrendItem(
                    id=f"reddit:{post_id}",
                    source=self.source_name,
                    title=title,
                    url=post_url,
                    author=author,
                    timestamp=ts,
                    content=selftext,
                    metadata={"subreddit": self.subreddit, "ups": ups, "num_comments": pdata.get("num_comments", 0)},
                )
            )

        return tuple(items)
