"""How the browser's menus read: related items together, an icon for the
ones people look for, and labels written one way.

Menus are built where their actions live (browser_window); this only orders
them. Anything not named here keeps its place at the end, before Exit.

Labels are keys here (and for saved shortcuts): each is written once where
its action is made, and found by key() whatever its case, so a table, a saved
shortcut or a page naming it in another case ("Tab Map" for "Tab map") still
finds it.
"""

from PyQt6 import sip
from PyQt6.QtWidgets import QMenu

from ui import terms


def label(action):
    """The text as shown: "&&" is a literal "&", "..." is "…"."""
    return shown(action.text())


def shown(text):
    """A label's text as shown: "&&" is a literal "&", "..." is "…"."""
    text = text.replace("&&", "\0").replace("&", "").replace("\0", "&")
    return text[:-3] + "…" if text.endswith("...") else text


def key(text):
    """A label as a key: as shown, whatever its case and spacing ("Tab Map",
    "Tab map" and "&Tab map" are one key)."""
    return " ".join(shown(text).split()).casefold()


def find(table, text, default=None):
    """table's entry for a label (a dict keyed by labels), whatever its case."""
    folded = _FOLDED.get(id(table))
    if folded is None or folded[0] != len(table):
        folded = _FOLDED[id(table)] = (
            len(table),
            {key(k): v for k, v in table.items()},
        )
    return folded[1].get(key(text), default)


_FOLDED = {}


GROUPS = {
    # Tools: at most about seven items to a group, each group one kind (17
    # in one list, Bitwarden and Sync beside Customize New Tab: design
    # review). Bitwarden, Sync, Dictation and Search Keywords were buried
    # under More Tools (power review, round 10): each is in a group, or a
    # sub-menu, named for its kind (SUBMENUS: Customize, Import and Sync).
    "general": (
        ("Print…", "Settings…"),
        # Your passwords and what sites may do (User Scripts & Styles with
        # them: what power users reach for, two levels from ☰).
        (
            "Passwords…",
            "Fill login",
            "Downloads…",
            "Ad blocking…",
            "Website permissions…",
            "User scripts & styles…",
            "Clear browsing data…",
        ),
        ("Extensions", "Dictation"),
    ),
    "tabs": (
        (
            "New tab",
            "New window",
            "Restore closed tab",
            "Reopen closed window",
            "Recently closed windows",
            "Close tab",
            "Close window",
        ),
        ("Back", "Forward", "Reload", "Home"),
        ("Tab groups", "Saved groups", "Workspaces"),
        ("Organize tabs with agent…", "Compare tabs with agent…"),
    ),
    "view": (
        ("Find in page…", "Command palette…"),
        ("Zoom in", "Zoom out", "Reset zoom", "Reset zoom (100%)"),
        (
            "Reader view",
            "Read aloud",
            "Translate page",
            "Save to reading list",
            "Reading list…",
        ),
        ("Full screen", "Bookmarks bar"),
        (
            "Save page as…",
            "Take screenshot",
            "Split view with next tab",
            "Close split view",
        ),
        ("Page style…", "Reset layout"),
        ("Your pages…", "Packs…", "Your commands"),
    ),
    "cookies": (
        ("Bookmark this page…", "Manage bookmarks…"),
        (
            "Browsing history…",
            "Tabs from other devices",
            "Search what you've read…",
            "Find a page I saw…",
            "Clear browsing history…",
        ),
    ),
    # One short Agents menu of everyday items (17 were too many, and three
    # sub-menus read as three menus); the rest is in Settings → Agents.
    "agents": (
        # Take Back Tab shows only while an agent uses the tab in front.
        ("Agent sidebar", "Ask about this page", "Give tab control…", "Take back tab"),
        ("Watches…", "Automations", "Agent activity"),
        ("Pause all agents", "What can my assistant do?"),
        ("Agent settings…",),
    ),
}
# Items kept out of a menu, listed in Settings instead, and still found in the
# command palette under this name (they keep their shortcuts).
PALETTE_ONLY = {
    # Steed's about:config, for advanced use (Settings → Everything too).
    "general": ("Advanced", ("Every setting by name (steed:config)…",)),
    "agents": (
        "Agent settings",
        (
            "Agents in a tab",
            "Skills",
            "Agent dashboards",
            "Website chats",
            "Add an assistant…",
            "Agent permissions…",
            "Approvals…",
            "App connections…",
            "Agent file library…",
            "Agent connection setup…",
            "Enable local agent access",
        ),
    ),
}
# Items gathered into sub-menus near the end, out of the way of everyday use:
# each menu keeps what people reach for, and every command stays in the
# command palette and keeps its shortcut.
SUBMENUS = {
    "general": (
        # Making Steed yours: its look, keys and searches.
        (
            "Customize",
            (
                ("Customize New Tab…", "Layout settings…"),
                ("Keyboard shortcuts…", "Search keywords…"),
            ),
        ),
        # Bringing your things in, and keeping computers in step.
        (
            "Import and sync",
            (
                ("Import from another browser…", "Sync…", "Bitwarden…"),
                ("Export settings…", "Import settings…"),
            ),
        ),
        ("Help", (("Welcome to Steed", "Crash log…"),)),
    ),
    "tabs": (
        (
            "More tab tools",
            (
                ("Duplicate tab", "Pin tab", "Mute tab", "Move tab to new window"),
                ("Next tab", "Previous tab"),
                ("Save session…", "Sessions…", "Session history…"),
                ("Save all tabs as group…",),
                ("Send to your phone…", "Group my recent history into topics…"),
            ),
        ),
        ("Site apps", (("Install this site as an app…", "Site apps…"),)),
    ),
    "view": (
        (
            "Keyboard navigation",
            (
                ("Find next", "Find previous", "Go to address bar", "Web search"),
                (
                    "Next part of the window",
                    "Previous part of the window",
                    "This site's settings…",
                ),
                ("Search tabs…", "Search history…"),
                (
                    "Follow a link with the keyboard",
                    "Open a link in a new tab with the keyboard",
                ),
            ),
        ),
        (
            "Appearance",
            (
                ("Liquid glass", "Compact mode", "Tabs on the side"),
                ("Show top menu bar", "Show bottom status bar", "App panel"),
                ("Find bar across the page",),
                ("Reset page style…", "Recover previous layout"),
                ("Import layout…", "Export layout…"),
            ),
        ),
        (
            "Media",
            (("Play or pause media", "Mini player"), ("Read aloud voice…",)),
        ),
        (
            "Advanced",
            (
                ("View page source", "Developer tools"),
                ("Memory & performance…", "Engine & features…"),
            ),
        ),
    ),
}
# What each place agents work for you is for, in a few words: the Agents
# menu's tooltips and a new chat's list say the same (round 9: "What's the
# difference between Watches, Automations, Errands and Agent Activity?").
# (menu item, name, what it is for)
AGENT_PLACES = (
    (
        "Watches…",
        "Watches",
        terms.tip("watches"),
    ),
    (
        "Automations",
        "Automations",
        "a skill or question that runs on a schedule, or when something happens",
    ),
    ("Agent activity", "Agent activity", "what your agents did and used, day by day"),
)


def _place_tip(item):
    words = next(words for name, _, words in AGENT_PLACES if key(name) == key(item))
    return words[0].upper() + words[1:]


# What an item does, shown when you point at it (and in the status bar).
TIPS = {
    "Agent sidebar": "Open or close the chat with your assistant beside the page",
    "Agents in a tab": "The agent sidebar, with your chats, in a tab of its own",
    "Watches…": _place_tip("Watches…"),
    "Agent activity": _place_tip("Agent activity"),
    "Ask about this page": "Ask your assistant about the page in front, with the "
    "page attached",
    "Give tab control…": "Let your assistant use the tab in front: read it, "
    "scroll and fill it in; you choose whether it may press buttons",
    "Take back tab": "The tab in front comes back to you and the agent stops "
    "using it; the chat goes on",
    "Agent settings…": "Everything else for agents: permissions, skills, "
    "dashboards, website chats, connections and files",
    "Pause all agents": "Stop every agent until you resume: replies, tasks, "
    "automations and tab control",
    "What can my assistant do?": "A short tour of what your assistant can do here",
    "Skills": "Instructions you use often, saved to run in one go (type / in the chat)",
    "Automations": _place_tip("Automations"),
    # Steed's own words, each with an example (ui/terms.py; design reviews).
    "Agent dashboards": terms.tip("panels"),
    # The names alone didn't say what these are (power review).
    "Your pages…": terms.tip("pages"),
    "Packs…": terms.tip("packs"),
    "App panel": "Show your panel apps: "
    + terms.tip("apps")[0].lower()
    + terms.tip("apps")[1:],
    "Website chats": "Use a chatbot website (ChatGPT, Claude, Gemini…) in the "
    "chat sidebar",
    "Add an assistant…": "Connect another assistant: a model, a coding agent or "
    "your own",
    "Agent permissions…": "How much agents ask first, each site's rule, and what they may never do",
    "Approvals…": "The permissions you gave each chat or task, their "
    "steps and receipts; revoke them here",
    "App connections…": "Accounts and services agents may use through Steed",
    "Agent file library…": "Files and folders you share with your agents",
    "Agent connection setup…": "Connect an agent program from outside Steed (an "
    "editor or terminal agent)",
    "Enable local agent access": "Let agent programs on this computer connect to "
    "Steed for this browser run",
}
LAST = ("Close window", "Quit Steed")

# Icons (drawn in menu.js) for the items people look for.
ICONS = {
    "New tab": "plus",
    "Restore closed tab": "undo",
    "Close tab": "close",
    "Back": "back",
    "Forward": "forward",
    "Reload": "reload",
    "Home": "home",
    "Tab groups": "layers",
    "Saved groups": "layers",
    "Session history…": "clock",
    "Bookmark this page…": "star",
    "Manage bookmarks…": "bookmarks",
    "Organize tabs with agent…": "spark",
    "Compare tabs with agent…": "columns",
    "Settings…": "gear",
    "Print…": "print",
    "Keyboard shortcuts…": "keyboard",
    "New window": "window",
    "Full screen": "expand",
    "Bookmarks bar": "bookmarks",
    "Customize New Tab…": "brush",
    "Layout settings…": "layout",
    "Passwords…": "key",
    "Downloads…": "download",
    "Dictation": "mic",
    "Extensions": "puzzle",
    "Import from another browser…": "import",
    "Ad blocking…": "shield",
    "Website permissions…": "lock",
    "Clear browsing data…": "trash",
    "Quit Steed": "exit",
    "Find in page…": "search",
    "Command palette…": "command",
    "Zoom": "zoom-in",
    "Zoom in": "zoom-in",
    "Zoom out": "zoom-out",
    "Reader view": "book",
    "Read aloud": "speaker",
    "Translate page": "translate",
    "Take screenshot": "camera",
    "Save page as…": "save",
    "Page style…": "brush",
    "Developer tools": "code",
    "Agent sidebar": "spark",
    "Ask about this page": "chat",
    "Agent settings…": "gear",
    "Agents in a tab": "chat",
    "Watches…": "eye",
    "Routines…": "clock",
    "Website chats": "chat",
    "Agent permissions…": "lock",
    "New profile…": "user",
    "Switch profile…": "users",
    "Browsing history…": "clock",
    "Search what you've read…": "search",
    "View cookies…": "cookie",
    # The ☰ menu's rows all have one (icons on every row of a panel, or none).
    "New incognito window": "incognito",
    "Tools": "wrench",
    "Customize": "brush",
    "Import and sync": "import",
    "Profile": "user",
    "Tabs": "tab",
    "View": "panel",
    "Bookmarks and history": "bookmarks",
    "Agents": "spark",
}


# The browser menu's (☰) own items, above its sub-menus: what people open it
# for every day, as other browsers' menus have them.
EVERYDAY = (
    ("New tab", "New window", "New incognito window"),
    ("Browsing history…", "Downloads…", "Manage bookmarks…"),
    # Zoom − 100% + on one row (the everyday review missed it, and Find, Save
    # Page As and Quit, which Chrome's and Firefox's menus have).
    ("Zoom",),
    ("Print…", "Find in page…", "Save page as…"),
    ("Command palette…", "Settings…"),
)
# The ☰ menu's very last items, after its sub-menus.
EVERYDAY_LAST = ("Quit Steed",)


def everyday(menus, extra=None, groups=EVERYDAY):
    """groups' actions (EVERYDAY's by default), by group, found in the menus
    and their sub-menus; extra: {label: action} for items no menu holds."""
    found = {key(text): action for text, action in (extra or {}).items()}
    pending = [menu for menu in menus.values() if menu is not None]
    while pending:
        menu = pending.pop(0)
        for action in menu.actions():
            if action.menu() is not None:
                pending.append(action.menu())
            elif not action.isSeparator():
                found.setdefault(key(label(action)), action)
    return [
        [found[key(text)] for text in group if key(text) in found]
        for group in groups
        if any(key(text) in found for text in group)
    ]


def _members(by_label, texts):
    """The actions named by texts, in order: by_label is {key: action}."""
    return [by_label[key(text)] for text in texts if key(text) in by_label]


def tidy_separators(menu):
    """No separator first, last or twice in a row."""
    previous = True  # The start counts as one.
    for action in menu.actions():
        if action.isSeparator() and previous:
            menu.removeAction(action)
        else:
            previous = action.isSeparator()
    actions = menu.actions()
    while actions and actions[-1].isSeparator():
        menu.removeAction(actions.pop())


def tip(action):
    """Give an item its line saying what it does, unless it has one."""
    text = find(TIPS, label(action))
    if text and not action.statusTip():
        action.setStatusTip(text)


def arrange(menus):
    """Order each named menu by GROUPS, a separator between groups."""
    for name, groups in GROUPS.items():
        menu = menus.get(name)
        if menu is None or sip.isdeleted(menu):
            continue
        actions = [a for a in menu.actions() if not a.isSeparator()]
        for action in actions:
            tip(action)
        by_label = {}
        for action in actions:
            by_label.setdefault(key(label(action)), action)
        last_keys = {key(text) for text in LAST}
        placed, ordered = set(), []
        for group in groups:
            members = _members(by_label, group)
            if members:
                ordered.append(members)
                placed.update(id(a) for a in members)
        subs = []
        for title, sub_groups in SUBMENUS.get(name, ()):
            sub = QMenu(title, menu)
            for group in sub_groups:
                members = _members(by_label, group)
                if members and sub.actions():
                    sub.addSeparator()
                sub.addActions(members)
                placed.update(id(a) for a in members)
            if sub.actions():
                tip(sub.menuAction())
                subs.append(sub)
        hidden = None
        if name in PALETTE_ONLY:
            title, texts = PALETTE_ONLY[name]
            members = _members(by_label, texts)
            if members:
                hidden = QMenu(title, menu)
                hidden.addActions(members)
                placed.update(id(a) for a in members)
                # Not shown in the menu; the command palette still walks it.
                hidden.menuAction().setVisible(False)
                hidden.menuAction().setProperty("steed_palette", True)
        rest = [
            a for a in actions if id(a) not in placed and key(label(a)) not in last_keys
        ]
        last = [
            a for a in actions if id(a) not in placed and key(label(a)) in last_keys
        ]
        if rest:
            ordered.append(rest)
        if subs:
            ordered.append([sub.menuAction() for sub in subs])
        if last:  # Close Window and Quit stay at the very end.
            ordered.append(last)
        if hidden is not None:  # In the last group: no separator before it.
            if ordered:
                ordered[-1].append(hidden.menuAction())
            else:
                ordered.append([hidden.menuAction()])
        for action in menu.actions():
            menu.removeAction(action)
        for index, group in enumerate(ordered):
            if index:
                menu.addSeparator()
            menu.addActions(group)
