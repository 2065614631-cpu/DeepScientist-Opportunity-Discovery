"""Deterministic arXiv literature searches for preliminary novelty audits.

Web-search-only novelty checks can miss prior work whose wording differs from
the lead.  The opportunity pipeline therefore generates several broad search
queries, runs them through the arXiv API, and gives the retrieved titles and
abstracts to the deep-scout model as mandatory context.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any
from xml.etree import ElementTree as ET

import httpx

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ATOM_NS = "{http://www.w3.org/2005/Atom}"
USER_AGENT = "DeepScientist-Opportunity-Novelty/1.0"


class ArxivSearchError(RuntimeError):
    pass


def _text(entry: ET.Element, tag: str) -> str:
    node = entry.find(f"{ATOM_NS}{tag}")
    return " ".join((node.text or "").split()) if node is not None else ""


def parse_arxiv_feed(xml_text: str) -> list[dict[str, Any]]:
    """Parse an arXiv API Atom feed into small paper dictionaries."""
    root = ET.fromstring(xml_text)
    hits: list[dict[str, Any]] = []
    for entry in root.findall(f"{ATOM_NS}entry"):
        identifier = _text(entry, "id")
        match = re.search(r"/abs/([^/?#]+?)(?:v\d+)?$", identifier)
        if not match:
            continue
        arxiv_id = match.group(1)
        title = _text(entry, "title")
        abstract = _text(entry, "summary")
        if not title:
            continue
        hits.append(
            {
                "arxiv_id": arxiv_id,
                "title": title,
                "abstract": abstract,
                "published": _text(entry, "published") or None,
                "updated": _text(entry, "updated") or None,
                "url": f"https://arxiv.org/abs/{arxiv_id}",
                "authors": [
                    _text(author, "name")
                    for author in entry.findall(f"{ATOM_NS}author")
                    if _text(author, "name")
                ][:12],
            }
        )
    return hits


class ArxivSearchClient:
    def __init__(
        self,
        *,
        timeout_seconds: float = 30.0,
        max_attempts: int = 3,
        request_delay_seconds: float = 3.0,
    ) -> None:
        self._client = httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "application/atom+xml"},
        )
        self.max_attempts = max_attempts
        self.request_delay_seconds = request_delay_seconds

    def search(self, query: str, *, max_results: int = 8) -> list[dict[str, Any]]:
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self._client.get(
                    ARXIV_API_URL,
                    params={
                        "search_query": query,
                        "start": 0,
                        "max_results": max(1, min(int(max_results), 25)),
                        "sortBy": "relevance",
                        "sortOrder": "descending",
                    },
                )
                if response.status_code in {429, 500, 502, 503, 504} and attempt < self.max_attempts:
                    time.sleep(min(15.0, 2.0 ** attempt))
                    continue
                response.raise_for_status()
                return parse_arxiv_feed(response.text)
            except Exception as exc:  # noqa: BLE001 - retried and re-raised below
                last_error = exc
                if attempt < self.max_attempts:
                    time.sleep(min(15.0, 2.0 ** attempt))
        raise ArxivSearchError(f"arXiv API search failed for {query!r}: {last_error}") from last_error

    def search_many(
        self,
        queries: list[str],
        *,
        max_results_per_query: int = 8,
        max_rows_per_query: int = 5,
    ) -> dict[str, Any]:
        """Run queries sequentially and return deduplicated hits + coverage."""
        hits: list[dict[str, Any]] = []
        seen: set[str] = set()
        coverage: list[dict[str, Any]] = []
        errors: list[str] = []
        total_unique = 0
        for index, query in enumerate(queries):
            if index:
                time.sleep(self.request_delay_seconds)
            try:
                results = self.search(query, max_results=max_results_per_query)
            except Exception as exc:  # noqa: BLE001 - one bad query should not lose the rest
                errors.append(str(exc))
                coverage.append({"query": query, "returned": 0, "error": str(exc)})
                continue
            total_unique += len(results)
            used = 0
            covered = {"query": query, "returned": len(results), "kept": 0}
            for item in results:
                arxiv_id = str(item.get("arxiv_id") or "")
                if arxiv_id and arxiv_id not in seen and used < max_rows_per_query:
                    seen.add(arxiv_id)
                    copied = dict(item)
                    copied["query"] = query
                    hits.append(copied)
                    used += 1
            covered["kept"] = used
            coverage.append(covered)
        return {
            "queries": list(queries),
            "hits": hits,
            "coverage": coverage,
            "errors": errors,
            "raw_hit_count": total_unique,
            "unique_hit_count": len(seen),
            "searched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ArxivSearchClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
