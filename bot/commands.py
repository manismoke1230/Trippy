"""Turn Telegram command text into changes to saved watches (pure, no I/O)."""
import re
from urllib.parse import urlparse, urlunparse

from bot.filters import parse_price
from bot.models import Watch
from bot.state import State

HELP = """Commands:
/add <url> [options] - start watching a search
  e.g. /add https://www.facebook.com/marketplace/toronto/search?query=civic name: Civic exclude: parts, salvage must: honda min price: 1k max price: 8k
  Options: name: exclude: must: min price: max price:
/list - show your watches
  e.g. /list
/remove N - delete watch N
  e.g. /remove 2
/pause N - stop alerts for watch N
  e.g. /pause 1
/resume N - restart alerts for watch N
  e.g. /resume 1
/status - last check and problems
  e.g. /status
/login - try logging into Facebook again after fixing a login problem
  e.g. /login
/help - this message"""

LOGIN_PROBLEM = "Facebook logins are paused: "

_HOSTS = {"facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com", "fb.me"}
_KEY_RE = re.compile(r"(?<!\w)(name|exclude|must|min\s+price|max\s+price)\s*:", re.I)
_URL_ERROR = (
    "That doesn't look like a Facebook Marketplace link. Send a "
    "facebook.com/marketplace/... or facebook.com/share/... link (or fb.me/...)."
)
_ITEM_ERROR = (
    "That's a link to one listing. Open Marketplace, set up your search and filters, "
    "then share/copy that search page's link."
)
_MOBILE_HOSTS = {"m.facebook.com", "web.facebook.com"}


def _valid_url(url: str) -> bool:
    try:
        p = urlparse(url)
        host = (p.hostname or "").lower()
    except ValueError:
        return False
    if p.scheme not in ("http", "https") or host not in _HOSTS:
        return False
    if host == "fb.me":
        return True
    return p.path.startswith(("/marketplace", "/share"))


def _desktop_url(url: str) -> str:
    """m./web.facebook.com links -> www.facebook.com (the parser expects desktop pages)."""
    p = urlparse(url)
    if (p.hostname or "").lower() in _MOBILE_HOSTS:
        return urlunparse(p._replace(netloc="www.facebook.com"))
    return url


def _parse_options(text: str) -> dict[str, str] | None:
    """Split 'key: value key: value' text; None if there is stray text."""
    matches = list(_KEY_RE.finditer(text))
    if text[: matches[0].start() if matches else len(text)].strip():
        return None
    opts = {}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        key = " ".join(m.group(1).lower().split())
        opts[key] = text[m.end():end].strip()
    return opts


def _split_list(value: str) -> list[str]:
    return [p.strip() for p in value.split(",") if p.strip()]


def _add(arg: str, state: State) -> str:
    parts = arg.split(None, 1)
    if not parts:
        return "Send /add followed by a Facebook Marketplace link. Try /help for examples."
    url = parts[0]
    if not _valid_url(url):
        return _URL_ERROR
    if urlparse(url).path.startswith("/marketplace/item/"):
        return _ITEM_ERROR
    url = _desktop_url(url)
    opts = _parse_options(parts[1] if len(parts) > 1 else "")
    if opts is None:
        return "I couldn't understand the text after the link. Options look like 'max price: 8k'. See /help."
    prices = {}
    for key in ("min price", "max price"):
        if key in opts:
            price = parse_price(opts[key])
            if price is None:
                return f"I couldn't read the {key} '{opts[key]}'. Try something like 8000, $8,000 or 8k."
            prices[key] = price
    lo, hi = prices.get("min price"), prices.get("max price")
    if lo is not None and hi is not None and lo > hi:
        return "The min price is higher than the max price. Nothing was added."
    watch_id = state.next_id
    watch = Watch(
        id=watch_id,
        name=opts.get("name") or f"Watch {watch_id}",
        url=url,
        exclude=_split_list(opts.get("exclude", "")),
        must=_split_list(opts.get("must", "")),
        min_price=lo,
        max_price=hi,
    )
    state.watches.append(watch)
    state.next_id += 1
    return (
        f"Added '{watch.name}' as #{len(state.watches)}.\n"
        "The first check only records what's already listed, so you'll get "
        "alerts for listings posted after that."
    )


def _money(n: int) -> str:
    return f"${n:,}"


def _describe(pos: int, w: Watch) -> str:
    line = f"{pos}. {w.name}"
    if w.paused:
        line += " (paused)"
    details = []
    if w.must:
        details.append("must: " + ", ".join(w.must))
    if w.exclude:
        details.append("exclude: " + ", ".join(w.exclude))
    if w.min_price is not None:
        details.append("min " + _money(w.min_price))
    if w.max_price is not None:
        details.append("max " + _money(w.max_price))
    if details:
        line += "\n   " + "; ".join(details)
    return line


def _list(state: State) -> str:
    if not state.watches:
        return "No watches yet. Add one with /add <url>."
    return "\n".join(_describe(i, w) for i, w in enumerate(state.watches, 1))


def _pick(arg: str, state: State) -> int | str:
    """Return a 0-based index, or an error message."""
    arg = arg.strip()
    if not arg.isdecimal():
        return "Send the watch number from /list, e.g. /remove 2."
    n = int(arg)
    if not 1 <= n <= len(state.watches):
        return f"There's no watch {n}. Use /list to see your watches."
    return n - 1


def _status(state: State) -> str:
    lines = [f"Watches: {len(state.watches)}"]
    lines.append(f"Last check: {state.last_run}" if state.last_run else "No checks have run yet.")
    if state.problems:
        lines.append("Problems:")
        lines.extend(f"- {p}" for p in state.problems)
    else:
        lines.append("No problems.")
    return "\n".join(lines)


def _login(state: State) -> str:
    if state.login_blocked is None:
        return "Facebook logins aren't paused, so there's nothing to do."
    state.login_blocked = None
    state.problems = [p for p in state.problems if not p.startswith(LOGIN_PROBLEM)]
    return "OK — I'll try logging into Facebook again on the next check."


def handle_command(text: str, state: State) -> str:
    parts = text.strip().split(None, 1)
    if not parts or not parts[0].startswith("/"):
        return HELP
    cmd = parts[0][1:].split("@", 1)[0].lower()
    arg = parts[1] if len(parts) > 1 else ""

    if cmd == "add":
        return _add(arg, state)
    if cmd == "list":
        return _list(state)
    if cmd == "status":
        return _status(state)
    if cmd == "login":
        return _login(state)
    if cmd in ("remove", "pause", "resume"):
        idx = _pick(arg, state)
        if isinstance(idx, str):
            return idx
        w = state.watches[idx]
        if cmd == "remove":
            del state.watches[idx]
            state.seen.pop(str(w.id), None)
            return f"Removed '{w.name}'."
        w.paused = cmd == "pause"
        return f"{'Paused' if w.paused else 'Resumed'} '{w.name}'."
    return HELP
