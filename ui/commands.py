"""Every command in Steed's menus by a stable id, apart from the words it
shows.

Labels used to be the keys: menu_layout's tables, saved shortcuts and the
palette's words named each command by its label. A label is display text
(it changes when it is reworded, and with the language Steed is shown in),
so each command has an id here and everything that keeps or looks up a
command uses it. COMMANDS gives each id its English label, the text
translators see.

Menus are still built where their actions live (browser_window), with their
English labels; assign() then gives each action its id, found by that label
(an action can also be named explicitly: name()). An action whose label no
command has is something of yours (a profile, a skill, a saved group), and
is found by its label as before.
"""

# Where an action keeps its id.
PROPERTY = "steed_command"

# id: English label. The menus first, by the ids layouts save them under
# (layout_preferences.MENU_ITEMS); then each menu's commands in its order.
COMMANDS = {
    "general": "Tools",
    "profile": "Profile",
    "tabs": "Tabs",
    "view": "View",
    "cookies": "Bookmarks and history",
    "agents": "Agents",
    # Tools
    "print": "Print…",
    "settings": "Settings…",
    "passwords": "Passwords…",
    "fill_login": "Fill login",
    "downloads": "Downloads…",
    "ad_blocking": "Ad blocking…",
    "website_permissions": "Website permissions…",
    "user_scripts_and_styles": "User scripts & styles…",
    "clear_browsing_data": "Clear browsing data…",
    "extensions": "Extensions",
    "manage_extensions": "Manage extensions…",
    "browse_web_store": "Browse Chrome Web Store",
    "add_from_web_store": "Add from Chrome Web Store link…",
    "pin_to_toolbar": "Pin to toolbar",
    "dictation": "Dictation",
    "dictate": "Dictate",
    "dictation_settings": "Dictation settings…",
    "customize": "Customize",
    "customize_new_tab": "Customize New Tab…",
    "layout_settings": "Layout settings…",
    "keyboard_shortcuts": "Keyboard shortcuts…",
    "search_keywords": "Search keywords…",
    "import_and_sync": "Import and sync",
    "import_from_another_browser": "Import from another browser…",
    "sync": "Sync…",
    "bitwarden": "Bitwarden…",
    "help": "Help",
    "welcome": "Welcome to Steed",
    "crash_log": "Crash log…",
    "quit": "Quit Steed",
    "tools_advanced": "Advanced",
    "every_setting": "Every setting by name (steed:config)…",
    # Profile
    "new_profile": "New profile…",
    "switch_profile": "Switch profile…",
    "manage_profiles": "Manage profiles…",
    "rename_profile": "Rename profile…",
    "delete_profile": "Delete profile…",
    "new_incognito_window": "New incognito window",
    "switch_to_incognito": "Switch to incognito",
    "quick_switch": "Quick switch",
    "open_profile_in_new_window": "Open profile in new window",
    "new_profile_in_new_window": "New profile in new window…",
    # Tabs
    "new_tab": "New tab",
    "new_window": "New window",
    "restore_closed_tab": "Restore closed tab",
    "reopen_closed_window": "Reopen closed window",
    "recently_closed_windows": "Recently closed windows",
    "close_tab": "Close tab",
    "close_window": "Close window",
    "back": "Back",
    "forward": "Forward",
    "reload": "Reload",
    "home": "Home",
    "tab_groups": "Tab groups",
    "tab_map": "Tab map",
    "set_tab_group": "Set current tab group…",
    "remove_tab_from_group": "Remove current tab from group",
    "collapse_expand_group": "Collapse / expand current group",
    "manage_tab_groups": "Manage tab groups…",
    "saved_groups": "Saved groups",
    "workspaces": "Workspaces",
    "switch_workspace": "Switch workspace…",
    "new_workspace": "New workspace…",
    "rename_workspace": "Rename this workspace…",
    "workspace_agents": "Agents in this workspace",
    "keep_tab_in_every_workspace": "Keep this tab in every workspace",
    "delete_workspace": "Delete this workspace…",
    "organize_tabs": "Organize tabs with agent…",
    "compare_tabs": "Compare tabs with agent…",
    "more_tab_tools": "More tab tools",
    "duplicate_tab": "Duplicate tab",
    "pin_tab": "Pin tab",
    "mute_tab": "Mute tab",
    "move_tab_to_new_window": "Move tab to new window",
    "next_tab": "Next tab",
    "previous_tab": "Previous tab",
    "save_all_tabs_as_group": "Save all tabs as group…",
    "session_history": "Session history…",
    "send_to_phone": "Send to your phone…",
    "history_topics": "Group my recent history into topics…",
    "site_apps_menu": "Site apps",
    "install_site_app": "Install this site as an app…",
    "site_apps": "Site apps…",
    # View
    "find_in_page": "Find in page…",
    "command_palette": "Command palette…",
    "zoom": "Zoom",
    "zoom_in": "Zoom in",
    "zoom_out": "Zoom out",
    "reset_zoom": "Reset zoom",
    "reader_view": "Reader view",
    "read_aloud": "Read aloud",
    "translate_page": "Translate page",
    "save_to_reading_list": "Save to reading list",
    "reading_list": "Reading list…",
    "full_screen": "Full screen",
    "bookmarks_bar": "Bookmarks bar",
    "bookmarks_bar_always": "Always show bookmarks bar",
    "bookmarks_bar_new_tab": "Show bookmarks bar on New Tab only",
    "bookmarks_bar_never": "Never show bookmarks bar",
    "save_page_as": "Save page as…",
    "take_screenshot": "Take screenshot",
    "save_full_page": "Save full page…",
    "save_visible_area": "Save visible area…",
    "copy_full_page": "Copy full page",
    "copy_visible_area": "Copy visible area",
    "edit_full_page": "Edit full page…",
    "edit_visible_area": "Edit visible area…",
    "split_view": "Split view with next tab",
    "close_split_view": "Close split view",
    "page_style": "Page style…",
    "reset_layout": "Reset layout",
    "your_pages": "Your pages…",
    "packs": "Packs…",
    "your_commands": "Your commands",
    "no_commands_yet": "No commands yet: add a user script set to run when you "
    "choose it",
    "manage_commands": "Manage commands…",
    "keyboard_navigation": "Keyboard navigation",
    "find_next": "Find next",
    "find_previous": "Find previous",
    "go_to_address_bar": "Go to address bar",
    "web_search": "Web search",
    "search_tabs": "Search tabs…",
    "search_history": "Search history…",
    "link_hints": "Follow a link with the keyboard",
    "link_hints_new_tab": "Open a link in a new tab with the keyboard",
    "appearance": "Appearance",
    "liquid_glass": "Liquid glass",
    "compact_mode": "Compact mode",
    "tabs_on_the_side": "Tabs on the side",
    "show_menu_bar": "Show top menu bar",
    "show_status_bar": "Show bottom status bar",
    "app_panel": "App panel",
    "find_bar_across": "Find bar across the page",
    "reset_page_style": "Reset page style…",
    "recover_previous_layout": "Recover previous layout",
    "import_layout": "Import layout…",
    "export_layout": "Export layout…",
    "media": "Media",
    "play_or_pause_media": "Play or pause media",
    "mini_player": "Mini player",
    "read_aloud_voice": "Read aloud voice…",
    "advanced": "Advanced",
    "view_page_source": "View page source",
    "developer_tools": "Developer tools",
    "toggle_developer_tools": "Toggle developer tools",
    "javascript_console": "JavaScript console",
    "inspect_element": "Inspect element",
    "dock_to_right": "Dock to right",
    "dock_to_bottom": "Dock to bottom",
    "separate_window": "Separate window",
    "memory_and_performance": "Memory & performance…",
    "engine_and_features": "Engine & features…",
    # Bookmarks and history
    "bookmark_this_page": "Bookmark this page…",
    "manage_bookmarks": "Manage bookmarks…",
    "browsing_history": "Browsing history…",
    "search_what_you_read": "Search what you've read…",
    "find_a_page_i_saw": "Find a page I saw…",
    "clear_browsing_history": "Clear browsing history…",
    "view_cookies": "View cookies…",
    "clear_all_cookies": "Clear all cookies",
    "global_cookies_for_site": "Use global cookies for this site…",
    # Agents
    "agent_sidebar": "Agent sidebar",
    "ask_about_this_page": "Ask about this page",
    "give_tab_control": "Give tab control…",
    "take_back_tab": "Take back tab",
    "watches": "Watches…",
    "automations": "Automations",
    "no_automations_yet": "No automations yet",
    "manage_automations": "Manage automations…",
    "agent_activity": "Agent activity",
    "pause_all_agents": "Pause all agents",
    "approve_all_agent_requests": "Approve all agent requests (unsafe)",
    "assistant_tour": "What can my assistant do?",
    "agent_settings": "Agent settings…",
    "agent_settings_menu": "Agent settings",
    "agents_in_a_tab": "Agents in a tab",
    "skills": "Skills",
    "manage_skills": "Manage skills…",
    "agent_dashboards": "Agent dashboards",
    "website_chats": "Website chats",
    "web_chat_dock": "Current tab in chat sidebar",
    "web_chat_share": "Share instructions with a chat…",
    "chatbot_relay": "Chatbot relay…",
    "add_an_assistant": "Add an assistant…",
    "agent_permissions": "Agent permissions…",
    "approvals": "Approvals…",
    "app_connections": "App connections…",
    "agent_file_library": "Agent file library…",
    "agent_connection_setup": "Agent connection setup…",
    "enable_local_agent_access": "Enable local agent access",
    "routines": "Routines…",
}


def shown(text):
    """A label's text as shown: "&&" is a literal "&", "..." is "…"."""
    text = text.replace("&&", "\0").replace("&", "").replace("\0", "&")
    return text[:-3] + "…" if text.endswith("...") else text


def key(text):
    """A label as a key: as shown, whatever its case and spacing ("Tab Map",
    "Tab map" and "&Tab map" are one key)."""
    return " ".join(shown(text).split()).casefold()


def label(action):
    """The text an action shows (see shown())."""
    return shown(action.text())


_BY_LABEL = {}


def by_label(text):
    """The id of the command with this label (as shown, see label()),
    whatever its case, or None."""
    if not _BY_LABEL:
        for command, english in COMMANDS.items():
            _BY_LABEL.setdefault(key(english), command)
    return _BY_LABEL.get(key(text))


def name(action, command):
    """Give an action (or a menu's action) its command's id; returns it."""
    action.setProperty(PROPERTY, command)
    return action


def id_of(action):
    """An action's command id: the one it was given, else the command its
    label names (kept on it from then on, so a later change of its text
    never changes it), else None (something of yours, found by its label)."""
    found = action.property(PROPERTY)
    if found:
        return found
    found = by_label(label(action))
    if found is not None:
        action.setProperty(PROPERTY, found)
    return found


def saved_key(action):
    """What saved settings call an action: its id, or (something of yours)
    its label as shown."""
    return id_of(action) or label(action)


def english(action):
    """The English label of an action's command, or its label as shown."""
    found = id_of(action)
    return COMMANDS[found] if found in COMMANDS else label(action)


def actions(menus):
    """Every action in the menus and their sub-menus (each menu's own action
    too), each once, in menu order."""
    found, seen = [], set()

    def walk(menu):
        if id(menu) in seen:
            return
        seen.add(id(menu))
        for action in menu.actions():
            if action.isSeparator():
                continue
            found.append(action)
            if action.menu() is not None:
                walk(action.menu())

    for menu in menus.values() if isinstance(menus, dict) else menus:
        if menu is None:
            continue
        found.append(menu.menuAction())
        walk(menu)
    return found


def assign(menus):
    """Give every action in the menus its command's id, from the English
    label it was made with. Run once the menus are built, before anything
    looks a command up."""
    for command, menu in menus.items() if isinstance(menus, dict) else ():
        if menu is not None and command in COMMANDS:
            name(menu.menuAction(), command)
    for action in actions(menus):
        id_of(action)
