"""The persistent opportunity-discovery pipeline.

Stages:
    monitor -> opportunity analysis -> deep scout -> final recommendation

The pipeline is intentionally a plain Python state machine.  The daemon owns
scheduling, the store owns durable files, and the Codex adapter owns all model
calls.  Each stage may fail without corrupting work from earlier cycles.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from .ai import CodexAnalysisClient
from .arxiv import ArxivFetcher, enumerate_recent, fetch_metadata
from .literature import ArxivSearchClient
from .profile import source_map
from .prompts import (
    ARTICLE_TYPES,
    deep_scout_prompt,
    deep_scout_schema,
    detail_prompt,
    detail_schema,
    literature_query_prompt,
    literature_query_schema,
    opportunity_prompt,
    opportunity_schema,
    screen_prompt,
    screen_schema,
)
from .scoring import score_paper, score_recommendation
from .store import OpportunityStore, utc_now

Progress = Callable[[str, str], None] | None

_DETAIL_FIELDS = {
    "title_zh",
    "summary_zh",
    "tags",
    "materials",
    "methods",
    "group_relevance",
    "evidence_caveat",
    "follow_up_question",
    "scores",
}
_AI_DERIVED_FIELDS = {
    "article_type",
    "experimental_basis",
    "screen_confidence",
    "screen_fingerprint",
    "screen_error",
    "title_zh",
    "summary_zh",
    "tags",
    "materials",
    "methods",
    "group_relevance",
    "evidence_caveat",
    "follow_up_question",
    "scores",
    "overall_score_100",
    "eligible",
    "flags",
    "evidence_level",
    "confidence",
    "relevance_score_100",
    "raw_quality_score_100",
    "adjusted_quality_score_100",
    "actionability_score_100",
    "selection_utility",
    "detail_error",
    "detail_fingerprint",
    "scored_at",
}


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _merge_source(paper: dict[str, Any], entry: dict[str, Any]) -> None:
    categories = set(paper.get("source_categories") or [])
    categories.update(entry.get("source_categories") or [])
    if entry.get("source_category"):
        categories.add(entry["source_category"])
    if categories:
        paper["source_categories"] = sorted(categories)
    paper.setdefault("source_category", entry.get("source_category"))
    paper.setdefault("source_list_url", entry.get("source_list_url"))
    if not paper.get("listed_at"):
        paper["listed_at"] = entry.get("listed_at")


def _needs_screen(paper: dict[str, Any]) -> bool:
    fingerprint = paper.get("content_fingerprint")
    return not (
        fingerprint
        and paper.get("screen_fingerprint") == fingerprint
        and paper.get("article_type") in ARTICLE_TYPES
    )


def _needs_detail(paper: dict[str, Any], *, experimental_only: bool) -> bool:
    if experimental_only and paper.get("article_type") != "experimental":
        return False
    fingerprint = paper.get("content_fingerprint")
    if fingerprint and paper.get("detail_fingerprint") == fingerprint and paper.get("summary_zh"):
        return False
    return True


def _validate_screen(result: dict[str, Any], batch: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    rows = result.get("papers")
    if not isinstance(rows, list):
        raise ValueError("Screen response has no papers array")
    expected = {str(item["arxiv_id"]) for item in batch}
    by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Screen response contains a non-object row")
        arxiv_id = str(row.get("arxiv_id") or "")
        if arxiv_id not in expected or arxiv_id in by_id:
            raise ValueError(f"Screen response has an unknown or duplicate arxiv_id: {arxiv_id}")
        if row.get("article_type") not in ARTICLE_TYPES:
            raise ValueError(f"Invalid article_type for {arxiv_id}")
        if not isinstance(row.get("experimental_basis"), str):
            raise ValueError(f"Missing experimental_basis for {arxiv_id}")
        by_id[arxiv_id] = row
    if set(by_id) != expected:
        raise ValueError("Screen response did not cover every input paper")
    return by_id


def _validate_detail(result: dict[str, Any], batch: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    rows = result.get("papers")
    if not isinstance(rows, list):
        raise ValueError("Detail response has no papers array")
    expected = {str(item["arxiv_id"]) for item in batch}
    by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Detail response contains a non-object row")
        arxiv_id = str(row.get("arxiv_id") or "")
        if arxiv_id not in expected or arxiv_id in by_id:
            raise ValueError(f"Detail response has an unknown or duplicate arxiv_id: {arxiv_id}")
        missing = _DETAIL_FIELDS - set(row)
        if missing:
            raise ValueError(f"Detail response for {arxiv_id} is missing fields: {sorted(missing)}")
        by_id[arxiv_id] = row
    if set(by_id) != expected:
        raise ValueError("Detail response did not cover every input paper")
    return by_id


class OpportunityPipeline:
    SCREEN_BATCH_SIZE = 8
    DETAIL_BATCH_SIZE = 4

    def __init__(
        self,
        *,
        store: OpportunityStore,
        ai: CodexAnalysisClient,
        lock: Any,
        logger: Any | None = None,
        fetcher_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.store = store
        self.ai = ai
        self.lock = lock
        self.logger = logger
        self._fetcher_factory = fetcher_factory or ArxivFetcher

    # ------------------------------------------------------------------
    # Lifecycle / state helpers
    # ------------------------------------------------------------------
    def _log(self, message: str, **fields: Any) -> None:
        if self.logger is not None:
            try:
                self.logger.log("info", "opportunity", message=message, **fields)
            except Exception:
                pass

    def _monitor_state_update(self, **values: Any) -> None:
        with self.lock:
            state = self.store.load_state()
            state["monitor"].update(values)
            self.store.save_state(state)

    def _progress(self, progress: Progress, stage: str, detail: str) -> None:
        if progress is not None:
            progress(stage, detail)

    # ------------------------------------------------------------------
    # Cycle orchestration
    # ------------------------------------------------------------------
    def run_cycle(self, profile: dict[str, Any], progress: Progress = None) -> dict[str, Any]:
        cycle_started = utc_now()
        summary: dict[str, Any] = {
            "started_at": cycle_started,
            "errors": [],
        }
        self._progress(progress, "monitor", "开始 arXiv 监测")
        try:
            summary["monitor"] = self._run_monitor(profile, cycle_started, progress)
        except Exception as exc:  # noqa: BLE001 - stage failures are durable state
            summary["errors"].append(f"monitor: {exc}")
            self._log(str(exc), stage="monitor")
            self._monitor_state_update(
                last_attempt_at=utc_now(),
                last_error=str(exc),
            )

        monitor_errors = (summary.get("monitor") or {}).get("errors") or []
        summary["errors"].extend(f"monitor: {item}" for item in monitor_errors[:5])
        new_scored_ids = list((summary.get("monitor") or {}).get("new_scored_ids") or [])
        self._progress(progress, "opportunity", "从近期实验论文中生成机会线索")
        try:
            summary["opportunity"] = self._run_opportunity(profile, new_scored_ids, progress)
        except Exception as exc:  # noqa: BLE001
            summary["errors"].append(f"opportunity: {exc}")
            self._log(str(exc), stage="opportunity")

        self._progress(progress, "deep_scout", "深度评估候选线索")
        try:
            summary["deep_scout"] = self._run_deep_scout(profile, progress)
        except Exception as exc:  # noqa: BLE001
            summary["errors"].append(f"deep_scout: {exc}")
            self._log(str(exc), stage="deep_scout")

        self._progress(progress, "recommend", "生成最终推荐")
        try:
            summary["recommendations"] = self.build_recommendations()
        except Exception as exc:  # noqa: BLE001
            summary["errors"].append(f"recommend: {exc}")
            self._log(str(exc), stage="recommend")

        summary["finished_at"] = utc_now()
        self._progress(progress, "idle", "")
        return summary

    # ------------------------------------------------------------------
    # Monitor stage
    # ------------------------------------------------------------------
    def _run_monitor(self, profile: dict[str, Any], cycle_started: str, progress: Progress) -> dict[str, Any]:
        now = _parse_iso(cycle_started) or datetime.now(timezone.utc)
        with self.lock:
            state = self.store.load_state()
            monitor_state = state["monitor"]
            pending_items = [
                dict(item)
                for item in (monitor_state.get("pending_entries") or [])
                if isinstance(item, dict) and isinstance(item.get("entry"), dict)
            ]
        pending_map: dict[str, dict[str, Any]] = {
            str(item["entry"].get("arxiv_id")): item
            for item in pending_items
            if item["entry"].get("arxiv_id")
        }
        last_successful = _parse_iso(monitor_state.get("last_successful_run_at"))
        window_start = last_successful or (now - timedelta(hours=int(profile.get("lookback_hours", 24))))
        sources = source_map(profile.get("sources") or [])
        if not sources:
            raise ValueError("No valid arXiv recent listing sources are configured")
        papers = self.store.load_papers()
        errors: list[str] = []
        new_scored_ids: list[str] = []
        request_delay = max(0.0, float(profile.get("request_delay_seconds", 0.5)))
        experimental_only = bool(profile.get("experimental_only", True))
        fetcher = self._fetcher_factory()
        found: list[dict[str, Any]] = []
        try:
            self._progress(progress, "monitor", "枚举配置的 arXiv recent 页面")
            found, coverage = enumerate_recent(fetcher.get, sources, window_start)
            self._progress(progress, "monitor", f"监测窗口内枚举到 {len(found)} 条记录")

            entries: dict[str, dict[str, Any]] = {}
            for item in pending_map.values():
                entry = dict(item["entry"])
                entries[str(entry["arxiv_id"])] = entry
            for entry in found:
                entries[str(entry["arxiv_id"])] = dict(entry)

            to_fetch: list[dict[str, Any]] = []
            for arxiv_id, entry in entries.items():
                existing = papers.get(arxiv_id)
                if (
                    existing
                    and existing.get("abstract")
                    and str(existing.get("version")) == str(entry.get("version"))
                ):
                    _merge_source(existing, entry)
                    pending_map.pop(arxiv_id, None)
                else:
                    to_fetch.append(entry)

            if to_fetch:
                self._progress(progress, "monitor", f"读取 {len(to_fetch)} 篇新/变更论文的元数据")
            for index, entry in enumerate(to_fetch, 1):
                arxiv_id = str(entry["arxiv_id"])
                try:
                    if request_delay:
                        time.sleep(request_delay)
                    metadata = fetch_metadata(fetcher.get, arxiv_id)
                except Exception as exc:  # noqa: BLE001
                    previous = pending_map.get(arxiv_id) or {}
                    pending_map[arxiv_id] = {
                        "entry": entry,
                        "attempts": int(previous.get("attempts", 0)) + 1,
                        "last_error": str(exc),
                        "added_at": previous.get("added_at") or utc_now(),
                    }
                    errors.append(f"metadata {arxiv_id}: {exc}")
                    continue

                existing = dict(papers.get(arxiv_id) or {})
                same_fingerprint = existing.get("content_fingerprint") == metadata.get("content_fingerprint")
                if not same_fingerprint:
                    existing = {
                        key: existing[key]
                        for key in ("source_categories", "source_category", "source_list_url", "listed_at")
                        if key in existing
                    }
                existing.update(metadata)
                existing["arxiv_id"] = arxiv_id
                existing["source_category"] = entry.get("source_category") or existing.get("source_category")
                existing["source_list_url"] = entry.get("source_list_url") or existing.get("source_list_url")
                existing["listed_at"] = entry.get("listed_at") or existing.get("listed_at")
                existing["fetched_at"] = utc_now()
                _merge_source(existing, entry)
                if not same_fingerprint:
                    for key in _AI_DERIVED_FIELDS:
                        existing.pop(key, None)
                    existing["status"] = "new"
                elif not existing.get("status"):
                    existing["status"] = "new"
                papers[arxiv_id] = existing
                pending_map.pop(arxiv_id, None)
                if index % 5 == 0 or index == len(to_fetch):
                    self.store.save_papers(papers)
                    self._progress(progress, "monitor", f"元数据 {index}/{len(to_fetch)}")

            self.store.save_papers(papers)
            self._monitor_state_update(pending_entries=list(pending_map.values()))

            # Lightweight two-stage classification: screen, then detail/score only
            # for papers that pass the experimental gate.
            screen_papers = [paper for paper in papers.values() if _needs_screen(paper)]
            self._progress(
                progress,
                "monitor",
                f"初筛 {len(screen_papers)} 篇论文",
            )
            for start in range(0, len(screen_papers), self.SCREEN_BATCH_SIZE):
                batch = screen_papers[start : start + self.SCREEN_BATCH_SIZE]
                try:
                    result = self.ai.run_json(
                        prompt=screen_prompt(profile, batch),
                        schema=screen_schema(),
                        search=False,
                        model=str(profile.get("analysis_model") or ""),
                        reasoning_effort="medium",
                        timeout_seconds=300,
                    )
                    rows = _validate_screen(result, batch)
                except Exception as exc:  # noqa: BLE001
                    for paper in batch:
                        paper["screen_error"] = str(exc)
                    errors.append(f"screen batch: {exc}")
                    self.store.save_papers(papers)
                    continue
                for paper in batch:
                    arxiv_id = str(paper["arxiv_id"])
                    row = rows[arxiv_id]
                    paper["article_type"] = row["article_type"]
                    paper["experimental_basis"] = row["experimental_basis"]
                    paper["screen_confidence"] = row.get("confidence")
                    paper["screen_fingerprint"] = paper.get("content_fingerprint")
                    paper.pop("screen_error", None)
                    if experimental_only and row["article_type"] != "experimental":
                        paper["status"] = "excluded"
                    else:
                        paper["status"] = "screened"
                self.store.save_papers(papers)
                self._progress(
                    progress,
                    "monitor",
                    f"初筛 {min(start + len(batch), len(screen_papers))}/{len(screen_papers)}",
                )

            detail_papers = [
                paper for paper in papers.values() if _needs_detail(paper, experimental_only=experimental_only)
            ]
            self._progress(
                progress,
                "monitor",
                f"为 {len(detail_papers)} 篇实验候选评分",
            )
            for start in range(0, len(detail_papers), self.DETAIL_BATCH_SIZE):
                batch = detail_papers[start : start + self.DETAIL_BATCH_SIZE]
                try:
                    result = self.ai.run_json(
                        prompt=detail_prompt(profile, batch),
                        schema=detail_schema(),
                        search=False,
                        model=str(profile.get("analysis_model") or ""),
                        reasoning_effort="medium",
                        timeout_seconds=300,
                    )
                    rows = _validate_detail(result, batch)
                except Exception as exc:  # noqa: BLE001
                    for paper in batch:
                        paper["detail_error"] = str(exc)
                    errors.append(f"detail batch: {exc}")
                    self.store.save_papers(papers)
                    continue
                for paper in batch:
                    arxiv_id = str(paper["arxiv_id"])
                    row = rows[arxiv_id]
                    for key in _DETAIL_FIELDS:
                        if key in row:
                            paper[key] = row[key]
                    paper["evidence_level"] = "abstract_only"
                    paper["detail_fingerprint"] = paper.get("content_fingerprint")
                    paper.pop("detail_error", None)
                    try:
                        scored = score_paper(
                            paper,
                            min_fit=float(profile.get("minimum_research_fit", 3.5)),
                            min_evidence=float(profile.get("minimum_evidence_quality", 3.0)),
                            experimental_only=experimental_only,
                        )
                    except Exception as exc:  # noqa: BLE001
                        paper["detail_error"] = str(exc)
                        errors.append(f"score {arxiv_id}: {exc}")
                        continue
                    paper.update(scored)
                    paper["status"] = "scored"
                    paper["scored_at"] = utc_now()
                    new_scored_ids.append(arxiv_id)
                self.store.save_papers(papers)
                self._progress(
                    progress,
                    "monitor",
                    f"评分 {min(start + len(batch), len(detail_papers))}/{len(detail_papers)}",
                )

            self._monitor_state_update(
                last_successful_run_at=cycle_started,
                last_attempt_at=utc_now(),
                last_error="; ".join(errors[:3]) if errors else None,
                pending_entries=list(pending_map.values()),
                last_discovered=len(found),
                last_new_scored=len(new_scored_ids),
            )
            return {
                "found": len(found),
                "new_scored_ids": new_scored_ids,
                "errors": errors,
                "coverage": coverage,
            }
        finally:
            close = getattr(fetcher, "close", None)
            if callable(close):
                close()

    # ------------------------------------------------------------------
    # Opportunity stage
    # ------------------------------------------------------------------
    def _run_opportunity(
        self,
        profile: dict[str, Any],
        new_scored_ids: list[str],
        progress: Progress,
    ) -> dict[str, Any]:
        papers = self.store.load_papers()
        leads = self.store.load_leads()
        eligible = [
            paper
            for paper in papers.values()
            if paper.get("eligible")
            and paper.get("status") == "scored"
            and not isinstance(paper.get("replay"), dict)
        ]
        if not eligible:
            self._progress(progress, "opportunity", "暂无符合条件的实验论文")
            return {"updated": 0, "skipped": "no eligible papers"}
        if not leads and not new_scored_ids:
            return {"updated": 0, "skipped": "no new evidence"}
        if not new_scored_ids and leads:
            return {"updated": 0, "skipped": "no new papers"}

        now = datetime.now(timezone.utc)
        window_hours = int(profile.get("opportunity_window_hours", 168))
        cutoff = (now - timedelta(hours=window_hours)).date()
        recent = []
        for paper in eligible:
            listed = str(paper.get("listed_at") or "")
            try:
                listed_date = date.fromisoformat(listed[:10])
            except ValueError:
                listed_date = now.date()
            if listed_date >= cutoff:
                recent.append(paper)
        if not recent:
            recent = eligible
        recent.sort(key=lambda item: (-float(item.get("overall_score_100") or 0), str(item.get("arxiv_id", ""))))
        pool = recent[: int(profile.get("opportunity_pool_size", 25))]
        self._progress(
            progress,
            "opportunity",
            f"从 {len(pool)} 篇候选论文提炼方向/样品线索",
        )
        result = self.ai.run_json(
            prompt=opportunity_prompt(profile, pool, list(leads.values())),
            schema=opportunity_schema(),
            search=False,
            model=str(profile.get("analysis_model") or ""),
            reasoning_effort="high",
            timeout_seconds=600,
        )
        raw_leads = result.get("leads")
        if not isinstance(raw_leads, list):
            raise ValueError("Opportunity response has no leads array")
        maximum = int(profile.get("top_leads", 5))
        valid_ids = {str(paper.get("arxiv_id")) for paper in pool}

        def provisional_value(item: Any) -> float:
            if not isinstance(item, dict):
                return 0.0
            try:
                return max(1.0, min(5.0, float(item.get("provisional_score", 3))))
            except (TypeError, ValueError):
                return 3.0

        raw_leads = sorted(raw_leads, key=provisional_value, reverse=True)[:maximum]
        kept: list[dict[str, Any]] = []
        for raw in raw_leads:
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or "").strip()
            kind = str(raw.get("kind") or "").strip().lower()
            if not title or kind not in {"direction", "sample"}:
                continue
            try:
                provisional = max(1.0, min(5.0, float(raw.get("provisional_score", 3))))
            except (TypeError, ValueError):
                provisional = 3.0
            supporting = [
                str(item)
                for item in (raw.get("supporting_arxiv_ids") or [])
                if str(item) in valid_ids
            ]
            lead_id = self._lead_id(kind, title)
            previous = leads.get(lead_id) if isinstance(leads.get(lead_id), dict) else {}
            lead = {
                **previous,
                "id": lead_id,
                "kind": kind,
                "title": title,
                "summary": str(raw.get("summary") or ""),
                "why_now": str(raw.get("why_now") or ""),
                "materials": [str(item) for item in (raw.get("materials") or [])],
                "phenomena": [str(item) for item in (raw.get("phenomena") or [])],
                "supporting_arxiv_ids": supporting,
                "suggested_measurements": [str(item) for item in (raw.get("suggested_measurements") or [])],
                "required_capabilities": [str(item) for item in (raw.get("required_capabilities") or [])],
                "preliminary_novelty": str(raw.get("preliminary_novelty") or ""),
                "risks": [str(item) for item in (raw.get("risks") or [])],
                "confidence": str(raw.get("confidence") or "medium"),
                "provisional_score": round(provisional, 2),
                "created_at": previous.get("created_at") or utc_now(),
                "updated_at": utc_now(),
            }
            leads[lead_id] = lead
            kept.append(lead)
        kept.sort(key=lambda item: -float(item.get("provisional_score") or 0))
        self.store.save_leads(leads)
        with self.lock:
            state = self.store.load_state()
            state["last_opportunity_at"] = utc_now()
            self.store.append_event(
                state,
                "opportunity",
                f"从 {len(pool)} 篇近期论文生成 {len(kept)} 条机会线索",
            )
            self.store.save_state(state)
        return {"updated": len(kept), "pool": len(pool)}

    # ------------------------------------------------------------------
    # Deep-scout stage
    # ------------------------------------------------------------------
    def _generate_novelty_queries(self, profile: dict[str, Any], lead: dict[str, Any]) -> list[str]:
        result = self.ai.run_json(
            prompt=literature_query_prompt(profile, lead),
            schema=literature_query_schema(),
            search=False,
            model=str(profile.get("analysis_model") or ""),
            reasoning_effort="medium",
            timeout_seconds=180,
        )
        queries: list[str] = []
        for item in result.get("queries") or []:
            if isinstance(item, dict):
                query = str(item.get("search_query") or "").strip()
            else:
                query = str(item or "").strip()
            if query and query not in queries:
                queries.append(query)
        if not queries:
            raise ValueError("arXiv query generation returned no usable search queries.")
        return queries[:8]

    def _run_literature_search(self, profile: dict[str, Any], lead: dict[str, Any]) -> dict[str, Any]:
        audit: dict[str, Any] = {
            "started_at": utc_now(),
            "queries": [],
            "hits": [],
            "coverage": [],
            "errors": [],
        }
        try:
            queries = self._generate_novelty_queries(profile, lead)
            audit["queries"] = queries
            with ArxivSearchClient(request_delay_seconds=3.0) as client:
                found = client.search_many(queries, max_results_per_query=8, max_rows_per_query=5)
            supporting = {str(item) for item in (lead.get("supporting_arxiv_ids") or [])}
            hits = []
            for hit in found.get("hits") or []:
                arxiv_id = str(hit.get("arxiv_id") or "")
                if arxiv_id in supporting:
                    continue
                copied = dict(hit)
                copied["abstract"] = str(copied.get("abstract") or "")[:1200]
                hits.append(copied)
            audit.update(
                {
                    "hits": hits,
                    "coverage": found.get("coverage") or [],
                    "errors": list(found.get("errors") or []),
                    "raw_hit_count": found.get("raw_hit_count", 0),
                    "unique_hit_count": found.get("unique_hit_count", 0),
                    "finished_at": utc_now(),
                }
            )
        except Exception as exc:  # noqa: BLE001 - novelty search is additive; web scouting can continue
            audit["errors"].append(str(exc))
            audit["finished_at"] = utc_now()
        return audit

    def _run_deep_scout(self, profile: dict[str, Any], progress: Progress) -> dict[str, Any]:
        limit = int(profile.get("deep_scout_limit", 1))
        if limit <= 0:
            return {"assessed": 0, "skipped": "deep scout disabled"}
        leads = self.store.load_leads()
        candidates = []
        for lead in leads.values():
            if not isinstance(lead, dict):
                continue
            if isinstance(lead.get("assessment"), dict):
                continue
            decision = lead.get("decision")
            if isinstance(decision, dict) and decision.get("status"):
                continue
            # Historical replay test fixtures are read-only snapshots.  They stay
            # visible in the UI but must not be picked up by the live scout loop.
            if isinstance(lead.get("replay"), dict):
                continue
            candidates.append(lead)
        candidates.sort(
            key=lambda item: (-float(item.get("provisional_score") or 0), str(item.get("created_at") or ""))
        )
        selected = candidates[:limit]
        if not selected:
            self._progress(progress, "deep_scout", "没有待深度评估的新线索")
            return {"assessed": 0, "skipped": "no unassessed leads"}
        papers = self.store.load_papers()
        assessed = 0
        for lead in selected:
            self._progress(progress, "deep_scout", f"深度调研：{lead.get('title', '')[:100]}")
            supporting = [
                papers[arxiv_id]
                for arxiv_id in (lead.get("supporting_arxiv_ids") or [])
                if arxiv_id in papers
            ]
            self._progress(progress, "deep_scout", f"自动 arXiv 查新：{lead.get('title', '')[:80]}")
            literature_search = self._run_literature_search(profile, lead)
            lead["literature_search"] = literature_search
            lead["literature_search_error"] = (
                "; ".join(literature_search.get("errors") or []) or None
            )
            leads[str(lead["id"])] = lead
            self.store.save_leads(leads)
            try:
                result = self.ai.run_json(
                    prompt=deep_scout_prompt(
                        profile,
                        lead,
                        supporting,
                        literature_search=literature_search,
                        web_search_available=bool(getattr(self.ai, "supports_web_search", True)),
                    ),
                    schema=deep_scout_schema(),
                    search=bool(getattr(self.ai, "supports_web_search", True)),
                    model=str(profile.get("analysis_model") or ""),
                    reasoning_effort="high",
                    timeout_seconds=900,
                )
            except Exception as exc:  # noqa: BLE001
                lead["assessment_error"] = str(exc)
                lead["updated_at"] = utc_now()
                leads[str(lead["id"])] = lead
                self.store.save_leads(leads)
                raise
            assessment = {
                key: value
                for key, value in result.items()
                if key not in {"_meta"}
            }
            assessment["assessed_at"] = utc_now()
            lead["assessment"] = assessment
            lead["assessment_error"] = None
            lead["updated_at"] = utc_now()
            leads[str(lead["id"])] = lead
            assessed += 1
            self.store.save_leads(leads)
        with self.lock:
            state = self.store.load_state()
            self.store.append_event(state, "deep_scout", f"深度评估了 {assessed} 条线索")
            self.store.save_state(state)
        return {"assessed": assessed}

    # ------------------------------------------------------------------
    # Recommendation stage
    # ------------------------------------------------------------------
    def build_recommendations(self) -> list[dict[str, Any]]:
        leads = self.store.load_leads()
        recommendations: list[dict[str, Any]] = []
        for lead in leads.values():
            if not isinstance(lead, dict) or not isinstance(lead.get("assessment"), dict):
                continue
            assessment = lead["assessment"]
            score = score_recommendation(assessment)
            decision = lead.get("decision") if isinstance(lead.get("decision"), dict) else {}
            recommendations.append(
                {
                    "lead_id": lead.get("id"),
                    "kind": lead.get("kind"),
                    "title": lead.get("title"),
                    "summary": lead.get("summary"),
                    "final_score": score["final_score"],
                    "status": score["status"],
                    "verdict": score["verdict"],
                    "label": {
                        "recommended": "值得真实实验（初步）",
                        "watch": "继续观察",
                        "not_recommended": "暂不建议",
                    }.get(score["status"], score["status"]),
                    "feasibility_score": score["feasibility_score"],
                    "novelty_score": score["novelty_score"],
                    "impact_score": score["impact_score"],
                    "fit_score": score["fit_score"],
                    "decision": decision.get("status"),
                    "decision_note": decision.get("note"),
                    "updated_at": utc_now(),
                }
            )
        recommendations.sort(
            key=lambda item: (
                0 if item["status"] == "recommended" else 1,
                -float(item["final_score"] or 0),
            )
        )
        self.store.save_recommendations(recommendations)
        return recommendations

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _lead_id(kind: str, title: str) -> str:
        normalized = " ".join(title.lower().split())
        digest = hashlib.sha1(f"{kind}\0{normalized}".encode("utf-8")).hexdigest()[:10]
        return f"lead-{digest}"
