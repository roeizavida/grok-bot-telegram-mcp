"""Turn raw Bot API updates into the JSON the tools return."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .config import Config

MEDIA_TYPES = (
    "photo",
    "video",
    "animation",
    "document",
    "audio",
    "voice",
    "video_note",
    "sticker",
    "poll",
    "location",
    "venue",
    "contact",
    "dice",
    "game",
)


def iso(ts: int, config: Config) -> str:
    return datetime.fromtimestamp(ts, config.tz).isoformat()


def update_message(update: dict[str, Any]) -> tuple[bool, dict[str, Any]] | None:
    """Return (is_edit, message) for a channel post update, or None for anything else."""
    if "channel_post" in update:
        return False, update["channel_post"]
    if "edited_channel_post" in update:
        return True, update["edited_channel_post"]
    return None


def media_type(message: dict[str, Any]) -> str | None:
    for key in MEDIA_TYPES:
        if key in message:
            return key
    return None


def _person(user: dict[str, Any]) -> str:
    name = " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p)
    return name or user.get("username") or str(user.get("id", "unknown"))


def forward_info(message: dict[str, Any], config: Config) -> dict[str, Any] | None:
    origin = message.get("forward_origin")
    if origin:
        kind = origin.get("type")
        if kind == "user":
            source = _person(origin.get("sender_user", {}))
        elif kind == "hidden_user":
            source = origin.get("sender_user_name", "hidden user")
        elif kind == "chat":
            source = origin.get("sender_chat", {}).get("title", "chat")
        elif kind == "channel":
            source = origin.get("chat", {}).get("title", "channel")
        else:
            source = "unknown"
        info: dict[str, Any] = {"from": source, "type": kind}
        if origin.get("date"):
            info["date"] = iso(origin["date"], config)
        return info

    if "forward_date" in message:
        chat = message.get("forward_from_chat")
        user = message.get("forward_from")
        source = (
            (chat or {}).get("title")
            or (_person(user) if user else None)
            or message.get("forward_sender_name")
            or "unknown"
        )
        return {"from": source, "date": iso(message["forward_date"], config)}
    return None


def format_post(is_edit: bool, message: dict[str, Any], config: Config) -> dict[str, Any]:
    text = message.get("text") or message.get("caption") or ""
    post: dict[str, Any] = {
        "message_id": message["message_id"],
        "date": iso(message["date"], config),
        "text": text,
        "media_type": media_type(message),
        "is_edit": is_edit,
    }
    if len(text) > config.max_text_chars:
        post["text"] = text[: config.max_text_chars]
        post["truncated"] = True
        post["original_length"] = len(text)
    if is_edit and message.get("edit_date"):
        post["edit_date"] = iso(message["edit_date"], config)
    forward = forward_info(message, config)
    if forward:
        post["forward"] = forward
    return post
