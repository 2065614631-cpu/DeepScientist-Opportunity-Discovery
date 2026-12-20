from __future__ import annotations

from pathlib import Path

from deepscientist.channels.weixin import WeixinRelayChannel


def test_long_message_becomes_a_markdown_report_attachment(tmp_path: Path) -> None:
    channel = WeixinRelayChannel(tmp_path, {})
    quest_root = tmp_path / "quests" / "003"
    quest_root.mkdir(parents=True)
    text = "## 核验结论\n\n" + "这是一段适合放进文档的详细分析和证据说明。" * 40 + "\n\n- 下一步：核对样品与设备\n- 来源：arXiv"
    record = {
        "kind": "assistant",
        "text": text,
        "quest_root": str(quest_root),
        "quest_id": "003",
        "attachments": [],
    }

    changed = channel._maybe_convert_long_message(record)

    assert changed is True
    assert len(record["text"]) < 500
    assert "完整内容已整理为文档" in record["text"]
    assert record["attachments"]
    attachment = record["attachments"][0]
    report_path = Path(attachment["path"])
    assert report_path.is_file()
    assert report_path.suffix == ".md"
    assert "artifacts/reports/wechat" in report_path.as_posix()
    assert attachment["connector_delivery"]["weixin"]["media_kind"] == "file"
    body = report_path.read_text(encoding="utf-8")
    assert text.strip() in body
    assert body.startswith("# ")

    # Replaying the already-converted message must not add a second attachment.
    channel._maybe_convert_long_message(record)
    assert len(record["attachments"]) == 1


def test_decision_request_stays_a_direct_text_message(tmp_path: Path) -> None:
    channel = WeixinRelayChannel(tmp_path, {})
    text = "请选择：\n1. 做输运复核\n2. 做 O K 边谱学\n" + "补充说明。" * 150
    record = {"kind": "decision_request", "text": text, "attachments": []}

    changed = channel._maybe_convert_long_message(record)

    assert changed is False
    assert record["text"] == text
    assert record["attachments"] == []


def test_short_message_stays_plain_text(tmp_path: Path) -> None:
    channel = WeixinRelayChannel(tmp_path, {})
    record = {"kind": "progress", "text": "已完成初步核验，下一步核对样品与设备。", "attachments": []}

    assert channel._maybe_convert_long_message(record) is False
    assert "完整内容已整理为文档" not in record["text"]



def test_text_only_generic_connector_does_not_create_attachment(tmp_path: Path) -> None:
    from deepscientist.channels.relay import GenericRelayChannel

    channel = GenericRelayChannel(tmp_path, "telegram", {})
    original = "这是一段很长但当前连接器不支持原生文件上传的报告。" * 40
    record = {"kind": "assistant", "text": original, "attachments": []}

    assert channel._maybe_convert_long_message(record) is False
    assert record["text"] == original
    assert record["attachments"] == []


def test_qq_document_conversion_only_when_file_upload_enabled(tmp_path: Path) -> None:
    from deepscientist.channels.qq import QQRelayChannel

    quest_root = tmp_path / "quests" / "003"
    quest_root.mkdir(parents=True)
    text = "这是一段很长的 QQ 报告。" * 60
    off = QQRelayChannel(tmp_path / "off", {"enable_file_upload_experimental": False})
    record = {"kind": "assistant", "text": text, "quest_root": str(quest_root), "quest_id": "003", "attachments": []}
    assert off._maybe_convert_long_message(record) is False
    assert record["attachments"] == []

    on = QQRelayChannel(tmp_path / "on", {"enable_file_upload_experimental": True})
    assert on._maybe_convert_long_message(record) is True
    attachment = record["attachments"][0]
    assert attachment["connector_delivery"] == {"qq": {"media_kind": "file"}}
    assert "/artifacts/reports/qq/" in Path(attachment["path"]).as_posix()
