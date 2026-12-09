import re

from bot.models import Listing, Watch

_PRICE_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(k)?", re.IGNORECASE)


def parse_price(text: str) -> int | None:
    """Parse '$8,000', '8k', '8.5k', '8000', 'Free' into whole dollars.

    Only the first price is used if several are present. Returns None if
    no price can be found.
    """
    m = _PRICE_RE.search(text)
    if m:
        value = float(m.group(1).replace(",", ""))
        if m.group(2):
            value *= 1000
        return round(value)
    if "free" in text.lower():
        return 0
    return None


def matches(listing: Listing, watch: Watch) -> bool:
    title = listing.title.lower()
    if any(w.lower() in title for w in watch.exclude):
        return False
    if not all(w.lower() in title for w in watch.must):
        return False
    if listing.price is not None:
        if watch.min_price is not None and listing.price < watch.min_price:
            return False
        if watch.max_price is not None and listing.price > watch.max_price:
            return False
    return True
