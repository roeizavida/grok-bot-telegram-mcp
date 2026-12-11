"""Environment-based configuration, validated once at startup."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TZ = "Asia/Jerusalem"
DEFAULT_MAX_TEXT_CHARS = 4000


class ConfigError(Exception):
    """Raised with every configuration problem found, one per line."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass(frozen=True)
class Config:
    bot_token: str
    channel_ids: tuple[int, ...]
    channel_names: Mapping[int, str]
    tz: ZoneInfo
    max_text_chars: int

    def label(self, chat_id: int) -> str:
        return self.channel_names.get(chat_id, str(chat_id))


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _parse_channel_ids(raw: str, problems: list[str]) -> tuple[int, ...]:
    ids: list[int] = []
    for part in _split(raw):
        try:
            ids.append(int(part))
        except ValueError:
            problems.append(f"TELEGRAM_CHANNEL_IDS: '{part}' is not an integer chat ID")
    if not ids and not any("TELEGRAM_CHANNEL_IDS" in p for p in problems):
        problems.append("TELEGRAM_CHANNEL_IDS is required (comma-separated, e.g. -1001234567890)")
    return tuple(dict.fromkeys(ids))


def _parse_channel_names(raw: str, problems: list[str]) -> dict[int, str]:
    names: dict[int, str] = {}
    for part in _split(raw):
        chat_id, sep, label = part.partition("=")
        label = label.strip()
        try:
            key = int(chat_id.strip())
        except ValueError:
            key = None
        if not sep or key is None or not label:
            problems.append(f"TELEGRAM_CHANNEL_NAMES: '{part}' is not in the form id=Label")
            continue
        names[key] = label
    return names


def load_config(env: Mapping[str, str]) -> Config:
    problems: list[str] = []

    token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        problems.append("TELEGRAM_BOT_TOKEN is required")

    channel_ids = _parse_channel_ids(env.get("TELEGRAM_CHANNEL_IDS", ""), problems)
    channel_names = _parse_channel_names(env.get("TELEGRAM_CHANNEL_NAMES", ""), problems)
    for chat_id in channel_names:
        if chat_id not in channel_ids:
            problems.append(
                f"TELEGRAM_CHANNEL_NAMES: {chat_id} is not listed in TELEGRAM_CHANNEL_IDS"
            )

    tz_name = env.get("TZ_NAME", "").strip() or DEFAULT_TZ
    tz = None
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        problems.append(f"TZ_NAME: unknown time zone '{tz_name}' (example: Asia/Jerusalem)")

    max_raw = env.get("MAX_TEXT_CHARS", "").strip()
    max_text_chars = DEFAULT_MAX_TEXT_CHARS
    if max_raw:
        try:
            max_text_chars = int(max_raw)
            if max_text_chars < 1:
                raise ValueError
        except ValueError:
            problems.append(f"MAX_TEXT_CHARS: '{max_raw}' is not a positive integer")

    if problems:
        raise ConfigError(problems)

    assert tz is not None
    return Config(
        bot_token=token,
        channel_ids=channel_ids,
        channel_names=channel_names,
        tz=tz,
        max_text_chars=max_text_chars,
    )
