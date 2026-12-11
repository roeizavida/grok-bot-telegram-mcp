import json
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from grok_bot_telegram_mcp.config import Config
from grok_bot_telegram_mcp.telegram import TelegramClient

TOKEN = "123456:SECRET-token"
CHANNEL_A = -1001111111111
CHANNEL_B = -1002222222222
OTHER_CHAT = -1009999999999
BASE_TS = 1_700_000_000
API = f"https://api.telegram.org/bot{TOKEN}"


@pytest.fixture
def config():
    return Config(
        bot_token=TOKEN,
        channel_ids=(CHANNEL_A, CHANNEL_B),
        channel_names={CHANNEL_A: "News"},
        tz=ZoneInfo("Asia/Jerusalem"),
        max_text_chars=50,
    )


@pytest.fixture
async def client():
    c = TelegramClient(TOKEN)
    yield c
    await c.aclose()


@pytest.fixture
def api():
    with respx.mock(assert_all_called=False) as mock:
        yield mock


def post(update_id, chat_id=CHANNEL_A, text="hello", edited=False, **extra):
    message = {
        "message_id": update_id * 10,
        "chat": {"id": chat_id, "type": "channel", "title": "t"},
        "date": BASE_TS + update_id,
        **extra,
    }
    if text is not None:
        message["text"] = text
    key = "edited_channel_post" if edited else "channel_post"
    if edited:
        message["edit_date"] = BASE_TS + update_id + 5
    return {"update_id": update_id, key: message}


def ok(result):
    return {"ok": True, "result": result}


def fail(code, description, **extra):
    return {"ok": False, "error_code": code, "description": description, **extra}


def updates_route(api, pages):
    """Mock getUpdates to return the given pages in order; returns the route for inspection."""
    route = api.post(f"{API}/getUpdates")
    route.side_effect = [
        page
        if isinstance(page, (Exception, httpx.Response))
        else httpx.Response(200, json=ok(page))
        for page in pages
    ]
    return route


def sent_offsets(route):
    return [json.loads(call.request.content).get("offset") for call in route.calls]
