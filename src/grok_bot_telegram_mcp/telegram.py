"""Thin Telegram Bot API client that turns failures into readable errors."""

from __future__ import annotations

from typing import Any

import httpx

API_BASE = "https://api.telegram.org"
UPDATE_TYPES = ["channel_post", "edited_channel_post"]
PAGE_SIZE = 100


class TelegramError(Exception):
    """A Telegram or network failure with a message that is safe to show to the agent."""

    def __init__(self, message: str, code: int | None = None):
        self.code = code
        super().__init__(message)


def _explain(method: str, code: int | None, description: str, retry_after: int | None) -> str:
    lowered = description.lower()
    if code == 401:
        return "Telegram rejected the bot token (401 Unauthorized). Check TELEGRAM_BOT_TOKEN."
    if code == 409 and "webhook" in lowered:
        return (
            "Telegram refuses getUpdates because a webhook is set for this bot (409). "
            "Remove it with the Bot API call deleteWebhook, then try again."
        )
    if code == 409:
        return (
            "Telegram reports a conflict (409): another process is polling getUpdates with "
            "the same bot token. Only one consumer per token is allowed; stop the other one."
        )
    if code == 429:
        wait = f" Retry after {retry_after}s." if retry_after else ""
        return f"Telegram rate limit hit (429).{wait}"
    return f"Telegram {method} failed ({code}): {description}"


class TelegramClient:
    def __init__(self, token: str, client: httpx.AsyncClient | None = None, timeout: float = 30):
        self._token = token
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _redact(self, text: str) -> str:
        return text.replace(self._token, "<token>")

    async def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{API_BASE}/bot{self._token}/{method}"
        try:
            response = await self._client.post(url, json=params or {})
        except httpx.TimeoutException:
            raise TelegramError(f"Telegram {method} timed out") from None
        except httpx.HTTPError as exc:
            raise TelegramError(
                f"Could not reach Telegram for {method} ({type(exc).__name__})"
            ) from None

        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}

        if response.is_success and body.get("ok"):
            return body.get("result")

        code = body.get("error_code", response.status_code)
        description = self._redact(str(body.get("description", response.reason_phrase)))
        retry_after = (body.get("parameters") or {}).get("retry_after")
        raise TelegramError(_explain(method, code, description, retry_after), code=code)

    async def get_me(self) -> dict[str, Any]:
        return await self.call("getMe")

    async def get_webhook_info(self) -> dict[str, Any]:
        return await self.call("getWebhookInfo")

    async def get_chat(self, chat_id: int) -> dict[str, Any]:
        return await self.call("getChat", {"chat_id": chat_id})

    async def get_chat_member(self, chat_id: int, user_id: int) -> dict[str, Any]:
        return await self.call("getChatMember", {"chat_id": chat_id, "user_id": user_id})

    async def get_updates(
        self, offset: int | None = None, limit: int = PAGE_SIZE
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "timeout": 0,
            "limit": limit,
            "allowed_updates": UPDATE_TYPES,
        }
        if offset is not None:
            params["offset"] = offset
        return await self.call("getUpdates", params)
