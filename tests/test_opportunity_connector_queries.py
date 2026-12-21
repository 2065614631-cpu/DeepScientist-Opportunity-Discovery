from __future__ import annotations

from datetime import datetime, timezone

from deepscientist.daemon.app import DaemonApp


class _FakeChannel:
    def __init__(self) -> None:
        self.payload: dict | None = None

    def send(self, payload: dict) -> dict:
        self.payload = payload
        return {"ok": True, "queued": False, "payload": payload}


class _FakeOpportunityService:
    def __init__(self, snapshot: dict) -> None:
        self._snapshot = snapshot

    def snapshot(self) -> dict:
        return self._snapshot


def test_opportunity_question_is_not_sent_to_bound_quest() -> None:
    assert DaemonApp._looks_like_opportunity_query("今天新增的推荐有哪些")
    assert DaemonApp._looks_like_opportunity_query("机会分析页面现在有哪些推荐？")
    assert DaemonApp._looks_like_opportunity_query("看看最新推荐")
    assert not DaemonApp._looks_like_opportunity_query("这个任务推荐怎么做")
    assert not DaemonApp._looks_like_opportunity_query("Quest 003 现在进度如何")


def test_opportunity_connector_reply_lists_only_today_new_recommendations() -> None:
    now = datetime.now(timezone.utc).isoformat()
    snapshot = {
        "recommendations": [
            {
                "lead_id": "lead-new",
                "title": "New recommendation",
                "final_score": 3.15,
                "label": "继续观察",
                "decision": None,
            },
            {
                "lead_id": "lead-old",
                "title": "Old recommendation",
                "final_score": 3.0,
                "label": "继续观察",
                "decision": None,
            },
        ],
        "leads": [
            {"id": "lead-new", "assessment": {"assessed_at": now}},
            {"id": "lead-old", "assessment": {"assessed_at": "2026-12-19T01:00:00+00:00"}},
        ],
    }
    app = DaemonApp.__new__(DaemonApp)
    app.opportunity_service = _FakeOpportunityService(snapshot)
    channel = _FakeChannel()

    result = app._connector_opportunity_reply(
        channel,
        conversation_id="weixin:direct:test",
        only_today=True,
    )

    assert result["ok"] is True
    assert channel.payload is not None
    message = channel.payload["message"]
    assert "新增推荐 1 条" in message
    assert "New recommendation" in message
    assert "Old recommendation" not in message
    assert "不是某个 Quest 的进度" in message


def test_opportunity_connector_reply_handles_no_new_recommendations() -> None:
    snapshot = {
        "recommendations": [
            {
                "lead_id": "lead-old",
                "title": "Old recommendation",
                "final_score": 3.0,
                "label": "继续观察",
            }
        ],
        "leads": [{"id": "lead-old", "assessment": {"assessed_at": "2026-12-19T01:00:00+00:00"}}],
    }
    app = DaemonApp.__new__(DaemonApp)
    app.opportunity_service = _FakeOpportunityService(snapshot)
    channel = _FakeChannel()

    app._connector_opportunity_reply(
        channel,
        conversation_id="weixin:direct:test",
        only_today=True,
    )

    message = channel.payload["message"]
    assert "暂无新增推荐" in message
    assert "当前前 1 条" in message
    assert "Old recommendation" in message
