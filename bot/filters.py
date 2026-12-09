import re
from decimal import Decimal

from bot.models import Listing, Watch

_NUM = r"(\d[\d,]*(?:\.\d+)?)(?:\s*([kK])\b)?"
# Whole string must be price-shaped: "$8,000", "8k", "$ 8,000", or a repeated
# price such as "$7,500$8,000" (old and new price shown together).
_PRICE_RE = re.compile(r"\$?\s*" + _NUM + r"(?:\s*\$\s*" + _NUM + r")*")


def parse_price(text: str) -> int | None:
    """Parse '$8,000', '8k', '8.5k', '8000', 'Free' into whole dollars.

    The whole stripped text must look like a price, so lines such as
    '2010 Honda Civic' or '120,000 km' return None. If several prices are
    shown, the first is used. Cents are truncated ('$1,200.50' -> 1200).
    """
    text = text.strip()
    if text.lower() == "free":
        return 0
    m = _PRICE_RE.fullmatch(text)
    if not m:
        return None
    value = Decimal(m.group(1).replace(",", ""))
    if m.group(2):
        value *= 1000
    return int(value)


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
