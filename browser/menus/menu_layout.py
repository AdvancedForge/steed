"""How the browser's menus read: related items together, an icon for the
ones people look for, and labels written one way.

Menus are built where their actions live (browser_window); this only orders
them. Anything not named here keeps its place at the end, before Exit.

Every table here names commands by their ids (browser/menus/commands.py), never by
their labels: a label is display text, reworded now and then and shown in
your language, while a command's id stays.
"""

from PyQt6 import sip
from PyQt6.QtWidgets import QMenu

from browser.i18n import N_, tr
from browser.menus import commands
from browser.menus.commands import (  # noqa: F401 (menu_layout.key)
    id_of,
    key,
    label,
    shown,
)
from browser.surfaces import terms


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
    # sub-menu, named for its kind (SUBMENUS: Customize, Import and sync).
    "general": (
        ("print", "settings"),
        # Your passwords and what sites may do (User Scripts & Styles with
        # them: what power users reach for, two levels from ☰).
        (
            "passwords",
            "fill_login",
            "downloads",
            "ad_blocking",
            "website_permissions",
            "user_scripts_and_styles",
            "clear_browsing_data",
        ),
        ("extensions", "dictation"),
    ),
    "tabs": (
        (
            "new_tab",
            "new_window",
            "restore_closed_tab",
            "reopen_closed_window",
            "recently_closed_windows",
            "close_tab",
            "close_window",
        ),
        ("back", "forward", "reload", "home"),
        ("tab_groups", "saved_groups", "workspaces", "containers"),
        ("organize_tabs",),
    ),
    "view": (
        ("find_in_page", "command_palette"),
        ("zoom_in", "zoom_out", "reset_zoom"),
        (
            "reader_view",
            "read_aloud",
            "translate_page",
            "save_to_reading_list",
            "reading_list",
        ),
        ("full_screen", "bookmarks_bar"),
        ("save_page_as", "take_screenshot", "split_view", "close_split_view"),
        ("page_style", "reset_layout"),
        ("your_pages", "packs", "your_commands"),
    ),
    "cookies": (
        ("bookmark_this_page", "manage_bookmarks"),
        (
            "browsing_history",
            "tabs_from_other_devices",
            "search_what_you_read",
            "find_a_page_i_saw",
            "clear_browsing_history",
        ),
    ),
    # One short Agents menu of everyday items (17 were too many, and three
    # sub-menus read as three menus); the rest is in Settings → Agents.
    "agents": (
        # Take Back Tab shows only while an agent uses the tab in front.
        ("agent_sidebar", "ask_about_this_page", "give_tab_control", "take_back_tab"),
        ("watches", "automations", "agent_activity"),
        ("pause_all_agents", "assistant_tour"),
        ("agent_settings",),
    ),
}
# Items kept out of a menu, listed in Settings instead, and still found in the
# command palette under this sub-menu (they keep their shortcuts).
PALETTE_ONLY = {
    # Steed's about:config, for advanced use (Settings → Everything too).
    "general": ("tools_advanced", ("every_setting",)),
    "agents": (
        "agent_settings_menu",
        (
            "agents_in_a_tab",
            "skills",
            "agent_dashboards",
            "website_chats",
            "add_an_assistant",
            "agent_permissions",
            "approvals",
            "app_connections",
            "agent_file_library",
            "agent_connection_setup",
            "enable_local_agent_access",
        ),
    ),
}
# Items gathered into sub-menus near the end, out of the way of everyday use:
# each menu keeps what people reach for, and every command stays in the
# command palette and keeps its shortcut. (sub-menu, groups of commands)
SUBMENUS = {
    "general": (
        # Making Steed yours: its look, keys and searches.
        (
            "customize",
            (
                ("customize_new_tab", "layout_settings"),
                ("keyboard_shortcuts", "search_keywords"),
            ),
        ),
        # Bringing your things in, and keeping computers in step.
        (
            "import_and_sync",
            (
                ("import_from_another_browser", "sync", "bitwarden"),
                ("export_settings", "import_settings"),
            ),
        ),
        ("help", (("welcome", "crash_log"),)),
    ),
    "tabs": (
        (
            "more_tab_tools",
            (
                ("duplicate_tab", "pin_tab", "mute_tab", "move_tab_to_new_window"),
                ("next_tab", "previous_tab"),
                ("save_session", "sessions", "session_history"),
                ("save_all_tabs_as_group",),
                ("send_to_phone", "history_topics", "compare_tabs"),
            ),
        ),
        ("site_apps_menu", (("install_site_app", "site_apps"),)),
    ),
    "view": (
        (
            "keyboard_navigation",
            (
                ("find_next", "find_previous", "go_to_address_bar", "web_search"),
                ("next_part_of_window", "previous_part_of_window", "site_settings"),
                ("search_tabs", "search_history"),
                ("link_hints", "link_hints_new_tab"),
            ),
        ),
        (
            "appearance",
            (
                ("liquid_glass", "compact_mode", "tabs_on_the_side"),
                ("show_menu_bar", "show_status_bar", "app_panel"),
                ("find_bar_across",),
                ("reset_page_style", "recover_previous_layout"),
                ("import_layout", "export_layout"),
            ),
        ),
        (
            "media",
            (("play_or_pause_media", "mini_player"), ("read_aloud_voice",)),
        ),
        (
            "advanced",
            (
                ("view_page_source", "developer_tools"),
                ("memory_and_performance", "engine_and_features"),
            ),
        ),
    ),
}
# What each place agents work for you is for, in a few words: the Agents
# menu's tooltips and a new chat's list say the same (round 9: "What's the
# difference between Watches, Automations, Errands and Agent Activity?").
# (command, name, what it is for)
AGENT_PLACES = (
    ("watches", "Watches", terms.tip("watches")),
    (
        "automations",
        "Automations",
        "a skill or question that runs on a schedule, or when something happens",
    ),
    ("agent_activity", "Agent activity", "what your agents did and used, day by day"),
)


def _place_tip(command):
    words = next(words for item, _, words in AGENT_PLACES if item == command)
    return words[0].upper() + words[1:]


# What an item does, shown when you point at it (and in the status bar).
TIPS = {
    # The words stay with the kind, whatever Settings → Privacy offers.
    "new_incognito_window": N_(
        "A window that starts empty and forgets everything once it and the "
        "windows opened from it close"
    ),
    "new_private_window": N_(
        "The private profile: its windows share its sign-ins until Steed quits "
        "or you forget it"
    ),
    "forget_private_profile": N_(
        "Close the private profile's windows and forget its sign-ins and site data now"
    ),
    "agent_sidebar": N_("Open or close the chat with your assistant beside the page"),
    "agents_in_a_tab": N_("The agent sidebar, with your chats, in a tab of its own"),
    "watches": _place_tip("watches"),
    "agent_activity": _place_tip("agent_activity"),
    "ask_about_this_page": N_(
        "Ask your assistant about the page in front, with the page attached"
    ),
    "give_tab_control": N_(
        "Let your assistant use the tab in front: read it, scroll and fill it "
        "in; you choose whether it may press buttons"
    ),
    "take_back_tab": N_(
        "The tab in front comes back to you and the agent stops using it; the "
        "chat goes on"
    ),
    "agent_settings": N_(
        "Everything else for agents: permissions, skills, dashboards, website "
        "chats, connections and files"
    ),
    "pause_all_agents": N_(
        "Stop every agent until you resume: replies, tasks, automations and tab control"
    ),
    "assistant_tour": N_("A short tour of what your assistant can do here"),
    "skills": N_(
        "Instructions you use often, saved to run in one go (type / in the chat)"
    ),
    "automations": _place_tip("automations"),
    # Steed's own words, each with an example (browser/surfaces/terms.py; design reviews).
    "agent_dashboards": terms.tip("panels"),
    # The names alone didn't say what these are (power review).
    "your_pages": terms.tip("pages"),
    "packs": terms.tip("packs"),
    "app_panel": "Show your panel apps: "
    + terms.tip("apps")[0].lower()
    + terms.tip("apps")[1:],
    "website_chats": N_(
        "Use a chatbot website (ChatGPT, Claude, Gemini…) in the chat sidebar"
    ),
    "add_an_assistant": N_(
        "Connect another assistant: a model, a coding agent or your own"
    ),
    "agent_permissions": N_(
        "How much agents ask first, each site's rule, and what they may never do"
    ),
    "approvals": N_(
        "The permissions you gave each chat or task, their steps and receipts; "
        "revoke them here"
    ),
    "app_connections": N_("Accounts and services agents may use through Steed"),
    "agent_file_library": N_("Files and folders you share with your agents"),
    "agent_connection_setup": N_(
        "Connect an agent program from outside Steed (an editor or terminal agent)"
    ),
    "enable_local_agent_access": N_(
        "Let agent programs on this computer connect to Steed for this browser run"
    ),
}
LAST = ("close_window", "quit")

# Icons (drawn in menu.js) for the items people look for.
ICONS = {
    "new_tab": "plus",
    # Tabs › Containers: with each container's colour dot between them.
    "new_tab_in_container": "tab",
    "new_container": "plus",
    "manage_containers": "gear",
    "restore_closed_tab": "undo",
    "close_tab": "close",
    "back": "back",
    "forward": "forward",
    "reload": "reload",
    "home": "home",
    "tab_groups": "layers",
    "saved_groups": "layers",
    "session_history": "clock",
    "bookmark_this_page": "star",
    "manage_bookmarks": "bookmarks",
    "organize_tabs": "spark",
    "compare_tabs": "columns",
    "settings": "gear",
    "print": "print",
    "keyboard_shortcuts": "keyboard",
    "new_window": "window",
    "full_screen": "expand",
    "bookmarks_bar": "bookmarks",
    "customize_new_tab": "brush",
    "layout_settings": "layout",
    "passwords": "key",
    "downloads": "download",
    "dictation": "mic",
    "extensions": "puzzle",
    "import_from_another_browser": "import",
    "ad_blocking": "shield",
    "website_permissions": "lock",
    "clear_browsing_data": "trash",
    "quit": "exit",
    "find_in_page": "search",
    "command_palette": "command",
    "zoom": "zoom-in",
    "zoom_in": "zoom-in",
    "zoom_out": "zoom-out",
    "reader_view": "book",
    "read_aloud": "speaker",
    "translate_page": "translate",
    "take_screenshot": "camera",
    "save_page_as": "save",
    "page_style": "brush",
    "developer_tools": "code",
    "agent_sidebar": "spark",
    "ask_about_this_page": "chat",
    "agent_settings": "gear",
    "agents_in_a_tab": "chat",
    "watches": "eye",
    "routines": "clock",
    "website_chats": "chat",
    "agent_permissions": "lock",
    "new_profile": "user",
    "switch_profile": "users",
    "browsing_history": "clock",
    "search_what_you_read": "search",
    "view_cookies": "cookie",
    # The ☰ menu's rows all have one (icons on every row of a panel, or none).
    "new_incognito_window": "incognito",
    "new_private_window": "private",
    "general": "wrench",
    "customize": "brush",
    "import_and_sync": "import",
    "profile": "user",
    "tabs": "tab",
    "view": "panel",
    "cookies": "bookmarks",
    "agents": "spark",
}


def icon(action):
    """The icon menu.js draws for an action, or ""."""
    return ICONS.get(id_of(action), "")


# The browser menu's (☰) own items, above its sub-menus: what people open it
# for every day, as other browsers' menus have them.
EVERYDAY = (
    # Incognito, the private profile or both, as Settings → Privacy offers
    # them (the others are hidden).
    ("new_tab", "new_window", "new_incognito_window", "new_private_window"),
    ("browsing_history", "downloads", "manage_bookmarks"),
    # Zoom − 100% + on one row (the everyday review missed it, and Find, Save
    # Page As and Quit, which Chrome's and Firefox's menus have).
    ("zoom",),
    ("print", "find_in_page", "save_page_as"),
    ("command_palette", "settings"),
)
# The ☰ menu's very last items, after its sub-menus.
EVERYDAY_LAST = ("quit",)


def everyday(menus, extra=None, groups=EVERYDAY):
    """groups' actions (EVERYDAY's by default), by group, found in the menus
    and their sub-menus; extra: {command: action} for items no menu holds."""
    found = dict(extra or {})
    pending = [menu for menu in menus.values() if menu is not None]
    while pending:
        menu = pending.pop(0)
        for action in menu.actions():
            if action.menu() is not None:
                pending.append(action.menu())
            elif not action.isSeparator() and id_of(action):
                found.setdefault(id_of(action), action)
    return [
        [found[command] for command in group if command in found]
        for group in groups
        if any(command in found for command in group)
    ]


def _members(by_command, group):
    """The actions of a group's commands, in order: by_command is {id:
    action}."""
    return [by_command[command] for command in group if command in by_command]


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
    """Give an item its line saying what it does, unless it has one (in the
    language Steed is shown in: those of browser/surfaces/terms.py stay in English)."""
    text = TIPS.get(id_of(action))
    if text and not action.statusTip():
        action.setStatusTip(tr(text))


def submenu(command, parent):
    """A sub-menu for a command (SUBMENUS, PALETTE_ONLY), titled and named."""
    menu = QMenu(commands.text(command), parent)
    commands.name(menu.menuAction(), command)
    return menu


def arrange(menus):
    """Order each named menu by GROUPS, a separator between groups."""
    for name, groups in GROUPS.items():
        menu = menus.get(name)
        if menu is None or sip.isdeleted(menu):
            continue
        actions = [a for a in menu.actions() if not a.isSeparator()]
        for action in actions:
            tip(action)
        by_command = {}
        for action in actions:
            if id_of(action):
                by_command.setdefault(id_of(action), action)
        placed, ordered = set(), []
        for group in groups:
            members = _members(by_command, group)
            if members:
                ordered.append(members)
                placed.update(id(a) for a in members)
        subs = []
        for title, sub_groups in SUBMENUS.get(name, ()):
            sub = submenu(title, menu)
            for group in sub_groups:
                members = _members(by_command, group)
                if members and sub.actions():
                    sub.addSeparator()
                sub.addActions(members)
                placed.update(id(a) for a in members)
            if sub.actions():
                tip(sub.menuAction())
                subs.append(sub)
        hidden = None
        if name in PALETTE_ONLY:
            title, group = PALETTE_ONLY[name]
            members = _members(by_command, group)
            if members:
                hidden = submenu(title, menu)
                hidden.addActions(members)
                placed.update(id(a) for a in members)
                # Not shown in the menu; the command palette still walks it.
                hidden.menuAction().setVisible(False)
                hidden.menuAction().setProperty("steed_palette", True)
        rest = [a for a in actions if id(a) not in placed and id_of(a) not in LAST]
        last = [a for a in actions if id(a) not in placed and id_of(a) in LAST]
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
