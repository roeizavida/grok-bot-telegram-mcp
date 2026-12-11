from conftest import BASE_TS, CHANNEL_A, post

from grok_bot_telegram_mcp.formatting import format_post, media_type, update_message


def fmt(update, config):
    is_edit, message = update_message(update)
    return format_post(is_edit, message, config)


def test_basic_post_uses_configured_timezone(config):
    result = fmt(post(1, text="hi"), config)
    assert result["text"] == "hi"
    assert result["media_type"] is None
    assert result["is_edit"] is False
    assert result["date"].endswith("+02:00")  # Nov 2023 is Israel standard time


def test_truncation_marks_post(config):
    result = fmt(post(1, text="x" * 80), config)
    assert result["text"] == "x" * 50
    assert result["truncated"] is True
    assert result["original_length"] == 80


def test_text_at_limit_is_not_truncated(config):
    assert "truncated" not in fmt(post(1, text="x" * 50), config)


def test_edit(config):
    result = fmt(post(1, text="v2", edited=True), config)
    assert result["is_edit"] is True
    assert "edit_date" in result


def test_media_only_post(config):
    result = fmt(post(1, text=None, photo=[{"file_id": "a"}]), config)
    assert result["text"] == ""
    assert result["media_type"] == "photo"


def test_caption_used_when_no_text(config):
    result = fmt(post(1, text=None, caption="look", video={"file_id": "v"}), config)
    assert result["text"] == "look"
    assert result["media_type"] == "video"


def test_forward_origin_channel(config):
    origin = {"type": "channel", "chat": {"title": "Src"}, "date": BASE_TS}
    assert fmt(post(1, forward_origin=origin), config)["forward"]["from"] == "Src"


def test_legacy_forward(config):
    update = post(1, forward_from_chat={"title": "Old"}, forward_date=BASE_TS)
    assert fmt(update, config)["forward"]["from"] == "Old"


def test_media_type_none_for_plain_text():
    assert media_type({"text": "x"}) is None


def test_update_message_ignores_other_kinds():
    assert update_message({"update_id": 1, "message": {}}) is None
    assert post(1, chat_id=CHANNEL_A)["update_id"] == 1
