from dataclasses import dataclass, field


@dataclass
class Listing:
    id: str
    title: str
    price: int | None
    location: str
    url: str
    image: str | None
    source: str
    extra: dict = field(default_factory=dict)


@dataclass
class Watch:
    id: int
    name: str
    url: str
    source: str = "facebook"
    exclude: list[str] = field(default_factory=list)
    must: list[str] = field(default_factory=list)
    min_price: int | None = None
    max_price: int | None = None
    paused: bool = False
    primed: bool = False
    bad_runs: int = 0
    warned: bool = False
