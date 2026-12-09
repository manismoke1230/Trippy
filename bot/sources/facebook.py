import json
import os
import random
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from bot.filters import CURRENCY_RE, parse_price
from bot.models import Listing, Watch
from bot.sources.base import LoginError, SourceError

LOGIN_URL = "https://www.facebook.com/login/"
SITE_URL = "https://www.facebook.com/"
TIMEOUT_MS = 30_000
_ITEM_RE = re.compile(r"/marketplace/item/(\d+)")
_MILEAGE_RE = re.compile(r"\d[\d,.]*\s?K?\s?(?:miles|km)", re.IGNORECASE)
_SECURITY_RE = re.compile(r"/checkpoint|two_step_verification|two_factor")
# Query parameters a share link adds that are not part of the search itself.
_TRACKING_PARAMS = {
    "mibextid", "rdid", "share_url", "ref", "referral_code", "referral_story_type", "tracking",
}

NEEDS_LOGIN = (
    "Facebook requires a login from this server. Add the FB_EMAIL and FB_PASSWORD "
    "secrets for a spare Facebook account (not your main one)."
)
SECURITY_CHECK = (
    "Facebook wants a security check for the bot's account. Log into that account "
    "in the Facebook app on your phone and approve the login."
)
LOGIN_FAILED = (
    "Facebook login failed. Check the FB_EMAIL and FB_PASSWORD secrets, or log into "
    "that account on your phone to see if Facebook blocked it."
)
STILL_WALLED = (
    "Facebook still shows a login page after logging in. Log into the bot's account "
    "on your phone to check it."
)
LOGIN_PAUSED = "Facebook wants a login, but logins are paused until you send /login."


class _PageParser(HTMLParser):
    """Collects Marketplace item anchors as (id, text lines, first image) and input names."""

    def __init__(self):
        super().__init__()
        self.cards: list[tuple[str, list[str], str | None]] = []
        self.inputs: set[str] = set()
        self._card: dict | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("name"):
            self.inputs.add(attrs["name"])
        elif tag == "a" and self._card is None:
            m = _ITEM_RE.search(attrs.get("href") or "")
            if m:
                self._card = {"id": m.group(1), "lines": [], "image": None}
        elif tag == "img" and self._card is not None and not self._card["image"]:
            self._card["image"] = attrs.get("src") or None

    def handle_endtag(self, tag):
        if tag == "a" and self._card is not None:
            self.cards.append((self._card["id"], self._card["lines"], self._card["image"]))
            self._card = None

    def handle_data(self, data):
        line = " ".join(data.split())
        if self._card is not None and line:
            self._card["lines"].append(line)


def _parse(html: str) -> _PageParser:
    parser = _PageParser()
    parser.feed(html)
    parser.close()
    return parser


def _price_of(line: str) -> int | None:
    """A price line starts with a currency ($, CA$, £, ...) or is "Free"."""
    if CURRENCY_RE.match(line) or line.lower() == "free":
        return parse_price(line)
    return None


def _to_listing(item_id: str, lines: list[str], image: str | None) -> Listing:
    price, start = None, 0
    for i, line in enumerate(lines):
        price = _price_of(line)
        if price is not None:
            start = i + 1
            break
    mileage = next((line for line in lines if _MILEAGE_RE.fullmatch(line)), None)
    rest = [line for line in lines[start:] if _price_of(line) is None and line != mileage]
    return Listing(
        id=item_id,
        title=rest[0] if rest else "",
        price=price,
        location=rest[1] if len(rest) > 1 else "",
        url=f"https://www.facebook.com/marketplace/item/{item_id}/",
        image=image,
        source="facebook",
        extra={"mileage": mileage} if mileage else {},
    )


def _listings(page: _PageParser) -> list[Listing]:
    listings: dict[str, Listing] = {}
    for item_id, lines, image in page.cards:
        if item_id in listings:
            continue  # Facebook often links the same item more than once
        listing = _to_listing(item_id, lines, image)
        if listing.title:
            listings[item_id] = listing
    return list(listings.values())


def parse_listings(html: str) -> list[Listing]:
    return _listings(_parse(html))


def is_login_wall(html: str) -> bool:
    """A login form and no listings (logged-out pages with listings also carry a login popup)."""
    page = _parse(html)
    return {"email", "pass"} <= page.inputs and not _listings(page)


def _is_marketplace(url: str) -> bool:
    path = urlsplit(url).path
    return path == "/marketplace" or path.startswith("/marketplace/")


def _is_search(url: str) -> bool:
    """A Marketplace search or category page: not the bare home page, not one listing."""
    path = urlsplit(url).path
    return (path.startswith("/marketplace/") and path.rstrip("/") != "/marketplace"
            and not path.startswith("/marketplace/item/"))


def without_tracking(url: str) -> str:
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k not in _TRACKING_PARAMS]
    return urlunsplit(parts._replace(query=urlencode(query), fragment=""))


def with_newest_first(url: str) -> str:
    if not _is_marketplace(url):
        return url
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "sortBy"]
    query.append(("sortBy", "creation_time_descend"))
    return urlunsplit(parts._replace(query=urlencode(query)))


def _is_newest_first(url: str) -> bool:
    return dict(parse_qsl(urlsplit(url).query)).get("sortBy") == "creation_time_descend"


def _is_login_url(url: str) -> bool:
    return urlsplit(url).path.startswith("/login")


def _raise_if_security_check(url: str) -> None:
    if _SECURITY_RE.search(urlsplit(url).path):
        raise LoginError(SECURITY_CHECK)


def _first_line(error: Exception) -> str:
    text = str(error).strip()
    return text.splitlines()[0][:200] if text else type(error).__name__


class FacebookSource:
    """Facebook Marketplace. Use as a context manager: one browser for the whole run."""

    name = "facebook"
    allow_login = True  # run_once sets False while logins are paused

    def __init__(self, session_path: Path | None = None, email: str | None = None,
                 password: str | None = None):
        self._session_path = Path(session_path) if session_path else None
        self._email = email
        self._password = password
        self._playwright = self._browser = self._context = None
        self._logged_in = False
        self._login_error: LoginError | None = None

    def __enter__(self):
        self._playwright = sync_playwright().start()
        try:
            self._browser = self._playwright.chromium.launch(
                headless=True, executable_path=os.environ.get("CHROMIUM_PATH") or None
            )
            major = self._browser.version.split(".")[0]
            self._context = self._browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    f"Chrome/{major}.0.0.0 Safari/537.36"
                ),
                locale="en-US",
                storage_state=self._saved_session(),
            )
            self._context.set_default_timeout(TIMEOUT_MS)
        except PlaywrightError as e:
            self.__exit__(None, None, None)
            raise SourceError(f"Could not start the browser: {_first_line(e)}") from None
        return self

    def _saved_session(self) -> dict | None:
        """Cookies saved by an earlier login, or None (no file, or a damaged one)."""
        if self._session_path is None:
            return None
        try:
            return json.loads(self._session_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def __exit__(self, *exc):
        if self._context is not None:
            try:
                self._save_session()  # keep Facebook's refreshed cookies for the next run
            except (PlaywrightError, OSError):
                pass
        for closer in (self._context, self._browser):
            if closer is not None:
                try:
                    closer.close()
                except PlaywrightError:
                    pass
        if self._playwright is not None:
            self._playwright.stop()
        self._playwright = self._browser = self._context = None

    def fetch(self, watch: Watch) -> list[Listing]:
        try:
            page = self._context.new_page()
            try:
                html = self._open(page, watch)
                if html is None:
                    self._log_in(page)
                    html = self._open(page, watch)
                    if html is None:
                        raise LoginError(STILL_WALLED)
                return parse_listings(html)
            finally:
                page.close()
        except PlaywrightTimeoutError:
            raise SourceError("Facebook took too long to load the page (over 30 s).") from None
        except PlaywrightError as e:
            raise SourceError(f"Browser error while loading Facebook: {_first_line(e)}") from None

    def _open(self, page, watch: Watch) -> str | None:
        """Load a search page newest-first; return its HTML, or None if Facebook wants a login."""
        page.goto(with_newest_first(watch.url), wait_until="domcontentloaded")
        # Share links redirect to the search they point at: keep that search as the
        # watch's link (so later runs skip the share link), and re-open it newest-first.
        if not _is_marketplace(watch.url) and _is_search(page.url):
            watch.url = without_tracking(page.url)
        if _is_marketplace(page.url) and not _is_newest_first(page.url):
            page.goto(with_newest_first(page.url), wait_until="domcontentloaded")
        _raise_if_security_check(page.url)
        if _is_login_url(page.url):
            return None
        try:
            page.wait_for_selector('a[href*="/marketplace/item/"]', timeout=10_000)
        except PlaywrightTimeoutError:
            pass  # no results, or a wall; decided from the HTML below
        page.keyboard.press("Escape")  # dismiss the logged-out login popup
        page.mouse.wheel(0, 3000)
        page.wait_for_timeout(random.uniform(2000, 5000))
        html = page.content()
        return None if is_login_wall(html) else html

    def _log_in(self, page) -> None:
        """Log in at most once per run, and only if allowed; a failure is remembered and re-raised."""
        if not self.allow_login:
            raise LoginError(LOGIN_PAUSED)
        if self._login_error:
            raise self._login_error
        if self._logged_in:
            raise LoginError(STILL_WALLED)
        try:
            self._submit_login(page)
        except (SourceError, PlaywrightError) as e:
            # Never pass Playwright's text through here: it could echo what was typed.
            self._login_error = e if isinstance(e, LoginError) else LoginError(LOGIN_FAILED)
            raise self._login_error from None
        self._logged_in = True

    def _has_login_cookie(self) -> bool:
        """Facebook sets c_user only once an account is fully logged in."""
        return any(c.get("name") == "c_user" for c in self._context.cookies(SITE_URL))

    def _save_session(self) -> None:
        """Save the cookies, owner-only, but only for a real login (c_user present)."""
        if self._session_path is None or not self._has_login_cookie():
            return
        self._context.storage_state(path=self._session_path)
        os.chmod(self._session_path, 0o600)

    def _submit_login(self, page) -> None:
        if not (self._email and self._password):
            raise LoginError(NEEDS_LOGIN)
        page.goto(LOGIN_URL, wait_until="domcontentloaded")
        start = page.url
        page.fill('input[name="email"]', self._email)
        page.fill('input[name="pass"]', self._password)
        page.press('input[name="pass"]', "Enter")
        try:
            page.wait_for_url(lambda u: u != start)
        except PlaywrightTimeoutError:
            raise LoginError(LOGIN_FAILED) from None
        _raise_if_security_check(page.url)
        # Wrong password, an unknown "confirm it's you" page, ...: no c_user, no login.
        if not self._has_login_cookie():
            raise LoginError(LOGIN_FAILED)
        self._save_session()


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        sys.exit("usage: python -m bot.sources.facebook <marketplace url>")
    try:
        with FacebookSource(
            Path("fb-session.json"), os.environ.get("FB_EMAIL"), os.environ.get("FB_PASSWORD")
        ) as source:
            listings = source.fetch(Watch(0, "smoke test", sys.argv[1]))
    except SourceError as e:
        sys.exit(f"SourceError: {e}")
    for listing in listings:
        price = f"${listing.price:,}" if listing.price is not None else "no price"
        print(f"{listing.id} | {price} | {listing.title} | {listing.location} | "
              f"{listing.extra} | {listing.url}")
    print(f"{len(listings)} listings")
