"""Extensions from your other profiles, when you choose so (off by default).

A profile's Manage extensions has **Bring in extensions from your
profiles…**: your other profiles' extensions, a switch each, so your Global
profile's uBlock can run in Work too. config.json's extensions_from keeps
the choices ({profile: [{"profile": the one it is from, "id": extension
id}]}, empty by default; steed:config lists it).

Each one brought in is its own copy, loaded from the other profile's
installed copy (Qt's loadExtension: nothing copied), with its own settings
and data in this profile: a password manager is signed in to separately. It
is listed with the profile's own (Manage extensions, the puzzle menu, "from
Global"), its popup and toolbar button work as theirs do, and Steed's
stand-ins through the profile's bridge pages answer it as they do them (page
menus, badges, scripting, offscreen documents, bookmarks, history, opening
tabs, network rules: Extensions.listed).

Kept in step (browser/extensions/extension_copies.py, as containers' copies are):
switched off, updated or removed in its own profile, it follows here at once
(let go of before its files go); removed there, the choice goes too. One the
profile has installed itself wins over a copy of the same id (its switch
says "already here"). Copies are watched while their background starts:
Steed waits for them before it closes.

attach(registry, name, engine) takes any engine profile and the name its
choices are kept under: a profile's own (ProfileRegistry.create), and the
private profile's (":private": Settings → Privacy & security → Private
browsing → Private profile: Bring in extensions from your profiles…), whose copies keep
their data, and Steed's state for them, in its folder in memory; going()
before it goes. Incognito windows never run any. A tab opening while the
copies of a just-made engine profile load waits for them (BrowserTab.load_pending,
extension_copies.when_loaded: 3 s at most), so they reach its first page.
"""

import base64
import json
import re

from browser.extensions import extension_copies
from browser.incognito import SEARCH_NAME, is_private

SETTING = "extensions_from"
# Where Qt WebEngine installs a profile's extensions, in its storage folder.
INSTALLED = "Extensions"
_ID = re.compile(r"^[a-p]{32}$")


def settle_name(name) -> str:
    """What the copies brought into a profile are watched under."""
    return f"{name}/from"


# ---------- The choices ----------


def choices(config) -> dict:
    """{profile: [(the profile it is from, extension id)]}, in the order
    chosen (what config.json holds, cleaned)."""
    raw = config.get(SETTING, {})
    found = {}
    for target, items in raw.items() if isinstance(raw, dict) else ():
        # Incognito windows never run extensions (Qt WebEngine has none off
        # the record): only the private profile among private windows.
        if not isinstance(target, str) or not isinstance(items, list):
            continue
        if target == SEARCH_NAME:
            continue
        pairs = []
        for item in items:
            if not isinstance(item, dict):
                continue
            source, extension_id = item.get("profile"), item.get("id")
            if (
                isinstance(source, str)
                and source
                and not is_private(source)
                and source != target
                and isinstance(extension_id, str)
                and _ID.match(extension_id)
                and (source, extension_id) not in pairs
            ):
                pairs.append((source, extension_id))
        if pairs:
            found[target] = pairs
    return found


def _save(config, found):
    config.set(
        SETTING,
        {
            target: [{"profile": p, "id": i} for p, i in pairs]
            for target, pairs in found.items()
            if pairs
        },
    )


def chosen(config, name) -> list:
    """[(profile it is from, extension id)] a profile brings in."""
    return choices(config).get(name, [])


def choose(registry, name, source, extension_id, on):
    """Bring source's extension into profile name, or stop (on False)."""
    if name == SEARCH_NAME or is_private(source) or source == name:
        return
    found = choices(registry.config)
    pairs = found.setdefault(name, [])
    pair = (source, extension_id)
    if bool(on) == (pair in pairs):
        return
    if on:
        pairs.append(pair)
    else:
        pairs.remove(pair)
    _save(registry.config, found)
    if not on:
        _forget(registry, name, extension_id)
    extension_copies.sync(registry)


def renamed(registry, old, new):
    """A profile was renamed: what it brings in, and what others bring in
    from it, go along (loaded again from its new folder)."""
    found = {}
    for target, pairs in choices(registry.config).items():
        target = new if target == old else target
        found.setdefault(target, []).extend(
            (new if source == old else source, extension_id)
            for source, extension_id in pairs
        )
    _save(registry.config, found)
    extension_copies.sync(registry)


def deleted(registry, name):
    """A profile was deleted: what it brought in, and what others brought
    in from it, are no longer chosen."""
    found = {
        target: [pair for pair in pairs if pair[0] != name]
        for target, pairs in choices(registry.config).items()
        if target != name
    }
    _save(registry.config, found)
    extension_copies.sync(registry)


def _forget(registry, name, extension_id):
    """No longer brought in: what Steed kept for its copy here (pinned, its
    page menu items, scripts and network rules) goes, unless the profile
    has it installed itself."""
    extensions = registry.extensions
    if name not in extensions.profiles or extension_id in own(registry, name):
        return
    state = extensions.state(name)
    state["pinned"] = [i for i in state["pinned"] if i != extension_id]
    state["menus"].pop(extension_id, None)
    state["scripts"].pop(extension_id, None)
    extensions._write(name, state)
    extensions.bridges.rules.forget(name, extension_id)


# ---------- What a profile has, and brings in ----------


def folder(registry, name):
    """A profile's folder, or None (incognito, the private profile, one
    that is gone)."""
    from browser.utils import get_profile_path

    config = registry.config
    if name == "global":
        path = config.config_dir / "global_profile"
    elif not name or is_private(name):
        return None
    else:
        path = get_profile_path(config.profiles_dir, name)
        if not registry.storage.active(name, path):
            return None
    return path if path.is_dir() else None


def on_disk(registry, name) -> dict:
    """{extension id: {"id", "path", "enabled"}} a profile has installed, read
    from its folder: for a profile Steed hasn't opened yet this time."""
    from browser.extensions.extension_build import extension_id
    from browser.extensions.extensions import SOURCES, read_state

    where = folder(registry, name)
    if where is None:
        return {}
    try:
        manifest = registry.storage.manifest(where)
    except (OSError, ValueError):
        return {}
    suffix = manifest["identity"] if manifest and manifest["isolated"] else ""
    root = where / "storage" / suffix / INSTALLED
    enabled = set(read_state(where)["enabled"])
    found = {}
    try:
        children = sorted(root.iterdir()) if root.is_dir() else []
    except OSError:
        children = []
    for path in children:
        try:
            raw = json.loads((path / "manifest.json").read_text("utf-8-sig"))
            key = base64.b64decode(raw["key"], validate=True)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        identity = extension_id(key)
        kept = where / SOURCES / identity
        found[identity] = {
            "id": identity,
            "path": str(path),
            "enabled": identity in enabled,
            "source": str(kept if kept.is_dir() else path),
        }
    return found


_KINDS = {}  # (installed folder, its manifest's time) -> kind_of


def _resolved(text, manifest, files):
    """text with its __MSG_…__ resolved from the default locale's messages
    (as Chrome shows it); None when the message it names is missing."""
    from browser.extensions.extensions import _localized

    found = re.fullmatch(r"__MSG_(\w+)__", str(text or ""))
    if not found:
        return str(text or "")
    said = _localized(text, manifest, files)
    return None if said == found.group(1) else said


def kind_of(path) -> str:
    """What tells one extension from another across profiles when their ids
    differ: its name and description as it shows them (__MSG_…__ resolved
    from its default locale's messages), case-insensitive; "" when its name
    can't be resolved (then only the id counts).

    Ids match only for copies of one installed folder or the store's: the
    same folder added in two profiles gets an id of its own in each, so ids
    took one extension for two (round 21's second walk: two "Steed data
    test" running in Home). Its manifest's key tells no more: the id comes
    from the key (equal keys, equal ids), and Steed gives each folder it
    installs without one a key of its own, so different keys don't mean
    different extensions. The raw name doesn't do (many extensions are
    "__MSG_extName__"). Versions may differ: still the same."""
    from pathlib import Path

    from browser.extensions.extensions import _Files

    path = Path(path)
    try:
        stamp = (path / "manifest.json").stat().st_mtime_ns
    except OSError:
        return ""
    key = (str(path), stamp)
    if key not in _KINDS:
        try:
            files = _Files(path)
            manifest = json.loads(files.read("manifest.json").decode("utf-8-sig"))
            name = _resolved(manifest.get("name"), manifest, files) or ""
            about = _resolved(manifest.get("description"), manifest, files) or ""
        except (OSError, ValueError, AttributeError, TypeError):
            name = about = ""
        words = [" ".join(str(part).split()).casefold() for part in (name, about)]
        _KINDS[key] = "\n".join(words) if words[0] else ""
    return _KINDS[key]


def offered_by(registry, name) -> dict:
    """{extension id: entry} a profile has installed: Extensions' entries
    while it is open, else read from its folder."""
    extensions = registry.extensions
    if is_private(name):
        return {}  # Never a profile extensions come from.
    if name in extensions.profiles:
        return {entry["id"]: entry for entry in extensions.installed(name)}
    return on_disk(registry, name)


def own(registry, name) -> set:
    """Ids of the extensions a profile has installed itself (or is
    installing): a copy of one of those is never brought in."""
    extensions = registry.extensions
    found = set(on_disk(registry, name)) | extensions.installing(name)
    engine = _engines(registry).get(name)
    manager = engine.extensionManager() if extension_copies.alive(engine) else None
    for info in manager.extensions() if manager else []:
        if info.isInstalled():
            found.add(info.id())
    return found


def here(registry, name) -> tuple:
    """(ids, kinds) of the extensions a profile has installed itself, or is
    installing: one of those, or the same extension by kind_of, is never
    brought in (its own wins)."""
    extensions = registry.extensions
    entries = list(on_disk(registry, name).values())
    if name in extensions.profiles:
        entries += extensions.installed(name)
    kinds = {kind_of(entry["path"]) for entry in entries}
    kinds.discard("")
    return own(registry, name), kinds


def is_here(entry, found) -> bool:
    """Whether an extension of another profile is one found here (here())."""
    ids, kinds = found
    return entry["id"] in ids or kind_of(entry["path"]) in kinds


def wanted(registry, name) -> dict:
    """{extension id: {"path", "profile"}} a profile brings in now: each
    one chosen that is switched on in its own profile, isn't being removed
    or installed again there, and isn't installed here (its own wins), once
    (the same extension chosen from two profiles: the first)."""
    pairs = chosen(registry.config, name)
    if not pairs:
        return {}
    found_here = here(registry, name)
    going = extension_copies.going(registry)
    sources, found, kinds = {}, {}, set()
    for source, extension_id in pairs:
        if extension_id in found or (source, extension_id) in going:
            continue
        if source not in sources:
            sources[source] = offered_by(registry, source)
        entry = sources[source].get(extension_id)
        if entry is None or not entry["enabled"] or is_here(entry, found_here):
            continue
        kind = kind_of(entry["path"])
        if kind and kind in kinds:
            continue
        kinds.add(kind)
        found[extension_id] = {"path": entry["path"], "profile": source}
    return found


# ---------- Engine profiles ----------


def _engines(registry) -> dict:
    """name -> the engine profile copies are brought into, still there."""
    kept = {
        name: engine
        for name, engine in getattr(registry, "steed_from_engines", {}).items()
        if extension_copies.alive(engine)
    }
    registry.steed_from_engines = kept
    return kept


def attach(registry, name, engine):
    """An engine profile was just made for profile name (its own, or the
    private profile's): load what it brings in from your other profiles,
    and keep them in step."""
    _engines(registry)[name] = engine
    extensions = registry.extensions

    def changed():
        extensions.changed.emit(name)

    def before_unload(extension_id):
        # Its bridge page first: Chromium stops the extension's process if
        # one goes while its page is showing.
        extensions.bridges.drop(name, extension_id)

    extension_copies.keep(
        registry,
        engine,
        lambda: {
            extension_id: (item["path"], item["profile"])
            for extension_id, item in wanted(registry, name).items()
        },
        settle_name(name),
        owner=name,
        changed=changed,
        before_unload=before_unload,
    )


def going(registry, name, engine):
    """The engine profile copies are brought into for name is about to go
    (the private profile forgotten, or Steed quitting): its bridge pages go
    first, and nothing more is loaded into it. It goes itself once
    extension_copies.starting(registry, engine) is empty."""
    extensions = registry.extensions
    if extensions.profiles.get(name, (None,))[0] is engine:
        extensions.detach(name)
    if _engines(registry).get(name) is engine:
        del registry.steed_from_engines[name]
    extension_copies.retire(registry, engine)


def before_install(registry, name, extension_id):
    """Profile name is about to install an extension itself: a copy of it
    brought in goes first (Qt WebEngine keeps the copy and loses the
    installed one otherwise)."""
    engine = _engines(registry).get(name)
    if extension_id in extension_copies.held(engine):
        extension_copies._let_go(engine, extension_id)


def removing(registry, name, extension_id):
    """Profile name's extension is about to go: removed (not installed
    again), it is no longer brought in anywhere."""
    if extension_id in registry.extensions.installing(name):
        return  # Installed again: it comes back.
    found = choices(registry.config)
    changed = False
    for pairs in found.values():
        if (name, extension_id) in pairs:
            pairs.remove((name, extension_id))
            changed = True
    if changed:
        _save(registry.config, found)


def entries(registry, name) -> list:
    """The copies a profile brings in that are loaded, as Extensions lists
    its own, each with "from": the profile it is from."""
    engine = _engines(registry).get(name)
    loaded = extension_copies.held(engine)
    if not loaded:
        return []
    from browser.extensions.extensions import SOURCES

    extensions = registry.extensions
    state = extensions.state(name) if name in extensions.profiles else None
    found = []
    for info in engine.extensionManager().extensions():
        if info.id() not in loaded:
            continue
        source = engine.steed_from.get(info.id(), "")
        entry = extensions.entry(name, info, state, brought_from=source or "?")
        where = folder(registry, source)
        kept = where / SOURCES / info.id() if where else None
        if kept is not None and kept.is_dir():
            entry["source"] = str(kept)  # Its permissions as it asks.
        found.append(entry)
    return found


# ---------- The switches ----------


def used_by(registry, source, extension_id) -> list:
    """The profiles that bring source's extension in (the private profile
    last), leaving out one that has it installed itself."""
    entry = offered_by(registry, source).get(extension_id)
    if entry is None:
        return []
    found = [
        target
        for target, pairs in choices(registry.config).items()
        if (source, extension_id) in pairs
        and not is_here(entry, here(registry, target))
    ]
    order = {name: at for at, name in enumerate(registry.profile_names())}
    return sorted(found, key=lambda name: (is_private(name), order.get(name, 0), name))


def named(names) -> str:
    """Profiles as a sentence names them: "Work and the private profile"."""
    from browser.i18n import fill, tr
    from browser.incognito import PRIVATE_NAME
    from browser.newtab.start_pages import profile_title

    words = [
        tr("the private profile") if name == PRIVATE_NAME else profile_title(name)
        for name in names
    ]
    if len(words) < 2:
        return "".join(words)
    return fill(tr("{names} and {last}"), names=", ".join(words[:-1]), last=words[-1])


def bring_in_all(registry, name, source) -> list:
    """Profile name brings in every extension source has installed, pinned
    to the toolbar as there (a new profile made from source's window: New
    profile in a new window, or Settings → Profile → New profile with Bring
    in this window's extensions too). Their names."""
    extensions = registry.extensions
    names = []
    for extension_id, entry in offered_by(registry, source).items():
        choose(registry, name, source, extension_id, True)
        if entry.get("pinned") and name in extensions.profiles:
            extensions.set_pinned(name, extension_id, True)
        names.append(entry.get("name") or extension_id)
    return sorted(names, key=str.lower)


def anything_to_bring(registry, name) -> bool:
    """Whether profile name has anything to bring in, or brings something
    in already: else Bring in extensions from your profiles… isn't offered
    (it only said "Your other profiles have no extensions yet")."""
    found = here(registry, name)
    sources = {
        source: offered_by(registry, source)
        for source in registry.profile_names()
        if source != name
    }
    for source, extension_id in chosen(registry.config, name):
        entry = sources.get(source, {}).get(extension_id)
        if entry is not None and not is_here(entry, found):
            return True
    # One it has installed itself, or the same extension, can't be brought
    # in (round 21's walks: the line showed, and the switches a bare "From
    # Global"; or Global's own beside it).
    return any(
        not is_here(entry, found)
        for entries in sources.values()
        for entry in entries.values()
    )


def offered(registry, name) -> list:
    """Your other profiles' extensions for profile name to bring in, each
    {"profile", "id", "name", "icon", "on" (switched on there), "chosen",
    "here" (installed in name itself), "taken" (brought in from another
    profile already)}, by profile and then name."""
    from browser.extensions.extensions import inspect

    pairs = chosen(registry.config, name)
    found = here(registry, name)
    # One row per extension: the same one in two profiles is offered once,
    # from the profile it is brought in from, else the first that has it (the
    # private profile's switches listed it twice: round 21's second walk).
    every = []
    for source in registry.profile_names():
        if source != name:
            for extension_id, entry in offered_by(registry, source).items():
                every.append((source, extension_id, entry))
    first = {}
    for source, extension_id, entry in every:
        kind = kind_of(entry["path"]) or extension_id
        mine = (source, extension_id) in pairs
        if kind not in first or (mine and first[kind][2] is False):
            first[kind] = (source, extension_id, mine)
    rows = []
    for source in registry.profile_names():
        items = []
        for at_source, extension_id, entry in every:
            kind = kind_of(entry["path"]) or extension_id
            if at_source != source or first[kind][:2] != (source, extension_id):
                continue
            try:
                details = inspect(entry.get("source") or entry["path"])
            except (OSError, ValueError):
                continue
            items.append(
                {
                    "profile": source,
                    "id": extension_id,
                    "name": details["name"],
                    "icon": details["icon"],
                    "on": bool(entry["enabled"]),
                    "chosen": (source, extension_id) in pairs,
                    "here": is_here(entry, found),
                    "taken": "",
                }
            )
        rows += sorted(items, key=lambda row: row["name"].lower())
    return rows
