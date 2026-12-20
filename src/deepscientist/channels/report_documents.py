"""Shared long-message formatting for external chat connectors.

Chat bubbles are a poor place for long structured reports.  Connectors that
can send native files use this helper to move oversized report-like messages
into a quest-local Markdown document and deliver a short summary plus one file
attachment.  Connectors without native file delivery simply do not opt in.
Decision requests stay direct plain text.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LONG_MESSAGE_DOCUMENT_THRESHOLD = 500
DIRECT_TEXT_KINDS = {"decision_request", "ack", "help", "projects", "binding_notice"}
KIND_LABELS = {
    "progress": "进展",
    "milestone": "里程碑",
    "assistant": "回复",
    "answer": "回复",
    "summary": "摘要",
    "report": "报告",
}
_DOCUMENT_CONTENT_TYPES = {
    "text/markdown",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _plain_inline(value: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", value)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = re.sub(r"^\s{0,3}(?:#{1,6}|[-*+]|\d+[.)])\s+", "", text)
    return " ".join(text.split())


def _short_summary(text: str, limit: int = 110) -> str:
    for line in text.splitlines():
        plain = _plain_inline(line)
        if plain:
            return plain if len(plain) <= limit else plain[: limit - 1].rstrip() + "…"
    return "详细内容已整理为文档。"


def _report_title(text: str, kind: str, connector: str) -> str:
    for line in text.splitlines():
        plain = _plain_inline(line)
        if plain:
            return plain[:72].rstrip("。；; ") or f"{connector} 报告"
    return KIND_LABELS.get(kind, f"{connector} 报告")


def report_folder_name(connector: str) -> str:
    normalized = str(connector or "report").strip().lower() or "report"
    return "wechat" if normalized == "weixin" else normalized


def maybe_materialize_report_document(
    record: dict[str, Any],
    *,
    connector: str,
    fallback_root: Path,
    config: dict[str, Any],
    delivery_hint: dict[str, Any],
) -> bool:
    """Mutate a long outbound record into a short summary + document attachment.

    Returns ``True`` when a report document was created.  On any failure the
    original text is left untouched so a message is never lost.
    """
    if not bool(config.get("auto_document_long_messages", True)):
        return False
    text = str(record.get("text") or "").strip()
    kind = str(record.get("kind") or "report").strip().lower()
    if not text or kind in DIRECT_TEXT_KINDS:
        return False
    try:
        threshold = int(config.get("long_message_document_threshold", LONG_MESSAGE_DOCUMENT_THRESHOLD))
    except (TypeError, ValueError):
        threshold = LONG_MESSAGE_DOCUMENT_THRESHOLD
    if threshold <= 0 or len(text) < threshold:
        return False

    attachments = record.get("attachments")
    if not isinstance(attachments, list):
        attachments = []
    connector_slug = str(connector or "report").strip().lower() or "report"
    folder = report_folder_name(connector_slug)
    report_prefix = f"{folder}-report-"
    if any(
        isinstance(item, dict) and str(item.get("label") or "").startswith(report_prefix)
        for item in attachments
    ):
        return False
    if any(
        isinstance(item, dict)
        and str(item.get("content_type") or "").lower() in _DOCUMENT_CONTENT_TYPES
        for item in attachments
    ):
        return False

    try:
        now = datetime.now(timezone.utc)
        title = _report_title(text, kind, connector_slug)
        summary = _short_summary(text)
        quest_root_raw = str(record.get("quest_root") or "").strip()
        quest_root = Path(quest_root_raw).expanduser() if quest_root_raw else None
        if quest_root is not None and quest_root.is_absolute() and quest_root.exists():
            report_dir = quest_root / "artifacts" / "reports" / folder
        else:
            report_dir = Path(fallback_root) / "reports" / folder
        report_dir.mkdir(parents=True, exist_ok=True)
        safe_kind = re.sub(r"[^a-z0-9_-]+", "-", kind).strip("-") or "report"
        stem = f"{report_prefix}{now.strftime('%Y%m%d-%H%M%S')}-{safe_kind}"
        document_path = report_dir / f"{stem}.md"
        suffix = 2
        while document_path.exists():
            document_path = report_dir / f"{stem}-{suffix}.md"
            suffix += 1
        header = [
            f"# {title}",
            "",
            f"> DeepScientist · {KIND_LABELS.get(kind, kind)} · {now.strftime('%Y-%m-%d %H:%M UTC')}",
        ]
        quest_id = str(record.get("quest_id") or "").strip()
        if quest_id:
            header.append(f"> Quest `{quest_id}`")
        header.extend(["", "---", "", text, ""])
        document_path.write_text("\n".join(header), encoding="utf-8", newline="\n")
        attachments.append(
            {
                "kind": "path",
                "path": str(document_path),
                "label": document_path.name,
                "content_type": "text/markdown",
                "connector_delivery": delivery_hint,
            }
        )
        record["attachments"] = attachments
        record["text"] = f"{summary}\n\n完整内容已整理为文档《{document_path.name}》，请查看附件。"
        return True
    except Exception:
        # Never lose a message because document formatting failed.
        return False
