import pytest
import requests

from bot.models import Listing, Watch
from bot.telegram import Telegram, format_alert, own_messages


class Resp:
    def __init__(self, data=None):
        self._data = data or {}

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


@pytest.fixture
def calls(monkeypatch):
    rec = {"get": [], "post": [], "fail_photo": False, "fail_message": False}

    def fake_get(url, **kw):
        rec["get"].append((url, kw))
        return Resp({"ok": True, "result": [{"update_id": 5}]})

    def fake_post(url, **kw):
        rec["post"].append((url, kw))
        if rec["fail_photo"] and url.endswith("/sendPhoto"):
            raise requests.ConnectionError("boom")
        if rec["fail_message"] and url.endswith("/sendMessage"):
            raise requests.ConnectionError("down")
        return Resp()

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(requests, "post", fake_post)
    return rec


def listing(**kw):
    d = dict(id="1", title="Nice Bike", price=8000, location="Austin, TX",
             url="https://fb.com/item/1", image="https://img/1.jpg", source="facebook")
    d.update(kw)
    return Listing(**d)


WATCH = Watch(id=1, name="Bikes", url="u")


def test_own_messages_filters_other_chats():
    updates = [
        {"update_id": 1, "message": {"chat": {"id": 42}, "text": "/list"}},
        {"update_id": 2, "message": {"chat": {"id": 99}, "text": "evil"}},
        {"update_id": 3, "edited_message": {"chat": {"id": 42}, "text": "x"}},
        {"update_id": 4, "message": {"chat": {"id": 42}, "sticker": {}}},
        {"update_id": 5, "channel_post": {"chat": {"id": 42}, "text": "y"}},
    ]
    assert own_messages(updates, "42") == ["/list"]


def test_format_alert_contents():
    text = format_alert(listing(), WATCH)
    for part in ("Bikes", "Nice Bike", "$8,000", "Austin, TX", "https://fb.com/item/1"):
        assert part in text


def test_format_alert_no_price():
    assert "Price not listed" in format_alert(listing(price=None), WATCH)


def test_format_alert_truncates_long_title():
    text = format_alert(listing(title="x" * 5000), WATCH)
    assert len(text) <= 1024
    assert "https://fb.com/item/1" in text


def test_send_alert_falls_back_when_photo_fails(calls):
    calls["fail_photo"] = True
    Telegram("TOK", "42").send_alert(listing(), WATCH)
    urls = [u for u, _ in calls["post"]]
    assert urls[0].endswith("/sendPhoto") and urls[-1].endswith("/sendMessage")


def test_send_alert_no_image_uses_message(calls):
    Telegram("TOK", "42").send_alert(listing(image=None), WATCH)
    assert [u.rsplit("/", 1)[1] for u, _ in calls["post"]] == ["sendMessage"]


def test_send_alert_photo_success(calls):
    Telegram("TOK", "42").send_alert(listing(), WATCH)
    url, kw = calls["post"][0]
    assert url.endswith("/sendPhoto")
    assert kw["data"]["chat_id"] == "42" and "Nice Bike" in kw["data"]["caption"]
    assert kw["timeout"] == 20 and len(calls["post"]) == 1


def test_send_raises_when_telegram_down(calls):
    calls["fail_message"] = True
    with pytest.raises(requests.RequestException):
        Telegram("TOK", "42").send("hi")
    with pytest.raises(requests.RequestException):
        Telegram("TOK", "42").send_alert(listing(image=None), WATCH)


def test_send_truncates_to_message_limit(calls):
    Telegram("TOK", "42").send("y" * 9000)
    assert len(calls["post"][0][1]["data"]["text"]) <= 4096


def test_get_updates(calls):
    tg = Telegram("TOK", "42")
    assert tg.chat_id == "42"
    assert tg.get_updates(7) == [{"update_id": 5}]
    url, kw = calls["get"][0]
    assert "getUpdates" in url
    assert kw["params"] == {"offset": 7, "timeout": 0} and kw["timeout"] == 20


class _Resp:
    def __init__(self, status):
        self.status_code = status

    def raise_for_status(self):
        raise requests.HTTPError(f"{self.status_code} for url https://api.telegram.org/bot123:SECRETxyz/x",
                                 response=self)


@pytest.mark.parametrize("status,expected", [
    (401, "TELEGRAM_TOKEN secret is wrong"),
    (404, "TELEGRAM_TOKEN secret is wrong"),
    (500, "HTTP 500"),
])
def test_http_errors_explain_cause_without_token(monkeypatch, status, expected):
    monkeypatch.setattr(requests, "get", lambda url, **kw: _Resp(status))
    with pytest.raises(requests.RequestException) as e:
        Telegram("123:SECRETxyz", "1").get_updates(0)
    assert expected in str(e.value)
    assert "SECRETxyz" not in str(e.value)


def test_bad_chat_id_explained(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda url, **kw: _Resp(400))
    with pytest.raises(requests.RequestException) as e:
        Telegram("123:SECRETxyz", "1").send("hi")
    assert "TELEGRAM_CHAT_ID" in str(e.value)
    assert "SECRETxyz" not in str(e.value)
