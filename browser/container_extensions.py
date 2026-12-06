"""Extensions in containers, when you choose so (off by default).

Manage containers… → Run extensions in container tabs too (config.json's
container_extensions; steed:config lists it). Firefox runs one copy of each
extension across its containers; Steed can't: each container is an engine
profile of its own (browser/containers.py), and Qt WebEngine keeps an
extension, its background and its data per engine profile. So a container in
use gets its own copy of each extension switched on in its profile, loaded
from the profile's installed copy (Qt's loadExtension: nothing copied,
nothing kept in the container's folder):

- Its own settings and sign-ins, kept in the container (a password manager is
  signed in to separately, in its popup from a tab in that container).
- Its own background in memory, for each container in use.
- Content scripts, its background, chrome.storage and the engine's own APIs
  (alarms, declarativeNetRequest's lists, i18n, runtime, tabs, webRequest).
  Steed's stand-ins that go through the profile's bridge pages (page menus,
  badges, scripting, offscreen documents, notifications, bookmarks, history,
  opening tabs) answer the profile's own copy only.

The crash risk: Qt WebEngine 6.11 crashes when an engine profile goes while an
extension's background is still starting (the Bitwarden crash, November 2026;
browser/extensions.py waits for the profile's own). A container's copies are
watched the same way (Extensions.watch_start with the container's engine):
Steed waits for them before it closes, and a container's engine profile isn't
let go (Containers.unload: deleting the container, a profile deleted or
renamed) while one is starting. A copy is let go of before the profile's
extension is removed or installed again (its files go).

The setting, and an extension switched on, off, added or removed in the
profile, reach containers in use at once; a tab already open picks a newly
loaded copy's scripts up when it loads again.
"""

from PyQt6 import sip

SETTING = "container_extensions"


def wanted(config) -> bool:
    return bool(config.get(SETTING, False))


def settle_name(profile, key) -> str:
    """What a container's copies are watched under (Extensions.settling)."""
    return f"{profile}/container/{key}"


def attach(registry, profile, key, engine):
    """A container's engine profile was just made: load its profile's
    extensions into it, if you chose so, and keep them in step."""
    manager = engine.extensionManager()
    if manager is None:
        return
    manager.loadFinished.connect(
        lambda info: _loaded(registry, profile, key, engine, info)
    )
    manager.unloadFinished.connect(
        lambda _info: (
            sip.isdeleted(engine) or sync_engine(registry, profile, key, engine)
        )
    )
    sync_engine(registry, profile, key, engine)


def sync(registry, profile=None, changed=False):
    """Every container in use (of profile) loads or lets go of copies to
    match the setting and its profile's switched-on extensions. changed:
    the profile's extensions changed (an extension being removed or
    installed again has gone, or is back)."""
    if changed:
        _going(registry).difference_update(
            {pair for pair in _going(registry) if pair[0] == profile}
        )
    for (name, key), engine in list(registry.containers.engines.items()):
        if profile in (None, name) and not sip.isdeleted(engine):
            sync_engine(registry, name, key, engine)


def _going(registry) -> set:
    """(profile, extension id) being removed or installed again: not loaded
    into containers meanwhile (its files are going)."""
    if not hasattr(registry, "steed_extensions_going"):
        registry.steed_extensions_going = set()
    return registry.steed_extensions_going


def _profile_entries(registry, profile):
    extensions = registry.extensions
    return extensions.installed(profile) if extensions.available(profile) else []


def copies(registry, profile, engine) -> dict:
    """{extension id: path} of the profile's extensions loaded in a
    container's engine (Chromium's own, such as its PDF viewer, left out)."""
    manager = engine.extensionManager()
    ours = {entry["id"] for entry in _profile_entries(registry, profile)}
    return {
        info.id(): info.path()
        for info in (manager.extensions() if manager else [])
        if info.id() in ours and info.isLoaded()
    }


def sync_engine(registry, profile, key, engine):
    manager = engine.extensionManager()
    if manager is None:
        return
    entries = _profile_entries(registry, profile)
    going = _going(registry)
    want = (
        {
            entry["id"]: entry["path"]
            for entry in entries
            if entry["enabled"] and (profile, entry["id"]) not in going
        }
        if wanted(registry.config)
        else {}
    )
    loaded = copies(registry, profile, engine)
    for extension_id, path in loaded.items():
        if want.get(extension_id) != path:
            _unload(registry, engine, extension_id)
    pending = getattr(engine, "steed_loading", set())
    for extension_id, path in want.items():
        # Loaded once the one going has gone (unloadFinished syncs again).
        if extension_id not in loaded and extension_id not in pending:
            pending.add(extension_id)
            manager.loadExtension(path)
    engine.steed_loading = pending


def _unload(registry, engine, extension_id):
    """Let go of a container's copy (not while it is starting: Qt WebEngine
    could crash; it is let go of once it has started, at the next sync)."""
    if registry.extensions.starting(engine):
        return
    manager = engine.extensionManager()
    for info in manager.extensions():
        if info.id() == extension_id and info.isLoaded():
            manager.unloadExtension(info)


def _loaded(registry, profile, key, engine, info):
    """A copy loaded in a container: switch it on and watch it start. info
    is valid only during this call."""
    if sip.isdeleted(engine):
        return
    getattr(engine, "steed_loading", set()).discard(info.id())
    if info.error() or not info.isLoaded():
        return
    entries = {e["id"]: e for e in _profile_entries(registry, profile)}
    entry = entries.get(info.id())
    if not wanted(registry.config) or entry is None or not entry["enabled"]:
        sync_engine(registry, profile, key, engine)
        return
    if not info.isEnabled():
        engine.extensionManager().setExtensionEnabled(info, True)
    registry.extensions.watch_start(settle_name(profile, key), info.id(), engine)


def before_uninstall(registry, profile, extension_id):
    """The profile's extension is about to be removed or installed again
    (its files go): its containers' copies go first, and none is loaded
    until it has (sync with changed)."""
    _going(registry).add((profile, extension_id))
    for (name, _key), engine in list(registry.containers.engines.items()):
        if name == profile and not sip.isdeleted(engine):
            manager = engine.extensionManager()
            for info in manager.extensions() if manager else []:
                if info.id() == extension_id and info.isLoaded():
                    manager.unloadExtension(info)


def engine_for(registry, profile, key, extension_id):
    """The engine profile of container key's copy of an extension (for its
    toolbar popup from a tab in that container), or None."""
    engine = registry.containers.engines.get((profile, key)) if key else None
    if engine is None or sip.isdeleted(engine):
        return None
    return engine if extension_id in copies(registry, profile, engine) else None
