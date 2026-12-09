# Marketplace Alert Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Telegram-controlled bot, run every 5 min by GitHub Actions, that alerts on new Facebook Marketplace listings matching saved watches.

**Architecture:** One run = read Telegram commands → for each active watch fetch listings via a `Source` plug-in → filter → dedup against seen IDs → send alerts → save state JSON to a `state` branch. `run_once()` is pure orchestration over injected deps so Option A (always-on server) can later call it in a loop.

**Tech Stack:** Python 3.12, Playwright (Chromium), requests, pytest.

**Spec:** `docs/superpowers/specs/2026-12-09-marketplace-alert-bot-design.md`

## Global Constraints
- Python 3.12; runtime deps only `playwright`, `requests`; dev dep `pytest`.
- Secrets read from env: `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`, optional `FB_EMAIL`, `FB_PASSWORD`. Never logged or written to state.
- Only messages from `TELEGRAM_CHAT_ID` are obeyed; others ignored silently.
- First check of a new watch alerts nothing (marks all as seen).
- Seen IDs kept per watch, trimmed to the most recent 3000.
- Health warning after 3 consecutive empty/failed runs of a watch, sent once until results return.
- Tests never hit the network or live Facebook.

## Review Focus
1. Telegram command with bot suffix (`/add@MyBot ...`) or extra spaces/caps → handled same as `/add`. (Task 3)
2. Facebook share links (`facebook.com/share/...`, `fb.me/...`) as well as `facebook.com/marketplace/...` → accepted; non-Facebook URL → friendly error. (Task 3)
3. Prices written `$8,000`, `8k`, `8000` in commands and `$8,000`/`Free`/`$0` on listings → parsed consistently; unknown listing price passes price filters. (Tasks 2, 3)
4. `/remove 9` when only 2 watches exist, or `/remove abc` → error reply, state unchanged. (Task 3)
5. A source raising an exception for one watch → other watches still checked, run still saves state. (Task 6)

---

### Task 1: Project skeleton, models, state

**Files:**
- Create: `requirements.txt`, `requirements-dev.txt`, `bot/__init__.py`, `bot/models.py`, `bot/state.py`, `tests/__init__.py`, `tests/test_state.py`, `.gitignore`

**Interfaces:**
- Produces:
  - `Listing(id: str, title: str, price: int | None, location: str, url: str, image: str | None, source: str, extra: dict = {})` (dataclass)
  - `Watch(id: int, name: str, url: str, source: str = "facebook", exclude: list[str] = [], must: list[str] = [], min_price: int | None = None, max_price: int | None = None, paused: bool = False, primed: bool = False, bad_runs: int = 0, warned: bool = False)` (dataclass)
  - `State(watches: list[Watch], seen: dict[str, list[str]], tg_offset: int = 0, next_id: int = 1, last_run: str | None = None, problems: list[str] = [])`
  - `load_state(path: Path) -> State` (missing file → empty State), `save_state(state: State, path: Path) -> None`, `mark_seen(state, watch_id: int, ids: list[str]) -> None` (append, dedupe, trim to last 3000)

- [ ] **Step 1: Write failing tests** in `tests/test_state.py`: `test_load_missing_returns_empty` (`load_state(tmp/"x.json").watches == []`), `test_roundtrip` (save then load equals original incl. a Watch with exclude list), `test_mark_seen_trims` (mark 3005 ids → `len(state.seen["1"]) == 3000` and last id kept), `test_mark_seen_dedupes`.
- [ ] **Step 2: Run** `pytest tests/test_state.py -v` → FAIL (module missing).
- [ ] **Step 3: Implement** models (dataclasses, `field(default_factory=...)`) and state (JSON via `dataclasses.asdict`, create parent dirs on save).
- [ ] **Step 4: Run** `pytest tests/test_state.py -v` → PASS.
- [ ] **Step 5: Commit** `feat: models and state storage`.

### Task 2: Filters and price parsing

**Files:** Create `bot/filters.py`, `tests/test_filters.py`

**Interfaces:**
- Produces: `parse_price(text: str) -> int | None` (`"$8,000"`→8000, `"8k"`→8000, `"8.5k"`→8500, `"Free"`→0, `"$0"`→0, `"abc"`→None; first price only if two shown e.g. `"$7,500$8,000"`→7500); `matches(listing: Listing, watch: Watch) -> bool`.

- [ ] **Step 1: Write failing tests:** each `parse_price` case above; `matches` cases: exclude word in title (case-insensitive) → False; `must` word missing → False; all `must` present → True; price above max → False; below min → False; `price=None` with max set → True.
- [ ] **Step 2: Run** `pytest tests/test_filters.py -v` → FAIL.
- [ ] **Step 3: Implement.** Word matching is substring on lowercased title.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: listing filters`.

### Task 3: Telegram commands

**Files:** Create `bot/commands.py`, `tests/test_commands.py`

**Interfaces:**
- Consumes: `State`, `Watch`, `parse_price`.
- Produces: `handle_command(text: str, state: State) -> str` — mutates state, returns reply text. Commands: `/add <url> [name: ..] [exclude: a, b] [must: a, b] [min price: ..] [max price: ..]`, `/list`, `/remove N`, `/pause N`, `/resume N`, `/status`, `/help`. Unknown/non-command text → help text. `N` is the watch's position in `/list` (1-based).

- [ ] **Step 1: Write failing tests:** `test_add_full` (all options parsed; name defaults to `"Watch <id>"` when absent; `next_id` increments; `primed` False); `test_add_with_bot_suffix` (`"/ADD@MyBot  <url>"` works); `test_add_share_link` (`https://www.facebook.com/share/abc123/` and `https://fb.me/xyz` accepted); `test_add_rejects_other_url` (`https://craigslist.org/...` → reply contains "Facebook", no watch added); `test_add_missing_url`; `test_remove_out_of_range` and `test_remove_not_number` (reply error, watches unchanged); `test_remove_drops_seen` (seen entry for that watch deleted); `test_pause_resume`; `test_list_empty` and `test_list_shows_filters_and_paused`; `test_status_shows_last_run_and_problems`.
- [ ] **Step 2: Run** `pytest tests/test_commands.py -v` → FAIL.
- [ ] **Step 3: Implement.** Option parsing: regex split on the known keys (`name|exclude|must|min price|max price` followed by `:`), case-insensitive; value runs until the next key; lists split on commas and trimmed. Accepted URL hosts: `facebook.com`, `www.facebook.com`, `m.facebook.com`, `fb.me`, `web.facebook.com`; path must start with `/marketplace` or `/share`, any path for `fb.me`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: telegram command handling`.

### Task 4: Telegram client and alert formatting

**Files:** Create `bot/telegram.py`, `tests/test_telegram.py`

**Interfaces:**
- Produces: `class Telegram(token: str, chat_id: str)` with `get_updates(offset: int) -> list[dict]` (GET `getUpdates?offset=..&timeout=0`), `send(text: str) -> None`, `send_alert(listing: Listing, watch: Watch) -> None` (`sendPhoto` with caption; on any error or no image fall back to `send`); `own_messages(updates: list[dict], chat_id: str) -> list[str]` (texts from that chat only); `format_alert(listing, watch) -> str` (watch name, title, price as `$8,000` or "Price not listed", location, url).

- [ ] **Step 1: Write failing tests** using monkeypatched `requests.get/post` recording calls: `test_own_messages_filters_other_chats`; `test_format_alert_contents`; `test_format_alert_no_price`; `test_send_alert_falls_back_when_photo_fails` (post raises for sendPhoto → sendMessage called); `test_send_alert_no_image_uses_message`.
- [ ] **Step 2: Run** `pytest tests/test_telegram.py -v` → FAIL.
- [ ] **Step 3: Implement** with `requests`, 20 s timeouts, `raise_for_status()`. Plain text (no parse_mode) so titles with `*_[` never break messages.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: telegram client`.

### Task 5: Source plug-in interface and Facebook source

**Files:** Create `bot/sources/__init__.py`, `bot/sources/base.py`, `bot/sources/facebook.py`, `tests/fixtures/fb_search.html`, `tests/fixtures/fb_login_wall.html`, `tests/test_facebook.py`

**Interfaces:**
- Produces:
  - `base.py`: `class SourceError(Exception)`; `class Source(Protocol)`: `name: str`, `fetch(watch: Watch) -> list[Listing]` (raises `SourceError` with a human-readable message on login wall/block).
  - `facebook.py`: `parse_listings(html: str) -> list[Listing]` (pure), `is_login_wall(html: str) -> bool` (pure), `with_newest_first(url: str) -> str` (adds/overrides `sortBy=creation_time_descend` on `/marketplace/` URLs, leaves others alone), `class FacebookSource` (`name = "facebook"`, used as a context manager owning one Playwright browser for the whole run; `fetch(watch)`).
  - `sources/__init__.py`: `SOURCES: dict[str, type]` = `{"facebook": FacebookSource}`.

- [ ] **Step 1: Capture fixtures.** Try loading a public Marketplace vehicle search with Playwright from this container and save the HTML to `tests/fixtures/fb_search.html` (strip anything personal). If Facebook is unreachable, hand-build a fixture mirroring Marketplace's markup: `a[href*="/marketplace/item/<id>/"]` cards containing an `img` and text spans for price, title, location. Save a login-wall page (or minimal equivalent containing the login form) as `fb_login_wall.html`.
- [ ] **Step 2: Write failing tests:** `test_parse_listings_from_fixture` (non-empty; every listing has numeric `id`, `url` starting `https://www.facebook.com/marketplace/item/`, a title, `source == "facebook"`; ids unique); `test_parse_extracts_price` (known card's price as int); `test_login_wall_detected` / `test_search_page_not_login_wall`; `test_with_newest_first_adds_param`, `..._overrides_existing`, `..._ignores_share_links`.
- [ ] **Step 3: Run** `pytest tests/test_facebook.py -v` → FAIL.
- [ ] **Step 4: Implement.** `parse_listings`: parse item anchors (BeautifulSoup is NOT allowed — use Playwright's DOM in `fetch` and a regex/`html.parser`-based extractor for the pure function; keep both paths in one function by passing HTML from `page.content()`). Card text lines → price = first line `parse_price` succeeds on, title = next line, location = following line; `extra["mileage"]` if a line matches `\d+K? (miles|km)`. `fetch`: open URL (share links redirect), then if final URL is a `/marketplace/` search, reload `with_newest_first(final_url)`; dismiss the login popup if present (press Escape / click close); scroll once; wait 2–5 s random; if `is_login_wall` and `FB_EMAIL`/`FB_PASSWORD` set, log in once per run and retry; if still walled or a checkpoint URL appears, raise `SourceError("Facebook wants a login/security check …")`. Browser: Chromium headless, realistic user agent, `en-US` locale.
- [ ] **Step 5: Run** → PASS. Then a manual live smoke check `python -m bot.sources.facebook <marketplace url>` printing listings (add a tiny `__main__` block); note result in commit message.
- [ ] **Step 6: Commit** `feat: facebook marketplace source`.

### Task 6: Run orchestration

**Files:** Create `bot/main.py`, `tests/test_main.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `run_once(state: State, tg, sources: dict[str, Source], now: str) -> None` (tg duck-typed: `get_updates`, `send`, `send_alert`; `chat_id` attr); `main(argv: list[str] | None = None) -> int` with `--state PATH` (default `state-data/state.json`).

Order inside `run_once`: get updates from `state.tg_offset` → for own messages call `handle_command` and `tg.send(reply)` → set `tg_offset` to last update_id + 1 → for each non-paused watch: fetch; on `SourceError`/any exception or zero listings increment `bad_runs`, else reset `bad_runs=0, warned=False`; when `bad_runs >= 3 and not warned` send one warning naming the watch and the error, set `warned=True`; if not `primed` → mark all seen, `primed=True`, send "Now watching <name> — you'll get alerts for new listings."; else for listings not in seen and `matches` → `send_alert`, then mark all fetched ids seen → `state.problems` = current warnings, `state.last_run = now`.

- [ ] **Step 1: Write failing tests** with `FakeTelegram` and `FakeSource`: `test_command_processed_and_offset_advanced`; `test_other_chat_ignored`; `test_first_run_primes_without_alerts`; `test_new_matching_listing_alerted_once` (two runs, same listing → one alert); `test_filtered_listing_not_alerted_but_marked_seen`; `test_paused_watch_not_fetched`; `test_source_error_does_not_stop_other_watches`; `test_warning_sent_once_after_three_bad_runs` and `test_warning_resets_after_recovery`; `test_last_run_set`.
- [ ] **Step 2: Run** `pytest tests/test_main.py -v` → FAIL.
- [ ] **Step 3: Implement** `run_once`; `main` builds `Telegram` from env (exit 1 with clear message if missing), opens `FacebookSource` as context manager, loads/saves state (save in `finally`).
- [ ] **Step 4: Run** `pytest -v` (whole suite) → PASS.
- [ ] **Step 5: Commit** `feat: run orchestration`.

### Task 7: GitHub Actions workflow and phone setup guide

**Files:** Create `.github/workflows/watch.yml`, `README.md`

- Workflow: triggers `schedule: cron "*/5 * * * *"` and `workflow_dispatch`; `concurrency: {group: watch, cancel-in-progress: false}`; `permissions: contents: write`; `timeout-minutes: 10`. Steps: checkout default branch; checkout `state` branch into `state-data/` (if the branch doesn't exist, create an orphan `state` branch there); setup-python 3.12 with pip cache; `pip install -r requirements.txt`; `python -m playwright install --with-deps chromium` (cache `~/.cache/ms-playwright`); `python -m bot.main --state state-data/state.json` with the four secrets as env; commit & push `state-data` to `state` only if changed (`git diff --quiet || ...`), as `github-actions[bot]`. Also a `test` job on push running `pytest`.
- README (written for phone, plain language, numbered, no jargon): what it does; set up Telegram bot via @BotFather (copy token); send the bot "hi"; get chat ID by opening `https://api.telegram.org/bot<TOKEN>/getUpdates` in the phone browser and finding `"chat":{"id":...}`; GitHub → Settings → Secrets and variables → Actions → add `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` (optional `FB_EMAIL`, `FB_PASSWORD` for a spare account); make repo public (Settings → Danger zone) and note searches become visible; Actions tab → enable workflows → "Run workflow" to test; how to copy a Marketplace link from the Facebook app and `/add` it; command list; expected delays (5–20 min, replies at next run); GitHub pauses schedules after 60 days with no repo activity — how to re-enable; what the health warning means.

- [ ] **Step 1: Write** workflow and README.
- [ ] **Step 2: Validate** workflow: `pip install pyyaml && python -c "import yaml;yaml.safe_load(open('.github/workflows/watch.yml'))"` → no error; run `actionlint` if installable → no errors.
- [ ] **Step 3: Dry run locally:** `TELEGRAM_TOKEN=x TELEGRAM_CHAT_ID=1 python -m bot.main --state /tmp/s.json` with Telegram calls failing → exits non-zero with clear message, no traceback spam, state file still written.
- [ ] **Step 4: Run** `pytest -v` → PASS.
- [ ] **Step 5: Commit** `feat: github actions schedule and phone setup guide`, push branch.
