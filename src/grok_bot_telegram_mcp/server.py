"""FastMCP server exposing get_new_posts, ack_posts and health_check over stdio."""

from __future__ import annotations

import functools
import logging
import os
import sys
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from .config import Config, ConfigError, load_config
from .formatting import format_post, iso, update_message
from .telegram import PAGE_SIZE, TelegramClient, TelegramError

log = logging.getLogger("grok_bot_telegram_mcp")


async def drain_updates(
    client: TelegramClient, acknowledge: bool
) -> tuple[list[dict[str, Any]], bool, list[str]]:
    """Fetch pending updates; returns (updates, has_more, warnings).

    getUpdates only reaches past the first page by passing offset, which also confirms
    everything before it. So a peek (acknowledge=False) stops after one page.
    """
    updates: list[dict[str, Any]] = []
    warnings: list[str] = []
    offset: int | None = None
    has_more = False
    while True:
        try:
            page = await client.get_updates(offset=offset)
        except TelegramError as exc:
            if not updates:
                raise
            warnings.append(
                f"Stopped early: {exc} Posts fetched before the failure are included; "
                "anything after them stays pending on Telegram."
            )
            has_more = True
            break
        if not page:
            break
        updates.extend(page)
        if len(page) < PAGE_SIZE:
            break
        if not acknowledge:
            has_more = True
            break
        offset = page[-1]["update_id"] + 1
    return updates, has_more, warnings


def group_posts(updates: list[dict[str, Any]], config: Config) -> tuple[dict[int, list], int, list]:
    by_channel: dict[int, list[dict[str, Any]]] = {cid: [] for cid in config.channel_ids}
    ignored = 0
    timestamps: list[int] = []
    for update in updates:
        parsed = update_message(update)
        if parsed is None:
            ignored += 1
            continue
        is_edit, message = parsed
        chat_id = message.get("chat", {}).get("id")
        if chat_id not in by_channel:
            ignored += 1
            continue
        by_channel[chat_id].append(format_post(is_edit, message, config))
        timestamps.append(message["date"])
    return by_channel, ignored, timestamps


async def get_new_posts(
    client: TelegramClient,
    config: Config,
    acknowledge: bool = True,
    limit_per_channel: int | None = None,
) -> dict[str, Any]:
    if limit_per_channel is not None and limit_per_channel < 1:
        raise ToolError("limit_per_channel must be at least 1")

    updates, has_more, warnings = await drain_updates(client, acknowledge)
    by_channel, ignored, timestamps = group_posts(updates, config)

    omitted = 0
    channels = []
    for chat_id, posts in by_channel.items():
        if limit_per_channel is not None and len(posts) > limit_per_channel:
            omitted += len(posts) - limit_per_channel
            posts = posts[-limit_per_channel:]
        if posts:
            channels.append(
                {
                    "label": config.label(chat_id),
                    "chat_id": chat_id,
                    "post_count": len(posts),
                    "posts": posts,
                }
            )

    last_update_id = updates[-1]["update_id"] if updates else None
    first_update_id = updates[0]["update_id"] if updates else None

    acknowledged = False
    if acknowledge and last_update_id is not None:
        if omitted:
            warnings.append(
                f"{omitted} post(s) were left out by limit_per_channel, so the last page was "
                "not acknowledged and will be delivered again."
            )
        else:
            try:
                await client.get_updates(offset=last_update_id + 1, limit=1)
                acknowledged = True
            except TelegramError as exc:
                warnings.append(
                    f"Could not acknowledge: {exc} These posts will be delivered again; "
                    f"call ack_posts with up_to_update_id={last_update_id} to retry."
                )
    elif acknowledge:
        acknowledged = True

    result: dict[str, Any] = {
        "total_posts": sum(c["post_count"] for c in channels),
        "ignored_updates": ignored,
        "omitted_posts": omitted,
        "first_update_id": first_update_id,
        "last_update_id": last_update_id,
        "time_range": (
            {"from": iso(min(timestamps), config), "to": iso(max(timestamps), config)}
            if timestamps
            else None
        ),
        "acknowledged": acknowledged,
        "has_more": has_more,
        "channels": channels,
    }
    if warnings:
        result["warnings"] = warnings
    if not channels:
        result["message"] = "No new posts."
    elif not acknowledge and last_update_id is not None:
        result["message"] = (
            f"Peek only, nothing confirmed. Call ack_posts with up_to_update_id={last_update_id} "
            "after processing."
        )
    return result


async def ack_posts(client: TelegramClient, up_to_update_id: int) -> dict[str, Any]:
    if up_to_update_id < 0:
        raise ToolError("up_to_update_id must be zero or greater")
    await client.get_updates(offset=up_to_update_id + 1, limit=1)
    return {"acknowledged_up_to": up_to_update_id}


async def health_check(client: TelegramClient, config: Config) -> str:
    me = await client.get_me()
    lines = [f"Bot: @{me.get('username')} (id {me.get('id')}) - token OK"]

    webhook = await client.get_webhook_info()
    if webhook.get("url"):
        lines.append(
            f"WARNING: a webhook is set ({webhook['url']}). getUpdates will fail with 409. "
            "Remove it with the Bot API call deleteWebhook (not done by this server)."
        )
    else:
        lines.append("Webhook: none")
    if webhook.get("last_error_message"):
        lines.append(f"Last webhook error: {webhook['last_error_message']}")
    if webhook.get("pending_update_count"):
        lines.append(f"Pending updates on Telegram: {webhook['pending_update_count']}")

    for chat_id in config.channel_ids:
        label = config.label(chat_id)
        try:
            chat = await client.get_chat(chat_id)
            member = await client.get_chat_member(chat_id, me["id"])
        except TelegramError as exc:
            lines.append(f"[FAIL] {label} ({chat_id}): {exc}")
            continue
        status = member.get("status")
        ok = status in ("administrator", "creator")
        note = "" if ok else " - bot is not an admin, it will not receive posts"
        lines.append(
            f"[{'OK' if ok else 'FAIL'}] {label} ({chat_id}): "
            f"'{chat.get('title')}', bot status: {status}{note}"
        )
    return "\n".join(lines)


def build_server(config: Config, client: TelegramClient | None = None) -> FastMCP:
    client = client or TelegramClient(config.bot_token)
    mcp = FastMCP("grok-bot-telegram-mcp")

    def tool_errors(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            try:
                return await func(*args, **kwargs)
            except TelegramError as exc:
                raise ToolError(str(exc)) from None

        return wrapper

    @mcp.tool(name="get_new_posts")
    @tool_errors
    async def get_new_posts_tool(
        acknowledge: bool = True, limit_per_channel: int | None = None
    ) -> dict[str, Any]:
        """Return new posts (and edits) from the configured Telegram channels, grouped by channel.

        With acknowledge=true (default) the posts are confirmed with Telegram and will not be
        returned again. With acknowledge=false it is a peek: at most 100 updates, nothing
        confirmed; confirm later with ack_posts using last_update_id from the result.
        limit_per_channel keeps only the newest N posts per channel; if it omits any, nothing
        is confirmed for the last page.
        """
        return await get_new_posts(client, config, acknowledge, limit_per_channel)

    @mcp.tool(name="ack_posts")
    @tool_errors
    async def ack_posts_tool(up_to_update_id: int) -> dict[str, Any]:
        """Confirm all updates up to and including up_to_update_id so Telegram drops them."""
        return await ack_posts(client, up_to_update_id)

    @mcp.tool(name="health_check")
    @tool_errors
    async def health_check_tool() -> str:
        """Check the bot token, webhook state, and that the bot is an admin in each channel."""
        return await health_check(client, config)

    return mcp


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        config = load_config(os.environ)
    except ConfigError as exc:
        print("grok-bot-telegram-mcp: invalid configuration:", file=sys.stderr)
        for problem in exc.problems:
            print(f"  - {problem}", file=sys.stderr)
        sys.exit(2)
    build_server(config).run(transport="stdio")


if __name__ == "__main__":
    main()
