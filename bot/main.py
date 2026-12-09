import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from bot.commands import handle_command
from bot.filters import matches
from bot.sources.base import SourceError
from bot.sources.facebook import FacebookSource
from bot.state import State, load_state, mark_seen, save_state
from bot.telegram import Telegram, own_text

BAD_RUN_LIMIT = 3
EMPTY_REASON = (
    f"found no listings {BAD_RUN_LIMIT} checks in a row — "
    "the link may be wrong or Facebook changed its page"
)


def _check(watch, sources):
    """Fetch a watch's listings; return (listings, failure reason or None)."""
    source = sources.get(watch.source)
    if source is None:
        return [], f"unknown source '{watch.source}'"
    try:
        listings = source.fetch(watch)
    except SourceError as e:
        return [], str(e)
    except Exception as e:
        return [], f"unexpected error ({type(e).__name__})"
    if not listings:
        return [], EMPTY_REASON
    return listings, None


def _one_line(error: Exception) -> str:
    return " ".join(str(error).split()) or type(error).__name__


def _handle_commands(state: State, tg) -> None:
    """Apply each new command exactly once.

    The offset moves past an update before it is handled, so a reply that fails
    to send can't make the next run apply the same command again.
    """
    for update in tg.get_updates(state.tg_offset):
        state.tg_offset = max(state.tg_offset, update["update_id"] + 1)
        text = own_text(update, tg.chat_id)
        if text is None:
            continue
        reply = handle_command(text, state)
        try:
            tg.send(reply)
        except Exception as e:  # Telegram errors carry no token (see telegram.py)
            print(f"Could not send a command reply: {_one_line(e)}", file=sys.stderr)


def run_once(state: State, tg, sources: dict, now: str) -> None:
    _handle_commands(state, tg)

    problems: dict[int, str] = {}
    for watch in state.watches:
        if watch.paused:
            # keep an existing warning visible in /status
            for line in state.problems:
                if watch.warned and line.startswith(f"{watch.name}: "):
                    problems[watch.id] = line
            continue
        listings, reason = _check(watch, sources)
        if reason is not None:
            watch.bad_runs += 1
            if watch.bad_runs >= BAD_RUN_LIMIT:
                line = f"{watch.name}: {reason}"
                problems[watch.id] = line
                if not watch.warned:
                    tg.send(f"⚠️ Problem with watch {line}")
                    watch.warned = True
            continue
        watch.bad_runs = 0
        watch.warned = False

        ids = [li.id for li in listings]
        if not watch.primed:
            mark_seen(state, watch.id, ids)
            watch.primed = True
            tg.send(f"Now watching {watch.name} — you'll get alerts for new listings.")
            continue
        seen = set(state.seen.get(str(watch.id), []))
        for li in listings:
            if li.id not in seen and matches(li, watch):
                tg.send_alert(li, watch)
                mark_seen(state, watch.id, [li.id])
        mark_seen(state, watch.id, ids)

    state.problems = list(problems.values())
    state.last_run = now


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bot.main")
    parser.add_argument("--state", default="state-data/state.json")
    parser.add_argument("--session", default="fb-session.json")
    args = parser.parse_args(argv)

    # Pasted secrets often carry a stray space or newline. Never strip the password.
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    missing = [n for n, v in (("TELEGRAM_TOKEN", token), ("TELEGRAM_CHAT_ID", chat_id)) if not v]
    if missing:
        print(f"Missing environment variable(s): {', '.join(missing)}", file=sys.stderr)
        return 1

    state_path = Path(args.state)
    state = load_state(state_path)
    tg = Telegram(token, chat_id)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    code = 0
    try:
        with FacebookSource(
            session_path=Path(args.session),
            email=os.environ.get("FB_EMAIL", "").strip() or None,
            password=os.environ.get("FB_PASSWORD") or None,
        ) as fb:
            run_once(state, tg, {"facebook": fb}, now)
    except Exception as e:
        msg = " ".join(str(e).replace(token, "***").split()) or type(e).__name__
        print(f"Run failed: {msg}", file=sys.stderr)
        code = 1
    finally:
        save_state(state, state_path)
    return code


if __name__ == "__main__":
    sys.exit(main())
