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
            "Fill Login",
            "Downloads…",
            "Ad Blocking…",
            "Website Permissions…",
            "User Scripts & Styles…",
            "Clear Browsing Data…",
        ),
        ("Extensions", "Dictation"),
    ),
    "tabs": (
        (
            "New Tab",
            "New Window",
            "Restore Closed Tab",
            "Reopen Closed Window",
            "Recently Closed Windows",
            "Close Tab",
            "Close Window",
        ),
        ("Back", "Forward", "Reload", "Home"),
        ("Tab Groups", "Saved Groups", "Workspaces"),
        ("Organize Tabs with Agent…", "Compare Tabs with Agent…"),
    ),
    "view": (
        ("Find in Page…", "Command Palette…"),
        ("Zoom In", "Zoom Out", "Reset Zoom", "Reset Zoom (100%)"),
        (
            "Reader View",
            "Read Aloud",
            "Translate Page",
            "Save to Reading List",
            "Reading List…",
        ),
        ("Full Screen", "Bookmarks Bar"),
        (
            "Save Page As…",
            "Take Screenshot",
            "Split View with Next Tab",
            "Close Split View",
        ),
        ("Page Style…", "Reset Layout"),
        ("Your Pages…", "Packs…", "Your Commands"),
    ),
    "cookies": (
        ("Bookmark This Page…", "Manage Bookmarks…"),
        (
            "Browsing History…",
            "Search What You've Read…",
            "Find a Page I Saw…",
            "Clear Browsing History…",
        ),
    ),
    # One short Agents menu of everyday items (17 were too many, and three
    # sub-menus read as three menus); the rest is in Settings → Agents.
    "agents": (
        # Take Back Tab shows only while an agent uses the tab in front.
        ("Agent Sidebar", "Ask About This Page", "Give Tab Control…", "Take Back Tab"),
        ("Watches…", "Automations", "Agent Activity"),
        ("Pause All Agents", "What Can My Assistant Do?"),
        ("Agent Settings…",),
    ),
}
# Items kept out of a menu, listed in Settings instead, and still found in the
# command palette under this name (they keep their shortcuts).
PALETTE_ONLY = {
    # Steed's about:config, for advanced use (Settings → Everything too).
    "general": ("Advanced", ("Every Setting by Name (steed:config)…",)),
    "agents": (
        "Agent Settings",
        (
            "Agents in a Tab",
            "Skills",
            "Agent Dashboards",
            "Website Chats",
            "Add an Assistant…",
            "Agent Permissions…",
            "Approvals…",
            "App Connections…",
            "Agent File Library…",
            "Agent Connection Setup…",
            "Enable Local Agent Access",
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
                ("Customize New Tab…", "Layout Settings…"),
                ("Keyboard Shortcuts…", "Search Keywords…"),
            ),
        ),
        # Bringing your things in, and keeping computers in step.
        (
            "Import and Sync",
            (("Import from Another Browser…", "Sync…", "Bitwarden…"),),
        ),
        ("Help", (("Welcome to Steed", "Crash Log…"),)),
    ),
    "tabs": (
        (
            "More Tab Tools",
            (
                ("Duplicate Tab", "Pin Tab", "Mute Tab", "Move Tab to New Window"),
                ("Next Tab", "Previous Tab"),
                ("Save All Tabs as Group…", "Session History…"),
                ("Send to Your Phone…", "Group My Recent History into Topics…"),
            ),
        ),
        ("Site Apps", (("Install This Site as an App…", "Site Apps…"),)),
    ),
    "view": (
        (
            "Keyboard Navigation",
            (
                ("Find Next", "Find Previous", "Go to Address Bar", "Web Search"),
                ("Search Tabs…", "Search History…"),
                (
                    "Follow a Link with the Keyboard",
                    "Open a Link in a New Tab with the Keyboard",
                ),
            ),
        ),
        (
            "Appearance",
            (
                ("Liquid Glass", "Compact Mode", "Tabs on the Side"),
                ("Show Top Menu Bar", "Show Bottom Status Bar", "App Panel"),
                ("Find Bar Across the Page",),
                ("Reset Page Style…", "Recover Previous Layout"),
                ("Import Layout…", "Export Layout…"),
            ),
        ),
        (
            "Media",
            (("Play or Pause Media", "Mini Player"), ("Read Aloud Voice…",)),
        ),
        (
            "Advanced",
            (
                ("View Page Source", "Developer Tools"),
                ("Memory & Performance…", "Engine & Features…"),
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
    ("Agent Activity", "Agent Activity", "what your agents did and used, day by day"),
)


def _place_tip(item):
    words = next(words for name, _, words in AGENT_PLACES if key(name) == key(item))
    return words[0].upper() + words[1:]


# What an item does, shown when you point at it (and in the status bar).
TIPS = {
    "Agent Sidebar": "Open or close the chat with your assistant beside the page",
    "Agents in a Tab": "The agent sidebar, with your chats, in a tab of its own",
    "Watches…": _place_tip("Watches…"),
    "Agent Activity": _place_tip("Agent Activity"),
    "Ask About This Page": "Ask your assistant about the page in front, with the "
    "page attached",
    "Give Tab Control…": "Let your assistant use the tab in front: read it, "
    "scroll and fill it in; you choose whether it may press buttons",
    "Take Back Tab": "The tab in front comes back to you and the agent stops "
    "using it; the chat goes on",
    "Agent Settings…": "Everything else for agents: permissions, skills, "
    "dashboards, website chats, connections and files",
    "Pause All Agents": "Stop every agent until you resume: replies, tasks, "
    "automations and tab control",
    "What Can My Assistant Do?": "A short tour of what your assistant can do here",
    "Skills": "Instructions you use often, saved to run in one go (type / in the chat)",
    "Automations": _place_tip("Automations"),
    # Steed's own words, each with an example (ui/terms.py; design reviews).
    "Agent Dashboards": terms.tip("panels"),
    # The names alone didn't say what these are (power review).
    "Your Pages…": terms.tip("pages"),
    "Packs…": terms.tip("packs"),
    "App Panel": "Show your panel apps: "
    + terms.tip("apps")[0].lower()
    + terms.tip("apps")[1:],
    "Website Chats": "Use a chatbot website (ChatGPT, Claude, Gemini…) in the "
    "chat sidebar",
    "Add an Assistant…": "Connect another assistant: a model, a coding agent or "
    "your own",
    "Agent Permissions…": "How much agents ask first, each site's rule, and what they may never do",
    "Approvals…": "The permissions you gave each chat or task, their "
    "steps and receipts; revoke them here",
    "App Connections…": "Accounts and services agents may use through Steed",
    "Agent File Library…": "Files and folders you share with your agents",
    "Agent Connection Setup…": "Connect an agent program from outside Steed (an "
    "editor or terminal agent)",
    "Enable Local Agent Access": "Let agent programs on this computer connect to "
    "Steed for this browser run",
}
LAST = ("Close Window", "Quit Steed")

# Icons (drawn in menu.js) for the items people look for.
ICONS = {
    "New Tab": "plus",
    "Restore Closed Tab": "undo",
    "Close Tab": "close",
    "Back": "back",
    "Forward": "forward",
    "Reload": "reload",
    "Home": "home",
    "Tab Groups": "layers",
    "Saved Groups": "layers",
    "Session History…": "clock",
    "Bookmark This Page…": "star",
    "Manage Bookmarks…": "bookmarks",
    "Organize Tabs with Agent…": "spark",
    "Compare Tabs with Agent…": "columns",
    "Settings…": "gear",
    "Print…": "print",
    "Keyboard Shortcuts…": "keyboard",
    "New Window": "window",
    "Full Screen": "expand",
    "Bookmarks Bar": "bookmarks",
    "Customize New Tab…": "brush",
    "Layout Settings…": "layout",
    "Passwords…": "key",
    "Downloads…": "download",
    "Dictation": "mic",
    "Extensions": "puzzle",
    "Import from Another Browser…": "import",
    "Ad Blocking…": "shield",
    "Website Permissions…": "lock",
    "Clear Browsing Data…": "trash",
    "Quit Steed": "exit",
    "Find in Page…": "search",
    "Command Palette…": "command",
    "Zoom": "zoom-in",
    "Zoom In": "zoom-in",
    "Zoom Out": "zoom-out",
    "Reader View": "book",
    "Read Aloud": "speaker",
    "Translate Page": "translate",
    "Take Screenshot": "camera",
    "Save Page As…": "save",
    "Page Style…": "brush",
    "Developer Tools": "code",
    "Agent Sidebar": "spark",
    "Ask About This Page": "chat",
    "Agent Settings…": "gear",
    "Agents in a Tab": "chat",
    "Watches…": "eye",
    "Routines…": "clock",
    "Website Chats": "chat",
    "Agent Permissions…": "lock",
    "New Profile…": "user",
    "Switch Profile…": "users",
    "Browsing History…": "clock",
    "Search What You've Read…": "search",
    "View Cookies…": "cookie",
    # The ☰ menu's rows all have one (icons on every row of a panel, or none).
    "New Incognito Window": "incognito",
    "Tools": "wrench",
    "Customize": "brush",
    "Import and Sync": "import",
    "Profile": "user",
    "Tabs": "tab",
    "View": "panel",
    "Bookmarks and History": "bookmarks",
    "Agents": "spark",
}


# The browser menu's (☰) own items, above its sub-menus: what people open it
# for every day, as other browsers' menus have them.
EVERYDAY = (
    ("New Tab", "New Window", "New Incognito Window"),
    ("Browsing History…", "Downloads…", "Manage Bookmarks…"),
    # Zoom − 100% + on one row (the everyday review missed it, and Find, Save
    # Page As and Quit, which Chrome's and Firefox's menus have).
    ("Zoom",),
    ("Print…", "Find in Page…", "Save Page As…"),
    ("Command Palette…", "Settings…"),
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
