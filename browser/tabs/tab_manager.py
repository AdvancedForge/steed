"""Tab persistence per profile."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QObject, pyqtSignal

from browser.incognito import is_private
from browser.utils import load_json, save_json


@dataclass
class TabState:
    url: str
    title: str
    group: str | None = None
    tab_id: str = field(default_factory=lambda: uuid4().hex, compare=False)
    group_id: str | None = None
    pinned: bool = False
    # Exempt from freezing and unloading by memory modes.
    keep_loaded: bool = False
    # Where the page was scrolled to, restored after the next start.
    scroll: list[float] | None = None
    # The tab that was selected: selected again when the session returns.
    active: bool = field(default=False, compare=False)
    # The site's icon (a small PNG data URL), shown on a tab restored
    # without loading it.
    icon: str = field(default="", compare=False, repr=False)
    # The container it is in (browser/profiles/containers.py), "" for none.
    container: str = ""


# A group's own colour; "" uses the next automatic colour.
GROUP_COLORS = {
    "blue": "#4f7cff",
    "red": "#e5484d",
    "yellow": "#c99a06",
    "green": "#2f9e44",
    "teal": "#1b998b",
    "purple": "#9b5de5",
    "pink": "#e0457b",
    "orange": "#f08a24",
    "grey": "#5c6f84",
}
# Your own colour, beyond the nine: #rrggbb (as containers take one).
_OWN_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def group_color_value(color) -> str:
    """A group's colour as saved: one of GROUP_COLORS' names, your own colour
    as #rrggbb, or "" (automatic) when it is neither."""
    if isinstance(color, str):
        color = color.strip().lower()
        if color in GROUP_COLORS or _OWN_COLOR.match(color):
            return color
    return ""


def group_color_hex(color) -> str:
    """The colour a group's choice draws in (#rrggbb), "" for automatic."""
    value = group_color_value(color)
    return GROUP_COLORS.get(value, value)


MAX_SAVED_GROUPS = 50
MAX_SAVED_TABS = 200
MAX_SAVED_ICON = 8 * 1024
# A container's id as saved (browser/profiles/containers.py).
_CONTAINER = re.compile(r"^[a-z0-9]{1,32}$")


def _container(value) -> str:
    """A saved tab's container: its id, or "" for none."""
    return value if isinstance(value, str) and _CONTAINER.match(value) else ""


@dataclass
class TabGroup:
    group_id: str
    name: str
    collapsed: bool = False
    color: str = ""


def _saved_group(item):
    """A saved group read from disk, or None when it is not one."""
    if not (
        isinstance(item, dict)
        and isinstance(item.get("group_id"), str)
        and isinstance(item.get("name"), str)
        and item["name"].strip()
        and isinstance(item.get("tabs"), list)
    ):
        return None
    tabs = [
        {
            "url": tab["url"],
            "title": str(tab.get("title", ""))[:300],
            # Its container, so it reopens there.
            **(
                {"container": _container(tab.get("container"))}
                if _container(tab.get("container"))
                else {}
            ),
        }
        for tab in item["tabs"][:MAX_SAVED_TABS]
        if isinstance(tab, dict) and isinstance(tab.get("url"), str) and tab["url"]
    ]
    if not tabs:
        return None
    return {
        "group_id": item["group_id"],
        "name": item["name"][:100],
        "color": group_color_value(item.get("color", "")),
        "tabs": tabs,
        "saved_at": str(item.get("saved_at", ""))[:40],
    }


@dataclass
class ClosedTab:
    state: TabState
    index: int
    # The page's Back and Forward (webengine history bytes), kept in memory.
    history: bytes = b""
    # Its Steed pages as they were (BrowserWindow._steed_kept): where each was
    # (Settings' section), the pages shown in place before and after the one
    # it showed, and those left at places in its Back and Forward.
    steed: dict = field(default_factory=dict)
    # When it closed (time.time()): Ctrl+Shift+T reopens whichever of the
    # closed tabs and windows closed last, as in Chrome.
    closed_at: float = field(default_factory=time.time)


class ClosedTabHistory:
    """Bounded, non-persistent histories; incognito records never reach disk."""

    def __init__(self, limit: int = 50) -> None:
        self.limit = limit
        self._profiles: dict[str, list[ClosedTab]] = {}

    def push(
        self,
        profile: str,
        state: TabState,
        index: int,
        pages: bytes = b"",
        steed: dict | None = None,
    ) -> None:
        history = self._profiles.setdefault(profile, [])
        history.append(ClosedTab(state, index, pages, dict(steed or {})))
        del history[: -self.limit]

    def pop(self, profile: str) -> ClosedTab | None:
        history = self._profiles.get(profile, [])
        return history.pop() if history else None

    def available(self, profile: str) -> bool:
        return bool(self._profiles.get(profile))

    def last(self, profile: str) -> ClosedTab | None:
        """The tab Ctrl+Shift+T would reopen, left in the list."""
        history = self._profiles.get(profile)
        return history[-1] if history else None

    def entries(self, profile: str) -> list[ClosedTab]:
        return list(reversed(self._profiles.get(profile, [])))

    def clear(self, profile: str) -> None:
        self._profiles.pop(profile, None)

    def rename(self, old: str, new: str) -> None:
        """A renamed profile's closed tabs, under its new name."""
        history = self._profiles.pop(old, None)
        self._profiles.pop(new, None)
        if history is not None:
            self._profiles[new] = history

    def pop_id(self, profile: str, tab_id: str) -> ClosedTab | None:
        history = self._profiles.get(profile, [])
        for index in range(len(history) - 1, -1, -1):
            if history[index].state.tab_id == tab_id:
                return history.pop(index)
        return None


# Open windows per session file, shared by every window in this process. Keys are
# window IDs; "saved:N" keys hold saved windows nobody has reopened yet;
# "away:ID" keys hold the tabs of a window that switched to another profile,
# kept in this profile's session until it (or another window) shows them.
_OPEN: dict[str, dict[str, list[TabState]]] = {}
# When each "away:ID" entry left its window (time.time()), by session file.
_AWAY_AT: dict[str, dict[str, float]] = {}
# The Back and Forward of the tabs kept for a window that switched to another
# profile, by session file and tab ID: (webengine history bytes, its Steed
# pages as BrowserWindow._steed_kept gives them). In memory only, as Reopen
# Closed Tab keeps them; never written to the session file.
_PAGES: dict[str, dict[str, tuple[bytes, dict]]] = {}
# Each entry's window frame (see _frame), by session file, under the same keys
# as _OPEN: where the window was and its size, so it comes back there.
_FRAMES: dict[str, dict[str, dict]] = {}
# The profiles with a window open, kept in the data folder (and so as they
# were when Steed crashed or was stopped, too): the next start reopens them.
OPEN_PROFILES_FILE = "open_profiles.json"
MAX_OPEN_PROFILES = 16
# Entries that are not a live window of this process.
NOT_LIVE = ("saved:", "kept:", "away:")


def _scroll(value) -> list[float] | None:
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(
            isinstance(n, (int, float)) and not isinstance(n, bool) and 0 <= n < 1e7
            for n in value
        )
    ):
        return [float(value[0]), float(value[1])]
    return None


def _icon(value) -> str:
    if (
        isinstance(value, str)
        and value.startswith("data:image/png;base64,")
        and len(value) <= MAX_SAVED_ICON
    ):
        return value
    return ""


def _frame(value) -> dict | None:
    """A saved window frame: {x, y, width, height, maximized}, else None."""
    if not isinstance(value, dict):
        return None
    numbers = [value.get(key) for key in ("x", "y", "width", "height")]
    if not all(type(n) is int and -100_000 < n < 100_000 for n in numbers):
        return None
    if not (100 <= numbers[2] and 100 <= numbers[3]):
        return None
    return dict(zip(("x", "y", "width", "height"), numbers, strict=True)) | {
        "maximized": value.get("maximized") is True
    }


def last_open_profiles(config_dir: Path) -> list[str]:
    """The profiles that had a window open when Steed last ran (never
    incognito), in the order they opened."""
    raw = load_json(Path(config_dir) / OPEN_PROFILES_FILE, {})
    names = raw.get("profiles") if isinstance(raw, dict) else None
    if not isinstance(names, list):
        return []
    found = []
    for name in names:
        if isinstance(name, str) and name.strip() and not is_private(name):
            if name not in found:
                found.append(name)
    return found[:MAX_OPEN_PROFILES]


def record_open_profiles(config_dir: Path, names: list[str]) -> None:
    """Keep which profiles have a window open now, for the next start."""
    names = [n for n in dict.fromkeys(names) if not is_private(n)]
    names = names[:MAX_OPEN_PROFILES]
    if names != last_open_profiles(config_dir):
        save_json(
            Path(config_dir) / OPEN_PROFILES_FILE, {"version": 1, "profiles": names}
        )


def renamed_session(old_dir: Path, new_dir: Path) -> None:
    """A profile's folder was renamed: what this process keeps of its session
    (the tabs of windows that switched away from it, their Back and Forward,
    their frames) is kept under its new folder, and nothing under the old."""
    old, new = str(old_dir / "tabs.json"), str(new_dir / "tabs.json")
    for kept in (_OPEN, _AWAY_AT, _PAGES, _FRAMES):
        moving = kept.pop(old, None)
        kept.pop(new, None)
        if moving is not None:
            kept[new] = moving


def forget_session(profile_dir: Path) -> None:
    """A profile was deleted: nothing this process kept of its session stays
    for a new profile of its name."""
    for kept in (_OPEN, _AWAY_AT, _PAGES, _FRAMES):
        kept.pop(str(profile_dir / "tabs.json"), None)


def renamed_open_profile(config_dir: Path, old: str, new: str) -> None:
    """A profile was renamed: the next start reopens its window by its new
    name."""
    names = last_open_profiles(config_dir)
    if old in names:
        record_open_profiles(config_dir, [new if n == old else n for n in names])


def _parse_states(raw) -> list[TabState]:
    states: list[TabState] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        states.append(
            TabState(
                url=item.get("url", "https://www.google.com"),
                title=item.get("title", "New tab"),
                group=item.get("group"),
                tab_id=item.get("tab_id") or uuid4().hex,
                group_id=item.get("group_id"),
                pinned=item.get("pinned") is True,
                keep_loaded=item.get("keep_loaded") is True,
                scroll=_scroll(item.get("scroll")),
                active=item.get("active") is True,
                icon=_icon(item.get("icon")),
                container=_container(item.get("container")),
            )
        )
    return states


class TabManager(QObject):
    """Saves/restores each open window's tabs in <profile_dir>/tabs.json."""

    group_data_updated = pyqtSignal()

    def __init__(
        self,
        profile_dir: Path,
        parent: QObject | None = None,
        window_id: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.window_id = window_id or uuid4().hex
        self.profile_dir = profile_dir
        self.tabs_file = self.profile_dir / "tabs.json"
        self.tab_states: list[TabState] = []
        self.groups_file = self.profile_dir / "groups.json"
        self.saved_groups_file = self.profile_dir / "saved_groups.json"
        self.groups: dict[str, TabGroup] = {}
        raw = load_json(self.groups_file, []) if str(profile_dir) != "." else []
        for item in raw if isinstance(raw, list) else []:
            if (
                isinstance(item, dict)
                and isinstance(item.get("group_id"), str)
                and isinstance(item.get("name"), str)
            ):
                group = TabGroup(
                    item["group_id"],
                    item["name"],
                    bool(item.get("collapsed", False)),
                    group_color_value(item.get("color", "")),
                )
                self.groups[group.group_id] = group

    def save_groups(self):
        if str(self.profile_dir) != ".":
            save_json(
                self.groups_file, [asdict(group) for group in self.groups.values()]
            )

    @property
    def private(self):
        return str(self.profile_dir) == "."

    def saved_groups(self) -> list[dict]:
        """Groups saved with "Save and Close Group", newest first."""
        if self.private:
            return []
        raw = load_json(self.saved_groups_file, [])
        groups = [_saved_group(item) for item in raw if isinstance(raw, list)]
        return [group for group in groups if group is not None]

    def save_closed_group(self, group: TabGroup, tabs: list[dict]) -> dict:
        from datetime import datetime, timezone

        if self.private:
            raise ValueError("Incognito windows do not save groups.")
        saved = _saved_group(
            {
                "group_id": group.group_id,
                "name": group.name,
                "color": group.color,
                "tabs": tabs,
                "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
        )
        if saved is None:
            raise ValueError("A saved group needs at least one web page.")
        others = [g for g in self.saved_groups() if g["group_id"] != group.group_id]
        if len(others) >= MAX_SAVED_GROUPS:
            raise ValueError(f"Delete a saved group first (limit {MAX_SAVED_GROUPS}).")
        save_json(self.saved_groups_file, [saved, *others])
        self.group_data_updated.emit()
        return saved

    def take_saved_group(self, group_id) -> dict | None:
        """Remove a saved group from the list and return it, to reopen."""
        groups = self.saved_groups()
        found = next((g for g in groups if g["group_id"] == group_id), None)
        if found is not None:
            save_json(self.saved_groups_file, [g for g in groups if g is not found])
            self.group_data_updated.emit()
        return found

    def delete_saved_group(self, group_id) -> None:
        self.take_saved_group(group_id)

    def ensure_group(self, name):
        for group in self.groups.values():
            if group.name == name:
                return group
        group = TabGroup(uuid4().hex, name)
        self.groups[group.group_id] = group
        self.save_groups()
        return group

    def _windows(self) -> dict[str, list[TabState]]:
        return _OPEN.setdefault(str(self.tabs_file), {})

    def _frames(self) -> dict[str, dict]:
        return _FRAMES.setdefault(str(self.tabs_file), {})

    def frame(self, key: str | None = None) -> dict | None:
        """Where a window of this session was and its size (this window's
        own unless key names another entry), or None when not known."""
        return self._frames().get(key or self.window_id)

    def set_frame(self, frame: dict | None) -> None:
        """This window's frame, saved with its tabs at the next save."""
        frame = _frame(frame)
        if frame is not None:
            self._frames()[self.window_id] = frame

    def _write(self) -> None:
        entries = [(key, w) for key, w in self._windows().items() if w]
        frames = self._frames()
        save_json(
            self.tabs_file,
            {
                "version": 2,
                "windows": [[asdict(s) for s in w] for _, w in entries],
                # In the same order as windows (each null when not known).
                "frames": [frames.get(key) for key, _ in entries],
            },
        )

    def others_open(self) -> bool:
        """Whether another live window already shows this profile."""
        return any(
            key != self.window_id and not key.startswith(NOT_LIVE)
            for key in self._windows()
        )

    def _rename(self, old: str, new: str) -> None:
        """An entry under another key, in its place in the session."""
        windows = self._windows()
        renamed = {
            (new if key == old else key): value for key, value in windows.items()
        }
        windows.clear()
        windows.update(renamed)
        frames = self._frames()
        if old in frames:
            frames[new] = frames.pop(old)

    def park(self, pages: dict[str, tuple[bytes, dict]] | None = None) -> int:
        """The window shows another profile now: its tabs stay in this
        profile's session, kept for when it switches back (or for this
        profile's next window, or the next start), never dropped (a window of
        10 tabs was lost switching back and forth: power review, round 13).
        pages: each tab's Back and Forward by tab ID, kept in memory until
        the tab shows again (take_pages). Returns how many tabs were kept."""
        if self.private:
            return 0
        windows = self._windows()
        states = windows.get(self.window_id)
        if not states:
            windows.pop(self.window_id, None)
            self._frames().pop(self.window_id, None)
            return 0
        key = f"away:{self.window_id}"
        self._rename(self.window_id, key)
        _AWAY_AT.setdefault(str(self.tabs_file), {})[key] = time.time()
        kept = _PAGES.setdefault(str(self.tabs_file), {})
        kept.update(pages or {})
        # Only for tabs this session still keeps somewhere.
        here = {state.tab_id for entry in windows.values() for state in entry}
        for tab_id in [tab_id for tab_id in kept if tab_id not in here]:
            del kept[tab_id]
        self._write()
        return len(states)

    def take_pages(self, tab_id: str) -> tuple[bytes, dict] | None:
        """A kept tab's Back and Forward (see park), for the tab that shows
        it again; None when none were kept."""
        return _PAGES.get(str(self.tabs_file), {}).pop(tab_id, None)

    def take_parked(self) -> list[TabState] | None:
        """This window's tabs, kept when it switched away: its own again
        (None when none are kept, or another window has shown them since)."""
        key = f"away:{self.window_id}"
        windows = self._windows()
        if key not in windows:
            return None
        _AWAY_AT.get(str(self.tabs_file), {}).pop(key, None)
        states = list(windows[key])
        self._rename(key, self.window_id)
        self.tab_states = states
        return states

    def kept_windows(self) -> list[tuple[str, list[TabState], float]]:
        """Windows of this profile kept in its session but shown nowhere:
        those switched to another profile ("away:ID", with when) and those
        from the last session not reopened yet ("saved:N", time 0)."""
        times = _AWAY_AT.get(str(self.tabs_file), {})
        return [
            (key, list(states), times.get(key, 0.0))
            for key, states in self._windows().items()
            if states
            and key.startswith(("away:", "saved:"))
            and key != f"away:{self.window_id}"
        ]

    def take_kept(self, key: str) -> list[TabState] | None:
        """A kept window's tabs, to open in a window of their own."""
        if not key.startswith(("away:", "saved:")):
            return None
        states = self._windows().pop(key, None)
        _AWAY_AT.get(str(self.tabs_file), {}).pop(key, None)
        self._frames().pop(key, None)
        if states is not None:
            self._write()
        return states

    def save_tabs(self, states: list[TabState]) -> None:
        self.tab_states = list(states)
        self._windows()[self.window_id] = list(states)
        self._write()
        self.group_data_updated.emit()

    def get_saved_windows(self) -> list[list[TabState]]:
        return [states for states, _ in self._saved_session()]

    def _saved_session(self) -> list[tuple[list[TabState], dict | None]]:
        """The saved windows: each one's tabs and its frame (None if not known)."""
        raw = load_json(self.tabs_file, default=[])
        if isinstance(raw, dict) and raw.get("version") == 2:
            windows = raw.get("windows")
            frames = raw.get("frames")
            windows = windows if isinstance(windows, list) else []
            frames = frames if isinstance(frames, list) else []
            frames = frames[: len(windows)] + [None] * (len(windows) - len(frames))
            return [
                (states, _frame(frame))
                for states, frame in (
                    (_parse_states(w), f) for w, f in zip(windows, frames, strict=True)
                )
                if states
            ][:16]
        states = _parse_states(raw)
        return [(states, None)] if states else []

    def claim_saved(self) -> list[list[TabState]]:
        """First window of a profile: own the first saved window, hold the rest."""
        session = self._saved_session()
        windows = [states for states, _ in session]
        open_windows = self._windows()
        frames = self._frames()
        # The file holds every kept window (those switched away included):
        # they are this window's and the saved ones' now.
        for key in [k for k in open_windows if k.startswith(NOT_LIVE)]:
            del open_windows[key]
            frames.pop(key, None)
        _AWAY_AT.pop(str(self.tabs_file), None)
        for index, (states, frame) in enumerate(session[1:], 1):
            open_windows[f"saved:{index}"] = states
            if frame is not None:
                frames[f"saved:{index}"] = frame
        if windows:
            open_windows[self.window_id] = windows[0]
            self.tab_states = list(windows[0])
            if session[0][1] is not None:
                frames[self.window_id] = session[0][1]
        return windows

    def drop_saved(self, index: int) -> None:
        """A reopened window now saves its own entry instead."""
        self._windows().pop(f"saved:{index}", None)
        self._frames().pop(f"saved:{index}", None)

    def release(self, keep: bool = False) -> None:
        """Leave the session when the window closes or switches profile.

        A window closed while another window of this profile stays open loses
        its saved entry. When quitting (keep) or closing the profile's last
        window, the file keeps the tabs as the session to restore.
        """
        windows = self._windows()
        if keep:
            # Quitting: the entry stays (in its place, no longer a live
            # window), so windows that close after this one still write it
            # into the session to restore.
            if self.window_id in windows:
                self._rename(self.window_id, f"kept:{self.window_id}")
            return
        drop = self.others_open()
        windows.pop(self.window_id, None)
        self._frames().pop(self.window_id, None)
        if drop:
            self._write()

    def get_saved_tabs(self) -> list[TabState]:
        windows = self.get_saved_windows()
        self.tab_states = windows[0] if windows else []
        return list(self.tab_states)
