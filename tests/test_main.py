import pytest
import requests

from bot import main as main_mod
from bot.main import run_once
from bot.models import Listing, Watch
from bot.sources.base import LoginError, SourceError
from bot.state import State, load_state

URL = "https://www.facebook.com/marketplace/toronto/search?query=civic"
CHAT = "42"


def listing(i, title="Honda Civic", price=3000):
    return Listing(id=i, title=title, price=price, location="Toronto",
                   url=f"https://fb/{i}", image=None, source="facebook")


class FakeTelegram:
    chat_id = CHAT

    def __init__(self, updates=None):
        self.updates = updates or []
        self.sent = []
        self.alerts = []
        self.offsets = []

    def get_updates(self, offset):
        self.offsets.append(offset)
        return [u for u in self.updates if u["update_id"] >= offset]  # like Telegram

    def send(self, text):
        self.sent.append(text)

    def send_alert(self, lst, watch):
        self.alerts.append((lst.id, watch.id))


class FakeSource:
    name = "facebook"

    def __init__(self, results=None):
        self.results = results or {}  # watch id -> list or Exception
        self.fetched = []
        self.allow_login_seen = []

    def fetch(self, watch):
        self.fetched.append(watch.id)
        self.allow_login_seen.append(getattr(self, "allow_login", None))
        r = self.results.get(watch.id, [])
        if isinstance(r, Exception):
            raise r
        return r


def update(uid, text, chat=CHAT):
    return {"update_id": uid, "message": {"chat": {"id": int(chat)}, "text": text}}


def state_with(*watches, **kw):
    s = State()
    for w in watches:
        s.watches.append(w)
        s.next_id = max(s.next_id, w.id + 1)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def watch(i=1, **kw):
    kw.setdefault("primed", True)
    return Watch(id=i, name=f"W{i}", url=URL, **kw)


def test_command_processed_and_offset_advanced():
    s = State(tg_offset=5)
    tg = FakeTelegram([update(7, "/help"), update(8, "/list")])
    run_once(s, tg, {"facebook": FakeSource()}, "t")
    assert tg.offsets == [5]
    assert s.tg_offset == 9
    assert len(tg.sent) == 2


def test_failed_reply_does_not_reapply_command_next_run(capsys):
    class NoReply(FakeTelegram):
        def send(self, text):
            raise requests.RequestException("Telegram sendMessage failed (ConnectionError)")

    s = state_with(watch(1), watch(2), watch(3), tg_offset=10)
    tg = NoReply([update(10, "/remove 1"), update(11, "/pause 1")])
    src = FakeSource({2: [listing("a")], 3: [listing("b")]})
    run_once(s, tg, {"facebook": src}, "t1")
    assert [w.id for w in s.watches] == [2, 3] and s.watches[0].paused  # both applied
    assert s.tg_offset == 12
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 2 and all("sendMessage failed" in line for line in err)
    run_once(s, tg, {"facebook": src}, "t2")  # the next run must not apply them again
    assert [w.id for w in s.watches] == [2, 3]
    assert tg.offsets == [10, 12]


def test_offset_advanced_past_other_chats_and_non_text_updates():
    s = State(tg_offset=1)
    tg = FakeTelegram([update(1, "/help", chat="999"), {"update_id": 2, "edited_message": {}}])
    run_once(s, tg, {"facebook": FakeSource()}, "t")
    assert s.tg_offset == 3 and tg.sent == []


def test_other_chat_ignored():
    s = State()
    tg = FakeTelegram([update(3, f"/add {URL} name: X", chat="999")])
    run_once(s, tg, {"facebook": FakeSource()}, "t")
    assert s.watches == [] and tg.sent == []
    assert s.tg_offset == 4


def test_watch_added_by_command_is_primed_same_run():
    s = State()
    tg = FakeTelegram([update(1, f"/add {URL} name: Civic")])
    src = FakeSource({1: [listing("a")]})
    run_once(s, tg, {"facebook": src}, "t")
    assert src.fetched == [1]
    assert tg.alerts == []
    assert s.watches[0].primed
    assert s.seen["1"] == ["a"]
    assert any("Now watching Civic" in m for m in tg.sent)


def test_first_run_primes_without_alerts():
    s = state_with(watch(primed=False))
    tg = FakeTelegram()
    run_once(s, tg, {"facebook": FakeSource({1: [listing("a"), listing("b")]})}, "t")
    assert tg.alerts == []
    assert s.watches[0].primed
    assert s.seen["1"] == ["a", "b"]
    assert any("Now watching W1" in m for m in tg.sent)


def test_new_matching_listing_alerted_once():
    s = state_with(watch())
    tg = FakeTelegram()
    src = FakeSource({1: [listing("a")]})
    run_once(s, tg, {"facebook": src}, "t1")
    run_once(s, tg, {"facebook": src}, "t2")
    assert tg.alerts == [("a", 1)]


def test_filtered_listing_not_alerted_but_marked_seen():
    s = state_with(watch(exclude=["parts"]))
    tg = FakeTelegram()
    run_once(s, tg, {"facebook": FakeSource({1: [listing("a", title="Civic for parts")]})}, "t")
    assert tg.alerts == []
    assert s.seen["1"] == ["a"]


def test_paused_watch_not_fetched():
    s = state_with(watch(paused=True))
    src = FakeSource({1: [listing("a")]})
    run_once(s, FakeTelegram(), {"facebook": src}, "t")
    assert src.fetched == []


def test_source_error_does_not_stop_other_watches():
    s = state_with(watch(1), watch(2))
    tg = FakeTelegram()
    src = FakeSource({1: SourceError("login wall"), 2: [listing("b")]})
    run_once(s, tg, {"facebook": src}, "t")
    assert src.fetched == [1, 2]
    assert s.watches[0].bad_runs == 1
    assert tg.alerts == [("b", 2)]


def test_unexpected_exception_counts_as_bad_run():
    s = state_with(watch(1), watch(2))
    src = FakeSource({1: RuntimeError("boom"), 2: [listing("b")]})
    run_once(s, FakeTelegram(), {"facebook": src}, "t")
    assert s.watches[0].bad_runs == 1
    assert s.watches[1].bad_runs == 0


def test_unknown_source_is_bad_run_with_problem():
    s = state_with(watch(1, source="craigslist", bad_runs=2))
    tg = FakeTelegram()
    run_once(s, tg, {"facebook": FakeSource()}, "t")
    assert s.watches[0].bad_runs == 3
    assert any("craigslist" in m for m in tg.sent)
    assert any("craigslist" in p for p in s.problems)


def test_warning_sent_once_after_three_bad_runs():
    s = state_with(watch())
    tg = FakeTelegram()
    src = FakeSource({1: SourceError("login wall")})
    for n in range(5):
        run_once(s, tg, {"facebook": src}, f"t{n}")
    assert len(tg.sent) == 1
    assert "W1" in tg.sent[0] and "login wall" in tg.sent[0]
    assert s.watches[0].warned
    assert len(s.problems) == 1 and "W1" in s.problems[0]


def test_empty_results_warning_text():
    s = state_with(watch(bad_runs=2))
    tg = FakeTelegram()
    run_once(s, tg, {"facebook": FakeSource({1: []})}, "t")
    assert "found no listings 3 checks in a row" in tg.sent[0]


def test_warning_resets_after_recovery():
    s = state_with(watch())
    tg = FakeTelegram()
    src = FakeSource({1: SourceError("x")})
    for n in range(3):
        run_once(s, tg, {"facebook": src}, "t")
    src.results[1] = [listing("a")]
    run_once(s, tg, {"facebook": src}, "t")
    w = s.watches[0]
    assert w.bad_runs == 0 and not w.warned and s.problems == []
    src.results[1] = SourceError("x")
    for n in range(3):
        run_once(s, tg, {"facebook": src}, "t")
    assert len([m for m in tg.sent if "W1" in m]) == 2


def test_alerted_listings_marked_seen_even_if_send_fails():
    class Flaky(FakeTelegram):
        def send_alert(self, lst, watch):
            if lst.id == "b":
                raise requests.RequestException("down")
            super().send_alert(lst, watch)

    s = state_with(watch())
    src = FakeSource({1: [listing("a"), listing("b")]})
    with pytest.raises(requests.RequestException):
        run_once(s, Flaky(), {"facebook": src}, "t")
    assert "a" in s.seen["1"] and "b" not in s.seen["1"]


REASON = "Facebook login failed. Check the FB_EMAIL and FB_PASSWORD secrets."


def test_login_error_pauses_logins_and_tells_user_once():
    s = state_with(watch(1), watch(2), watch(3))
    tg = FakeTelegram()
    src = FakeSource({1: [listing("a")], 2: LoginError(REASON), 3: [listing("c")]})
    run_once(s, tg, {"facebook": src}, "t")
    assert src.allow_login_seen == [True, True]
    assert src.fetched == [1, 2]  # stops checking the remaining watches
    assert s.login_blocked == REASON
    assert len(tg.sent) == 1
    msg = tg.sent[0]
    assert REASON in msg and "paused Facebook logins" in msg and "/login" in msg
    assert s.watches[1].bad_runs == 0  # the login pause is the warning, not a bad run
    assert any("paused" in p and REASON in p for p in s.problems)


def test_while_logins_paused_no_messages_no_bad_runs_no_login_attempts():
    s = state_with(watch(1), watch(2), login_blocked=REASON)
    tg = FakeTelegram()
    src = FakeSource({1: LoginError("paused"), 2: [listing("b")]})
    for n in range(4):
        run_once(s, tg, {"facebook": src}, f"t{n}")
    assert tg.sent == []
    assert src.allow_login_seen == [False] * 8
    assert s.watches[0].bad_runs == 0 and not s.watches[0].warned
    assert tg.alerts == [("b", 2)]  # a still-working saved session keeps alerts coming
    assert s.login_blocked == REASON  # only /login clears it
    assert len(s.problems) == 1 and REASON in s.problems[0]


def test_login_pause_keeps_other_watch_warnings_in_status():
    s = state_with(watch(1, bad_runs=3, warned=True), watch(2), login_blocked=REASON,
                   problems=["W1: found nothing"])
    src = FakeSource({1: LoginError("paused"), 2: [listing("b")]})
    run_once(s, FakeTelegram(), {"facebook": src}, "t")
    assert "W1: found nothing" in s.problems


def test_login_command_resumes_logins_same_run():
    s = state_with(watch(1), login_blocked=REASON, problems=[f"Facebook logins are paused: {REASON}"])
    tg = FakeTelegram([update(1, "/login")])
    src = FakeSource({1: [listing("a")]})
    run_once(s, tg, {"facebook": src}, "t")
    assert s.login_blocked is None
    assert src.allow_login_seen == [True]
    assert s.problems == []
    assert "try logging into Facebook again" in tg.sent[0]


def test_last_run_set():
    s = State()
    run_once(s, FakeTelegram(), {"facebook": FakeSource()}, "2026-01-01T00:00:00Z")
    assert s.last_run == "2026-01-01T00:00:00Z"


class FakeFB:
    name = "facebook"
    instances = []

    def __init__(self, **kw):
        self.kw = kw
        FakeFB.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def fetch(self, watch):
        return []


def patch_main(monkeypatch, tg_cls):
    monkeypatch.setattr(main_mod, "Telegram", tg_cls)
    monkeypatch.setattr(main_mod, "FacebookSource", FakeFB)
    monkeypatch.setenv("TELEGRAM_TOKEN", "SECRET-TOKEN")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    FakeFB.instances.clear()


def test_main_missing_env_returns_1_without_browser(monkeypatch, capsys, tmp_path):
    patch_main(monkeypatch, FakeTelegram)
    monkeypatch.delenv("TELEGRAM_TOKEN")
    assert main_mod.main(["--state", str(tmp_path / "s.json")]) == 1
    assert "TELEGRAM_TOKEN" in capsys.readouterr().err
    assert FakeFB.instances == []


def test_main_saves_state(monkeypatch, tmp_path):
    patch_main(monkeypatch, lambda token, chat_id: FakeTelegram([update(1, "/help")]))
    path = tmp_path / "sub" / "s.json"
    assert main_mod.main(["--state", str(path), "--session", "sess.json"]) == 0
    st = load_state(path)
    assert st.tg_offset == 2 and st.last_run
    assert str(FakeFB.instances[0].kw["session_path"]) == "sess.json"


def test_main_telegram_failure_returns_1_and_still_saves(monkeypatch, tmp_path, capsys):
    class Down(FakeTelegram):
        def get_updates(self, offset):
            raise requests.RequestException("connection failed")

    patch_main(monkeypatch, lambda token, chat_id: Down())
    path = tmp_path / "s.json"
    assert main_mod.main(["--state", str(path)]) == 1
    err = capsys.readouterr().err
    assert "SECRET-TOKEN" not in err and "Traceback" not in err
    assert len(err.strip().splitlines()) == 1
    assert path.exists()


def test_main_strips_whitespace_from_secrets_but_not_password(monkeypatch, tmp_path):
    made = []

    def tg_factory(token, chat_id):
        made.append((token, chat_id))
        return FakeTelegram()

    patch_main(monkeypatch, tg_factory)
    monkeypatch.setenv("TELEGRAM_TOKEN", "  SECRET-TOKEN\n")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", " 42 \n")
    monkeypatch.setenv("FB_EMAIL", " spare@example.com\n")
    monkeypatch.setenv("FB_PASSWORD", " pass word ")
    assert main_mod.main(["--state", str(tmp_path / "s.json")]) == 0
    assert made == [("SECRET-TOKEN", "42")]
    assert FakeFB.instances[0].kw["email"] == "spare@example.com"
    assert FakeFB.instances[0].kw["password"] == " pass word "


def test_main_whitespace_only_token_counts_as_missing(monkeypatch, tmp_path, capsys):
    patch_main(monkeypatch, FakeTelegram)
    monkeypatch.setenv("TELEGRAM_TOKEN", " \n")
    assert main_mod.main(["--state", str(tmp_path / "s.json")]) == 1
    assert "TELEGRAM_TOKEN" in capsys.readouterr().err
    assert FakeFB.instances == []
