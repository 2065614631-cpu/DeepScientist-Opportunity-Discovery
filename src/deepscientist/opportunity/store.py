"""Small atomic JSON store for the opportunity pipeline.

The store deliberately keeps its data separate from quests.  One opportunity
workspace belongs to the DeepScientist home and is shared by the profile,
monitor, opportunity-analysis, deep-scout and recommendation stages.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .profile import default_profile, normalize_profile


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def default_state() -> dict[str, Any]:
    return {
        "version": 1,
        "loop": {
            "enabled": False,
            "running": False,
            "current_stage": "idle",
            "current_detail": "",
            "next_run_at": None,
            "last_cycle_at": None,
            "last_success_at": None,
            "last_error": None,
            "cycle_count": 0,
            "consecutive_failures": 0,
        },
        "monitor": {
            "last_successful_run_at": None,
            "last_attempt_at": None,
            "last_error": None,
            "pending_entries": [],
            "last_discovered": 0,
            "last_new_scored": 0,
        },
        "last_opportunity_at": None,
        "recent_events": [],
    }


class OpportunityStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.profile_path = self.root / "profile.json"
        self.papers_path = self.root / "papers.json"
        self.leads_path = self.root / "leads.json"
        self.recommendations_path = self.root / "recommendations.json"
        self.state_path = self.root / "state.json"

    @staticmethod
    def _read(path: Path, default: Any) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default

    def _write(self, path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(value, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    # Profile -------------------------------------------------------------
    def load_profile(self) -> dict[str, Any]:
        raw = self._read(self.profile_path, None)
        if not isinstance(raw, dict):
            return default_profile()
        try:
            return normalize_profile(raw)
        except ValueError:
            return default_profile()

    def save_profile(self, profile: dict[str, Any]) -> dict[str, Any]:
        normalized = normalize_profile(profile)
        normalized["updated_at"] = utc_now()
        self._write(self.profile_path, normalized)
        return normalized

    # Papers / leads / recommendations -----------------------------------
    def load_papers(self) -> dict[str, Any]:
        value = self._read(self.papers_path, {})
        return value if isinstance(value, dict) else {}

    def save_papers(self, papers: dict[str, Any]) -> None:
        self._write(self.papers_path, papers)

    def load_leads(self) -> dict[str, Any]:
        value = self._read(self.leads_path, {})
        return value if isinstance(value, dict) else {}

    def save_leads(self, leads: dict[str, Any]) -> None:
        self._write(self.leads_path, leads)

    def load_recommendations(self) -> list[dict[str, Any]]:
        value = self._read(self.recommendations_path, [])
        return value if isinstance(value, list) else []

    def save_recommendations(self, recommendations: list[dict[str, Any]]) -> None:
        self._write(self.recommendations_path, recommendations)

    # Runtime state ------------------------------------------------------
    def load_state(self) -> dict[str, Any]:
        raw = self._read(self.state_path, {})
        state = default_state()
        if not isinstance(raw, dict):
            return state
        for key, value in raw.items():
            if key in {"loop", "monitor"} and isinstance(value, dict):
                state[key].update(value)
            elif key == "recent_events" and isinstance(value, list):
                state[key] = value
            else:
                state[key] = value
        return state

    def save_state(self, state: dict[str, Any]) -> None:
        self._write(self.state_path, state)

    def append_event(
        self,
        state: dict[str, Any],
        kind: str,
        message: str,
        **fields: Any,
    ) -> None:
        event = {"time": utc_now(), "kind": kind, "message": message, **fields}
        events = state.setdefault("recent_events", [])
        events.append(event)
        del events[:-60]
