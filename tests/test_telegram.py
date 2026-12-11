import httpx
import pytest
from conftest import API, TOKEN, fail, ok

from grok_bot_telegram_mcp.telegram import TelegramError


async def test_401_is_bad_token(api, client):
    api.post(f"{API}/getMe").respond(401, json=fail(401, "Unauthorized"))
    with pytest.raises(TelegramError, match="bot token"):
        await client.get_me()


async def test_409_webhook(api, client):
    desc = "Conflict: can't use getUpdates method while webhook is active; use deleteWebhook"
    api.post(f"{API}/getUpdates").respond(409, json=fail(409, desc))
    with pytest.raises(TelegramError, match="webhook is set") as exc:
        await client.get_updates()
    assert exc.value.code == 409


async def test_409_other_poller(api, client):
    desc = "Conflict: terminated by other getUpdates request; make sure that only one bot"
    api.post(f"{API}/getUpdates").respond(409, json=fail(409, desc))
    with pytest.raises(TelegramError, match="another process is polling"):
        await client.get_updates()


async def test_429_includes_retry_after(api, client):
    body = fail(429, "Too Many Requests", parameters={"retry_after": 7})
    api.post(f"{API}/getMe").respond(429, json=body)
    with pytest.raises(TelegramError, match="Retry after 7s"):
        await client.get_me()


async def test_network_error_does_not_leak_token(api, client):
    api.post(f"{API}/getMe").mock(side_effect=httpx.ConnectError(f"boom {TOKEN}"))
    with pytest.raises(TelegramError) as exc:
        await client.get_me()
    assert TOKEN not in str(exc.value)


async def test_timeout(api, client):
    api.post(f"{API}/getMe").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(TelegramError, match="timed out"):
        await client.get_me()


async def test_non_json_error_body(api, client):
    api.post(f"{API}/getMe").respond(502, text="<html>bad gateway</html>")
    with pytest.raises(TelegramError, match="502"):
        await client.get_me()


async def test_description_is_redacted(api, client):
    api.post(f"{API}/getMe").respond(400, json=fail(400, f"bad {TOKEN}"))
    with pytest.raises(TelegramError) as exc:
        await client.get_me()
    assert TOKEN not in str(exc.value)


async def test_get_updates_request_shape(api, client):
    route = api.post(f"{API}/getUpdates").respond(200, json=ok([]))
    await client.get_updates(offset=5)
    body = route.calls[0].request.content
    assert b'"timeout":0' in body.replace(b" ", b"")
    assert b"channel_post" in body
    assert b"edited_channel_post" in body
    assert b'"offset":5' in body.replace(b" ", b"")
