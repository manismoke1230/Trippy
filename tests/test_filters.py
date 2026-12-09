import pytest

from bot.filters import matches, parse_price
from bot.models import Listing, Watch


@pytest.mark.parametrize("text,expected", [
    ("$8,000", 8000),
    ("8000", 8000),
    ("8k", 8000),
    ("8K", 8000),
    ("$8k", 8000),
    ("8.5k", 8500),
    ("Free", 0),
    ("free", 0),
    ("$0", 0),
    ("$7,500$8,000", 7500),
    ("  $1,200  ", 1200),
    ("abc", None),
    ("", None),
    ("$ 8,000", 8000),
    ("8 k", 8000),
    ("$1,200.50", 1200),
    ("2010 Honda Civic", None),
    ("Listed 3 days ago", None),
    ("120,000 km", None),
    ("5 kids", None),
    ("8 km", None),
    ("Brooklyn, NY", None),
    ("Freeport, TX", None),
    ("Carefree RV", None),
    # Currency prefixes Facebook shows for other countries' listings
    ("US$8,000", 8000),
    ("CA$8,500", 8500),
    ("C$900", 900),
    ("A$1,200", 1200),
    ("£1,200", 1200),
    ("€950", 950),
    ("CA$7,500CA$8,000", 7500),
    ("£7,500£8,000", 7500),
    ("8,000 USD", None),  # suffix forms are not supported
    ("ABCD$5", None),
    ("NY", None),
])
def test_parse_price(text, expected):
    assert parse_price(text) == expected


def listing(title="Honda Civic 2010", price=5000):
    return Listing("1", title, price, "Town", "http://x", None, "facebook")


def test_exclude_word_case_insensitive():
    assert not matches(listing("Honda CIVIC salvage"), Watch(1, "w", "u", exclude=["Salvage"]))


def test_must_missing():
    assert not matches(listing(), Watch(1, "w", "u", must=["civic", "manual"]))


def test_must_all_present():
    assert matches(listing(), Watch(1, "w", "u", must=["CIVIC", "honda"]))


def test_price_above_max():
    assert not matches(listing(price=9000), Watch(1, "w", "u", max_price=8000))


def test_price_below_min():
    assert not matches(listing(price=500), Watch(1, "w", "u", min_price=1000))


def test_price_in_range_and_boundaries():
    w = Watch(1, "w", "u", min_price=1000, max_price=8000)
    assert matches(listing(price=1000), w)
    assert matches(listing(price=8000), w)


def test_unknown_price_passes():
    assert matches(listing(price=None), Watch(1, "w", "u", min_price=100, max_price=8000))


def test_free_listing_below_min():
    assert not matches(listing(price=0), Watch(1, "w", "u", min_price=100))


def test_no_filters():
    assert matches(listing(), Watch(1, "w", "u"))
