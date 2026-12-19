"""Polite, dependency-light arXiv recent-page monitor.

Discovery intentionally walks the configured ``/list/<category>/recent``
pages (the same source contract as the academic-assistant example).  Canonical
abstract pages are fetched only to enrich entries that were discovered on one
of those listings.
"""
from __future__ import annotations

import hashlib
import html as html_lib
import re
import time
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from typing import Any, Callable

import httpx

ARXIV_ID_RE = re.compile(r"/abs/(\d{4}\.\d{4,5})(?:v(\d+))?")
TOTAL_RE = re.compile(r"Total of\s+([\d,]+)\s+entries", re.IGNORECASE)
DATE_RE = re.compile(r"(\d{1,2}) ([A-Za-z]{3}) (\d{4})")
MONTHS = {month: index + 1 for index, month in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
USER_AGENT = "DeepScientist-Opportunity/1.0 (local research assistant; polite listing monitor)"


class ArxivRequestError(RuntimeError):
    def __init__(self, url: str, status_code: int | None, attempts: int, message: str = "") -> None:
        self.url = url
        self.status_code = status_code
        self.attempts = attempts
        detail = message or (f"HTTP {status_code}" if status_code else "network error")
        super().__init__(f"arXiv request failed: {url} ({detail}, attempts={attempts})")


class _ListingParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._heading = False
        self._heading_text = ""
        self._date: date | None = None
        self._in_entry = False
        self.entries: list[tuple[str, int, date | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "h3":
            self._heading = True
            self._heading_text = ""
        elif tag == "dt":
            self._in_entry = True
        elif tag == "a" and self._in_entry:
            href = dict(attrs).get("href", "") or ""
            match = ARXIV_ID_RE.fullmatch(href)
            if match:
                self.entries.append((match.group(1), int(match.group(2) or 1), self._date))
                self._in_entry = False

    def handle_data(self, value: str) -> None:
        if self._heading:
            self._heading_text += value

    def handle_endtag(self, tag: str) -> None:
        if tag == "dt":
            self._in_entry = False
        elif tag == "h3":
            self._heading = False
            match = DATE_RE.search(self._heading_text)
            if match and match.group(2) in MONTHS:
                self._date = date(int(match.group(3)), MONTHS[match.group(2)], int(match.group(1)))


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, list[str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "meta":
            return
        values = dict(attrs)
        name = values.get("name") or values.get("property")
        content = values.get("content")
        if name and content:
            self.meta.setdefault(name, []).append(html_lib.unescape(content).strip())


def _with_query(base: str, **params: Any) -> str:
    query = "&".join(f"{key}={value}" for key, value in params.items())
    return f"{base}{'&' if '?' in base else '?'}{query}"


def enumerate_recent(
    fetch: Callable[[str], str],
    sources: dict[str, str],
    window_start: datetime | date,
    page_size: int = 100,
    max_entries: int = 2000,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Enumerate recent entries from fixed listing pages.

    The function verifies the listing total and the number of parsed entries on
    every page.  A coverage check failure raises instead of silently advancing
    a monitor cursor.
    """
    if isinstance(window_start, datetime):
        start_date = window_start.astimezone(timezone.utc).date() if window_start.tzinfo else window_start.date()
    else:
        start_date = window_start

    found: dict[str, dict[str, Any]] = {}
    coverage: list[dict[str, Any]] = []
    for category, base in sources.items():
        seen: set[str] = set()
        offset = 0
        total: int | None = None
        dates: list[date] = []
        while total is None or offset < total:
            html = fetch(_with_query(base, show=page_size, skip=offset))
            match = TOTAL_RE.search(html_lib.unescape(html))
            if not match:
                raise RuntimeError(f"Cannot verify listing total, refusing to advance state: {base}")
            current_total = int(match.group(1).replace(",", ""))
            if total is not None and current_total != total:
                raise RuntimeError("Listing total changed while paging; run the monitor again")
            total = current_total
            if total > max_entries:
                raise RuntimeError(f"Listing exceeds safety limit {max_entries}: {base}")
            parser = _ListingParser()
            parser.feed(html)
            expected = min(page_size, total - offset)
            if len(parser.entries) != expected:
                raise RuntimeError(
                    f"Listing page count mismatch, refusing to advance state: {base}, skip={offset}"
                )
            for identity, version, listed_at in parser.entries:
                if identity in seen:
                    raise RuntimeError("Duplicate entry while paging listing")
                if listed_at is None:
                    raise RuntimeError("Listing entry has no verifiable date")
                seen.add(identity)
                dates.append(listed_at)
                if listed_at >= start_date:
                    if identity in found:
                        categories = found[identity]["source_categories"]
                        if category not in categories:
                            categories.append(category)
                    else:
                        found[identity] = {
                            "arxiv_id": identity,
                            "version": version,
                            "source_category": category,
                            "source_categories": [category],
                            "source_list_url": base,
                            "listed_at": listed_at.isoformat(),
                        }
            offset += len(parser.entries)
            if total == 0:
                break
        coverage.append(
            {
                "source": base,
                "total": total,
                "enumerated": len(seen),
                "oldest_listing_date": min(dates).isoformat() if dates else None,
                "newest_listing_date": max(dates).isoformat() if dates else None,
            }
        )
    return list(found.values()), coverage


def fetch_metadata(fetch: Callable[[str], str], arxiv_id: str) -> dict[str, Any]:
    """Fetch title/authors/abstract from a canonical arXiv abstract page."""
    html = fetch(f"https://arxiv.org/abs/{arxiv_id}")
    parser = _MetaParser()
    parser.feed(html)
    meta = parser.meta
    abstract = " ".join(meta.get("citation_abstract", meta.get("description", [""]))).strip()
    title = (meta.get("citation_title") or [arxiv_id])[0]
    if title == arxiv_id or not abstract:
        raise RuntimeError(f"Paper metadata is missing for arXiv:{arxiv_id}")
    versions = [int(value) for value in re.findall(r"\[v(\d+)\]", html)]
    version = max(versions, default=1)
    authors = meta.get("citation_author", [])
    normalized = " ".join((title + " " + abstract).split())
    return {
        "version": version,
        "title": title,
        "authors": authors,
        "abstract": abstract,
        "submitted_at": (meta.get("citation_date") or [""])[0],
        "canonical_url": f"https://arxiv.org/abs/{arxiv_id}v{version}",
        "abstract_sha256": hashlib.sha256(abstract.encode("utf-8")).hexdigest(),
        "content_fingerprint": hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
    }


class ArxivFetcher:
    """Synchronous HTTP client with retry/backoff and polite headers."""

    def __init__(self, *, timeout_seconds: float = 60.0, max_attempts: int = 4) -> None:
        self._client = httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
        )
        self.max_attempts = max_attempts

    def get(self, url: str) -> str:
        last_error: Exception | None = None
        status_code: int | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self._client.get(url)
                status_code = response.status_code
                if status_code in {403, 429, 500, 502, 503, 504}:
                    retry_after = response.headers.get("Retry-After")
                    delay = min(30.0, max(1.0, float(retry_after))) if retry_after and retry_after.isdigit() else min(15.0, 1.5 ** attempt)
                    if attempt < self.max_attempts:
                        time.sleep(delay)
                        continue
                response.raise_for_status()
                return response.text
            except Exception as exc:  # noqa: BLE001 - retried and re-raised below
                last_error = exc
                if attempt < self.max_attempts:
                    time.sleep(min(15.0, 1.5 ** attempt))
        message = str(last_error) if last_error else ""
        raise ArxivRequestError(url, status_code, self.max_attempts, message) from last_error

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ArxivFetcher":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def source_category(url: str) -> str | None:
    match = re.search(r"/list/([^/]+)/recent", url)
    return match.group(1) if match else None
