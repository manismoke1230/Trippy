"""Site plug-ins. SOURCES: dict[str, type] maps a watch's `source` name to its class."""


def __getattr__(name):
    # Imported lazily so `python -m bot.sources.facebook` doesn't load that module twice.
    if name == "SOURCES":
        from bot.sources.facebook import FacebookSource

        return {"facebook": FacebookSource}
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
