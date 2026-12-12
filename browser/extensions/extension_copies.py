"""Copies of extensions loaded in other engine profiles than their own, kept
in step: a container's (browser/extensions/container_extensions.py) and a profile's
brought in from your other profiles (browser/extensions/extensions_from.py).

Qt WebEngine keeps an extension, its background and its data per engine
profile, so each such place loads its own copy from the installed one (Qt's
loadExtension: nothing copied), with its own settings and data there.

The crash risk: Qt WebEngine 6.11 crashes when an engine profile goes while
an extension's background is still starting (the Bitwarden crash, November
2026; browser/extensions/extensions.py waits for a profile's own). Copies are watched
the same way (Extensions.watch_start with their engine): Steed waits for
them before it closes, and no engine profile holding one still loading or
starting goes, nor does the profile it is from (busy). A copy is let go of before its extension's files go
(removed or installed again in its profile: before_uninstall, or the
profile renamed or deleted: release), and is loaded again once they are
back.
"""

from PyQt6 import sip
from PyQt6.QtCore import QTimer

# A page opening in an engine profile whose copies are still loading waits for
# them (when_loaded) this long at most: a copy that never says it loaded.
LOAD_WAIT_MS = 3000
# Pages no extension's content scripts reach, which never wait for copies:
# blank ones and Steed's own.
UNREACHED_SCHEMES = ("about", "steed")


def going(registry) -> set:
    """(profile, extension id) being removed or installed again there: no
    copy of it is loaded meanwhile (its files are going)."""
    if not hasattr(registry, "steed_extensions_going"):
        registry.steed_extensions_going = set()
    return registry.steed_extensions_going


def engines(registry) -> list:
    """The engine profiles whose copies are kept, those still there."""
    kept = [e for e in getattr(registry, "steed_copy_engines", []) if alive(e)]
    registry.steed_copy_engines = kept
    return list(kept)


def alive(engine) -> bool:
    return engine is not None and not sip.isdeleted(engine)


def keep(registry, engine, want, settle, *, owner, changed=None, before_unload=None):
    """Keep engine's copies as want() says: {extension id: (its installed
    path, the profile it is from)}. settle: what they are watched under
    while they start (Extensions.settling); owner: the profile whose engine
    profile it is (its own, or one of its containers'). changed(): after a
    copy was loaded or let go of; before_unload(id): just before one is let
    go of (its bridge page goes first)."""
    manager = engine.extensionManager()
    if manager is None:
        return
    engine.steed_copies = {
        "want": want,
        "settle": settle,
        "owner": owner,
        "changed": changed,
        "before_unload": before_unload,
    }
    engine.steed_loading = {}  # path asked to load -> extension id
    engine.steed_copied = set()  # ids of the copies it loaded
    engine.steed_from = {}  # extension id -> the profile it is from
    registry.steed_copy_engines = [*engines(registry), engine]
    manager.loadFinished.connect(lambda info: _loaded(registry, engine, info))
    manager.unloadFinished.connect(lambda _info: _unloaded(registry, engine))
    sync_engine(registry, engine)


def loading(engine) -> bool:
    """Whether copies asked to load into engine haven't loaded yet."""
    return alive(engine) and bool(getattr(engine, "steed_loading", None))


def reaches(url) -> bool:
    """Whether copies' content scripts can reach a page at url (a QUrl), so
    it is worth waiting for them (not about: or Steed's own pages)."""
    return url.scheme() not in UNREACHED_SCHEMES


def when_loaded(engine, then, wait_ms=LOAD_WAIT_MS) -> bool:
    """Call then() once the copies loading into engine have loaded (switched
    on, so their content scripts apply), or failed to, or after wait_ms at
    most; False, and then() not called, when none is loading."""
    if not loading(engine):
        return False
    done = []

    def once():
        if not done:
            done.append(True)
            then()

    engine.steed_waiting = [*getattr(engine, "steed_waiting", []), once]
    QTimer.singleShot(wait_ms, once)
    return True


def _all_loaded(engine):
    """Those waiting for engine's copies go on once none is loading."""
    if not alive(engine) or getattr(engine, "steed_loading", None):
        return
    waiting, engine.steed_waiting = getattr(engine, "steed_waiting", []), []
    for then in waiting:
        then()


def held(engine) -> dict:
    """{extension id: path} of the copies loaded in engine (its own
    installed ones, and Chromium's, such as its PDF viewer, left out)."""
    if not alive(engine):
        return {}
    manager = engine.extensionManager()
    ours = getattr(engine, "steed_copied", set())
    return {
        info.id(): info.path()
        for info in (manager.extensions() if manager else [])
        if info.id() in ours and info.isLoaded() and not info.isInstalled()
    }


def sync(registry):
    """Every kept engine loads or lets go of copies to match what it wants."""
    for engine in engines(registry):
        sync_engine(registry, engine)


def sync_engine(registry, engine):
    keeper = getattr(engine, "steed_copies", None) if alive(engine) else None
    manager = (
        engine.extensionManager() if keeper and not keeper.get("retired") else None
    )
    if manager is None:
        return
    want = keeper["want"]()
    loaded = held(engine)
    for extension_id, path in loaded.items():
        if want.get(extension_id, ("",))[0] != path:
            _unload(registry, engine, extension_id)
    pending = engine.steed_loading
    for extension_id, (path, source) in want.items():
        # Loaded once the one going has gone (unloadFinished syncs again).
        if extension_id not in loaded and extension_id not in pending.values():
            pending[path] = extension_id
            engine.steed_from[extension_id] = source
            manager.loadExtension(path)


def _unload(registry, engine, extension_id):
    """Let go of a copy (not while one is starting in engine: Qt WebEngine
    could crash; it is let go of once started, at the next sync)."""
    if registry.extensions.starting(engine):
        return
    _let_go(engine, extension_id)


def _let_go(engine, extension_id):
    before = engine.steed_copies.get("before_unload")
    if before is not None:
        before(extension_id)
    manager = engine.extensionManager()
    for info in manager.extensions():
        if info.id() == extension_id and info.isLoaded() and not info.isInstalled():
            manager.unloadExtension(info)


def _loaded(registry, engine, info):
    """A copy loaded: switch it on and watch it start, then let those waiting
    for engine's copies go on once none is still loading. info is valid only
    during this call."""
    try:
        _switch_on(registry, engine, info)
    finally:
        _all_loaded(engine)


def _switch_on(registry, engine, info):
    if not alive(engine):
        return
    loading = engine.steed_loading
    for path in [
        p for p, i in loading.items() if p == info.path() or (i and i == info.id())
    ]:
        del loading[path]
    keeper = engine.steed_copies
    if info.error() or not info.isLoaded() or info.isInstalled():
        return
    engine.steed_copied.add(info.id())
    if keeper.get("retired"):
        return  # Its engine profile is going: left switched off, so idle.
    wanted = keeper["want"]().get(info.id())
    if wanted is None or wanted[0] != info.path():
        sync_engine(registry, engine)
        return
    if not info.isEnabled():
        engine.extensionManager().setExtensionEnabled(info, True)
    registry.extensions.watch_start(keeper["settle"], info.id(), engine)
    if keeper.get("changed") is not None:
        keeper["changed"]()


def _unloaded(registry, engine):
    if not alive(engine) or engine.steed_copies.get("retired"):
        return
    if engine.steed_copies.get("changed") is not None:
        engine.steed_copies["changed"]()
    sync_engine(registry, engine)


def before_uninstall(registry, profile, extension_id):
    """profile's extension is about to be removed or installed again (its
    files go): every copy of it goes first, and none is loaded until its
    files have gone or are back (after_uninstall)."""
    going(registry).add((profile, extension_id))
    for engine in engines(registry):
        if engine.steed_from.get(extension_id) == profile:
            _let_go(engine, extension_id)


def after_uninstall(registry, profile, extension_id):
    """profile's extension has gone (removed) or is back (installed again)."""
    going(registry).discard((profile, extension_id))


def starting(registry, engine) -> set:
    """Ids of the copies still loading or starting in engine: it can't go
    then (nor can the files they are loaded from)."""
    if not alive(engine):
        return set()
    found = set(getattr(engine, "steed_loading", {}).values())
    settling = registry.extensions.settling
    return found | {key[1] for key, entry in settling.items() if entry[2] is engine}


def busy(registry, profile) -> bool:
    """Whether a copy is still loading or starting in one of profile's
    engine profiles, or one from profile in any: none of them can go then
    (nor can the files it is loaded from)."""
    for engine in engines(registry):
        pending = starting(registry, engine)
        if pending and engine.steed_copies["owner"] == profile:
            return True
        if any(engine.steed_from.get(i) == profile for i in pending):
            return True
    return False


def retire(registry, engine):
    """engine is going (the private profile forgotten, Steed quitting):
    nothing more is loaded into it or let go of, and a copy still loading
    stays switched off. It goes once starting() is empty."""
    keeper = getattr(engine, "steed_copies", None) if alive(engine) else None
    if keeper is not None:
        # Still let go of before an extension's files go, until it has gone.
        keeper["retired"] = True


def release(registry, profile):
    """Before profile's files move (renamed, or deleted): the copies of its
    extensions elsewhere go (its own engine profiles go anyway)."""
    for engine in engines(registry):
        if engine.steed_copies["owner"] == profile:
            continue
        for extension_id in held(engine):
            if engine.steed_from.get(extension_id) == profile:
                _let_go(engine, extension_id)
