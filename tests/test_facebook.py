from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from bot.models import Watch
from bot.sources import SOURCES
from bot.sources import facebook
from bot.sources.base import LoginError, SourceError
from bot.sources.facebook import (
    FacebookSource,
    is_login_wall,
    parse_listings,
    with_newest_first,
)

FIXTURES = Path(__file__).parent / "fixtures"
SEARCH_HTML = (FIXTURES / "fb_search.html").read_text(encoding="utf-8")
LOGIN_HTML = (FIXTURES / "fb_login_wall.html").read_text(encoding="utf-8")
SEARCH_URL = "https://www.facebook.com/marketplace/nyc/vehicles"


def by_id(listings):
    return {listing.id: listing for listing in listings}


# --- parse_listings -------------------------------------------------------

def test_parse_listings_from_fixture():
    listings = parse_listings(SEARCH_HTML)
    assert listings
    for listing in listings:
        assert listing.id.isdigit()
        assert listing.url == f"https://www.facebook.com/marketplace/item/{listing.id}/"
        assert listing.title
        assert listing.source == "facebook"
    ids = [listing.id for listing in listings]
    assert len(ids) == len(set(ids))
    assert len(ids) == 6


@pytest.mark.parametrize("item_id,price", [
    ("1111222233334444", 8500),
    ("2222333344445555", 7500),   # "$7,500$8,000": new and old price in one line
    ("3333444455556666", 12900),  # new and old price in separate spans
    ("4444555566667777", 0),      # "Free"
    ("6666777788889999", 8500),   # "CA$8,500"
])
def test_parse_extracts_price(item_id, price):
    assert by_id(parse_listings(SEARCH_HTML))[item_id].price == price


def test_parse_card_fields():
    civic = by_id(parse_listings(SEARCH_HTML))["1111222233334444"]
    assert civic.title == "2014 Honda Civic LX Sedan 4D"
    assert civic.location == "Brooklyn, NY"
    assert civic.extra == {"mileage": "98K miles"}
    assert civic.image.startswith("https://scontent-lga3-1.xx.fbcdn.net/v/t45.5328-4/1111_n.jpg?")
    assert "&amp;" not in civic.image


def test_other_currency_card_fields():
    civic = by_id(parse_listings(SEARCH_HTML))["6666777788889999"]
    assert civic.price == 8500
    assert civic.title == "2014 Honda Civic LX"
    assert civic.location == "Toronto, ON"
    assert civic.extra == {"mileage": "98K km"}


def test_pound_price_line():
    html = ('<a href="/marketplace/item/9/"><span>£1,200</span><span>Vespa GTS 125</span>'
            "<span>London, United Kingdom</span></a>")
    [listing] = parse_listings(html)
    assert listing.price == 1200
    assert listing.title == "Vespa GTS 125"
    assert listing.location == "London, United Kingdom"


def test_old_price_not_used_as_title():
    mazda = by_id(parse_listings(SEARCH_HTML))["3333444455556666"]
    assert mazda.title == "2017 Mazda Mazda3 Touring Hatchback 4D"
    assert mazda.location == "Jersey City, NJ"


def test_card_without_image():
    listings = by_id(parse_listings(SEARCH_HTML))
    assert listings["3333444455556666"].image is None
    assert listings["3333444455556666"].extra == {}


def test_duplicate_anchor_keeps_full_card():
    civic = by_id(parse_listings(SEARCH_HTML))["1111222233334444"]
    assert civic.price == 8500


def test_price_only_from_dollar_or_free_line():
    html = (
        '<a href="/marketplace/item/42/"><span>2010</span>'
        "<span>Honda Civic EX</span><span>Newark, NJ</span><span>120,000 km</span></a>"
    )
    [listing] = parse_listings(html)
    assert listing.price is None
    assert listing.title == "2010"
    assert listing.location == "Honda Civic EX"
    assert listing.extra == {"mileage": "120,000 km"}


def test_mileage_line_not_used_as_location():
    html = '<a href="/marketplace/item/7/"><span>$900</span><span>Old Volvo</span><span>45K miles</span></a>'
    [listing] = parse_listings(html)
    assert listing.location == ""
    assert listing.extra == {"mileage": "45K miles"}


def test_anchor_without_text_skipped():
    html = '<a href="/marketplace/item/7/"><img src="https://x/1.jpg"></a>'
    assert parse_listings(html) == []


# --- is_login_wall --------------------------------------------------------

def test_login_wall_detected():
    assert is_login_wall(LOGIN_HTML)


def test_search_page_not_login_wall():
    # The fixture has a login popup form on top of the listings, like the real page.
    assert 'name="pass"' in SEARCH_HTML
    assert not is_login_wall(SEARCH_HTML)


def test_empty_page_not_login_wall():
    assert not is_login_wall("<html><body>No listings found</body></html>")


# --- with_newest_first ----------------------------------------------------

def query(url):
    return parse_qs(urlsplit(url).query)


def test_with_newest_first_adds_param():
    url = with_newest_first("https://www.facebook.com/marketplace/nyc/search?query=civic&maxPrice=9000")
    assert url.startswith("https://www.facebook.com/marketplace/nyc/search?")
    assert query(url) == {"query": ["civic"], "maxPrice": ["9000"], "sortBy": ["creation_time_descend"]}


def test_with_newest_first_adds_param_without_query():
    assert query(with_newest_first(SEARCH_URL)) == {"sortBy": ["creation_time_descend"]}


def test_with_newest_first_overrides_existing():
    url = with_newest_first("https://www.facebook.com/marketplace/nyc/vehicles?sortBy=price_ascend&make=Honda")
    assert query(url) == {"make": ["Honda"], "sortBy": ["creation_time_descend"]}


def test_with_newest_first_ignores_share_links():
    url = "https://www.facebook.com/share/1AbCdEfGh/?mibextid=K35XfP"
    assert with_newest_first(url) == url


# --- registry -------------------------------------------------------------

def test_sources_registry():
    assert SOURCES == {"facebook": FacebookSource}
    assert FacebookSource.name == "facebook"


# --- FacebookSource with a fake browser (no real browser in unit tests) ---

HOME = "https://www.facebook.com/"
CHECKPOINT = "https://www.facebook.com/checkpoint/?next=https%3A%2F%2Fwww.facebook.com%2F"
_SECURITY = "/checkpoint"


class FakeSite:
    """Pretend Facebook: walls logged-out visitors unless open=True."""

    def __init__(self, open=False, after_login=HOME):
        self.open = open
        self.after_login = after_login
        self.overlay = False  # wall with a login form on the page itself, no redirect
        self.logged_in = False  # the browser holds a c_user cookie
        self.visited = []
        self.filled = {}
        self.submits = 0
        self.goto_error = None

    def visit(self, url):
        if self.goto_error:
            raise self.goto_error
        self.visited.append(url)
        if urlsplit(url).path.startswith("/login"):
            return url, LOGIN_HTML
        if self.open or self.logged_in:
            return url, SEARCH_HTML
        if self.overlay:
            return url, LOGIN_HTML
        return "https://www.facebook.com/login/?next=https%3A%2F%2Fwww.facebook.com%2Fmarketplace%2F", LOGIN_HTML

    def submit(self):
        self.submits += 1
        if self.after_login == HOME:
            self.logged_in = True
            return HOME, "<html><body>News Feed</body></html>"
        if urlsplit(self.after_login).path.startswith("/login"):
            return self.after_login, LOGIN_HTML
        if _SECURITY in self.after_login:
            return self.after_login, "<html><body>Security check</body></html>"
        return self.after_login, "<html><body>Welcome! Tell us about yourself</body></html>"


class FakePage:
    def __init__(self, site):
        self.site = site
        self.url, self.html = "about:blank", ""
        self.keyboard = SimpleNamespace(press=lambda key: None)
        self.mouse = SimpleNamespace(wheel=lambda dx, dy: None)

    def goto(self, url, **kwargs):
        self.url, self.html = self.site.visit(url)

    def content(self):
        return self.html

    def fill(self, selector, value):
        self.site.filled[selector] = value

    def press(self, selector, key):
        assert key == "Enter"
        self.url, self.html = self.site.submit()

    def wait_for_url(self, predicate, **kwargs):
        if not predicate(self.url):
            raise PlaywrightTimeoutError("Timeout 30000ms exceeded.")

    def wait_for_selector(self, selector, **kwargs):
        pass

    def wait_for_timeout(self, ms):
        assert ms <= 5000

    def close(self):
        pass


class FakeBrowser:
    version = "158.0.8127.88"

    def __init__(self, site):
        self.site = site
        self.context_kwargs = None
        self.saved_to = None

    def new_context(self, **kwargs):
        self.context_kwargs = kwargs
        browser = self

        class Context:
            def new_page(self):
                return FakePage(browser.site)

            def set_default_timeout(self, ms):
                pass

            def cookies(self, urls=None):
                jar = [{"name": "datr", "value": "x", "domain": ".facebook.com"}]
                if browser.site.logged_in:
                    jar.append({"name": "c_user", "value": "1000", "domain": ".facebook.com"})
                return jar

            def storage_state(self, path):
                browser.saved_to = path
                Path(path).write_text("{}")

            def close(self):
                pass

        return Context()

    def close(self):
        pass


@pytest.fixture
def fake(monkeypatch):
    site = FakeSite()
    browser = FakeBrowser(site)
    launches = []

    class Chromium:
        def launch(self, **kwargs):
            launches.append(kwargs)
            return browser

    playwright = SimpleNamespace(chromium=Chromium(), stop=lambda: None)
    monkeypatch.setattr(facebook, "sync_playwright", lambda: SimpleNamespace(start=lambda: playwright))
    monkeypatch.delenv("CHROMIUM_PATH", raising=False)
    return SimpleNamespace(site=site, browser=browser, launches=launches)


def watch(url=SEARCH_URL):
    return Watch(1, "Civics", url)


def test_fetch_logged_out_returns_listings_newest_first(fake):
    fake.site.open = True
    with FacebookSource() as source:
        listings = source.fetch(watch())
    assert by_id(listings) == by_id(parse_listings(SEARCH_HTML))
    assert query(fake.site.visited[0])["sortBy"] == ["creation_time_descend"]
    assert len(fake.site.visited) == 1
    assert fake.site.submits == 0


def test_share_link_reloaded_newest_first(fake, monkeypatch):
    fake.site.open = True
    real_visit = fake.site.visit

    def visit(url):  # share links redirect to the search page they point at
        if "/share/" in url:
            url = SEARCH_URL + "?query=civic"
        return real_visit(url)

    monkeypatch.setattr(fake.site, "visit", visit)
    with FacebookSource() as source:
        assert source.fetch(watch("https://www.facebook.com/share/1AbCdEfGh/"))
    assert query(fake.site.visited[-1]) == {"query": ["civic"], "sortBy": ["creation_time_descend"]}


def test_walled_without_credentials_explains_secrets(fake):
    with FacebookSource() as source:
        with pytest.raises(LoginError) as err:
            source.fetch(watch())
    assert "login" in str(err.value).lower()
    assert "FB_EMAIL" in str(err.value) and "FB_PASSWORD" in str(err.value)
    assert fake.site.submits == 0


def test_login_fallback_saves_session(fake, tmp_path):
    session = tmp_path / "fb-session.json"
    with FacebookSource(session, "spare@example.com", "s3cret") as source:
        first = source.fetch(watch())
        second = source.fetch(watch())
    assert by_id(first) == by_id(parse_listings(SEARCH_HTML)) == by_id(second)
    assert sorted(fake.site.filled.values()) == ["s3cret", "spare@example.com"]
    assert fake.site.submits == 1
    assert Path(fake.browser.saved_to) == session and session.exists()
    assert session.stat().st_mode & 0o777 == 0o600


def test_saved_session_loaded_and_chromium_path_used(fake, tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMIUM_PATH", "/opt/pw-browsers/chromium")
    session = tmp_path / "fb-session.json"
    session.write_text('{"cookies": [{"name": "c_user"}], "origins": []}')
    with FacebookSource(session):
        pass
    assert fake.launches[0]["executable_path"] == "/opt/pw-browsers/chromium"
    assert fake.browser.context_kwargs["storage_state"] == {"cookies": [{"name": "c_user"}], "origins": []}
    assert fake.browser.context_kwargs["locale"] == "en-US"
    assert "HeadlessChrome" not in fake.browser.context_kwargs["user_agent"]
    assert "Chrome/158." in fake.browser.context_kwargs["user_agent"]


def test_missing_session_file_not_loaded(fake, tmp_path):
    with FacebookSource(tmp_path / "fb-session.json"):
        pass
    assert fake.launches[0].get("executable_path") is None
    assert fake.browser.context_kwargs.get("storage_state") is None


def test_damaged_session_file_ignored(fake, tmp_path):
    session = tmp_path / "fb-session.json"
    session.write_text('{"cookies": [')  # e.g. a run killed mid-write
    with FacebookSource(session):
        pass
    assert fake.browser.context_kwargs.get("storage_state") is None


def test_security_check_after_login(fake, tmp_path):
    fake.site.after_login = CHECKPOINT
    session = tmp_path / "fb-session.json"
    with FacebookSource(session, "spare@example.com", "s3cret") as source:
        with pytest.raises(LoginError) as err:
            source.fetch(watch())
    message = str(err.value)
    assert "security check" in message.lower()
    assert "phone" in message.lower()
    assert not session.exists()


def test_security_check_with_saved_session(fake):
    fake.site.visit = lambda url: (CHECKPOINT, "<html><body>Security check</body></html>")
    with FacebookSource() as source:
        with pytest.raises(LoginError, match="(?i)security check"):
            source.fetch(watch())


def test_failed_login_tried_once_per_run(fake, tmp_path):
    fake.site.after_login = "https://www.facebook.com/login/"  # stays on the login page
    with FacebookSource(tmp_path / "s.json", "spare@example.com", "s3cret") as source:
        errors = []
        for _ in range(2):
            with pytest.raises(LoginError) as err:
                source.fetch(watch())
            errors.append(str(err.value))
    assert fake.site.submits == 1
    assert errors[0] == errors[1]
    assert "login failed" in errors[0].lower()
    assert "s3cret" not in errors[0] and "spare@example.com" not in errors[0]


def test_timeout_becomes_source_error(fake):
    fake.site.goto_error = PlaywrightTimeoutError("Page.goto: Timeout 30000ms exceeded.")
    with FacebookSource() as source:
        with pytest.raises(SourceError, match="(?i)too long") as err:
            source.fetch(watch())
    assert not isinstance(err.value, LoginError)  # not a login problem: logins stay on


def test_wrong_password_is_login_error_and_not_saved(fake, tmp_path):
    # Facebook moves to a new login URL that still shows the form.
    fake.site.after_login = "https://www.facebook.com/login/?login_attempt=1&lwv=100"
    session = tmp_path / "fb-session.json"
    with FacebookSource(session, "spare@example.com", "s3cret") as source:
        with pytest.raises(LoginError, match="(?i)login failed"):
            source.fetch(watch())
    assert fake.site.submits == 1
    assert not session.exists() and fake.browser.saved_to is None


def test_overlay_wall_without_redirect_takes_login_path(fake, tmp_path):
    fake.site.overlay = True
    with FacebookSource(tmp_path / "s.json", "spare@example.com", "s3cret") as source:
        listings = source.fetch(watch())
    assert by_id(listings) == by_id(parse_listings(SEARCH_HTML))
    assert fake.site.submits == 1


def test_unknown_page_after_login_without_c_user_is_login_error(fake, tmp_path):
    fake.site.after_login = "https://www.facebook.com/gettingstarted/"
    session = tmp_path / "fb-session.json"
    with FacebookSource(session, "spare@example.com", "s3cret") as source:
        with pytest.raises(LoginError, match="(?i)login failed"):
            source.fetch(watch())
    assert not session.exists() and fake.browser.saved_to is None


def test_login_not_allowed_never_touches_the_form(fake, tmp_path):
    with FacebookSource(tmp_path / "s.json", "spare@example.com", "s3cret") as source:
        assert source.allow_login is True
        source.allow_login = False
        with pytest.raises(LoginError):
            source.fetch(watch())
    assert fake.site.filled == {} and fake.site.submits == 0
    assert not any(urlsplit(u).path.startswith("/login") for u in fake.site.visited)


def test_saved_session_works_while_logins_not_allowed(fake):
    fake.site.logged_in = True  # cookies from an earlier run
    with FacebookSource() as source:
        source.allow_login = False
        assert source.fetch(watch())
    assert fake.site.submits == 0


def test_logged_in_session_refreshed_on_exit(fake, tmp_path):
    fake.site.logged_in = True  # the saved cookies still work
    session = tmp_path / "fb-session.json"
    with FacebookSource(session, "spare@example.com", "s3cret") as source:
        assert source.fetch(watch())
        assert fake.browser.saved_to is None
    assert Path(fake.browser.saved_to) == session and session.exists()
    assert session.stat().st_mode & 0o777 == 0o600
    assert fake.site.submits == 0


def test_no_session_saved_on_exit_without_c_user(fake, tmp_path):
    session = tmp_path / "fb-session.json"
    with FacebookSource(session) as source:  # walled, no credentials
        with pytest.raises(LoginError):
            source.fetch(watch())
    fake.site.open = True
    with FacebookSource(session) as source:  # logged-out page that works
        assert source.fetch(watch())
    assert fake.browser.saved_to is None and not session.exists()


def test_no_session_path_nothing_saved_on_exit(fake):
    fake.site.logged_in = True
    with FacebookSource() as source:
        source.fetch(watch())
    assert fake.browser.saved_to is None


SHARE = "https://www.facebook.com/share/1AbCdEfGh/?mibextid=K35XfP"
LANDED = (
    "https://www.facebook.com/marketplace/nyc/search/?query=civic&maxPrice=9000&exact=false"
    "&mibextid=K35XfP&rdid=Zx9&share_url=https%3A%2F%2Fwww.facebook.com%2Fshare%2F1AbCdEfGh%2F"
    "&ref=share_attachment&referral_code=null&referral_story_type=listing&tracking=t1"
)
CLEAN = "https://www.facebook.com/marketplace/nyc/search/?query=civic&maxPrice=9000&exact=false"


def redirect_share_links(fake, monkeypatch, target):
    real_visit = fake.site.visit

    def visit(url):
        if "/share/" in url and (fake.site.open or fake.site.logged_in):
            url = target
        return real_visit(url)

    monkeypatch.setattr(fake.site, "visit", visit)


def test_share_link_replaced_by_clean_search_url(fake, monkeypatch):
    fake.site.open = True
    redirect_share_links(fake, monkeypatch, LANDED)
    w = watch(SHARE)
    with FacebookSource() as source:
        assert source.fetch(w)
        assert w.url == CLEAN
        fake.site.visited.clear()
        assert source.fetch(w)
    assert len(fake.site.visited) == 1 and "/share/" not in fake.site.visited[0]
    assert query(fake.site.visited[0])["query"] == ["civic"]


def test_share_link_canonicalised_after_login(fake, monkeypatch, tmp_path):
    redirect_share_links(fake, monkeypatch, LANDED)  # walled until logged in
    w = watch(SHARE)
    with FacebookSource(tmp_path / "s.json", "spare@example.com", "s3cret") as source:
        assert source.fetch(w)
    assert w.url == CLEAN


@pytest.mark.parametrize("target", [
    "https://www.facebook.com/marketplace/item/1111222233334444/?ref=share",  # one listing
    "https://www.facebook.com/marketplace/",  # e.g. an expired share link
])
def test_share_link_kept_unless_it_opens_a_search(fake, monkeypatch, target):
    fake.site.open = True
    redirect_share_links(fake, monkeypatch, target)
    w = watch(SHARE)
    with FacebookSource() as source:
        source.fetch(w)
    assert w.url == SHARE


def test_marketplace_url_never_rewritten(fake):
    fake.site.open = True
    url = "https://www.facebook.com/marketplace/nyc/search/?query=civic&ref=bookmark"
    w = watch(url)
    with FacebookSource() as source:
        source.fetch(w)
    assert w.url == url
