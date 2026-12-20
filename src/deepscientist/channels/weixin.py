from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..connector_runtime import parse_conversation_id
from ..bridges import get_connector_bridge
from .relay import GenericRelayChannel

# Long outbound prose is hard to read in a WeChat bubble.  The channel turns
# long report-like messages into a quest-local Markdown document and sends a
# short summary with the document attached.  Short updates and decision
# requests stay as plain text.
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


def _report_title(text: str, kind: str) -> str:
    for line in text.splitlines():
        plain = _plain_inline(line)
        if plain:
            return plain[:72].rstrip("。；; ") or "微信报告"
    return KIND_LABELS.get(kind, "微信报告")


class WeixinRelayChannel(GenericRelayChannel):
    name = "weixin"

    def __init__(self, home: Path, config: dict[str, Any] | None = None) -> None:
        super().__init__(home, "weixin", config)

    def normalize_inbound(self, payload: dict[str, Any]) -> dict[str, Any]:
        normalized = super().normalize_inbound(payload)
        attachments = [dict(item) for item in (payload.get("attachments") or []) if isinstance(item, dict)]
        if not normalized.get("accepted", False):
            if "raw_event" in payload and isinstance(payload.get("raw_event"), dict):
                normalized["raw_event"] = dict(payload["raw_event"])
            if str(payload.get("context_token") or "").strip():
                normalized["context_token"] = str(payload.get("context_token") or "").strip()
            if attachments:
                normalized["attachments"] = attachments
            return normalized
        if "raw_event" in payload and isinstance(payload.get("raw_event"), dict):
            normalized["raw_event"] = dict(payload["raw_event"])
        if str(payload.get("context_token") or "").strip():
            normalized["context_token"] = str(payload.get("context_token") or "").strip()
        if attachments:
            normalized["attachments"] = attachments
        return normalized

    def status(self) -> dict[str, Any]:
        payload = super().status()
        details = dict(payload.get("details") or {})
        details.update(
            {
                "base_url": str(self.config.get("base_url") or "").strip() or None,
                "cdn_base_url": str(self.config.get("cdn_base_url") or "").strip() or None,
                "account_id": str(self.config.get("account_id") or "").strip() or None,
                "login_user_id": str(self.config.get("login_user_id") or "").strip() or None,
            }
        )
        payload["details"] = details
        return payload

    def _deliver(self, record: dict[str, Any]) -> dict[str, Any] | None:
        self._maybe_convert_long_message(record)
        delivery_config = dict(self.config)
        parsed = parse_conversation_id(record.get("conversation_id"))
        if parsed is not None:
            delivery_config["conversation_id"] = parsed.get("conversation_id")
        delivery_config["_connector_root"] = str(self.root)
        bridge = get_connector_bridge(self.name)
        if bridge is None:
            return None
        return bridge.deliver(record, delivery_config)

    def _maybe_convert_long_message(self, record: dict[str, Any]) -> bool:
        """Move a long WeChat report into a Markdown attachment.

        The operation mutates ``record`` so the connector outbox, replay path,
        and the actual delivery all carry the same shortened message and
        attachment.  A failure falls back to sending the original text.
        """
        if not bool(self.config.get("auto_document_long_messages", True)):
            return False
        text = str(record.get("text") or "").strip()
        kind = str(record.get("kind") or "report").strip().lower()
        if not text or kind in DIRECT_TEXT_KINDS:
            return False
        try:
            threshold = int(self.config.get("long_message_document_threshold", LONG_MESSAGE_DOCUMENT_THRESHOLD))
        except (TypeError, ValueError):
            threshold = LONG_MESSAGE_DOCUMENT_THRESHOLD
        if threshold <= 0 or len(text) < threshold:
            return False
        attachments = record.get("attachments")
        if not isinstance(attachments, list):
            attachments = []
        if any(isinstance(item, dict) and str(item.get("label") or "").startswith("wechat-report-") for item in attachments):
            return False
        if any(
            isinstance(item, dict)
            and str(item.get("content_type") or "").lower()
            in {"text/markdown", "application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
            for item in attachments
        ):
            return False
        try:
            now = datetime.now(timezone.utc)
            title = _report_title(text, kind)
            summary = _short_summary(text)
            quest_root_raw = str(record.get("quest_root") or "").strip()
            quest_root = Path(quest_root_raw).expanduser() if quest_root_raw else None
            if quest_root is not None and quest_root.is_absolute() and quest_root.exists():
                report_dir = quest_root / "artifacts" / "reports" / "wechat"
            else:
                report_dir = self.root / "reports"
            report_dir.mkdir(parents=True, exist_ok=True)
            safe_kind = re.sub(r"[^a-z0-9_-]+", "-", kind).strip("-") or "report"
            stem = f"wechat-report-{now.strftime('%Y%m%d-%H%M%S')}-{safe_kind}"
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
                    "connector_delivery": {"weixin": {"media_kind": "file"}},
                }
            )
            record["attachments"] = attachments
            record["text"] = f"{summary}\n\n完整内容已整理为文档《{document_path.name}》，请查看附件。"
            return True
        except Exception:
            # Never lose a message because document formatting failed.
            return False
