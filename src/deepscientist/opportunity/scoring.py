"""Confidence-calibrated paper scoring and recommendation scoring.

The paper score is a compact port of the v2 scoring contract used by the
academic-assistant's condensed-matter example.  It keeps relevance, evidence
confidence and actionability separate so a preliminary abstract-only score is
never presented as a fully verified result.
"""
from __future__ import annotations

from typing import Any

QUALITY_WEIGHTS_PERCENT = {
    "novelty": 30,
    "technicality": 35,
    "implication": 25,
    "communication": 10,
}
OVERALL_WEIGHTS_PERCENT = {"relevance": 40, "quality": 45, "actionability": 15}
EVIDENCE_CONFIDENCE = {
    "full_text": 1.0,
    "abstract_plus_figures": 0.8,
    "abstract_only": 0.6,
    "metadata_only": 0.35,
}
QUALITY_PRIOR = 60.0
SCORE_KEYS = (
    "research_fit",
    "novelty",
    "technicality",
    "implication",
    "evidence_quality",
    "actionability",
    "presentation",
    "language_quality",
)
RECOMMENDATION_WEIGHTS = {
    "feasibility": 0.30,
    "novelty": 0.25,
    "impact": 0.25,
    "fit": 0.20,
}


def validate_weights(value: dict[str, Any] | None, defaults: dict[str, int], label: str) -> dict[str, int]:
    weights = defaults if value is None else value
    if not isinstance(weights, dict) or set(weights) != set(defaults):
        raise ValueError(f"{label} weights are incomplete")
    if any(type(number) is not int or not 0 <= number <= 100 for number in weights.values()):
        raise ValueError(f"{label} weights must be integers between 0 and 100")
    if sum(weights.values()) != 100:
        raise ValueError(f"{label} weights must sum to 100")
    return dict(weights)


def score_paper(
    record: dict[str, Any],
    *,
    min_fit: float = 3.5,
    min_evidence: float = 3.0,
    experimental_only: bool = True,
    evidence_confidence: dict[str, float] | None = None,
    quality_prior: float = QUALITY_PRIOR,
    overall_weights_percent: dict[str, int] | None = None,
    quality_weights_percent: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Return a score-enriched copy of one paper record.

    ``record['scores']`` must contain the eight v2 sub-scores on a 1–5 scale.
    The original record is not mutated.
    """
    overall_weights = validate_weights(overall_weights_percent, OVERALL_WEIGHTS_PERCENT, "Overall")
    quality_weights = validate_weights(quality_weights_percent, QUALITY_WEIGHTS_PERCENT, "Quality")

    raw_scores = dict(record.get("scores") or {})
    presentation = float(raw_scores.get("presentation", 0) or 0)
    language = float(raw_scores.get("language_quality", 0) or 0)
    raw_scores["communication"] = round((presentation + language) / 2, 3)
    for key in (
        "research_fit",
        "novelty",
        "technicality",
        "implication",
        "evidence_quality",
        "actionability",
        "communication",
    ):
        value = float(raw_scores.get(key, 0) or 0)
        if not 1 <= value <= 5:
            raise ValueError(f"{record.get('title', '<untitled>')}: {key} must be between 1 and 5")
        raw_scores[key] = value

    # Keep the two presentation inputs for auditability.
    raw_scores["presentation"] = presentation
    raw_scores["language_quality"] = language

    evidence_level = str(record.get("evidence_level") or "abstract_only")
    confidence_map = evidence_confidence or EVIDENCE_CONFIDENCE
    if evidence_level not in confidence_map:
        raise ValueError(f"Unknown evidence level: {evidence_level}")
    confidence = float(confidence_map[evidence_level])
    if not 0 <= confidence <= 1:
        raise ValueError(f"Invalid confidence for {evidence_level}")

    relevance = raw_scores["research_fit"] / 5 * 100
    raw_quality = (
        sum(raw_scores[key] * weight for key, weight in quality_weights.items()) / 5
    )
    adjusted_quality = confidence * raw_quality + (1 - confidence) * quality_prior
    actionability = raw_scores["actionability"] / 5 * 100
    overall = (
        relevance * overall_weights["relevance"]
        + adjusted_quality * overall_weights["quality"]
        + actionability * overall_weights["actionability"]
    ) / 100

    article_type = str(record.get("article_type") or "").strip().lower()
    eligible = not (experimental_only and article_type != "experimental")
    if raw_scores["research_fit"] < min_fit:
        eligible = False
    if raw_scores["evidence_quality"] < min_evidence:
        eligible = False

    flags: list[str] = []
    if evidence_level in {"abstract_only", "metadata_only"}:
        flags.append("preliminary_evidence")
    if experimental_only and article_type != "experimental":
        flags.append("not_experimental")
    if raw_scores["research_fit"] < min_fit:
        flags.append("low_research_fit")
    if raw_scores["evidence_quality"] < min_evidence:
        flags.append("low_evidence_quality")

    result = dict(record)
    result["scores"] = raw_scores
    result.update(
        {
            "evidence_level": evidence_level,
            "confidence": confidence,
            "relevance_score_100": round(relevance, 2),
            "raw_quality_score_100": round(raw_quality, 2),
            "adjusted_quality_score_100": round(adjusted_quality, 2),
            "actionability_score_100": round(actionability, 2),
            "overall_score_100": round(overall, 2),
            "eligible": eligible,
            "flags": flags,
        }
    )
    return result


def tag_overlap(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def diverse_select(candidates: list[dict[str, Any]], top: int, diversity_lambda: float) -> list[dict[str, Any]]:
    """Select at most ``top`` eligible candidates with tag diversity."""
    if top <= 0:
        return []
    remaining = [item for item in candidates if item.get("eligible")]
    selected: list[dict[str, Any]] = []
    while remaining and len(selected) < top:
        def utility(item: dict[str, Any]) -> tuple[float, float, str]:
            tags = set(map(str, item.get("tags") or []))
            overlap = max(
                (tag_overlap(tags, set(map(str, chosen.get("tags") or []))) for chosen in selected),
                default=0.0,
            )
            value = diversity_lambda * float(item.get("overall_score_100", 0)) + (
                1 - diversity_lambda
            ) * 100 * (1 - overlap)
            return value, float(item.get("overall_score_100", 0)), str(item.get("arxiv_id", ""))

        best = max(remaining, key=utility)
        chosen = dict(best)
        chosen["selection_utility"] = round(utility(best)[0], 2)
        selected.append(chosen)
        remaining.remove(best)
    return selected


def score_recommendation(assessment: dict[str, Any]) -> dict[str, Any]:
    """Compute a transparent 1–5 final score from a deep-scout assessment."""
    def number(key: str) -> float:
        value = assessment.get(key)
        try:
            return max(1.0, min(5.0, float(value)))
        except (TypeError, ValueError):
            return 1.0

    feasibility = number("feasibility_score")
    novelty = number("novelty_score")
    impact = number("impact_score")
    fit = number("fit_score")
    final = (
        feasibility * RECOMMENDATION_WEIGHTS["feasibility"]
        + novelty * RECOMMENDATION_WEIGHTS["novelty"]
        + impact * RECOMMENDATION_WEIGHTS["impact"]
        + fit * RECOMMENDATION_WEIGHTS["fit"]
    )
    verdict = str(assessment.get("verdict") or "").strip().lower()
    if verdict == "worth_real_experiment" and final >= 3.6 and feasibility >= 3.5:
        status = "recommended"
    elif verdict == "reject" or final < 2.8:
        status = "not_recommended"
    else:
        status = "watch"
    return {
        "final_score": round(final, 2),
        "status": status,
        "verdict": verdict or "watch",
        "feasibility_score": round(feasibility, 2),
        "novelty_score": round(novelty, 2),
        "impact_score": round(impact, 2),
        "fit_score": round(fit, 2),
    }
