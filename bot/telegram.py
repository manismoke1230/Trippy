import requests

from bot.models import Listing, Watch

TIMEOUT = 20
MAX_MESSAGE = 4096
MAX_CAPTION = 1024


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def format_alert(listing: Listing, watch: Watch) -> str:
    price = f"${listing.price:,}" if listing.price is not None else "Price not listed"
    return "\n".join([
        f"New match: {_clip(watch.name, 100)}",
        _clip(listing.title, 300),
        price,
        _clip(listing.location, 100),
        listing.url,
    ])


def own_text(update: dict, chat_id: str) -> str | None:
    """The text of a message sent from the owner's chat, else None."""
    message = update.get("message")
    if not message or "text" not in message:
        return None
    if str(message.get("chat", {}).get("id")) != str(chat_id):
        return None
    return message["text"]


def own_messages(updates: list[dict], chat_id: str) -> list[str]:
    texts = (own_text(update, chat_id) for update in updates)
    return [text for text in texts if text is not None]


def _describe(method: str, error: requests.RequestException) -> str:
    """A one-line, token-free explanation of a failed Telegram call."""
    status = getattr(getattr(error, "response", None), "status_code", None)
    if status in (401, 404):
        hint = "the TELEGRAM_TOKEN secret is wrong; copy the token from @BotFather again"
    elif status == 400 and method != "getUpdates":
        hint = "check the TELEGRAM_CHAT_ID secret, and send your bot a message first"
    elif status is not None:
        hint = f"HTTP {status}"
    else:
        hint = type(error).__name__
    return f"Telegram {method} failed ({hint})"


class Telegram:
    def __init__(self, token: str, chat_id: str):
        self._token = token
        self.chat_id = str(chat_id)

    def _url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self._token}/{method}"

    def _request(self, call, method: str, **kwargs):
        # requests' own errors embed the URL (and thus the token); re-raise without it.
        try:
            resp = call(self._url(method), timeout=TIMEOUT, **kwargs)
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            raise requests.RequestException(_describe(method, e)) from None

    def get_updates(self, offset: int) -> list[dict]:
        resp = self._request(
            requests.get, "getUpdates", params={"offset": offset, "timeout": 0}
        )
        return resp.json().get("result", [])

    def send(self, text: str) -> None:
        self._request(
            requests.post, "sendMessage",
            data={"chat_id": self.chat_id, "text": _clip(text, MAX_MESSAGE)},
        )

    def send_alert(self, listing: Listing, watch: Watch) -> None:
        text = format_alert(listing, watch)
        if listing.image:
            try:
                self._request(
                    requests.post, "sendPhoto",
                    data={"chat_id": self.chat_id, "photo": listing.image,
                          "caption": _clip(text, MAX_CAPTION)},
                )
                return
            except requests.RequestException:
                pass
        self.send(text)
