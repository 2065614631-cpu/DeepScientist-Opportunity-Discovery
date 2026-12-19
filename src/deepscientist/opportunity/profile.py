"""Profile and settings for the integrated literature opportunity pipeline.

The module is intentionally independent from the academic-assistant desktop
application.  It uses the condensed-matter example as an editable seed profile
and keeps the data in DeepScientist's own home directory.
"""
from __future__ import annotations

import copy
import re
from typing import Any

DEFAULT_SOURCES = [
    "https://arxiv.org/list/cond-mat.mtrl-sci/recent",
    "https://arxiv.org/list/cond-mat.str-el/recent",
    "https://arxiv.org/list/cond-mat.supr-con/recent",
]

DEFAULT_RESEARCH_PROFILE = """实验凝聚态研究方向（学术助手 App 的“凝聚态实验研究（内置示例）”）。

研究重点：
1. 非常规超导体：镍基、铁基、重费米子、kagome 等体系的配对机制、超导相图、上临界场、压力/磁场调控；
2. 关联拓扑与拓扑超导：拓扑半金属/绝缘体、关联拓扑相、表面态、磁拓扑和 Majorana 候选；
3. 量子临界与奇异金属：磁场、压力或掺杂驱动的量子相变、非费米液体和普朗克输运；
4. 方法学：低温 STM/STS、极端条件（高压/强场/低温）输运、扫描探针、FIB 微纳加工、器件制备与数据分析。

研究画像只用于判断相关性与实验可行性，不能用单篇论文替代长期研究方向。官方画像页面应在活跃使用期间定期核查。"""

DEFAULT_RESEARCH_DIRECTIONS = [
    "非常规超导（镍基、铁基、重费米子、kagome 等）的配对机制、压力/磁场相图与强关联电子态",
    "关联拓扑与拓扑超导",
    "量子临界性与奇异金属",
    "STM/STS、高压/强场/低温输运等极端条件测量",
    "候选材料平台：La3Ni2O7、UTe2、铁基超导体、SmB6、Co3Sn2S2 等",
]

DEFAULT_LAB_CAPABILITIES = (
    "STM/STS、低温/强磁场输运、高压测量、FIB 微纳加工、薄膜/异质结与器件制备能力。"
    "请按实验室实际设备、样品来源、可制备样品形态和人手/时间限制修改。"
)

DEFAULT_CONSTRAINTS = (
    "对需要真实实验的方向，必须考虑样品是否能获得或制备、是否能使用现有设备测量、"
    "时间与风险是否合理；计算结果、公开数据和文献不能替代真实实验。"
    "不要重复已明确放弃的方向；不要编造论文、数据、样品或结论。"
)

_SOURCE_RE = re.compile(r"/list/([^/]+)/recent(?:/)?$", re.IGNORECASE)
_DIRECTION_SPLIT_RE = re.compile(r"[\n\r]+")


def default_profile() -> dict[str, Any]:
    """Return a fresh copy of the built-in example profile."""
    return {
        "name": "凝聚态实验研究（内置示例）",
        "research_profile": DEFAULT_RESEARCH_PROFILE,
        "research_directions": list(DEFAULT_RESEARCH_DIRECTIONS),
        "lab_capabilities": DEFAULT_LAB_CAPABILITIES,
        "constraints": DEFAULT_CONSTRAINTS,
        "sources": list(DEFAULT_SOURCES),
        "experimental_only": True,
        "lookback_hours": 24,
        "opportunity_window_hours": 168,
        "opportunity_pool_size": 25,
        "top_leads": 5,
        "deep_scout_limit": 1,
        "interval_minutes": 1440,
        "auto_loop": False,
        "minimum_research_fit": 3.5,
        "minimum_evidence_quality": 3.0,
        "diversity_lambda": 0.85,
        "analysis_model": "",
        "request_delay_seconds": 0.5,
    }


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    return default


def _as_int(value: Any, default: int, low: int, high: int, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be an integer.")
    try:
        number = int(value) if value is not None and str(value).strip() != "" else default
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be an integer.") from exc
    if not low <= number <= high:
        raise ValueError(f"{label} must be between {low} and {high}.")
    return number


def _as_float(value: Any, default: float, low: float, high: float, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a number.")
    try:
        number = float(value) if value is not None and str(value).strip() != "" else default
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a number.") from exc
    if not low <= number <= high:
        raise ValueError(f"{label} must be between {low} and {high}.")
    return number


def _normalize_lines(value: Any) -> list[str]:
    if isinstance(value, str):
        parts = _DIRECTION_SPLIT_RE.split(value)
    elif isinstance(value, list):
        parts = [str(item) for item in value]
    else:
        parts = []
    return [item.strip() for item in parts if item and item.strip()]


def normalize_profile(raw: Any) -> dict[str, Any]:
    """Validate and normalize an externally supplied profile.

    Only known fields are read.  Values that violate obvious safety/range
    constraints raise ``ValueError`` so the API can return a useful 400.
    """
    profile = default_profile()
    if not isinstance(raw, dict):
        return profile

    if isinstance(raw.get("name"), str) and raw["name"].strip():
        profile["name"] = raw["name"].strip()

    for key in ("research_profile", "lab_capabilities", "constraints"):
        if key in raw and isinstance(raw[key], str):
            profile[key] = raw[key].strip()

    if "research_directions" in raw:
        profile["research_directions"] = _normalize_lines(raw["research_directions"])

    if "sources" in raw:
        sources = _normalize_lines(raw["sources"])
        if not sources:
            raise ValueError("At least one arXiv recent listing source is required.")
        for source in sources:
            if not re.match(r"^https?://", source, re.IGNORECASE):
                raise ValueError(f"Invalid source URL: {source}")
            if not _SOURCE_RE.search(source):
                raise ValueError(
                    f"Source must be an arXiv recent listing URL ending in /recent: {source}"
                )
        profile["sources"] = sources

    profile["experimental_only"] = _as_bool(raw.get("experimental_only"), profile["experimental_only"])
    profile["lookback_hours"] = _as_int(raw.get("lookback_hours"), profile["lookback_hours"], 1, 168, "lookback_hours")
    profile["opportunity_window_hours"] = _as_int(
        raw.get("opportunity_window_hours"), profile["opportunity_window_hours"], 1, 720, "opportunity_window_hours"
    )
    profile["opportunity_pool_size"] = _as_int(
        raw.get("opportunity_pool_size"), profile["opportunity_pool_size"], 5, 60, "opportunity_pool_size"
    )
    profile["top_leads"] = _as_int(raw.get("top_leads"), profile["top_leads"], 1, 12, "top_leads")
    profile["deep_scout_limit"] = _as_int(
        raw.get("deep_scout_limit"), profile["deep_scout_limit"], 0, 5, "deep_scout_limit"
    )
    profile["interval_minutes"] = _as_int(
        raw.get("interval_minutes"), profile["interval_minutes"], 5, 43200, "interval_minutes"
    )
    profile["auto_loop"] = _as_bool(raw.get("auto_loop"), profile["auto_loop"])
    profile["minimum_research_fit"] = _as_float(
        raw.get("minimum_research_fit"), profile["minimum_research_fit"], 1.0, 5.0, "minimum_research_fit"
    )
    profile["minimum_evidence_quality"] = _as_float(
        raw.get("minimum_evidence_quality"), profile["minimum_evidence_quality"], 1.0, 5.0, "minimum_evidence_quality"
    )
    profile["diversity_lambda"] = _as_float(
        raw.get("diversity_lambda"), profile["diversity_lambda"], 0.0, 1.0, "diversity_lambda"
    )
    if "analysis_model" in raw and isinstance(raw["analysis_model"], str):
        profile["analysis_model"] = raw["analysis_model"].strip()
    profile["request_delay_seconds"] = _as_float(
        raw.get("request_delay_seconds"), profile["request_delay_seconds"], 0.0, 5.0, "request_delay_seconds"
    )
    return copy.deepcopy(profile)


def source_map(sources: list[str]) -> dict[str, str]:
    """Return the category -> listing URL mapping used by the monitor."""
    result: dict[str, str] = {}
    for source in sources:
        match = _SOURCE_RE.search(source)
        if not match:
            continue
        result[match.group(1)] = source.rstrip("/")
    return result
