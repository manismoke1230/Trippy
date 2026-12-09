from typing import Protocol

from bot.models import Listing, Watch


class SourceError(Exception):
    """A site could not be read; the message is shown to the user as-is."""


class Source(Protocol):
    name: str

    def fetch(self, watch: Watch) -> list[Listing]:
        """Return the listings on the watch's page; raise SourceError on login wall/block."""
        ...
