"""Your own keyboard shortcuts for the browser's commands.

Every command in the menus can take a different shortcut, or none. Changes
are kept in config.json ("shortcuts": {command name: "Ctrl+Shift+K" or ""})
by the command's name as the menus show it, and apply to every window; a
shortcut taken from another command leaves that one without. Reset brings
back Steed's own.

A saved name finds its command whatever its case ("Command Palette…" saved
before menus went sentence case is "Command palette…" now), and is saved
again under the name the menus show (mine()); a name no command has now (an
automation's, an extension's) is kept as it is.
"""

from PyQt6.QtGui import QKeySequence

from ui.menu_layout import key, label


def commands(window):
    """[(name, action)] for every command in the window's menus, in menu order."""
    found, seen = [], set()

    def walk(menu):
        for action in menu.actions():
            if action.isSeparator():
                continue
            if action.menu() is not None:
                walk(action.menu())
                continue
            if action.property("placeholder"):
                continue  # "No automations yet" and the like: not a command.
            name = label(action)
            if name and key(name) not in seen:
                seen.add(key(name))
                found.append((name, action))

    for menu in window._layout_menus.values():
        walk(menu)
    return found


def _defaults(action):
    """Steed's own shortcuts for a command (some have more than one)."""
    if action.property("steed_default_shortcuts") is None:
        action.setProperty(
            "steed_default_shortcuts",
            [
                k.toString(QKeySequence.SequenceFormat.PortableText)
                for k in action.shortcuts()
            ],
        )
    return list(action.property("steed_default_shortcuts") or [])


# Commands that were renamed: a shortcut you set keeps working.
RENAMED = {
    "Pop Out Search Profile (Incognito)": "New Incognito Window",
    "Switch to Search Profile (Incognito)": "Switch to Incognito",
    "Agent Chat Tab": "Agents in a Tab",
    "Data Panels": "Agent Dashboards",
    "Access & Permissions…": "Agent Permissions…",
    "Task Permissions…": "Approvals…",
}


def overrides(config):
    """The shortcuts you changed, {name: keys}, as saved (renamed commands
    under their new names)."""
    raw = config.get("shortcuts", {})
    found = (
        {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
        if isinstance(raw, dict)
        else {}
    )
    renamed = {key(old): new for old, new in RENAMED.items()}
    for name in list(found):
        new = renamed.get(key(name))
        if new is not None and key(new) not in {key(n) for n in found}:
            found[new] = found.pop(name)
    return found


def named(window, found):
    """found ({name: keys}) under the names the window's menus show: a name
    saved in another case is its command's (both ways: an old Title Case
    name, or a newer name an older menu wrote otherwise). Where two names are
    one command's, the one written as the menus show it wins."""
    current = {key(name): name for name, _ in commands(window)}
    result = {}
    for name, keys in found.items():
        shown = current.get(key(name), name)
        if shown not in result or name == shown:
            result[shown] = keys
    return result


def mine(window):
    """Your shortcuts by the names the menus show now; saved again so when
    any was saved under an older name (a migration, once)."""
    saved = overrides(window.config)
    found = named(window, saved)
    if found != saved:
        window.config.set("shortcuts", found)
    return found


def apply(window):
    """Steed's shortcuts, then yours, on this window's commands."""
    mine_now = mine(window)
    for name, action in commands(window):
        defaults = _defaults(action)
        if name in mine_now:
            action.setShortcut(QKeySequence(mine_now[name]))
        else:
            action.setShortcuts([QKeySequence(k) for k in defaults])
    # Tooltips and labels that name a shortcut follow.
    shown = getattr(window, "show_shortcut_keys", None)
    if shown is not None:
        shown()


def keys_text(action) -> str:
    """The shortcuts a command has now, as tooltips show them ("Ctrl+R /
    F5"), or "" when it has none."""
    return " / ".join(
        key.toString(QKeySequence.SequenceFormat.NativeText)
        for key in action.shortcuts()
    )


def keys_by_label(window, labels) -> dict:
    """{command label: its shortcuts now} for the commands named, wherever
    they are in the window (pages that mention a shortcut show these), keyed
    as asked whatever the case the menus write the label in."""
    from PyQt6.QtGui import QAction

    wanted, found = {key(text): text for text in labels}, {}
    for action in window.findChildren(QAction):
        asked = wanted.get(key(label(action)))
        if asked is not None and asked not in found:
            found[asked] = keys_text(action)
    return found


def with_keys(text: str, keys: str) -> str:
    """ "Reload (Ctrl+R / F5)", or the text alone for a command without one."""
    return f"{text} ({keys})" if keys else text


def owner(window, sequence, besides=""):
    """The command that already has this shortcut (other than besides)."""
    wanted = QKeySequence(sequence)
    for name, action in commands(window):
        if (
            key(name) != key(besides)
            and not wanted.isEmpty()
            and wanted in action.shortcuts()
        ):
            return name
    return None


def command_name(window, name):
    """The name the menus show for a command named in any case, or name."""
    return next((n for n, _ in commands(window) if key(n) == key(name)), name)


def change(window, name, sequence):
    """Give a command a shortcut ("" for none); a command that had it loses
    it. Every window follows. Returns the name of that other command."""
    from PyQt6.QtWidgets import QApplication

    name = command_name(window, name)
    text = QKeySequence(sequence).toString(QKeySequence.SequenceFormat.PortableText)
    mine_now = mine(window)
    taken = owner(window, text, besides=name) if text else None
    if taken:
        mine_now[taken] = ""
    defaults = {n: _defaults(a) for n, a in commands(window)}
    if [text] == defaults.get(name):
        mine_now.pop(name, None)
    else:
        mine_now[name] = text
    window.config.set("shortcuts", mine_now)
    for other in QApplication.topLevelWidgets():
        if hasattr(other, "_layout_menus") and not getattr(other, "_closing", True):
            apply(other)
    return taken


def reset(window, name=None):
    """Steed's own shortcut back (for one command, or all)."""
    from PyQt6.QtWidgets import QApplication

    mine_now = {} if name is None else mine(window)
    if name is not None:
        mine_now.pop(command_name(window, name), None)
    window.config.set("shortcuts", mine_now)
    for other in QApplication.topLevelWidgets():
        if hasattr(other, "_layout_menus") and not getattr(other, "_closing", True):
            apply(other)
