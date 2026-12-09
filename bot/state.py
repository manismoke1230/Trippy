import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from bot.models import Watch

MAX_SEEN = 3000


@dataclass
class State:
    watches: list[Watch] = field(default_factory=list)
    seen: dict[str, list[str]] = field(default_factory=dict)
    tg_offset: int = 0
    next_id: int = 1
    last_run: str | None = None
    problems: list[str] = field(default_factory=list)
    # Why Facebook logins are paused (a user-facing message, never a secret); None = allowed.
    login_blocked: str | None = None


def _known(cls, data: dict) -> dict:
    """Keep only keys the dataclass has; missing ones fall back to its defaults."""
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in names}


def load_state(path: Path) -> State:
    path = Path(path)
    if not path.exists():
        return State()
    data = _known(State, json.loads(path.read_text()))
    data["watches"] = [Watch(**_known(Watch, w)) for w in data.get("watches", [])]
    return State(**data)


def save_state(state: State, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(state), indent=2))


def mark_seen(state: State, watch_id: int, ids: list[str]) -> None:
    key = str(watch_id)
    merged = list(state.seen.get(key, []))
    present = set(merged)
    for i in ids:
        if i not in present:
            merged.append(i)
            present.add(i)
    state.seen[key] = merged[-MAX_SEEN:]
