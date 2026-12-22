"""Daemon-owned service and persistent loop for opportunity discovery."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Any, Callable

from .ai import build_analysis_client
from .pipeline import OpportunityPipeline
from .profile import normalize_profile
from .store import OpportunityStore, utc_now

# A transient network error must not push the next attempt out by a full day.
RETRY_DELAYS_MINUTES = (5, 15, 45)

# arXiv announces new submissions Sunday through Thursday at 20:00 US Eastern
# (no announcements Friday or Saturday).  Run shortly after each announcement
# instead of polling at an arbitrary interval.
ARXIV_ANNOUNCEMENT_TZ = ZoneInfo("America/New_York")
ARXIV_ANNOUNCEMENT_WEEKDAYS = {6, 0, 1, 2, 3}  # Sunday .. Thursday (Monday == 0)
ARXIV_ANNOUNCEMENT_DELAY_MINUTES = 10
SCHEDULE_MODE = "arxiv_announcement_plus_10"


def _next_arxiv_announcement_run(now: datetime) -> datetime:
    """Return the next Sunday-Thursday arXiv announcement + 10 minutes as UTC."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local_now = now.astimezone(ARXIV_ANNOUNCEMENT_TZ)
    for offset in range(10):
        day = local_now.date() + timedelta(days=offset)
        if day.weekday() not in ARXIV_ANNOUNCEMENT_WEEKDAYS:
            continue
        candidate = datetime(
            day.year,
            day.month,
            day.day,
            20,
            ARXIV_ANNOUNCEMENT_DELAY_MINUTES,
            tzinfo=ARXIV_ANNOUNCEMENT_TZ,
        )
        if candidate > local_now:
            return candidate.astimezone(timezone.utc).replace(microsecond=0)
    raise RuntimeError("Could not find the next arXiv announcement slot.")


def _next_run_after_cycle(now: datetime, consecutive_failures: int) -> str:
    if 0 < consecutive_failures <= len(RETRY_DELAYS_MINUTES):
        delay = float(RETRY_DELAYS_MINUTES[consecutive_failures - 1])
        return (now + timedelta(minutes=delay)).replace(microsecond=0).isoformat()
    return _next_arxiv_announcement_run(now).isoformat()


class _FailingAI:
    def __init__(self, message: str) -> None:
        self.message = message

    def run_json(self, **_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError(self.message)


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class OpportunityService:
    """Runs the opportunity pipeline and owns persistence + the auto loop.

    A single daemon thread owns cycle execution.  The UI can request one cycle
    or enable the fixed arXiv-announcement schedule; either way the next run is
    persisted in ``opportunity/state.json`` and survives daemon restarts.
    """

    def __init__(
        self,
        home: Path,
        *,
        logger: Any | None = None,
        ai: Any | None = None,
        fetcher_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.home = Path(home)
        self.store = OpportunityStore(self.home / "opportunity")
        self.logger = logger
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._manual_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.quest_creator: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None
        self._ai_error: str | None = None
        if ai is not None:
            self.ai = ai
        else:
            try:
                self.ai = build_analysis_client(self.home)
            except Exception as exc:  # noqa: BLE001 - errors must not prevent the UI from loading
                self._ai_error = str(exc)
                self.ai = _FailingAI(self._ai_error)
        self.pipeline = OpportunityPipeline(
            store=self.store,
            ai=self.ai,
            lock=self._lock,
            logger=logger,
            fetcher_factory=fetcher_factory,
        )
        self._recover_runtime_state()

    def set_quest_creator(
        self,
        creator: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None,
    ) -> None:
        self.quest_creator = creator

    # ------------------------------------------------------------------
    def _recover_runtime_state(self) -> None:
        with self._lock:
            state = self.store.load_state()
            changed = False
            if state["loop"].get("running"):
                state["loop"]["running"] = False
                state["loop"]["current_stage"] = "idle"
                state["loop"]["current_detail"] = ""
                state["loop"]["last_error"] = "Previous cycle was interrupted; it will be retried."
                changed = True
            profile = self.store.load_profile()
            if state["loop"].get("enabled") != bool(profile.get("auto_loop")):
                state["loop"]["enabled"] = bool(profile.get("auto_loop"))
                changed = True
            if bool(profile.get("auto_loop")) and state["loop"].get("schedule_mode") != SCHEDULE_MODE:
                state["loop"]["next_run_at"] = _next_arxiv_announcement_run(
                    datetime.now(timezone.utc)
                ).isoformat()
                state["loop"]["schedule_mode"] = SCHEDULE_MODE
                changed = True
            if changed:
                self.store.save_state(state)

    def _event(self, state: dict[str, Any], kind: str, message: str, **fields: Any) -> None:
        self.store.append_event(state, kind, message, **fields)

    def _log(self, message: str, **fields: Any) -> None:
        if self.logger is None:
            return
        try:
            self.logger.log("info", "opportunity", message=message, **fields)
        except Exception:
            pass

    # ------------------------------------------------------------------
    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="opportunity-loop",
                daemon=True,
            )
            self._thread.start()
            self._log("Opportunity loop thread started")

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3.0)
        self._thread = None

    def _thread_alive(self) -> bool:
        thread = self._thread
        return bool(thread is not None and thread.is_alive())

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                with self._lock:
                    profile = self.store.load_profile()
                    state = self.store.load_state()
                    loop = state["loop"]
                    auto_loop = bool(profile.get("auto_loop"))
                    if loop.get("enabled") != auto_loop:
                        loop["enabled"] = auto_loop
                        self.store.save_state(state)
                now = datetime.now(timezone.utc)
                due_auto = False
                if auto_loop:
                    next_run = _parse_time(loop.get("next_run_at"))
                    due_auto = next_run is None or next_run <= now
                manual = self._manual_event.is_set()
                if due_auto or manual:
                    self._manual_event.clear()
                    with self._lock:
                        state = self.store.load_state()
                        # Avoid overlapping cycles.
                        if state["loop"].get("running"):
                            self._wake_event.wait(timeout=2.0)
                            self._wake_event.clear()
                            continue
                    self._execute_cycle(profile)
                    continue
                # Stay blocked until the fixed schedule (or an explicit start/stop/
                # manual-run request) wakes this thread.  When the schedule is off,
                # wait without a polling timeout so an idle daemon does no periodic work.
                wait_seconds: float | None = None
                if auto_loop:
                    next_run = _parse_time(loop.get("next_run_at"))
                    if next_run is not None:
                        wait_seconds = max(1.0, (next_run - now).total_seconds())
                self._wake_event.wait(timeout=wait_seconds)
                self._wake_event.clear()
            except Exception as exc:  # noqa: BLE001 - thread must stay alive
                self._log(str(exc), stage="loop")
                self._stop_event.wait(timeout=5.0)

    def _execute_cycle(self, profile: dict[str, Any]) -> None:
        with self._lock:
            state = self.store.load_state()
            loop = state["loop"]
            loop.update(
                running=True,
                current_stage="starting",
                current_detail="",
                enabled=bool(profile.get("auto_loop")),
                last_error=None,
            )
            self.store.save_state(state)
        last_stage = {"value": "starting"}

        def progress(stage: str, detail: str) -> None:
            with self._lock:
                state = self.store.load_state()
                loop = state["loop"]
                loop["current_stage"] = stage
                loop["current_detail"] = detail
                if stage != last_stage["value"]:
                    self._event(state, "stage", f"{stage}: {detail}"[:400])
                    last_stage["value"] = stage
                self.store.save_state(state)

        summary: dict[str, Any] = {}
        try:
            summary = self.pipeline.run_cycle(profile, progress=progress)
        except Exception as exc:  # noqa: BLE001
            summary = {"errors": [str(exc)], "finished_at": utc_now()}
        finished = utc_now()
        now = datetime.now(timezone.utc)
        auto_loop = bool(profile.get("auto_loop"))
        errors = [str(item) for item in (summary.get("errors") or []) if str(item).strip()]
        with self._lock:
            state = self.store.load_state()
            loop = state["loop"]
            if errors:
                consecutive_failures = int(loop.get("consecutive_failures") or 0) + 1
            else:
                consecutive_failures = 0
            next_run = None
            if auto_loop:
                next_run = _next_run_after_cycle(now, consecutive_failures)
            loop.update(
                running=False,
                current_stage="idle",
                current_detail="",
                last_cycle_at=finished,
                enabled=auto_loop,
                next_run_at=next_run,
                schedule_mode=SCHEDULE_MODE if auto_loop else None,
                consecutive_failures=consecutive_failures,
                cycle_count=int(loop.get("cycle_count") or 0) + 1,
            )
            if errors:
                loop["last_error"] = "; ".join(errors[:3])
            else:
                loop["last_error"] = None
                loop["last_success_at"] = finished
            monitor = state.get("monitor") or {}
            self._event(
                state,
                "cycle",
                f"本轮完成：窗口内 {monitor.get('last_discovered') or 0} 篇，评分 {monitor.get('last_new_scored') or 0} 篇，机会 {(summary.get('opportunity') or {}).get('updated') or 0} 条，深度评估 {(summary.get('deep_scout') or {}).get('assessed') or 0} 条，推荐 {len(summary.get('recommendations') or [])} 条",
                found=monitor.get("last_discovered"),
                new_scored=monitor.get("last_new_scored"),
                opportunities=(summary.get("opportunity") or {}).get("updated"),
                assessed=(summary.get("deep_scout") or {}).get("assessed"),
                recommendations=len(summary.get("recommendations") or []),
                error_count=len(errors),
            )
            self.store.save_state(state)
        self._log("Cycle finished", errors=len(errors))

    # ------------------------------------------------------------------
    # UI-facing commands
    # ------------------------------------------------------------------
    def request_cycle(self) -> dict[str, Any]:
        if not self._thread_alive():
            self.start()
        self._manual_event.set()
        self._wake_event.set()
        return {"ok": True, "scheduled": True, "message": "A monitoring cycle has been requested."}

    def start_loop(self) -> dict[str, Any]:
        with self._lock:
            profile = self.store.load_profile()
            profile["auto_loop"] = True
            profile["updated_at"] = utc_now()
            self.store.save_profile(profile)
            state = self.store.load_state()
            state["loop"].update(
                enabled=True,
                next_run_at=_next_arxiv_announcement_run(datetime.now(timezone.utc)).isoformat(),
                schedule_mode=SCHEDULE_MODE,
                consecutive_failures=0,
            )
            self.store.save_state(state)
        if not self._thread_alive():
            self.start()
        self._wake_event.set()
        return {"ok": True, "message": "Auto loop started."}

    def stop_loop(self) -> dict[str, Any]:
        with self._lock:
            profile = self.store.load_profile()
            profile["auto_loop"] = False
            profile["updated_at"] = utc_now()
            self.store.save_profile(profile)
            state = self.store.load_state()
            state["loop"].update(enabled=False, next_run_at=None)
            self.store.save_state(state)
        self._wake_event.set()
        return {"ok": True, "message": "Auto loop stopped. A running cycle may still finish."}

    def save_profile(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            previous = self.store.load_profile()
            normalized = normalize_profile(body)
            profile = self.store.save_profile(normalized)
            state = self.store.load_state()
            loop = state["loop"]
            auto_loop = bool(profile.get("auto_loop"))
            loop["enabled"] = auto_loop
            if auto_loop:
                if not previous.get("auto_loop") or not loop.get("next_run_at"):
                    loop["next_run_at"] = _next_arxiv_announcement_run(
                        datetime.now(timezone.utc)
                    ).isoformat()
                loop["schedule_mode"] = SCHEDULE_MODE
            else:
                loop["next_run_at"] = None
                loop["schedule_mode"] = None
            self.store.save_state(state)
        if not self._thread_alive():
            self.start()
        self._wake_event.set()
        return profile

    def decide_lead(self, lead_id: str, body: dict[str, Any]) -> dict[str, Any]:
        status = str(body.get("status") or "").strip().lower()
        if status not in {"accepted", "rejected", "watch"}:
            raise ValueError("Decision status must be accepted, rejected or watch.")
        note = str(body.get("note") or "").strip()
        created_quest_id: str | None = None
        with self._lock:
            state = self.store.load_state()
            if state.get("loop", {}).get("running"):
                raise ValueError("本轮仍在运行，请等待完成后再记录决定。")
            leads = self.store.load_leads()
            lead = leads.get(lead_id)
            if not isinstance(lead, dict):
                raise ValueError(f"Unknown lead: {lead_id}")
            previous_decision = lead.get("decision") if isinstance(lead.get("decision"), dict) else {}
            decision: dict[str, Any] = {"status": status, "note": note}
            if previous_decision.get("status") == status and previous_decision.get("decided_at"):
                decision["decided_at"] = previous_decision["decided_at"]
            else:
                decision["decided_at"] = utc_now()
            lead["decision"] = decision
            profile = self.store.load_profile()
            if (
                status == "accepted"
                and self.quest_creator is not None
                and not isinstance(lead.get("research_quest"), dict)
            ):
                try:
                    snapshot = self.quest_creator(lead, profile)
                except Exception as exc:  # noqa: BLE001 - keep the human decision and show why creation failed
                    lead["research_quest_error"] = str(exc)
                    self._event(
                        state,
                        "research_quest",
                        f"研究任务创建失败：{exc}",
                        lead_id=lead_id,
                    )
                else:
                    snapshot = snapshot if isinstance(snapshot, dict) else {}
                    quest_id = str(snapshot.get("quest_id") or "").strip()
                    if not quest_id:
                        lead["research_quest_error"] = "研究任务创建后未返回 quest_id。"
                        self._event(
                            state,
                            "research_quest",
                            "研究任务创建失败：未返回 quest_id",
                            lead_id=lead_id,
                        )
                    else:
                        lead["research_quest"] = {
                            "quest_id": quest_id,
                            "title": str(snapshot.get("title") or lead.get("title") or ""),
                            "created_at": utc_now(),
                            "auto_started": True,
                        }
                        lead.pop("research_quest_error", None)
                        created_quest_id = quest_id
                        self._event(
                            state,
                            "research_quest",
                            f"已创建并启动研究任务 {quest_id}",
                            lead_id=lead_id,
                            quest_id=quest_id,
                        )
            elif (
                status == "accepted"
                and self.quest_creator is None
                and not isinstance(lead.get("research_quest"), dict)
            ):
                lead["research_quest_error"] = "研究任务桥接尚未配置。"
            lead["updated_at"] = utc_now()
            leads[lead_id] = lead
            self.store.save_leads(leads)
            self._event(state, "decision", f"线索 {lead_id} 已标记为 {status}", lead_id=lead_id)
            self.store.save_state(state)
        self.pipeline.build_recommendations()
        existing_quest = lead.get("research_quest") if isinstance(lead.get("research_quest"), dict) else {}
        return {
            "ok": True,
            "lead": lead,
            "recommendations": self.store.load_recommendations(),
            "quest_id": created_quest_id or existing_quest.get("quest_id"),
            "quest_error": lead.get("research_quest_error"),
        }

    # ------------------------------------------------------------------
    # Read model for the Web UI
    # ------------------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            profile = self.store.load_profile()
            state = self.store.load_state()
            papers = self.store.load_papers()
            leads = self.store.load_leads()
            recommendations = self.store.load_recommendations()

        def score(paper: dict[str, Any]) -> float:
            try:
                return float(paper.get("overall_score_100") or -1)
            except (TypeError, ValueError):
                return -1

        paper_views = []
        for paper in sorted(
            papers.values(),
            key=lambda item: (score(item), str(item.get("listed_at") or ""), str(item.get("arxiv_id") or "")),
            reverse=True,
        ):
            paper_views.append(
                {
                    key: paper.get(key)
                    for key in (
                        "arxiv_id",
                        "title",
                        "title_zh",
                        "authors",
                        "listed_at",
                        "submitted_at",
                        "canonical_url",
                        "source_category",
                        "source_categories",
                        "source_list_url",
                        "status",
                        "article_type",
                        "screen_confidence",
                        "experimental_basis",
                        "tags",
                        "materials",
                        "methods",
                        "summary_zh",
                        "group_relevance",
                        "evidence_caveat",
                        "follow_up_question",
                        "scores",
                        "overall_score_100",
                        "eligible",
                        "replay",
                        "flags",
                        "evidence_level",
                        "screen_error",
                        "detail_error",
                        "fetched_at",
                        "scored_at",
                    )
                }
            )

        lead_views = list(leads.values())[:100]
        lead_views.sort(key=lambda item: (-float(item.get("provisional_score") or 0), str(item.get("updated_at") or "")))
        counts = {
            "papers": len(papers),
            "scored": sum(1 for item in papers.values() if item.get("status") == "scored"),
            "eligible": sum(1 for item in papers.values() if item.get("eligible")),
            "experimental": sum(1 for item in papers.values() if item.get("article_type") == "experimental"),
            "leads": len(leads),
            "assessed": sum(1 for item in leads.values() if isinstance(item.get("assessment"), dict)),
            "recommendations": len(recommendations),
        }
        loop = dict(state.get("loop") or {})
        loop["enabled"] = bool(profile.get("auto_loop"))
        loop["interval_minutes"] = profile.get("interval_minutes")
        monitor = dict(state.get("monitor") or {})
        return {
            "ok": True,
            "generated_at": utc_now(),
            "profile": profile,
            "loop": loop,
            "monitor": {
                "last_successful_run_at": monitor.get("last_successful_run_at"),
                "last_attempt_at": monitor.get("last_attempt_at"),
                "last_error": monitor.get("last_error"),
                "last_discovered": monitor.get("last_discovered"),
                "last_new_scored": monitor.get("last_new_scored"),
                "pending_entries": len(monitor.get("pending_entries") or []),
            },
            "counts": counts,
            "papers": paper_views,
            "leads": lead_views,
            "recommendations": recommendations,
            "events": list(state.get("recent_events") or [])[-30:],
            "ai": {"ready": self._ai_error is None, "error": self._ai_error},
        }
