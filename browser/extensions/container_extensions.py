"""Extensions in containers, when you choose so (off by default).

Manage containers… → Run extensions in container tabs too (config.json's
container_extensions; steed:config lists it). Firefox runs one copy of each
extension across its containers; Steed can't: each container is an engine
profile of its own (browser/profiles/containers.py), and Qt WebEngine keeps an
extension, its background and its data per engine profile. So a container in
use gets its own copy of each extension switched on in its profile (and of
each it brings in from your other profiles: browser/extensions/extensions_from.py), loaded
from the installed copy (Qt's loadExtension: nothing copied,
nothing kept in the container's folder; browser/extensions/extension_copies.py keeps
them in step):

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
browser/extensions/extensions.py waits for the profile's own). A container's copies are
watched the same way (Extensions.watch_start with the container's engine):
Steed waits for them before it closes, and a container's engine profile isn't
let go (Containers.unload: deleting the container, a profile deleted or
renamed) while one is starting. A copy is let go of before the profile's
extension is removed or installed again (its files go).

The setting, and an extension switched on, off, added or removed in the
profile, reach containers in use at once; a tab already open picks a newly
loaded copy's scripts up when it loads again. A container's first tab (its
engine profile just made, its copies asked to load) waits for them before it
loads its page, so their content scripts reach it (extension_copies.when_loaded:
3 s at most); a container with nothing to load doesn't wait.
"""

from browser.extensions import extension_copies

SETTING = "container_extensions"


def wanted(config) -> bool:
    return bool(config.get(SETTING, False))


def settle_name(profile, key) -> str:
    """What a container's copies are watched under (Extensions.settling)."""
    return f"{profile}/container/{key}"


def attach(registry, profile, key, engine):
    """A container's engine profile was just made: load its profile's
    extensions into it, if you chose so, and keep them in step."""
    extension_copies.keep(
        registry,
        engine,
        lambda: want(registry, profile),
        settle_name(profile, key),
        owner=profile,
    )


def want(registry, profile) -> dict:
    """What a container of profile runs: {extension id: (path, the profile
    it is from)}, if you chose so: the profile's switched-on extensions, and
    those it brings in from your other profiles (extensions_from.py)."""
    if not wanted(registry.config):
        return {}
    extensions = registry.extensions
    going = extension_copies.going(registry)
    entries = extensions.installed(profile) if extensions.available(profile) else []
    found = {
        entry["id"]: (entry["path"], profile)
        for entry in entries
        if entry["enabled"] and (profile, entry["id"]) not in going
    }
    from browser.extensions import extensions_from

    for extension_id, item in extensions_from.wanted(registry, profile).items():
        found.setdefault(extension_id, (item["path"], item["profile"]))
    return found


def sync(registry):
    """Every container in use (and every place extensions are brought into)
    loads or lets go of copies to match the setting and the extensions
    switched on."""
    extension_copies.sync(registry)


def copies(registry, profile, engine) -> dict:
    """{extension id: path} of the extensions loaded in a container's
    engine (Chromium's own, such as its PDF viewer, left out)."""
    return extension_copies.held(engine)


def engine_for(registry, profile, key, extension_id):
    """The engine profile of container key's copy of an extension (for its
    toolbar popup from a tab in that container), or None."""
    engine = registry.containers.engines.get((profile, key)) if key else None
    if not extension_copies.alive(engine):
        return None
    return engine if extension_id in extension_copies.held(engine) else None
