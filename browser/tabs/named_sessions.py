"""Named sessions: windows you save under a name and open again.

Tabs → More tab tools → Save session… keeps this window, or every window of
the profile, under a name; Sessions… beside it lists them (also in the tab
menu's More, and in the command palette) to open one in new windows or in place of this window's tabs,
update one with what is open now, rename or delete it. Each profile keeps its
own in <profile>/named_sessions.json, in Steed's session format (each window's
tabs as tabs.json keeps them, and their groups); incognito keeps none.

Unlike Session history, which Steed records by itself and trims, a named
session stays until you delete it.
"""

from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from browser.tabs.session_history import MAX_TABS, MAX_WINDOWS, _groups
from browser.tabs.tab_manager import TabGroup, TabState, _parse_states
from browser.utils import load_json, save_json

MAX_SESSIONS = 100
MAX_NAME = 80
SCOPES = ("window", "all")


def clean_name(name):
    """A session name: one line, at most 80 characters; ValueError if empty."""
    name = " ".join(str(name or "").split())[:MAX_NAME]
    if not name or any(not c.isprintable() for c in name):
        raise ValueError("Give the session a name.")
    return name


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _entry(item):
    if not (
        isinstance(item, dict)
        and isinstance(item.get("id"), str)
        and isinstance(item.get("windows"), list)
    ):
        return None
    try:
        name = clean_name(item.get("name"))
    except ValueError:
        return None
    windows = [
        states
        for states in (_parse_states(w) for w in item["windows"][:MAX_WINDOWS])
        if states
    ]
    if not windows:
        return None
    return {
        "id": item["id"][:32],
        "name": name,
        "scope": item.get("scope") if item.get("scope") in SCOPES else "window",
        "saved_at": str(item.get("saved_at", ""))[:40],
        "updated_at": str(item.get("updated_at") or item.get("saved_at", ""))[:40],
        "windows": windows,
        "groups": _groups(item.get("groups")),
    }


class NamedSessions:
    """A profile's named sessions, sorted by name."""

    def __init__(self, profile_dir):
        self.private = str(profile_dir) == "."
        self.path = Path(profile_dir) / "named_sessions.json"

    def entries(self):
        if self.private:
            return []
        raw = load_json(self.path, [])
        found = [_entry(item) for item in raw] if isinstance(raw, list) else []
        return sorted(
            (e for e in found if e is not None), key=lambda e: e["name"].casefold()
        )

    def get(self, session_id):
        return next((e for e in self.entries() if e["id"] == session_id), None)

    def named(self, name):
        wanted = " ".join(str(name).split()).casefold()
        return next((e for e in self.entries() if e["name"].casefold() == wanted), None)

    def _write(self, entries):
        save_json(
            self.path,
            [
                {
                    **entry,
                    "windows": [
                        [asdict(s) if isinstance(s, TabState) else s for s in window]
                        for window in entry["windows"]
                    ],
                }
                for entry in entries
            ],
        )

    def save(self, name, windows, groups=(), scope="window"):
        """A new session; ValueError when the name is taken (update it
        instead), when nothing is open, or in incognito."""
        if self.private:
            raise ValueError("Incognito windows keep no sessions.")
        name = clean_name(name)
        windows = [list(w)[:MAX_TABS] for w in windows if w][:MAX_WINDOWS]
        if not windows:
            raise ValueError("There are no tabs to save.")
        entries = self.entries()
        if any(e["name"].casefold() == name.casefold() for e in entries):
            raise ValueError(f"A session is already named “{name}”; update it instead.")
        if len(entries) >= MAX_SESSIONS:
            raise ValueError(f"Delete a session first (limit {MAX_SESSIONS}).")
        stamp = _now()
        entry = {
            "id": uuid4().hex,
            "name": name,
            "scope": scope if scope in SCOPES else "window",
            "saved_at": stamp,
            "updated_at": stamp,
            "windows": windows,
            "groups": _groups(list(groups)),
        }
        self._write([*entries, entry])
        return entry

    def update(self, session_id, windows, groups=()):
        """The session holds what is open now."""
        windows = [list(w)[:MAX_TABS] for w in windows if w][:MAX_WINDOWS]
        if not windows:
            raise ValueError("There are no tabs to save.")
        return self._change(
            session_id,
            windows=windows,
            groups=_groups(list(groups)),
            updated_at=_now(),
        )

    def rename(self, session_id, name):
        name = clean_name(name)
        clash = self.named(name)
        if clash is not None and clash["id"] != session_id:
            raise ValueError(f"A session is already named “{name}”.")
        return self._change(session_id, name=name)

    def delete(self, session_id):
        entries = self.entries()
        found = next((e for e in entries if e["id"] == session_id), None)
        if found is not None:
            self._write([e for e in entries if e is not found])
        return found

    def _change(self, session_id, **values):
        entries = self.entries()
        for entry in entries:
            if entry["id"] == session_id:
                entry.update(values)
                self._write(entries)
                return entry
        raise ValueError("That session is gone.")


def describe(entry, now=None):
    """ "Trip · 2 windows, 17 tabs · updated today 14:30" in local time."""
    windows = len(entry["windows"])
    tabs = sum(len(w) for w in entry["windows"])
    count = (
        f"{tabs} tab{'s' * (tabs != 1)}"
        if windows == 1
        else f"{windows} windows, {tabs} tabs"
    )
    try:
        when = datetime.fromisoformat(entry["updated_at"]).astimezone()
    except ValueError:
        return f"{entry['name']} · {count}"
    now = now or datetime.now().astimezone()
    if when.date() == now.date():
        stamp = "today " + when.strftime("%H:%M")
    elif (now.date() - when.date()).days == 1:
        stamp = "yesterday " + when.strftime("%H:%M")
    else:
        stamp = when.strftime("%b %d %Y")
    return f"{entry['name']} · {count} · saved {stamp}"


# ----- A window's side --------------------------------------------------------


def store(window):
    """The window's profile's sessions, or None in incognito."""
    manager = getattr(window, "tab_manager", None)
    if manager is None or manager.private:
        return None
    return NamedSessions(manager.profile_dir)


def capture(window, scope="window"):
    """(windows, groups) open now: this window's tabs, or every shown window
    of its profile ("all"), each saved first so the session has the latest.
    Windows kept in the profile's session but shown nowhere are not open now,
    so they stay out."""
    shown = [window]
    if scope == "all":
        shown += window._same_profile_windows()
    windows = []
    for each in shown:
        each._save_current_tabs()
        states = [s for s in each.tab_manager.tab_states if s.url]
        if states:
            windows.append(states)
    used = {s.group_id for w in windows for s in w if s.group_id}
    groups = [
        asdict(g) for g in window.tab_manager.groups.values() if g.group_id in used
    ]
    return windows, groups


def save(window, name, scope="window"):
    sessions = store(window)
    if sessions is None:
        raise ValueError("Incognito windows keep no sessions.")
    windows, groups = capture(window, scope)
    return sessions.save(name, windows, groups, scope)


def update(window, session_id):
    """The session takes what is open now, in its own scope."""
    sessions = store(window)
    entry = sessions.get(session_id) if sessions is not None else None
    if entry is None:
        raise ValueError("That session is gone.")
    windows, groups = capture(window, entry["scope"])
    return sessions.update(session_id, windows, groups)


def _fresh(window, entry):
    """The entry's windows with new tab ids, and its groups as new groups
    here (named apart from groups already open): opening a session twice
    gives two sets of tabs, never one tab twice."""
    manager = window.tab_manager
    taken = {g.name for g in manager.groups.values()}
    renamed = {}
    for group in entry["groups"]:
        name, number = group["name"], 2
        while name in taken:
            name, number = f"{group['name']} {number}", number + 1
        taken.add(name)
        fresh = TabGroup(uuid4().hex, name, group["collapsed"], group["color"])
        manager.groups[fresh.group_id] = fresh
        renamed[group["group_id"]] = fresh
    manager.save_groups()
    windows = []
    for states in entry["windows"]:
        copied = []
        for state in states:
            group = renamed.get(state.group_id)
            copied.append(
                replace(
                    state,
                    tab_id=uuid4().hex,
                    group_id=group.group_id if group else None,
                    group=group.name if group else None,
                )
            )
        windows.append(copied)
    return windows


def open_session(window, session_id, replace_tabs=False):
    """Open a session: in new windows, or its first window in place of this
    window's tabs (they stay in Session history, recorded first) and the
    others in new windows. Tabs load when selected. Returns the windows."""
    sessions = store(window)
    entry = sessions.get(session_id) if sessions is not None else None
    if entry is None:
        raise ValueError("That session is gone.")
    windows = _fresh(window, entry)
    profile = window.profile_manager.current_profile_name
    opened = []
    if replace_tabs:
        window._record_session("snapshot")
        old = list(window.tabs)
        first = windows.pop(0)
        window._restore_states(first)
        for tab in old:
            window._close_tab_object(tab)
        chosen = next((s for s in first if s.active), first[0])
        for index, tab in enumerate(window.tabs):
            if tab.tab_id == chosen.tab_id:
                window._switch_tab(index)
                break
        window._sync_tab_group_labels()
        window._save_current_tabs()
        opened.append(window)
    opened += [window._open_window(profile, states) for states in windows]
    return opened
