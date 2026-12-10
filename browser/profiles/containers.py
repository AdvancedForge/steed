"""Containers: tabs of one profile that keep their own sign-ins.

Like Firefox's Multi-Account Containers. A tab in the Work container and one
in Personal can be signed in to two accounts on one site side by side, while
both share the profile's bookmarks, history, settings, passwords, site
settings and site permissions. What a container keeps apart: cookies, site
storage (local storage, IndexedDB, service workers) and the cache.

Each container is an engine profile of its own, kept in the profile's folder
(<profile>/containers/<id>/). It is made the first time a tab uses it and kept
until Steed quits or the container is deleted. Measured (Qt WebEngine 6.11,
offscreen, a small local page): an engine profile with no page costs nothing
measurable (five of them: within noise), and a container's first tab costs
about what any new tab of that site costs, 15-25 MB, almost all of it the
tab's own page process, which goes when the tab closes.

The list (names, colours, and the sites that always open in one) is kept in
<profile>/containers.json. Incognito windows have no containers: they keep
nothing anyway.
"""

import re
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from browser import webengine
from browser.i18n import N_, tr
from browser.incognito import is_private
from browser.utils import get_profile_path, load_json, save_json

FILE = "containers.json"
FOLDER = "containers"
# Firefox's container colours, by the names it gives them.
COLORS = {
    "blue": "#37adff",
    "turquoise": "#00c79a",
    "green": "#51cd00",
    "yellow": "#ffcb00",
    "orange": "#ff9f00",
    "red": "#ff613d",
    "pink": "#ff4bda",
    "purple": "#af51f5",
    "grey": "#8f8f9d",
}
# What a profile starts with, as Firefox's: none of them costs anything until
# a tab uses it, and each can be renamed, recoloured or deleted.
DEFAULTS = (
    ("personal", N_("Personal"), "blue"),
    ("work", N_("Work"), "orange"),
    ("banking", N_("Banking"), "green"),
    ("shopping", N_("Shopping"), "pink"),
)
# After a deleted container's folder was moved aside, the engine can still
# write a little there on its own threads (its disk cache's index, measured
# under load): looked at again this long after, this many times.
SWEEP_MS = 1500
SWEEP_TRIES = 4
MAX_CONTAINERS = 40
MAX_NAME = 40
MAX_SITES = 2000
_ID = re.compile(r"^[a-z0-9]{1,32}$")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def color_value(color) -> str:
    """A container's colour as saved: one of COLORS' names, or your own
    colour as #rrggbb; "" when it is neither."""
    if isinstance(color, str):
        color = color.strip()
        if color.lower() in COLORS:
            return color.lower()
        if _HEX.match(color):
            return color.lower()
    return ""


def color_hex(color) -> str:
    """The colour to draw: #rrggbb."""
    value = color_value(color)
    return COLORS.get(value, value) or COLORS["grey"]


def site_of(host) -> str:
    """The site a rule is kept for: the host without www., lower case."""
    host = (host or "").strip().lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def _clean_name(name) -> str:
    return " ".join(str(name or "").split())[:MAX_NAME]


def _parse(raw) -> dict:
    """The saved list, checked: {"containers": [...], "sites": {...}}."""
    containers, seen = [], set()
    items = raw.get("containers") if isinstance(raw, dict) else None
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        key, name = item.get("id"), _clean_name(item.get("name"))
        if not isinstance(key, str) or not _ID.match(key) or key in seen or not name:
            continue
        seen.add(key)
        containers.append(
            {"id": key, "name": name, "color": color_value(item.get("color")) or "grey"}
        )
    sites = raw.get("sites") if isinstance(raw, dict) else None
    rules = {
        site_of(site): key
        for site, key in (sites.items() if isinstance(sites, dict) else ())
        if isinstance(site, str) and site_of(site) and key in seen
    }
    return {"containers": containers[:MAX_CONTAINERS], "sites": rules}


class Containers(QObject):
    """Every profile's containers, and the engine profiles of those in use.

    Lives on the profile registry (one per data folder); engine work stays on
    the Qt thread, and a container's engine profile goes only after its pages.
    """

    # A profile's list changed (name, colour, added, deleted, site rules).
    changed = pyqtSignal(str)

    def __init__(self, registry):
        super().__init__(registry)
        self.registry = registry
        self.config = registry.config
        # (profile, container id) -> engine profile, for those in use.
        self.engines = {}
        # (profile, container id) -> the cookies its sites set while Steed
        # is open (a CookieManager): a site's go at once when a window
        # closes (Forget site when tabs close).
        self.trackers = {}
        self._states = {}

    # ---------- The list ----------

    def folder(self, profile) -> Path | None:
        """The profile's folder, where its containers are kept; None for
        incognito and the private profile, which have none."""
        if not profile or is_private(profile):
            return None
        if profile == "global":
            return self.config.config_dir / "global_profile"
        return get_profile_path(self.config.profiles_dir, profile)

    def _state(self, profile) -> dict:
        if profile not in self._states:
            folder = self.folder(profile)
            if folder is None:
                return {"containers": [], "sites": {}}
            path = folder / FILE
            if path.exists():
                state = _parse(load_json(path, {}))
            else:
                # In the language Steed is shown in; saved as shown once you
                # change anything.
                state = {
                    "containers": [
                        {"id": key, "name": tr(name), "color": color}
                        for key, name, color in DEFAULTS
                    ],
                    "sites": {},
                }
            self._states[profile] = state
        return self._states[profile]

    def _save(self, profile):
        folder = self.folder(profile)
        if folder is None:
            raise ValueError("Incognito windows have no containers.")
        state = self._state(profile)
        save_json(folder / FILE, {"version": 1, **state})
        self.changed.emit(profile)

    def entries(self, profile) -> list[dict]:
        """The profile's containers, in their order: {id, name, color}."""
        return [dict(item) for item in self._state(profile)["containers"]]

    def get(self, profile, key) -> dict | None:
        if not key:
            return None
        found = next(
            (c for c in self._state(profile)["containers"] if c["id"] == key), None
        )
        return dict(found) if found is not None else None

    def create(self, profile, name, color="") -> dict:
        state = self._state(profile)
        name = _clean_name(name)
        if not name:
            raise ValueError("Give the container a name.")
        if len(state["containers"]) >= MAX_CONTAINERS:
            raise ValueError(f"Delete a container first (limit {MAX_CONTAINERS}).")
        used = [c["color"] for c in state["containers"]]
        color = color_value(color) or next((c for c in COLORS if c not in used), "grey")
        item = {"id": uuid4().hex, "name": name, "color": color}
        state["containers"].append(item)
        self._save(profile)
        return dict(item)

    def rename(self, profile, key, name) -> bool:
        item = self._find(profile, key)
        name = _clean_name(name)
        if item is None or not name:
            return False
        item["name"] = name
        self._save(profile)
        return True

    def recolor(self, profile, key, color) -> bool:
        item, color = self._find(profile, key), color_value(color)
        if item is None or not color:
            return False
        item["color"] = color
        self._save(profile)
        return True

    def _find(self, profile, key):
        return next(
            (c for c in self._state(profile)["containers"] if c["id"] == key), None
        )

    # ---------- Sites that always open in a container ----------

    def site_container(self, profile, host) -> str | None:
        """The container a site always opens in (its own rule, else its parent
        domain's: a rule for example.com covers mail.example.com), or None."""
        rules = self._state(profile)["sites"]
        site = site_of(host)
        while site:
            if site in rules:
                return rules[site]
            site = site.partition(".")[2]
        return None

    def set_site_container(self, profile, host, key) -> None:
        """Always open host's site in container key; None removes the rule."""
        state, site = self._state(profile), site_of(host)
        if not site:
            return
        if key:
            if self._find(profile, key) is None:
                raise ValueError("That container is gone.")
            if site not in state["sites"] and len(state["sites"]) >= MAX_SITES:
                raise ValueError(f"Too many site rules (limit {MAX_SITES}).")
            state["sites"][site] = key
        elif state["sites"].pop(site, None) is None:
            return
        self._save(profile)

    def sites(self, profile, key) -> list[str]:
        """The sites that always open in container key."""
        return sorted(s for s, k in self._state(profile)["sites"].items() if k == key)

    # ---------- Engine profiles ----------

    def engine(self, profile, key):
        """The engine profile of a container, made now if no tab used it yet;
        None for incognito or a container that is gone."""
        if self.folder(profile) is None or self.get(profile, key) is None:
            return None
        found = self.engines.get((profile, key))
        if found is not None:
            return found
        registry = self.registry
        registry.get(profile)  # The profile's own first: its defaults.
        folder = self.folder(profile) / FOLDER / key
        engine = webengine.stored_profile(
            f"{profile}.container.{key}",
            registry,
            storage=folder / "storage",
            cache=folder / "cache",
            keep_session_cookies=registry._keep_session_cookies(),
        )
        self.engines[(profile, key)] = engine
        from browser.profiles.cookie_manager import CookieManager

        self.trackers[(profile, key)] = CookieManager(engine, self)
        registry.prepare_engine(profile, engine)
        from browser.extensions import container_extensions

        # Your extensions too, if you chose so (off by default).
        container_extensions.attach(registry, profile, key, engine)
        return engine

    def tracked(self, profile, key):
        """The cookies a container's sites set while Steed is open (a
        CookieManager), or None when it is not in use."""
        return self.trackers.get((profile, key))

    def _drop_tracker(self, pair):
        tracker = self.trackers.pop(pair, None)
        if tracker is not None:
            tracker.close()

    def owner(self, engine):
        """(profile, container id) of a container's engine profile, else None."""
        return next((pair for pair, e in self.engines.items() if e is engine), None)

    def loaded(self, profile=None):
        """[(profile, engine)] for the containers in use (of one profile)."""
        return [
            (name, engine)
            for (name, _), engine in self.engines.items()
            if profile is None or name == profile
        ]

    @staticmethod
    def _shown(engine) -> bool:
        from PyQt6.QtWidgets import QApplication

        return any(
            webengine.is_view(widget)
            and widget.page() is not None
            and widget.page().profile() is engine
            for widget in QApplication.allWidgets()
        )

    def in_use(self, profile, key=None) -> bool:
        """Whether a page shows anything from a container of the profile."""
        return any(
            self._shown(engine)
            for (name, each), engine in self.engines.items()
            if name == profile and (key is None or each == key)
        )

    def unload(self, profile, key=None) -> bool:
        """Let go of the engine profiles of a profile's containers (of one);
        False, with nothing let go, while a page still uses one or a copy of
        an extension in one is still starting (Qt WebEngine 6.11 crashes when
        an engine profile goes then: browser/extensions/container_extensions.py)."""
        pairs = [p for p in self.engines if p[0] == profile and key in (None, p[1])]
        extensions = getattr(self.registry, "extensions", None)
        if self.in_use(profile, key) or (
            extensions is not None
            and any(extensions.starting(self.engines[p]) for p in pairs)
        ):
            return False
        going = []
        for pair in pairs:
            self._drop_tracker(pair)
            engine = self.engines.pop(pair)
            if extensions is not None:
                extensions.forget_engine(engine)
            going.append(engine)
        # Once the engine has stopped asking their cookie filters.
        webengine.delete_profiles(going)
        return True

    def delete(self, profile, key) -> bool:
        """Delete a container: its list entry, its site rules and its cookies
        and site storage (moved aside, as a deleted profile's are). False
        while one of its tabs is open."""
        item = self._find(profile, key)
        if item is None or not self.unload(profile, key):
            return False
        state = self._state(profile)
        state["containers"].remove(item)
        state["sites"] = {s: k for s, k in state["sites"].items() if k != key}
        data = self.folder(profile) / FOLDER / key
        self._move_aside(profile, key, data)
        self._save(profile)
        self._sweep_later(profile, key, SWEEP_TRIES)
        return True

    def _move_aside(self, profile, key, data):
        if data.exists():
            trash = self.config.config_dir / "deleted_profiles"
            trash.mkdir(exist_ok=True)
            data.rename(trash / f"{profile}-container-{key}-{uuid4().hex}")

    def _sweep_later(self, profile, key, tries):
        """What the engine writes to a deleted container's folder after it
        was moved aside (its cache index: the folder came back, under load)
        goes aside too, a moment later."""
        from PyQt6 import sip

        def sweep():
            if sip.isdeleted(self) or self._find(profile, key) is not None:
                return
            folder = self.folder(profile)
            if folder is not None:
                self._move_aside(profile, key, folder / FOLDER / key)
            if tries > 1:
                self._sweep_later(profile, key, tries - 1)

        QTimer.singleShot(SWEEP_MS, sweep)

    def forget(self, profile) -> None:
        """The profile was renamed or deleted: read its list again next time."""
        self._states.pop(profile, None)

    def close(self) -> None:
        """Steed quits: every container's engine profile goes (its pages went
        first)."""
        for pair in list(self.trackers):
            self._drop_tracker(pair)
        webengine.delete_profiles(list(self.engines.values()))
        self.engines.clear()
