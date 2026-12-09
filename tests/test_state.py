from bot.models import Watch
from bot.state import State, load_state, mark_seen, save_state


def test_load_missing_returns_empty(tmp_path):
    assert load_state(tmp_path / "x.json").watches == []


def test_roundtrip(tmp_path):
    s = State(
        watches=[Watch(id=1, name="bike", url="http://u", exclude=["broken"], max_price=100)],
        seen={"1": ["a", "b"]},
        tg_offset=7,
        next_id=2,
        last_run="2026-01-01T00:00:00",
        problems=["p"],
    )
    path = tmp_path / "sub" / "state.json"
    save_state(s, path)
    loaded = load_state(path)
    assert loaded == s
    assert isinstance(loaded.watches[0], Watch)


def test_mark_seen_trims():
    s = State(watches=[], seen={})
    mark_seen(s, 1, [str(i) for i in range(3005)])
    assert len(s.seen["1"]) == 3000
    assert s.seen["1"][-1] == "3004"


def test_mark_seen_dedupes():
    s = State(watches=[], seen={})
    mark_seen(s, 1, ["a", "b"])
    mark_seen(s, 1, ["b", "c", "c"])
    assert s.seen["1"] == ["a", "b", "c"]
