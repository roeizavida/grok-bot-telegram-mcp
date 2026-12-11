import httpx
import pytest
from conftest import (
    API,
    CHANNEL_A,
    CHANNEL_B,
    OTHER_CHAT,
    fail,
    ok,
    post,
    sent_offsets,
    updates_route,
)
from mcp.server.fastmcp.exceptions import ToolError

from grok_bot_telegram_mcp.server import ack_posts, build_server, get_new_posts, health_check
from grok_bot_telegram_mcp.telegram import TelegramError


def batch(start, count, chat_id=CHANNEL_A):
    return [post(i, chat_id=chat_id) for i in range(start, start + count)]


async def test_empty_is_not_an_error(api, client, config):
    route = updates_route(api, [[]])
    result = await get_new_posts(client, config)
    assert result["total_posts"] == 0
    assert result["channels"] == []
    assert result["last_update_id"] is None
    assert result["message"] == "No new posts."
    assert len(route.calls) == 1


async def test_groups_by_channel_with_labels(api, client, config):
    updates_route(api, [[post(1), post(2, chat_id=CHANNEL_B), post(3)], []])
    result = await get_new_posts(client, config)
    by_chat = {c["chat_id"]: c for c in result["channels"]}
    assert by_chat[CHANNEL_A]["label"] == "News"
    assert by_chat[CHANNEL_A]["post_count"] == 2
    assert by_chat[CHANNEL_B]["label"] == str(CHANNEL_B)
    assert result["total_posts"] == 3
    assert result["time_range"]["from"] < result["time_range"]["to"]


async def test_other_chats_ignored_but_confirmed(api, client, config):
    route = updates_route(api, [[post(1, chat_id=OTHER_CHAT), post(2)], [], []])
    result = await get_new_posts(client, config)
    assert result["total_posts"] == 1
    assert result["ignored_updates"] == 1
    assert sent_offsets(route)[-1] == 3


async def test_only_foreign_updates_still_confirmed(api, client, config):
    route = updates_route(api, [[post(7, chat_id=OTHER_CHAT)], []])
    result = await get_new_posts(client, config)
    assert result["channels"] == []
    assert result["acknowledged"] is True
    assert sent_offsets(route) == [None, 8]


async def test_paging_drains_all_pages(api, client, config):
    pages = [batch(1, 100), batch(101, 100), batch(201, 50)]
    route = updates_route(api, [*pages, []])
    result = await get_new_posts(client, config)
    assert result["total_posts"] == 250
    assert result["last_update_id"] == 250
    assert sent_offsets(route) == [None, 101, 201, 251]
    assert result["acknowledged"] is True
    assert result["has_more"] is False


async def test_acknowledge_confirms_after_last_page(api, client, config):
    route = updates_route(api, [[post(4), post(5)], []])
    result = await get_new_posts(client, config, acknowledge=True)
    assert sent_offsets(route) == [None, 6]
    assert result["acknowledged"] is True


async def test_peek_confirms_nothing_and_stops_at_one_page(api, client, config):
    route = updates_route(api, [batch(1, 100), batch(101, 100)])
    result = await get_new_posts(client, config, acknowledge=False)
    assert sent_offsets(route) == [None]
    assert result["acknowledged"] is False
    assert result["has_more"] is True
    assert result["last_update_id"] == 100
    assert "ack_posts" in result["message"]


async def test_small_peek_has_no_more_and_no_confirm_call(api, client, config):
    route = updates_route(api, [[post(1)]])
    result = await get_new_posts(client, config, acknowledge=False)
    assert len(route.calls) == 1
    assert result["has_more"] is False


async def test_edits_are_flagged(api, client, config):
    updates_route(api, [[post(1), post(2, text="fixed", edited=True)], []])
    result = await get_new_posts(client, config)
    posts = result["channels"][0]["posts"]
    assert [p["is_edit"] for p in posts] == [False, True]


async def test_limit_per_channel_keeps_newest_and_skips_ack(api, client, config):
    route = updates_route(api, [[post(1), post(2), post(3)]])
    result = await get_new_posts(client, config, limit_per_channel=2)
    posts = result["channels"][0]["posts"]
    assert [p["message_id"] for p in posts] == [20, 30]
    assert result["omitted_posts"] == 1
    assert result["acknowledged"] is False
    assert "not acknowledged" in result["warnings"][0]
    assert len(route.calls) == 1


async def test_limit_per_channel_validation(api, client, config):
    with pytest.raises(ToolError):
        await get_new_posts(client, config, limit_per_channel=0)


async def test_mid_paging_failure_returns_partial(api, client, config):
    route = updates_route(
        api,
        [
            batch(1, 100),
            httpx.Response(500, json=fail(500, "Internal Server Error")),
            [],
        ],
    )
    result = await get_new_posts(client, config)
    assert result["total_posts"] == 100
    assert "Stopped early" in result["warnings"][0]
    assert result["has_more"] is True
    assert sent_offsets(route)[-1] == 101  # last page still confirmed


async def test_first_page_failure_raises(api, client, config):
    updates_route(api, [httpx.Response(401, json=fail(401, "Unauthorized"))])
    with pytest.raises(TelegramError, match="bot token"):
        await get_new_posts(client, config)


async def test_webhook_conflict_raises_clear_error(api, client, config):
    desc = "Conflict: can't use getUpdates method while webhook is active"
    updates_route(api, [httpx.Response(409, json=fail(409, desc))])
    with pytest.raises(TelegramError, match="webhook"):
        await get_new_posts(client, config)


async def test_ack_failure_is_reported_not_raised(api, client, config):
    updates_route(api, [[post(1)], httpx.Response(500, json=fail(500, "oops"))])
    result = await get_new_posts(client, config)
    assert result["total_posts"] == 1
    assert result["acknowledged"] is False
    assert "up_to_update_id=1" in result["warnings"][0]


async def test_ack_posts_sends_offset_plus_one(api, client):
    route = updates_route(api, [[]])
    result = await ack_posts(client, 41)
    assert sent_offsets(route) == [42]
    assert result == {"acknowledged_up_to": 41}


async def test_ack_posts_rejects_negative(client):
    with pytest.raises(ToolError):
        await ack_posts(client, -1)


def mock_health(api, *, webhook_url="", member_status="administrator", chat_fails=()):
    api.post(f"{API}/getMe").respond(200, json=ok({"id": 99, "username": "mybot"}))
    api.post(f"{API}/getWebhookInfo").respond(200, json=ok({"url": webhook_url}))

    def get_chat(request):
        chat_id = int(request.content.decode().split(":")[1].split(",")[0].strip().strip("}"))
        if chat_id in chat_fails:
            return httpx.Response(400, json=fail(400, "Bad Request: chat not found"))
        return httpx.Response(200, json=ok({"id": chat_id, "title": "Chan"}))

    api.post(f"{API}/getChat").mock(side_effect=get_chat)
    api.post(f"{API}/getChatMember").respond(200, json=ok({"status": member_status}))


async def test_health_ok(api, client, config):
    mock_health(api)
    text = await health_check(client, config)
    assert "@mybot" in text
    assert "Webhook: none" in text
    assert text.count("[OK]") == 2


async def test_health_warns_on_webhook(api, client, config):
    mock_health(api, webhook_url="https://example.com/hook")
    text = await health_check(client, config)
    assert "WARNING" in text
    assert "deleteWebhook" in text
    assert not any(c.url.path.endswith("/deleteWebhook") for c, _ in api.calls)


async def test_health_reports_non_admin_and_missing_channel(api, client, config):
    mock_health(api, member_status="member", chat_fails=(CHANNEL_B,))
    text = await health_check(client, config)
    assert "not an admin" in text
    assert f"[FAIL] {CHANNEL_B} ({CHANNEL_B}): " in text
    assert "Bad Request: chat not found" in text


async def test_health_bad_token_raises(api, client, config):
    api.post(f"{API}/getMe").respond(401, json=fail(401, "Unauthorized"))
    with pytest.raises(TelegramError, match="bot token"):
        await health_check(client, config)


async def test_tools_registered_and_errors_become_tool_errors(api, client, config):
    api.post(f"{API}/getUpdates").respond(401, json=fail(401, "Unauthorized"))
    mcp = build_server(config, client)
    names = {t.name for t in await mcp.list_tools()}
    assert names == {"get_new_posts", "ack_posts", "health_check"}
    with pytest.raises(ToolError) as exc:
        await mcp.call_tool("get_new_posts", {})
    assert "bot token" in str(exc.value)
    assert "Traceback" not in str(exc.value)


async def test_tool_arguments_reach_the_implementation(api, client, config):
    route = updates_route(api, [[post(1)], []])
    mcp = build_server(config, client)
    await mcp.call_tool("get_new_posts", {"acknowledge": False})
    assert len(route.calls) == 1
    await mcp.call_tool("ack_posts", {"up_to_update_id": 9})
    assert sent_offsets(route) == [None, 10]
