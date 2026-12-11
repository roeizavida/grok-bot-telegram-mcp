# grok-bot-telegram-mcp

A small, read-only [MCP](https://modelcontextprotocol.io) server that lets an AI agent read **new posts from your Telegram channels**. It talks to Telegram through a **bot account** that you add as an admin to those channels. It never touches a personal Telegram account and never sends anything.

## Why a bot and not a user account

A bot is a separate, scoped identity: it can only see the channels you add it to, with every permission turned off, and you can revoke it in one step. Logging in with a personal account would hand an agent your entire Telegram, including private chats, and risks the account being flagged for automation.

The trade-off is how reading works. Bots cannot fetch channel history. Instead, when a bot is an admin of a channel, Telegram delivers every new post (and every edit) to the bot's update queue, and this server reads that queue with the Bot API `getUpdates` method.

The server keeps **no local state**. Telegram remembers which updates were confirmed, so it works on machines that do not keep files between runs.

## Setup

1. **Create a bot.** In Telegram, open [@BotFather](https://t.me/BotFather), send `/newbot`, and follow the prompts. Copy the bot token.
2. **Add the bot to each channel as an admin.** Channel settings > Administrators > Add Administrator > pick your bot. Turn **every permission off**; being an admin is all that is needed to receive posts.
3. **Get the channel IDs.** Private channel IDs look like `-1001234567890`. Easy ways to find one: forward a post from the channel to a bot such as @RawDataBot, or open the channel in Telegram Web and take the number from the URL (`web.telegram.org/a/#-1001234567890`).
4. **Make sure no webhook is set** for the bot. `getUpdates` does not work while a webhook is active. The `health_check` tool reports this, and you can remove a webhook with `https://api.telegram.org/bot<TOKEN>/deleteWebhook`.

## Run it

```bash
uvx --from git+https://github.com/roeizavida/grok-bot-telegram-mcp grok-bot-telegram-mcp
```

It speaks MCP over stdio and logs to stderr only.

### Environment variables

| Variable | Required | Description |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | yes | Token from @BotFather. |
| `TELEGRAM_CHANNEL_IDS` | yes | Comma-separated chat IDs, e.g. `-1001111111111,-1002222222222`. Updates from any other chat are ignored (and still confirmed, so they do not pile up). |
| `TELEGRAM_CHANNEL_NAMES` | no | `id=Label` pairs, e.g. `-1001111111111=News,-1002222222222=Alerts`. Used for readable output. |
| `TZ_NAME` | no | Time zone for dates. Default `Asia/Jerusalem`. |
| `MAX_TEXT_CHARS` | no | Maximum characters kept per post. Default `4000`; longer posts are cut and marked `truncated`. |

The configuration is validated at startup; a problem is printed to stderr and the server exits.

## Add it to Grok Bot

Grok Bot's **Add a custom connector** dialog has no field for environment variables, so the variables are passed through the `env` command, which sets them and then starts `uvx`. Fill the dialog like this:

- **Name:** `telegram-channels`
- **Type:** `Command`
- **Command:** `env`
- **Arguments:** one value per field, in this order:
  1. `TELEGRAM_BOT_TOKEN=123456:ABC...`
  2. `TELEGRAM_CHANNEL_IDS=-1001111111111,-1002222222222`
  3. `TELEGRAM_CHANNEL_NAMES=-1001111111111=News,-1002222222222=Alerts` (optional)
  4. `uvx`
  5. `--from`
  6. `git+https://github.com/roeizavida/grok-bot-telegram-mcp`
  7. `grok-bot-telegram-mcp`

Add any other variable from the table above (`TZ_NAME`, `MAX_TEXT_CHARS`) the same way, before the `uvx` argument.

Because the token is part of the argument list, anything that can read the process list on the machine running the connector can see it. Use a bot that is used only for this server, and revoke the token in @BotFather (`/revoke`) if it leaks.

After adding the connector, ask Grok Bot to run `health_check` to confirm the token, the webhook state and the bot's admin status in each channel.

If your MCP client has a separate environment-variables field, use it instead: set **Command** to `uvx`, put `--from`, the repository URL and `grok-bot-telegram-mcp` as the arguments, and enter the variables there.

## Tools

- **`get_new_posts(acknowledge=true, limit_per_channel=null)`** returns new posts and edits grouped by channel: label, chat ID, and for each post the message ID, date, text or caption, media type, whether it is an edit, and forward info. It also returns counts, the covered time range, and `last_update_id`. With `acknowledge=true` the posts are confirmed after the result is built and will not be returned again. With `acknowledge=false` it is a peek: it returns at most 100 updates and confirms nothing. If nothing is new you get an empty result, not an error.
- **`ack_posts(up_to_update_id)`** confirms updates explicitly. Use it after a peek, passing `last_update_id` from the peek result.
- **`health_check()`** checks the token, warns if a webhook is set (it only suggests `deleteWebhook`, it never calls it), and checks that the bot can see each channel and is an admin there.

## Example Routine prompt

> Every 3 hours, call `get_new_posts` and summarize what is important per channel. Lead with anything that needs action, mention edits to earlier posts, and skip channels with no new posts. If a tool call fails, run `health_check` and report what it says.

## Limitations

- **24-hour retention.** Telegram keeps unconfirmed updates for up to 24 hours. If the agent does not read for longer than that, older posts are gone.
- **One consumer per token.** Only one process may poll a bot at a time. A second poller, or a webhook, makes Telegram answer with a 409 error and the server reports it. Use a dedicated bot for this server.
- **Posts sent by the same bot are not received.** Telegram does not deliver a bot's own messages to it. Post with a different account or bot.
- **Peek is capped at 100 updates.** Reading past the first 100 requires confirming them, so a peek cannot look further. Peek, process, `ack_posts`, then peek again.
- **Read-only.** There are no tools to send, edit or delete anything.

## Development

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest
```

## License

MIT
