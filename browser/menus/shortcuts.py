"""Your own keyboard shortcuts for the browser's commands.

Every command in the menus can take a different shortcut, or none. Changes
are kept in config.json ("shortcuts": {command id: "Ctrl+Shift+K" or ""}) by
the command's id (browser/menus/commands.py), so a shortcut stays with its command when
its label is reworded or shown in another language; something of yours in a
menu (an extension's item) is kept by its label. They apply to every window;
a shortcut taken from another command leaves that one without. Reset brings
back Steed's own.

Shortcuts saved before commands had ids were kept by the command's label, in
any case ("Command Palette…" from before menus went sentence case): mine()
finds each one's command and saves it again under its id, once; a name no
command has now (an automation's not loaded yet) is kept as it is.
"""

from PyQt6.QtGui import QKeySequence

from browser.menus import commands as command_ids
from browser.menus.menu_layout import key, label


def _entries(window):
    """[(saved key, name shown, action)] for every command in the window's
    menus, in menu order, each once."""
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
            if action.property("steed_not_offered"):
                continue  # Incognito or the private profile, not offered.
            if action.property("steed_alias"):
                continue  # Another way to a command listed already.
            name = label(action)
            saved = command_ids.saved_key(action)
            if name and saved not in seen:
                seen.add(saved)
                found.append((saved, name, action))

    for menu in window._layout_menus.values():
        walk(menu)
    return found


def commands(window, english=False):
    """[(name, action)] for every command in the window's menus, in menu
    order: named as the menus show them, or (english) by their English
    labels, as agents are told them."""
    return [
        (command_ids.english(action) if english else name, action)
        for _, name, action in _entries(window)
    ]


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
    "Pop Out Search Profile (Incognito)": "new_incognito_window",
    "Switch to Search Profile (Incognito)": "switch_to_incognito",
    "Agent Chat Tab": "agents_in_a_tab",
    "Data Panels": "agent_dashboards",
    "Access & Permissions…": "agent_permissions",
    "Task Permissions…": "approvals",
    "Restore closed tab": "restore_closed_tab",
    # One name each now, in every window (round 20's walk).
    "Switch to incognito": "switch_to_incognito",
    "Leave incognito": "switch_to_incognito",
    "Switch to private profile": "switch_to_private",
    "Leave private profile": "switch_to_private",
}


RENAMED_KEYS = {key(old): new for old, new in RENAMED.items()}


def overrides(config):
    """The shortcuts you changed, {saved key: keys}, as saved (a command
    renamed since under its id)."""
    raw = config.get("shortcuts", {})
    found = (
        {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
        if isinstance(raw, dict)
        else {}
    )
    for name in list(found):
        new = RENAMED_KEYS.get(key(name))
        if new is not None and new not in found:
            found[new] = found.pop(name)
    return found


def saved_name(name):
    """The key a shortcut named name is kept under: its command's id for a
    command's label (English or as shown, any case, or an older name), else
    name itself (something of yours). For shortcuts read from elsewhere (a
    settings file) with no window to look in."""
    return command_ids.by_label(name) or RENAMED_KEYS.get(key(name)) or name


def shown_name(name):
    """What people read for a saved key: its command's label in the language
    Steed is shown in, or the key itself."""
    from browser.i18n import tr

    return tr(command_ids.COMMANDS[name]) if name in command_ids.COMMANDS else name


def find(window, name):
    """(saved key, name shown, action) for a command named by its id, the
    key it is saved under, its label as shown or in English (any case), or
    an older name it had; None for one the window has no such command."""
    entries = _entries(window)
    for entry in entries:
        if entry[0] == name:
            return entry
    wanted = command_ids.by_label(name) or RENAMED_KEYS.get(key(name))
    for entry in entries:
        if (wanted and entry[0] == wanted) or key(entry[1]) == key(name):
            return entry
    return None


def mine(window):
    """Your shortcuts by their commands' saved keys; saved again so when any
    was saved under a label or a command's older name (a migration, once)."""
    saved = overrides(window.config)
    found = {}
    for name, keys in saved.items():
        entry = find(window, name)
        kept = entry[0] if entry is not None else name
        # Where two names are one command's, the one saved by its key wins.
        if kept not in found or name == kept:
            found[kept] = keys
    if found != window.config.get("shortcuts", {}):
        window.config.set("shortcuts", found)
    return found


def named(window, found, english=False):
    """found ({saved key or name: keys}) under the names the window's menus
    show (or English labels): what people and agents read."""
    result = {}
    for name, keys in found.items():
        entry = find(window, name)
        if entry is None:
            shown = name
        else:
            shown = command_ids.english(entry[2]) if english else entry[1]
        if shown not in result or (entry is not None and name == entry[0]):
            result[shown] = keys
    return result


def apply(window):
    """Steed's shortcuts, then yours, on this window's commands."""
    mine_now = mine(window)
    for saved, _, action in _entries(window):
        defaults = _defaults(action)
        if saved in mine_now:
            action.setShortcut(QKeySequence(mine_now[saved]))
        else:
            action.setShortcuts([QKeySequence(k) for k in defaults])
    # Tooltips and labels that name a shortcut follow.
    shown = getattr(window, "show_shortcut_keys", None)
    if shown is not None:
        shown()


def shown(keys) -> str:
    """Keys as the language Steed is shown in names them, as Qt's own menus
    do ("Ctrl+Shift+N"; "Ctrl+Maj+N" in French): every place Steed shows a
    shortcut (menus, the palette, tooltips, Steed's pages) says it this way,
    one convention per language (w18 design walk: menus said Ctrl+Shift, the
    tab strip and Settings Ctrl+Maj). keys: a QKeySequence or its text."""
    sequence = keys if isinstance(keys, QKeySequence) else QKeySequence(keys)
    return sequence.toString(QKeySequence.SequenceFormat.NativeText)


def keys_text(action) -> str:
    """The shortcuts a command has now, as tooltips show them ("Ctrl+R /
    F5"), or "" when it has none."""
    return " / ".join(shown(key) for key in action.shortcuts())


def keys_by_label(window, labels) -> dict:
    """{command label: its shortcuts now} for the commands named (by their
    English labels, as Steed's pages name them, or their ids), wherever they
    are in the window, keyed as asked whatever the case."""
    from PyQt6.QtGui import QAction

    wanted = {}
    for text in labels:
        wanted.setdefault(command_ids.by_label(text) or text, text)
        wanted.setdefault(key(text), text)
    found = {}
    for action in window.findChildren(QAction):
        asked = wanted.get(command_ids.id_of(action)) or wanted.get(key(label(action)))
        if asked is not None and asked not in found:
            found[asked] = keys_text(action)
    return found


def with_keys(text: str, keys: str) -> str:
    """ "Reload (Ctrl+R / F5)", or the text alone for a command without one."""
    return f"{text} ({keys})" if keys else text


def _owner(window, sequence, besides=""):
    """The (saved key, name, action) of the command that already has this
    shortcut, other than besides (named in any of find()'s ways), or None."""
    wanted = QKeySequence(sequence)
    other = find(window, besides) if besides else None
    for entry in _entries(window):
        if (
            (other is None or entry[0] != other[0])
            and not wanted.isEmpty()
            and wanted in entry[2].shortcuts()
        ):
            return entry
    return None


def owner(window, sequence, besides=""):
    """The command that already has this shortcut (other than besides), by
    the name the menus show."""
    entry = _owner(window, sequence, besides)
    return entry[1] if entry is not None else None


def command_name(window, name):
    """The name the menus show for a command named in any of find()'s
    ways, or name."""
    entry = find(window, name)
    return entry[1] if entry is not None else name


def _everywhere(window):
    from PyQt6.QtWidgets import QApplication

    for other in QApplication.topLevelWidgets():
        if hasattr(other, "_layout_menus") and not getattr(other, "_closing", True):
            apply(other)


def change(window, name, sequence):
    """Give a command a shortcut ("" for none); a command that had it loses
    it. Every window follows. Returns the name of that other command."""
    entry = find(window, name)
    saved = entry[0] if entry is not None else name
    text = QKeySequence(sequence).toString(QKeySequence.SequenceFormat.PortableText)
    mine_now = mine(window)
    taken = _owner(window, text, besides=saved) if text else None
    if taken is not None:
        mine_now[taken[0]] = ""
    defaults = {key: _defaults(action) for key, _, action in _entries(window)}
    if [text] == defaults.get(saved):
        mine_now.pop(saved, None)
    else:
        mine_now[saved] = text
    window.config.set("shortcuts", mine_now)
    _everywhere(window)
    return taken[1] if taken is not None else None


def reset(window, name=None):
    """Steed's own shortcut back (for one command, or all)."""
    mine_now = {} if name is None else mine(window)
    if name is not None:
        entry = find(window, name)
        mine_now.pop(entry[0] if entry is not None else name, None)
    window.config.set("shortcuts", mine_now)
    _everywhere(window)
