# Marketplace Alert Bot — Design

## Why
The user wants to hear about new car listings on Facebook Marketplace that match their filters as fast as possible, so they can reach good deals before other buyers. They only have a phone, so everything (setup, filters, alerts) must work from a phone. Cars come first; later it should watch any Marketplace category, then other sites (Craigslist, OfferUp, eBay…) and other kinds of items.

## Goals
- Push alert on the phone (Telegram) for each new listing that matches a saved watch: photo, title, price, location, link.
- Add / list / pause / remove watches from the phone.
- Free to run (GitHub Actions on a public repo).
- Code split so new sites and categories plug in without rewrites, and so the same code can later move to an always-on server (Option A) unchanged.

## Non-goals (for now)
- True instant alerts (GitHub's scheduler runs every ~5 min and is often delayed 10–20 min; accepted for this stage).
- Auto-messaging sellers, price history, a web dashboard.
- Sites other than Facebook Marketplace (designed for, not built).

## Anti-goals
- Spamming: re-alerting the same listing, or a flood of old listings when a watch is added.
- Silent failure: if Facebook blocks it or the page layout changes, the user must be told in Telegram, not just get quiet.
- Getting the user's main Facebook account banned.

## Constraints
- Facebook Marketplace has no public API; listings are read from the web page with a headless browser. This is against Facebook's terms; the user accepts the risk.
- Public repo needed for free unlimited Actions minutes. Secrets (Telegram token, any Facebook login) stay in GitHub Secrets and are never visible. Watches (search terms, city) will be visible in the repo — acceptable.
- Everything the user does must be doable in a phone browser or the Telegram / GitHub apps.

## Approaches considered
- **A. Telegram bot + always-on cloud server** — near-instant, ~$5/mo, 15–30 min setup. Planned as the next step.
- **B. Telegram bot + GitHub Actions schedule** — free, little setup, 5–20 min delays. **Chosen** to try first; same code moves to A later.
- **C. Run on the phone (Termux)** — Android only, fragile. Rejected.

## How it works (B)
1. A GitHub Actions workflow runs on a 5-minute schedule (plus a manual "Run now" button usable from the GitHub app).
2. Each run:
   1. Reads new Telegram messages sent to the bot and applies commands (add/remove/pause watches), replying in chat. Because nothing runs between scheduled jobs, command replies arrive at the next run, not instantly.
   2. For each active watch, loads the Marketplace search page (sorted newest first) in headless Chromium and collects listings.
   3. Applies the watch's extra filters, drops listings already seen, sends a Telegram alert for each remaining one, records them as seen.
   4. Saves state (watches + seen listing IDs) by committing to a separate `state` branch, so main's history stays clean.
3. First check of a new watch marks everything currently listed as seen without alerting (no flood). *(builder's call, stated)*

## Setting filters (from the phone)
- **Main way: paste a Marketplace link.** In the Facebook app, set up the search with Facebook's own filters (Vehicles, make/model, price, year, mileage, distance, location), tap Share → Copy link, then send the bot: `/add <link> name: Cheap Civics`. This works for any category, not only cars, and uses Facebook's own filtering.
- **Extra filters on top**, set in the same message or later:
  - `exclude: salvage, rebuilt, parts` — skip titles containing these words
  - `must: manual` — require words in the title
  - `max price`, `min price` — re-checked on our side too
- **Commands:** `/add`, `/list`, `/remove <n>`, `/pause <n>`, `/resume <n>`, `/help`, `/status` (last run time and any problems).
- Only the user's own Telegram chat may control the bot (chat ID locked in a secret).

## Facebook access
- Start **logged out**: Marketplace search pages usually show listings without logging in, which avoids any account risk.
- If logged-out results stop working, fall back to logging in with a **spare** Facebook account whose email/password are stored as GitHub Secrets. If Facebook asks for a security check, the bot sends a Telegram message explaining what to do.
- Small random delays between page loads; one page per watch per run.

## Code layout (Python 3.12, Playwright)
- `bot/sources/base.py` — `Source` interface: given a watch, return a list of `Listing`s. `Listing` = id, title, price, location, url, image, source name, plus an `extra` dict for category-specific data (e.g. mileage).
- `bot/sources/facebook.py` — Facebook Marketplace implementation. New sites = new files here.
- `bot/filters.py` — generic filters (include/exclude words, price range), shared by all sources.
- `bot/telegram.py` — sending alerts and reading/answering commands.
- `bot/commands.py` — parses commands into watch changes.
- `bot/state.py` — watches + seen IDs (JSON), load/save.
- `bot/main.py` — one run: commands → check watches → alert → save. Option A later just calls this in a loop.
- `.github/workflows/watch.yml` — schedule + manual run.
- `tests/` — unit tests for parsing, filters, state, dedup, using saved sample pages (no live Facebook in tests).
- `README.md` — phone-only setup guide: create the bot in Telegram (BotFather), get chat ID, add GitHub Secrets, make the repo public, turn on Actions.

## Health / failure handling
- If a watch returns zero listings several runs in a row, or the page looks like a login wall/layout change, send one Telegram warning (not one per run).
- Seen-ID list trimmed to the most recent few thousand per watch.

## User's part of setup (all on phone)
1. Create a Telegram bot with @BotFather, copy its token.
2. Message the bot once; we read the chat ID (README explains).
3. Add secrets in GitHub (website in phone browser): `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`, optionally `FB_EMAIL`, `FB_PASSWORD`.
4. Make the repo public and enable Actions.

## Left to the builder
- Exact way to read listings off Facebook's page (embedded data vs. page elements), resilient to minor layout changes.
- Command wording details, message formatting.
