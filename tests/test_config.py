import pytest

from grok_bot_telegram_mcp.config import ConfigError, load_config

VALID = {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHANNEL_IDS": "-1001, -1002"}


def test_defaults():
    cfg = load_config(VALID)
    assert cfg.channel_ids == (-1001, -1002)
    assert cfg.max_text_chars == 4000
    assert str(cfg.tz) == "Asia/Jerusalem"
    assert cfg.label(-1001) == "-1001"


def test_names_and_overrides():
    cfg = load_config(
        {
            **VALID,
            "TELEGRAM_CHANNEL_NAMES": "-1001=News, -1002=Alerts",
            "TZ_NAME": "UTC",
            "MAX_TEXT_CHARS": "10",
        }
    )
    assert cfg.label(-1002) == "Alerts"
    assert cfg.max_text_chars == 10
    assert str(cfg.tz) == "UTC"


def test_missing_required_reports_both():
    with pytest.raises(ConfigError) as exc:
        load_config({})
    text = str(exc.value)
    assert "TELEGRAM_BOT_TOKEN" in text
    assert "TELEGRAM_CHANNEL_IDS" in text


@pytest.mark.parametrize(
    ("override", "needle"),
    [
        ({"TELEGRAM_CHANNEL_IDS": "abc"}, "'abc' is not an integer"),
        ({"TELEGRAM_CHANNEL_NAMES": "nolabel"}, "id=Label"),
        ({"TELEGRAM_CHANNEL_NAMES": "-1001="}, "id=Label"),
        ({"TELEGRAM_CHANNEL_NAMES": "-5=Other"}, "not listed in TELEGRAM_CHANNEL_IDS"),
        ({"TZ_NAME": "Mars/Base"}, "unknown time zone"),
        ({"MAX_TEXT_CHARS": "0"}, "positive integer"),
        ({"MAX_TEXT_CHARS": "lots"}, "positive integer"),
    ],
)
def test_invalid_values(override, needle):
    with pytest.raises(ConfigError) as exc:
        load_config({**VALID, **override})
    assert needle in str(exc.value)


def test_token_is_not_in_error_text():
    with pytest.raises(ConfigError) as exc:
        load_config({"TELEGRAM_BOT_TOKEN": "SECRET", "TELEGRAM_CHANNEL_IDS": "x"})
    assert "SECRET" not in str(exc.value)
