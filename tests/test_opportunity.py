from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from deepscientist.opportunity.arxiv import enumerate_recent
from deepscientist.opportunity.profile import normalize_profile, source_map
from deepscientist.opportunity.scoring import score_paper, score_recommendation
from deepscientist.opportunity.store import OpportunityStore
from deepscientist.opportunity.pipeline import OpportunityPipeline


def test_default_profile_uses_fixed_recent_sources_and_has_lab_constraints() -> None:
    profile = normalize_profile({})
    assert len(profile["sources"]) == 3
    assert all(url.endswith("/recent") for url in profile["sources"])
    assert profile["experimental_only"] is True
    assert profile["lab_capabilities"]
    assert profile["constraints"]
    mapping = source_map(profile["sources"])
    assert set(mapping) == {"cond-mat.mtrl-sci", "cond-mat.str-el", "cond-mat.supr-con"}


def test_profile_rejects_non_recent_source() -> None:
    with pytest.raises(ValueError):
        normalize_profile({"sources": ["https://arxiv.org/search/?query=UTe2"]})
    with pytest.raises(ValueError):
        normalize_profile({"lookback_hours": 0})
    with pytest.raises(ValueError):
        normalize_profile({"sources": []})


def test_profile_accepts_newline_text_and_numeric_strings() -> None:
    profile = normalize_profile(
        {
            "research_directions": "line one\nline two\n",
            "sources": "https://arxiv.org/list/cond-mat.str-el/recent\nhttps://arxiv.org/list/cond-mat.supr-con/recent",
            "top_leads": "4",
            "auto_loop": "true",
        }
    )
    assert profile["research_directions"] == ["line one", "line two"]
    assert len(profile["sources"]) == 2
    assert profile["top_leads"] == 4
    assert profile["auto_loop"] is True


def test_score_paper_applies_confidence_prior_and_experimental_gate() -> None:
    scores = {
        "research_fit": 4,
        "novelty": 4,
        "technicality": 4,
        "implication": 4,
        "evidence_quality": 4,
        "actionability": 4,
        "presentation": 4,
        "language_quality": 4,
    }
    record = {
        "title": "A demo experimental paper",
        "article_type": "experimental",
        "scores": scores,
        "evidence_level": "abstract_only",
    }
    result = score_paper(record)
    assert result["eligible"] is True
    assert result["relevance_score_100"] == pytest.approx(80.0)
    assert result["adjusted_quality_score_100"] == pytest.approx(72.0)
    assert result["overall_score_100"] == pytest.approx(76.4)
    assert "preliminary_evidence" in result["flags"]
    assert "scores" not in record or "overall_score_100" not in record

    excluded = score_paper({**record, "article_type": "theoretical"})
    assert excluded["eligible"] is False
    assert "not_experimental" in excluded["flags"]


def test_recommendation_score_is_transparent_and_marks_watch_or_reject() -> None:
    recommended = score_recommendation(
        {
            "feasibility_score": 4,
            "novelty_score": 4,
            "impact_score": 4,
            "fit_score": 4,
            "verdict": "worth_real_experiment",
        }
    )
    assert recommended["final_score"] == pytest.approx(4.0)
    assert recommended["status"] == "recommended"

    uncertain = score_recommendation(
        {
            "feasibility_score": 2,
            "novelty_score": 3,
            "impact_score": 3,
            "fit_score": 3,
            "verdict": "watch",
        }
    )
    assert uncertain["status"] in {"watch", "not_recommended"}


def test_arxiv_listing_parser_checks_total_and_date() -> None:
    html = """
    <html><body>
    <div class='paging'>Total of 2 entries : 1-2</div>
    <h3>Fri, 18 Dec 2026 (showing first 2 of 2 entries )</h3>
    <dl>
      <dt><a name="item1">[1]</a><a href="/abs/2612.00001" title="Abstract">arXiv:2612.00001</a></dt>
      <dd>One</dd>
      <dt><a name="item2">[2]</a><a href="/abs/2612.00002v2" title="Abstract">arXiv:2612.00002</a></dt>
      <dd>Two</dd>
    </dl>
    </body></html>
    """

    requests: list[str] = []

    def fetch(url: str) -> str:
        requests.append(url)
        return html

    found, coverage = enumerate_recent(
        fetch,
        {"cond-mat.str-el": "https://arxiv.org/list/cond-mat.str-el/recent"},
        date(2026, 12, 18),
        page_size=2,
    )
    assert [item["arxiv_id"] for item in found] == ["2612.00001", "2612.00002"]
    assert found[1]["version"] == 2
    assert found[0]["listed_at"] == "2026-12-18"
    assert coverage[0]["enumerated"] == 2
    assert len(requests) == 1

    old_window, _ = enumerate_recent(
        fetch,
        {"cond-mat.str-el": "https://arxiv.org/list/cond-mat.str-el/recent"},
        date(2026, 12, 19),
        page_size=2,
    )
    assert old_window == []


def test_arxiv_listing_parser_does_not_advance_on_count_mismatch() -> None:
    html = """
    <div class='paging'>Total of 2 entries</div>
    <h3>Fri, 18 Dec 2026</h3>
    <dl><dt><a href="/abs/2612.00001">one</a></dt></dl>
    """

    def fetch(_url: str) -> str:
        return html

    with pytest.raises(RuntimeError, match="count mismatch"):
        enumerate_recent(
            fetch,
            {"cond-mat.str-el": "https://arxiv.org/list/cond-mat.str-el/recent"},
            date(2026, 12, 18),
            page_size=2,
        )


def test_store_roundtrip_and_default_state(tmp_path: Path) -> None:
    store = OpportunityStore(tmp_path / "opportunity")
    profile = normalize_profile({"name": "Custom profile"})
    saved = store.save_profile(profile)
    assert saved["name"] == "Custom profile"
    assert "updated_at" in saved
    assert store.load_profile()["name"] == "Custom profile"

    state = store.load_state()
    assert state["loop"]["running"] is False
    assert state["recent_events"] == []
    store.append_event(state, "test", "hello")
    store.save_state(state)
    assert store.load_state()["recent_events"][0]["message"] == "hello"


def test_pipeline_exposes_stable_lead_ids() -> None:
    first = OpportunityPipeline._lead_id("sample", "UTe2  high-field  transport")
    second = OpportunityPipeline._lead_id("sample", "ute2 high-field transport")
    assert first == second
    assert first.startswith("lead-")


def test_quest_gitignore_excludes_codex_auth_home() -> None:
    from deepscientist.quest.layout import gitignore

    assert ".ds/codex-home/" in gitignore()



def test_opportunity_quest_payload_contains_brief_and_safety_context() -> None:
    from deepscientist.opportunity.quest_export import build_opportunity_quest

    lead = {
        "id": "lead-1",
        "kind": "direction",
        "title": "A test direction",
        "summary": "A possible test.",
        "why_now": "A recent result.",
        "supporting_arxiv_ids": ["2612.00001"],
        "assessment": {
            "verdict": "watch",
            "feasibility_score": 3,
            "novelty_score": 2,
            "impact_score": 3,
            "fit_score": 4,
            "rationale": "Needs verification.",
            "sources": [{"title": "Test source", "url": "https://arxiv.org/abs/2612.00001"}],
            "open_questions": ["Can the lab reach this pressure?"],
        },
    }
    payload = build_opportunity_quest(lead, {"research_profile": "A profile", "lab_capabilities": "DAC", "constraints": "Do not overclaim."})
    assert payload["auto_start"] is True
    assert payload["source"] == "opportunity"
    assert payload["startup_contract"]["decision_policy"] == "user_gated"
    assert "A test direction" in payload["goal"]
    assert "不是已经验证的科学结论" in payload["goal"]
    assert "2612.00001" in payload["goal"]
    assert payload["initial_message"]


def test_accepted_lead_creates_quest_once(tmp_path: Path) -> None:
    from deepscientist.opportunity import OpportunityService

    service = OpportunityService(tmp_path, ai=object())
    service.store.save_leads(
        {
            "lead-x": {
                "id": "lead-x",
                "kind": "direction",
                "title": "A test direction",
                "summary": "A possible test.",
                "assessment": {"verdict": "watch", "feasibility_score": 3, "novelty_score": 2, "impact_score": 3, "fit_score": 4},
            }
        }
    )
    calls: list[str] = []

    def create_quest(lead: dict, profile: dict) -> dict:
        calls.append(str(lead["id"]))
        return {"quest_id": "003", "title": "A test quest"}

    service.set_quest_creator(create_quest)
    result = service.decide_lead("lead-x", {"status": "accepted"})
    assert result["ok"] is True
    assert result["quest_id"] == "003"
    assert calls == ["lead-x"]
    stored = service.store.load_leads()["lead-x"]
    assert stored["decision"]["status"] == "accepted"
    assert stored["research_quest"]["quest_id"] == "003"

    # A second accept must not create a duplicate quest.
    service.decide_lead("lead-x", {"status": "accepted"})
    assert calls == ["lead-x"]



def test_retry_schedule_uses_backoff_then_fixed_arxiv_slot() -> None:
    from datetime import datetime, timezone

    from deepscientist.opportunity.service import _next_run_after_cycle

    # Saturday 21:00 EST: the next announcement is Sunday 20:10 EST.
    now = datetime(2026, 12, 20, 2, 0, tzinfo=timezone.utc)
    assert _next_run_after_cycle(now, 0) == "2026-12-21T01:10:00+00:00"
    assert _next_run_after_cycle(now, 1) == "2026-12-20T02:05:00+00:00"
    assert _next_run_after_cycle(now, 2) == "2026-12-20T02:15:00+00:00"
    assert _next_run_after_cycle(now, 3) == "2026-12-20T02:45:00+00:00"
    # After three quick retries, fall back to the next fixed announcement slot.
    assert _next_run_after_cycle(now, 4) == "2026-12-21T01:10:00+00:00"

    # Exactly at the Sunday 20:10 EST slot, schedule the next day instead of rerunning.
    at_slot = datetime(2026, 12, 21, 1, 10, tzinfo=timezone.utc)
    assert _next_run_after_cycle(at_slot, 0) == "2026-12-22T01:10:00+00:00"

    # Friday ET has no announcement; skip Friday and Saturday nights.
    friday = datetime(2026, 12, 18, 20, 0, tzinfo=timezone.utc)  # Friday 15:00 EST
    assert _next_run_after_cycle(friday, 0) == "2026-12-21T01:10:00+00:00"

    # In daylight saving time 20:10 EDT is 00:10 UTC the next day.
    summer = datetime(2026, 7, 19, 12, 0, tzinfo=timezone.utc)  # Sunday 08:00 EDT
    assert _next_run_after_cycle(summer, 0) == "2026-07-20T00:10:00+00:00"
