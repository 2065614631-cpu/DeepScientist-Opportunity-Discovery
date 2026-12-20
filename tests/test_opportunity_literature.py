from __future__ import annotations

from deepscientist.opportunity.literature import ArxivSearchClient, parse_arxiv_feed
from deepscientist.opportunity.profile import default_profile
from deepscientist.opportunity.prompts import deep_scout_prompt, deep_scout_schema


ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2601.01643v1</id>
    <title>Orbital Separation of Charge Order and Superconductivity in La2-xSrxCuO4</title>
    <summary>We report a combined XAS and oxygen K-edge RIXS study under uniaxial c-axis pressure.</summary>
    <published>2026-01-05T00:00:00Z</published>
    <updated>2026-01-05T00:00:00Z</updated>
    <author><name>A. Author</name></author>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2512.11439v1</id>
    <title>A second work</title>
    <summary>Another abstract.</summary>
  </entry>
</feed>
"""


def test_parse_arxiv_feed_extracts_ids_and_titles() -> None:
    hits = parse_arxiv_feed(ATOM)
    assert [hit["arxiv_id"] for hit in hits] == ["2601.01643", "2512.11439"]
    assert hits[0]["title"].startswith("Orbital Separation")
    assert "RIXS" in hits[0]["abstract"]
    assert hits[0]["url"] == "https://arxiv.org/abs/2601.01643"
    assert hits[0]["authors"] == ["A. Author"]


def test_search_many_deduplicates_and_limits_rows() -> None:
    client = ArxivSearchClient(request_delay_seconds=0)
    try:
        payload = {
            "2601.01643": {"arxiv_id": "2601.01643", "title": "A", "abstract": "x", "url": "https://arxiv.org/abs/2601.01643"},
            "2512.11439": {"arxiv_id": "2512.11439", "title": "B", "abstract": "y", "url": "https://arxiv.org/abs/2512.11439"},
        }
        client.search = lambda query, max_results=8: [payload["2601.01643"], payload["2512.11439"]]  # type: ignore[method-assign]
        result = client.search_many(["q1", "q2"], max_results_per_query=2, max_rows_per_query=2)
        assert [hit["arxiv_id"] for hit in result["hits"]] == ["2601.01643", "2512.11439"]
        assert result["hits"][0]["query"] == "q1"
        assert len(result["coverage"]) == 2
        assert result["coverage"][1]["kept"] == 0
        assert result["errors"] == []
    finally:
        client.close()


def test_deep_scout_prompt_contains_automatic_novelty_hits() -> None:
    profile = default_profile()
    lead = {"title": "LSCO pressure RIXS", "summary": "test", "kind": "direction"}
    literature = {
        "queries": ["all:cuprate AND all:RIXS AND all:pressure"],
        "hits": [
            {
                "arxiv_id": "2601.01643",
                "title": "Orbital Separation of Charge Order and Superconductivity in La2-xSrxCuO4",
                "published": "2026-01-05T00:00:00Z",
                "abstract": "O K-edge RIXS under pressure.",
                "url": "https://arxiv.org/abs/2601.01643",
                "query": "all:cuprate AND all:RIXS AND all:pressure",
            }
        ],
        "errors": [],
    }
    prompt = deep_scout_prompt(profile, lead, [], literature_search=literature)
    assert "2601.01643" in prompt
    assert "Orbital Separation" in prompt
    assert "closest_prior_work" in prompt
    assert "closest_prior_work" in deep_scout_schema()["required"]
    assert "novelty_audit" in deep_scout_schema()["required"]
