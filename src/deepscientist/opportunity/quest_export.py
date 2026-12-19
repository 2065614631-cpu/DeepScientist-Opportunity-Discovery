"""Build a DeepScientist quest payload from an accepted opportunity lead.

The bridge runs only after a human accepts a lead.  The initial brief keeps the
distinction between an AI-generated opportunity and verified scientific facts,
and asks the research quest to check the lead rather than assume it is true.
"""
from __future__ import annotations

from typing import Any


def _text(value: Any, default: str = "未说明") -> str:
    text = str(value or "").strip()
    return text or default


def _items(values: Any, default: str = "未说明") -> str:
    if not isinstance(values, list):
        return default
    cleaned = [str(item).strip() for item in values if str(item).strip()]
    return "；".join(cleaned) if cleaned else default


def build_opportunity_quest(lead: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    assessment = lead.get("assessment") if isinstance(lead.get("assessment"), dict) else {}
    verdict = str(assessment.get("verdict") or "watch")
    verdict_label = {
        "worth_real_experiment": "值得真实实验（初步）",
        "watch": "继续观察",
        "reject": "暂不建议",
    }.get(verdict, verdict)
    title = _text(lead.get("title"), "机会发现线索")
    kind_label = "方向" if lead.get("kind") == "direction" else "样品" if lead.get("kind") == "sample" else _text(lead.get("kind"))

    sources = assessment.get("sources") if isinstance(assessment.get("sources"), list) else []
    source_lines = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        url = str(source.get("url") or "").strip()
        if url:
            source_lines.append(f"- {_text(source.get('title'), url)}: {url}")
    supporting = [
        f"- https://arxiv.org/abs/{arxiv_id}"
        for arxiv_id in (lead.get("supporting_arxiv_ids") or [])
        if str(arxiv_id).strip()
    ]

    sections = [
        "以下研究任务由 DeepScientist「机会发现」工作台在人工接受一条 lead 后创建。",
        "这是一条由摘要监测、评分与 Codex web 调研产生的初步线索，不是已经验证的科学结论。请先质疑、核验，再决定是否推进真实实验；不要为了推进而重复已有工作或直接开展大规模实验。",
        f"【线索】{title}（{kind_label}）",
        f"【机会摘要】{_text(lead.get('summary'))}",
        f"【为什么是现在】{_text(lead.get('why_now'))}",
        f"【初步新颖性，尚未完整查新】{_text(lead.get('preliminary_novelty'))}",
        f"【材料 / 体系】{_items(lead.get('materials'))}",
        f"【现象 / 问题】{_items(lead.get('phenomena'))}",
        f"【建议测量】{_items(lead.get('suggested_measurements'))}",
        f"【所需能力】{_items(lead.get('required_capabilities'))}",
        f"【支持论文】\n" + ("\n".join(supporting) if supporting else "未列出"),
        "【深度评估：仅为初步调研】\n"
        f"结论：{verdict_label}；可行性 {assessment.get('feasibility_score', '未评分')}/5；"
        f"创新性 {assessment.get('novelty_score', '未评分')}/5；影响 {assessment.get('impact_score', '未评分')}/5；"
        f"画像契合 {assessment.get('fit_score', '未评分')}/5。",
        f"【综合理由】{_text(assessment.get('rationale'))}",
        f"【文献调研】{_text(assessment.get('literature_assessment'))}",
        f"【创新性评估】{_text(assessment.get('novelty_assessment'))}",
        f"【可行性评估】{_text(assessment.get('feasibility_assessment'))}",
        f"【样品 / 器件要求】{_text(assessment.get('sample_requirements'))}",
        f"【建议的真实实验（先验证，再决定）】{_text(assessment.get('recommended_experiment'))}",
        f"【已知风险】{_items(assessment.get('risks'))}",
        f"【待确认问题】{_items(assessment.get('open_questions'))}",
        "【深度调研来源】\n" + ("\n".join(source_lines) if source_lines else "未提供"),
        f"【研究画像】\n{_text(profile.get('research_profile'))}",
        f"【实验室能力（用户填写的画像）】{_text(profile.get('lab_capabilities'))}",
        f"【约束与偏好】{_text(profile.get('constraints'))}",
        "【执行要求】先核查关键论文全文、竞争工作、样品可获得性和本实验室设备/时间限制；"
        "判断这条 lead 是否值得进入真实实验，并给出可检验的下一步或明确的停止理由。"
        "不要直接采用未经核实的机制联系作为前提，尤其不要把光致氧杂化、静水压和平衡态输运之间的关联当作已证明的机制。",
    ]
    goal = "\n\n".join(sections)
    startup_contract = {
        "workspace_mode": "autonomous",
        "decision_policy": "user_gated",
        "launch_mode": "standard",
        "research_intensity": "balanced",
        "need_research_paper": False,
        "scope": "baseline_plus_direction",
        "time_budget_hours": 24,
    }
    return {
        "goal": goal,
        "title": f"机会发现｜{title}"[:120],
        "source": "opportunity",
        "auto_start": True,
        "initial_message": "请开始处理上述由机会发现接受的线索。先核验证据、文献与实验可行性，再给出下一步建议。",
        "startup_contract": startup_contract,
        "auto_bind_latest_connectors": False,
    }
