# Discord: webhook or bot

ymir can send its messages to Discord in two ways. Pick one, you never need both.

| | Webhook | Bot |
|---|---|---|
| Posts missions, raids, errors and stats | Yes | Yes |
| Control ymir from Discord with commands | No | Yes |
| Setup time | About 2 minutes | About 10 minutes |

> **Not sure?** Start with a **webhook**. You can switch to a bot later without losing anything.

## Option 1: Webhook

### 1. Create the webhook in Discord

1. Open your server and go to **Server Settings → Integrations**.
2. Open **Webhooks** and click **New Webhook**.

![Discord Server Settings showing Integrations and the Create Webhook button](https://support.discord.com/hc/article_attachments/1500000463501)

3. Name it (for example `ymir`) and choose the channel ymir should post in.
4. Click **Copy Webhook URL**.

![Discord webhook settings showing the name, channel selector and Copy Webhook URL button](https://support.discord.com/hc/article_attachments/360101553853)

Screenshots: Discord's [Server Integrations](https://support.discord.com/hc/en-us/articles/360045093012-Server-Integrations-Page) and [Intro to Webhooks](https://support.discord.com/hc/en-us/articles/228383668-Intro-to-Webhooks) guides.

### 2. Add it to ymir

1. Go to **Settings → Discord**.
2. Paste the link into the **WEBHOOK** box.
3. Click **Send test message**. A message should appear in your channel.

> **Keep it secret.** Anyone with the webhook URL can post in your channel. Never share it or put it in a screenshot.

## Option 2: Bot

A bot does everything a webhook does and also listens for `!commands` in one channel.

### 1. Create the bot

1. Open the [Discord Developer Portal](https://discord.com/developers/applications) and click **New Application**.
2. Open the **Bot** tab (click **Add Bot** if Discord asks).
3. Under **Privileged Gateway Intents**, turn on **Message Content Intent**. Without it the bot cannot read your commands.
4. Click **Reset Token**, then **Copy**.

> **Keep the token secret.** If it ever leaks, press **Reset Token** again to make the old one useless.

### 2. Invite it to your server

1. In the Developer Portal open **OAuth2 → URL Generator**.
2. Under **Scopes** tick `bot`.
3. Under **Bot Permissions** tick:
   - **View Channel**
   - **Send Messages**
   - **Attach Files**
   - **Read Message History**
4. Copy the link at the bottom, open it in your browser and add the bot to your server.

### 3. Get your IDs

Turn on **Developer Mode** first: **User Settings → Advanced → Developer Mode**.

![Discord User Settings showing Developer Mode enabled](https://support-dev.discord.com/hc/article_attachments/31564919139479)

- **Channel ID:** right-click the channel where ymir should listen and choose **Copy Channel ID**.
- **Your user ID:** right-click your own name and choose **Copy User ID**.

### 4. Fill it in ymir

1. Go to **Settings → Discord** and turn on **Use a bot instead of a webhook**.
2. Fill in **Bot token**, **Channel ID** and **Your user ID**.
3. Click **Send test message**.

## Choose what ymir posts

Under **MESSAGES** and **STATS GRAPH** in the same page:

- **Stats + screenshot** after every mission or raid
- **Error messages**, with an optional **Mention me** ping (needs your **User ID**)
- **Stats graph** every few hours while the macro runs (it never pings you)

## Bot commands

Type these in the channel you set. Only the user ID(s) you entered can use them, separate several with commas.

| Command | What it does |
|---|---|
| `!start` | Starts the macro |
| `!pause` | Pauses the macro |
| `!resume` | Resumes a paused macro |
| `!stop` | Stops the macro |
| `!reconnect` | Closes Roblox and rejoins the game |
| `!screenshot` | Posts a screenshot |
| `!stats` | Posts your current stats |
| `!status` | Shows if the macro is running or paused |
| `!help` | Lists all commands |

## Troubleshooting

| Problem | Fix |
|---|---|
| Test message does not arrive | Check the webhook URL (or token and channel ID) was copied completely, with no spaces. |
| Bot is online but ignores commands | Turn on **Message Content Intent** and check the bot can **View Channel** and **Read Message History** there. |
| Bot ignores only you | The **User ID** in ymir must be your own user ID, not the channel ID. |
| No screenshots | Give the bot the **Attach Files** permission. |
| Token or webhook leaked | Reset the token in the Developer Portal, or delete the webhook and make a new one. |

Tip: use **Send test message** before leaving ymir running unattended.

## Links

- [Discord Developer Portal](https://discord.com/developers/applications)
- [Where to find IDs](https://support-dev.discord.com/hc/en-us/articles/360028717192-Where-can-I-find-my-Application-Team-Server-ID)
- [Privileged Intents](https://support-dev.discord.com/hc/en-us/articles/6205754771351-How-do-I-get-Privileged-Intents-for-my-bot)
