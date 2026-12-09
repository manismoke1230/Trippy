# Marketplace alert bot

This bot watches Facebook Marketplace searches for you. When a new listing
appears, it sends you a Telegram message with the photo, price and a link.

You set it up once, using only your phone. After that you control it by
sending messages to the bot in Telegram.

## What to expect

- It checks Marketplace about every 5 minutes.
- Alerts usually arrive 5 to 20 minutes after a listing is posted.
- When you send a command, the reply comes at the next check (up to about 5 to 10 minutes).
- GitHub sometimes skips a check. That is normal. The next one catches up.
- It is free. It runs on GitHub's computers, so your phone does not need to stay on.

## Set up (about 20 minutes)

You need a free Telegram account and a free GitHub account, and the code
copied into your own GitHub repository (a "repo").

### 1. Make your Telegram bot

1. Open Telegram and search for **@BotFather**. Open the one with the blue tick.
2. Tap **Start**, then send `/newbot`.
3. Type a name for your bot, for example `My Marketplace Bot`.
4. Type a username for it. It must end in `bot`, for example `my_marketplace_alert_bot`.
5. BotFather replies with a long **token**. It looks like `123456789:ABCdef...`. Press and hold the token to copy it. Keep it private. Anyone with it can control your bot.

### 2. Say hi to your bot

1. In BotFather's reply, tap the link to your new bot (`t.me/your_bot_name`).
2. Tap **Start**, then send the message `hi`.

### 3. Find your chat number

**Easiest way:** in Telegram, search for **@userinfobot**, open it and tap **Start**. It replies with your **Id** (a number like `123456789`). That number is your **chat ID**. You're done with this step.

**Other way (using your browser):**

1. Open your phone browser (Chrome or Safari).
2. Type this into the address bar. Replace `<TOKEN>` with your token, and remove the `<` and `>`:

   `https://api.telegram.org/bot<TOKEN>/getUpdates`

   It should end up looking like `https://api.telegram.org/bot1234567890:AAHk-abc123/getUpdates`. The word `bot` goes right before the token, with no space.

3. You will see a page of text. Look for `"chat":{"id":` followed by a number, like `"chat":{"id":123456789`.
4. Copy that number. It is your **chat ID**.
5. If the page says `"result":[]`, go back to step 2, send `hi` again, and reload the page.
6. If the page says `"error_code":404,"description":"Not Found"`, the link has a typo. Check that the `<` and `>` are gone, that `bot` is right before the token, and that the token has no spaces or missing characters. Paste the token instead of typing it.

### 4. Add your secrets to GitHub

Secrets are private settings that only the bot can read.

1. Open **github.com** in your phone browser and sign in. If you see a mobile page, scroll to the bottom and choose the desktop site if you cannot find the menu.
2. Open your repo.
3. Tap **Settings** (it may be under the **...** menu).
4. Tap **Secrets and variables**, then **Actions**.
5. Tap **New repository secret**.
6. In **Name** type `TELEGRAM_TOKEN`. In **Secret** paste your token. Tap **Add secret**.
7. Tap **New repository secret** again. Name: `TELEGRAM_CHAT_ID`. Secret: your chat ID. Tap **Add secret**.

### 5. Add a spare Facebook account (you will very likely need this)

Facebook blocks most visitors who are not logged in when they come from
big data centers. GitHub's computers are data centers. So the bot most
likely has to log in to Facebook.

**Use a spare Facebook account, not your main one.** Facebook can lock or
ban accounts that look like robots. A spare account means you lose nothing
if that happens. Make a new account with a different email if you need one.

1. Add one more secret: Name `FB_EMAIL`, Secret: the spare account's email (or phone number).
2. Add another: Name `FB_PASSWORD`, Secret: the spare account's password.
3. Facebook may ask that account to approve the login ("Was this you?"). The bot then sends you a Telegram message right away and pauses its Facebook logins, so it does not keep trying and get the account flagged. Open Facebook with the spare account, find the security notice, and tap **Yes, it was me** (or similar). Then send `/login` to your bot. It tries again at the next check.

The bot also uses your Telegram token and the Facebook password together
to lock its saved Facebook login, so nobody can read it.

### 6. Make the repo public

GitHub only gives free, generous run time to public repos. Making it public means:

- Your saved searches (the file on the `state` branch) can be seen by anyone who looks.
- Your secrets (token, chat ID, Facebook password) stay hidden. GitHub never shows them.

Do not put anything private in a watch name.

1. In your repo, tap **Settings**.
2. Tap **General**, then scroll all the way down to the **Danger Zone**.
3. Tap **Change visibility**, then **Change to public**, and confirm.

### 7. Turn it on

1. In your repo, tap the **Actions** tab.
2. If GitHub asks, tap **I understand my workflows, go ahead and enable them**.
3. Tap **Marketplace watch** in the list.
4. Tap **Run workflow**, then the green **Run workflow** button.
5. Wait a minute or two and reload. A green tick means it worked. After this it runs by itself about every 5 minutes.
6. In Telegram, send your bot `/help`. You get a reply at the next check.

## Using it

### Get a Marketplace link

1. In the Facebook app, open **Marketplace** and search, for example `honda civic`.
2. Set your filters (price, location, and so on).
3. Tap **Share**, then **Copy link**.

Share the search page, not a single listing. The bot does not accept a link
to one listing (a link with `/marketplace/item/` in it) and tells you so.

### Add it

Send your bot a message that starts with `/add` and then paste the link. For example:

`/add https://www.facebook.com/marketplace/toronto/search?query=civic`

You can add options after the link:

`/add <link> name: Civic exclude: salvage, parts must: honda min price: 1k max price: 8k`

For a car search, a good one is:

`/add <link> name: Civic exclude: salvage, rebuilt, parts max price: 8k`

Options (all optional):

- `name:` a short name for this search
- `exclude:` skip listings containing these words (separate with commas)
- `must:` only listings containing these words
- `min price:` and `max price:` such as `1000`, `$1,000` or `1k`

The first time, the bot says it is watching. It does not alert for listings that already exist. You only get new ones.

### All commands

- `/add <link> [options]` start watching a search
- `/list` show your searches and their numbers
- `/remove N` delete search number N
- `/pause N` stop alerts for search N
- `/resume N` start alerts for search N again
- `/status` last check time and any problems
- `/login` let the bot log into Facebook again, after you fixed a login problem
- `/help` show the commands

## If something goes wrong

### I get no replies

1. In your repo, tap the **Actions** tab.
2. Look at the latest **Marketplace watch** runs. A red X means a problem. Tap it to see why. The error is one short line near the bottom of the "Check Marketplace" step.
3. Check that the secrets are spelled exactly: `TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID`. The token must have no spaces.
4. Make sure you sent the bot a message first (step 2).

### Green check, but no messages

A green check means the run finished without an error. That can mean:

- **Nothing new.** The bot checked your searches and found no new listings. This is the most common case. Send `/status` to see the last check time.
- **The secrets are missing.** The run stopped right away. Open the run, tap **Check setup**, and you will see "Not set up yet". Add `TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID` as in step 4. Check the spelling exactly.
- **Facebook logins are paused.** The bot already sent you a Telegram message about it. See the next section.

### Facebook login or "security check" message

Facebook did not accept the bot's login: it wants a security check, the
password was wrong, or the `FB_EMAIL` and `FB_PASSWORD` secrets are missing.
The bot sends you one message right away and **pauses its Facebook logins**,
so it does not keep sending the password and get the account flagged. While
logins are paused, `/status` shows it, and searches that need a login are
skipped quietly.

1. Fix the cause. Usually: open Facebook with the spare account and approve the login ("Was this you?"). If it asks for a code or photo check, do it in the app. If the message is about the password or missing secrets, fix the `FB_EMAIL` and `FB_PASSWORD` secrets (step 5).
2. Send `/login` to your bot. It tries to log in again at the next check.

If it still fails, try again in a day, or use a different spare account. Do not use your main account.

### "Problem with watch..." warning

The bot sends this when a search found nothing 3 checks in a row. Usually the link is wrong or Facebook changed its page. (Login problems get their own message, above.) Check the link by opening it in the Facebook app. You can fix it by sending `/remove N` and adding it again. The warning is sent once. `/status` shows current problems.

### It stopped after a long time

GitHub may pause scheduled runs after about 60 days without activity in the
repo (for example, nobody changing its files). The bot's own runs may not
count, so this can happen even when everything works.

How to notice: alerts stop, and your commands get no reply, or a `/status`
reply shows a **Last check** time from days or weeks ago. In the **Actions**
tab, the newest **Marketplace watch** run is old.

To turn it back on:

1. Open your repo and tap the **Actions** tab.
2. Tap **Marketplace watch**.
3. Tap **Enable workflow** at the top.

## Later: faster alerts

The same code can run on a small always-on computer or server instead of GitHub. Then it checks every minute or so and alerts arrive almost instantly. You can do this later if the 5 to 20 minute delay is too slow.
