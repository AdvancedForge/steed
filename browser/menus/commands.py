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

from browser.i18n import N_, language, tr

# Where an action keeps its id.
PROPERTY = "steed_command"

# id: English label, marked for translation (shown as tr(label)). The menus
# first, by the ids layouts save them under (layout_preferences.MENU_ITEMS);
# then each menu's commands in its order.
COMMANDS = {
    "general": N_("Tools"),
    "profile": N_("Profile"),
    "tabs": N_("Tabs"),
    "view": N_("View"),
    "cookies": N_("Bookmarks and history"),
    "agents": N_("Agents"),
    # Tools
    "print": N_("Print…"),
    "settings": N_("Settings…"),
    "passwords": N_("Passwords…"),
    "fill_login": N_("Fill login"),
    "downloads": N_("Downloads…"),
    "ad_blocking": N_("Ad blocking…"),
    "website_permissions": N_("Website permissions…"),
    "user_scripts_and_styles": N_("User scripts & styles…"),
    "clear_browsing_data": N_("Clear browsing data…"),
    "extensions": N_("Extensions"),
    "manage_extensions": N_("Manage extensions…"),
    "browse_web_store": N_("Browse Chrome Web Store"),
    "add_from_web_store": N_("Add from Chrome Web Store link…"),
    "pin_to_toolbar": N_("Pin to toolbar"),
    "dictation": N_("Dictation"),
    "dictate": N_("Dictate"),
    "dictation_settings": N_("Dictation settings…"),
    "customize": N_("Customize"),
    "customize_new_tab": N_("Customize New Tab…"),
    "layout_settings": N_("Layout settings…"),
    "keyboard_shortcuts": N_("Keyboard shortcuts…"),
    "search_keywords": N_("Search keywords…"),
    "import_and_sync": N_("Import and sync"),
    "import_from_another_browser": N_("Import from another browser…"),
    "sync": N_("Sync…"),
    "bitwarden": N_("Bitwarden…"),
    "export_settings": N_("Export settings…"),
    "import_settings": N_("Import settings…"),
    "help": N_("Help"),
    "welcome": N_("Welcome to Steed"),
    "crash_log": N_("Crash log…"),
    "quit": N_("Quit Steed"),
    "tools_advanced": N_("Advanced"),
    "every_setting": N_("Every setting by name (steed:config)…"),
    # Profile
    "new_profile": N_("New profile…"),
    "switch_profile": N_("Switch profile…"),
    "manage_profiles": N_("Manage profiles…"),
    "rename_profile": N_("Rename profile…"),
    "delete_profile": N_("Delete profile…"),
    "new_incognito_window": N_("New incognito window"),
    "new_private_window": N_("New private profile window"),
    # One name each, whichever window it is used in (it was "Leave
    # incognito" in one, so Keyboard shortcuts named it after the window it
    # was opened from: the walk after round 20).
    "switch_to_incognito": N_("Switch to incognito and back"),
    "switch_to_private": N_("Switch to private profile and back"),
    "forget_private_profile": N_("Forget private profile"),
    "quick_switch": N_("Quick switch"),
    "open_profile_in_new_window": N_("Open profile in new window"),
    "new_profile_in_new_window": N_("New profile in new window…"),
    # Tabs
    "new_tab": N_("New tab"),
    "new_window": N_("New window"),
    "restore_closed_tab": N_("Reopen closed tab"),
    "reopen_closed_window": N_("Reopen closed window"),
    "recently_closed_windows": N_("Recently closed windows"),
    "close_tab": N_("Close tab"),
    "close_window": N_("Close window"),
    "back": N_("Back"),
    "forward": N_("Forward"),
    "reload": N_("Reload"),
    "home": N_("Home"),
    "tab_groups": N_("Tab groups"),
    "tab_map": N_("Tab map"),
    "set_tab_group": N_("Set current tab group…"),
    "remove_tab_from_group": N_("Remove current tab from group"),
    "collapse_expand_group": N_("Collapse / expand current group"),
    "manage_tab_groups": N_("Manage tab groups…"),
    "saved_groups": N_("Saved groups"),
    "workspaces": N_("Workspaces"),
    # Tabs with their own sign-ins within a profile (browser/profiles/containers.py).
    "containers": N_("Containers"),
    "new_tab_in_container": N_("New tab in container…"),
    "new_container": N_("New container…"),
    "manage_containers": N_("Manage containers…"),
    "switch_workspace": N_("Switch workspace…"),
    "new_workspace": N_("New workspace…"),
    "rename_workspace": N_("Rename this workspace…"),
    "workspace_agents": N_("Agents in this workspace"),
    "keep_tab_in_every_workspace": N_("Keep this tab in every workspace"),
    "delete_workspace": N_("Delete this workspace…"),
    "organize_tabs": N_("Organize tabs with agent…"),
    "compare_tabs": N_("Compare tabs with agent…"),
    "more_tab_tools": N_("More tab tools"),
    "duplicate_tab": N_("Duplicate tab"),
    "pin_tab": N_("Pin tab"),
    "mute_tab": N_("Mute tab"),
    "move_tab_to_new_window": N_("Move tab to new window"),
    "next_tab": N_("Next tab"),
    "previous_tab": N_("Previous tab"),
    "save_session": N_("Save session…"),
    "sessions": N_("Sessions…"),
    "save_all_tabs_as_group": N_("Save all tabs as group…"),
    "session_history": N_("Session history…"),
    "send_to_phone": N_("Send to your phone…"),
    "history_topics": N_("Group my recent history into topics…"),
    "site_apps_menu": N_("Site apps"),
    "install_site_app": N_("Install this site as an app…"),
    "site_apps": N_("Site apps…"),
    # View
    "find_in_page": N_("Find in page…"),
    "command_palette": N_("Command palette…"),
    "zoom": N_("Zoom"),
    "zoom_in": N_("Zoom in"),
    "zoom_out": N_("Zoom out"),
    "reset_zoom": N_("Reset zoom"),
    "reader_view": N_("Reader view"),
    "read_aloud": N_("Read aloud"),
    "translate_page": N_("Translate page"),
    "save_to_reading_list": N_("Save to reading list"),
    "reading_list": N_("Reading list…"),
    "full_screen": N_("Full screen"),
    "bookmarks_bar": N_("Bookmarks bar"),
    "bookmarks_bar_always": N_("Always show bookmarks bar"),
    "bookmarks_bar_new_tab": N_("Show bookmarks bar on New Tab only"),
    "bookmarks_bar_never": N_("Never show bookmarks bar"),
    "save_page_as": N_("Save page as…"),
    "take_screenshot": N_("Take screenshot"),
    "save_full_page": N_("Save full page…"),
    "save_visible_area": N_("Save visible area…"),
    "copy_full_page": N_("Copy full page"),
    "copy_visible_area": N_("Copy visible area"),
    "edit_full_page": N_("Edit full page…"),
    "edit_visible_area": N_("Edit visible area…"),
    "split_view": N_("Split view with next tab"),
    "close_split_view": N_("Close split view"),
    "page_style": N_("Page style…"),
    "reset_layout": N_("Reset layout"),
    "your_pages": N_("Your pages…"),
    "packs": N_("Packs…"),
    "your_commands": N_("Your commands"),
    "no_commands_yet": N_(
        "No commands yet: add a user script set to run when you choose it"
    ),
    "manage_commands": N_("Manage commands…"),
    "keyboard_navigation": N_("Keyboard navigation"),
    "find_next": N_("Find next"),
    "find_previous": N_("Find previous"),
    "go_to_address_bar": N_("Go to address bar"),
    "web_search": N_("Web search"),
    "next_part_of_window": N_("Next part of the window"),
    "previous_part_of_window": N_("Previous part of the window"),
    "site_settings": N_("This site's settings…"),
    "search_tabs": N_("Search tabs…"),
    "search_history": N_("Search history…"),
    "link_hints": N_("Follow a link with the keyboard"),
    "link_hints_new_tab": N_("Open a link in a new tab with the keyboard"),
    "appearance": N_("Appearance"),
    "liquid_glass": N_("Liquid glass"),
    "compact_mode": N_("Compact mode"),
    "tabs_on_the_side": N_("Tabs on the side"),
    "show_menu_bar": N_("Show top menu bar"),
    "show_status_bar": N_("Show bottom status bar"),
    "app_panel": N_("App panel"),
    "find_bar_across": N_("Find bar across the page"),
    "reset_page_style": N_("Reset page style…"),
    "recover_previous_layout": N_("Recover previous layout"),
    "import_layout": N_("Import layout…"),
    "export_layout": N_("Export layout…"),
    "media": N_("Media"),
    "play_or_pause_media": N_("Play or pause media"),
    "mini_player": N_("Mini player"),
    "read_aloud_voice": N_("Read aloud voice…"),
    "advanced": N_("Advanced"),
    "view_page_source": N_("View page source"),
    "developer_tools": N_("Developer tools"),
    "toggle_developer_tools": N_("Toggle developer tools"),
    "javascript_console": N_("JavaScript console"),
    "inspect_element": N_("Inspect element"),
    "dock_to_right": N_("Dock to right"),
    "dock_to_bottom": N_("Dock to bottom"),
    "separate_window": N_("Separate window"),
    "memory_and_performance": N_("Memory & performance…"),
    "engine_and_features": N_("Engine & features…"),
    # Bookmarks and history
    "bookmark_this_page": N_("Bookmark this page…"),
    "manage_bookmarks": N_("Manage bookmarks…"),
    "browsing_history": N_("Browsing history…"),
    "tabs_from_other_devices": N_("Tabs from other devices"),
    "search_what_you_read": N_("Search what you've read…"),
    "find_a_page_i_saw": N_("Find a page I saw…"),
    "clear_browsing_history": N_("Clear browsing history…"),
    "view_cookies": N_("View cookies…"),
    "clear_all_cookies": N_("Clear all cookies"),
    "global_cookies_for_site": N_("Use global cookies for this site…"),
    # Agents
    "agent_sidebar": N_("Agent sidebar"),
    "ask_about_this_page": N_("Ask about this page"),
    "give_tab_control": N_("Give tab control…"),
    "take_back_tab": N_("Take back tab"),
    "watches": N_("Watches…"),
    "automations": N_("Automations"),
    "no_automations_yet": N_("No automations yet"),
    "manage_automations": N_("Manage automations…"),
    "agent_activity": N_("Agent activity"),
    "pause_all_agents": N_("Pause all agents"),
    "approve_all_agent_requests": N_("Approve all agent requests (unsafe)"),
    "assistant_tour": N_("What can my assistant do?"),
    "agent_settings": N_("Agent settings…"),
    "agent_settings_menu": N_("Agent settings"),
    "agents_in_a_tab": N_("Agents in a tab"),
    "skills": N_("Skills"),
    "manage_skills": N_("Manage skills…"),
    "agent_dashboards": N_("Agent dashboards"),
    "website_chats": N_("Website chats"),
    "web_chat_dock": N_("Current tab in chat sidebar"),
    "web_chat_share": N_("Share instructions with a chat…"),
    "chatbot_relay": N_("Chatbot relay…"),
    "add_an_assistant": N_("Add an assistant…"),
    "agent_permissions": N_("Agent permissions…"),
    "approvals": N_("Approvals…"),
    "app_connections": N_("App connections…"),
    "agent_file_library": N_("Agent file library…"),
    "agent_connection_setup": N_("Agent connection setup…"),
    "enable_local_agent_access": N_("Enable local agent access"),
    "routines": N_("Routines…"),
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
    """The id of the command with this label (as shown, see label()), in
    English or the language Steed is shown in, whatever its case, or None."""
    labels = _BY_LABEL.get(language())
    if labels is None:
        labels = _BY_LABEL[language()] = {}
        for command, english in COMMANDS.items():
            labels.setdefault(key(english), command)
        for command, english in COMMANDS.items():
            labels.setdefault(key(tr(english)), command)
    return labels.get(key(text))


def text(command):
    """A command's label in the language Steed is shown in, as an action's
    text ("&" written "&&")."""
    return tr(COMMANDS[command]).replace("&", "&&")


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
    if action.property("steed_user_text"):
        return None  # Yours (an extension called "Reload" is not Reload).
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


def adopt(action, command):
    """An action that joins a menu only later (as its menu fills): its id
    and its label now."""
    name(action, command)
    action.setText(text(command))
    return action


def assign(menus):
    """Give every action in the menus its command's id, from the English
    label it was made with, and its label in the language Steed is shown
    in. Run once the menus are built, before anything looks a command up;
    what is added later is labelled where it is made (tr())."""
    for command, menu in menus.items() if isinstance(menus, dict) else ():
        if menu is not None and command in COMMANDS:
            name(menu.menuAction(), command)
    for action in actions(menus):
        command = id_of(action)
        if command in COMMANDS:
            action.setText(text(command))
