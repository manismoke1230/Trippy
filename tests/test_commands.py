from bot.commands import handle_command
from bot.models import Watch
from bot.state import State

MP = "https://www.facebook.com/marketplace/toronto/search?query=civic"


def make_state(n=0):
    s = State(watches=[], seen={}, tg_offset=0, next_id=1, last_run=None, problems=[])
    for _ in range(n):
        s.watches.append(Watch(id=s.next_id, name=f"W{s.next_id}", url=MP))
        s.next_id += 1
    return s


def test_add_full():
    s = make_state()
    reply = handle_command(
        f"/add {MP} name: Civic exclude: Parts, Salvage must: honda min price: $1,500 max price: 8k",
        s,
    )
    assert len(s.watches) == 1
    w = s.watches[0]
    assert w.id == 1 and s.next_id == 2
    assert w.name == "Civic"
    assert w.url == MP
    assert w.exclude == ["Parts", "Salvage"]
    assert w.must == ["honda"]
    assert w.min_price == 1500 and w.max_price == 8000
    assert w.primed is False
    assert "already listed" in reply


def test_add_default_name_and_id_increment():
    s = make_state(2)
    handle_command(f"/add {MP}", s)
    assert s.watches[-1].id == 3
    assert s.watches[-1].name == "Watch 3"
    assert s.next_id == 4


def test_add_with_bot_suffix():
    s = make_state()
    handle_command(f"/ADD@MyBot   {MP}   name: X", s)
    assert len(s.watches) == 1 and s.watches[0].name == "X"


def test_add_share_link():
    s = make_state()
    handle_command("/add https://www.facebook.com/share/abc123/", s)
    handle_command("/add https://fb.me/xyz", s)
    assert len(s.watches) == 2


def test_add_rejects_other_url():
    s = make_state()
    reply = handle_command("/add https://craigslist.org/search/cta", s)
    assert "Facebook" in reply
    assert s.watches == [] and s.next_id == 1


def test_add_rejects_facebook_non_marketplace_path():
    s = make_state()
    reply = handle_command("/add https://www.facebook.com/somepage", s)
    assert "Facebook" in reply and s.watches == []


def test_add_missing_url():
    s = make_state()
    reply = handle_command("/add", s)
    assert "/add" in reply and s.watches == []


def test_add_bad_price():
    s = make_state()
    reply = handle_command(f"/add {MP} max price: cheap", s)
    assert "price" in reply.lower()
    assert s.watches == [] and s.next_id == 1


def test_add_min_above_max():
    s = make_state()
    reply = handle_command(f"/add {MP} min price: 9000 max price: 100", s)
    assert s.watches == []
    assert "min" in reply.lower()


def test_add_unrecognised_text_after_url():
    s = make_state()
    reply = handle_command(f"/add {MP} under 5000", s)
    assert s.watches == []
    assert "/help" in reply


def test_remove_out_of_range():
    s = make_state(2)
    reply = handle_command("/remove 9", s)
    assert "9" in reply and len(s.watches) == 2


def test_remove_not_number():
    s = make_state(2)
    reply = handle_command("/remove abc", s)
    assert "number" in reply.lower() and len(s.watches) == 2


def test_remove_drops_seen():
    s = make_state(2)
    s.seen = {"1": ["a"], "2": ["b"]}
    handle_command("/remove 1", s)
    assert [w.id for w in s.watches] == [2]
    assert s.seen == {"2": ["b"]}


def test_remove_uses_list_position():
    s = make_state(3)
    s.watches.pop(0)  # ids now 2, 3
    handle_command("/remove 1", s)
    assert [w.id for w in s.watches] == [3]


def test_pause_resume():
    s = make_state(2)
    handle_command("/pause 2", s)
    assert s.watches[1].paused and not s.watches[0].paused
    handle_command("/resume 2", s)
    assert not s.watches[1].paused
    assert "7" in handle_command("/pause 7", s)


def test_list_empty():
    reply = handle_command("/list", make_state())
    assert "/add" in reply


def test_list_shows_filters_and_paused():
    s = make_state(2)
    s.watches[0].exclude = ["parts"]
    s.watches[0].must = ["honda"]
    s.watches[0].min_price = 500
    s.watches[0].max_price = 8000
    s.watches[1].paused = True
    reply = handle_command("/list", s)
    assert "1. W1" in reply and "2. W2" in reply
    assert "parts" in reply and "honda" in reply
    assert "$500" in reply and "$8,000" in reply
    assert reply.count("paused") == 1


def test_status_no_runs():
    reply = handle_command("/status", make_state())
    assert "None" not in reply
    assert "no" in reply.lower()


def test_status_shows_last_run_and_problems():
    s = make_state(1)
    s.last_run = "2026-12-09T10:00:00+00:00"
    s.problems = ["Watch 1 returned nothing"]
    reply = handle_command("/status", s)
    assert "2026-12-09" in reply
    assert "Watch 1 returned nothing" in reply


def test_help_and_unknown():
    s = make_state()
    for text in ("/help", "hello there", "/bogus", ""):
        reply = handle_command(text, s)
        for cmd in ("/add", "/list", "/remove", "/pause", "/resume", "/status", "/login", "/help"):
            assert cmd in reply
        assert "exclude:" in reply and "max price:" in reply


def test_add_rejects_single_listing_link():
    s = make_state()
    for url in ("https://www.facebook.com/marketplace/item/1234567890123456/?ref=share",
                "https://m.facebook.com/marketplace/item/1234567890123456/"):
        reply = handle_command(f"/add {url}", s)
        assert "one listing" in reply
        assert "search" in reply
    assert s.watches == [] and s.next_id == 1


def test_add_rewrites_mobile_hosts_to_desktop():
    s = make_state()
    handle_command("/add https://m.facebook.com/marketplace/toronto/search?query=civic", s)
    handle_command("/add https://web.facebook.com/share/abc123/", s)
    assert [w.url for w in s.watches] == [
        "https://www.facebook.com/marketplace/toronto/search?query=civic",
        "https://www.facebook.com/share/abc123/",
    ]


def test_login_clears_pause():
    s = make_state()
    s.login_blocked = "Facebook login failed."
    s.problems = ["Facebook logins are paused: Facebook login failed.", "W1: broken"]
    reply = handle_command("/login", s)
    assert s.login_blocked is None
    assert s.problems == ["W1: broken"]
    assert reply == "OK — I'll try logging into Facebook again on the next check."


def test_login_when_not_paused():
    s = make_state()
    reply = handle_command("/login", s)
    assert s.login_blocked is None
    assert "not paused" in reply.lower() or "nothing" in reply.lower()


def test_status_shows_login_pause():
    s = make_state()
    s.problems = ["Facebook logins are paused: Facebook login failed."]
    assert "logins are paused" in handle_command("/status", s)
