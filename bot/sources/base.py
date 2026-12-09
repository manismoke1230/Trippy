from typing import Protocol

from bot.models import Listing, Watch


class SourceError(Exception):
    """A site could not be read; the message is shown to the user as-is."""


class LoginError(SourceError):
    """A login is needed and failed, or is not allowed right now (see Source.allow_login).

    Raised for every login problem (no credentials, security check, wrong password,
    still walled after logging in, logins paused). The run then pauses logins until
    the user sends /login, so a refused password is not re-submitted every run.
    """


class Source(Protocol):
    name: str
    # False: never submit a login form; raise LoginError if the site wants one.
    # Sites without logins ignore it.
    allow_login: bool

    def fetch(self, watch: Watch) -> list[Listing]:
        """Return the listings on the watch's page.

        Raise LoginError for login problems and SourceError for anything else
        (blocked, timeout, unreadable page).

        May canonicalise watch.url, e.g. replace a share link with the search page
        it opened; the caller saves the change with the rest of the state.
        """
        ...
