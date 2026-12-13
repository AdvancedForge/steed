"""The window's part for its menus: the menu bar and every menu's commands,
the ☰ browser menu, the page menu's own items, and your commands."""

from urllib.parse import quote

from PyQt6 import sip
from PyQt6.QtCore import QPoint, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import QLabel, QMenu

from browser import webengine
from browser.config import DEFAULT_SEARCH_ENGINE
from browser.i18n import fill, tr
from browser.incognito import PRIVATE_NAME, SEARCH_NAME
from browser.incognito import mode as incognito_mode
from browser.incognito import offered as offered_kinds
from browser.newtab.start_pages import WELCOME
from browser.page_tools import media_controls
from browser.window.navigation_part import search_engine_name
from browser.window.tab import placeholder, yours

# How often a profile's open windows are recorded (only when they changed).
SESSION_SNAPSHOT_MS = 10 * 60 * 1000


def reorder_menus(menubar, menus: dict, order) -> None:
    """Reorder a menu bar, keeping every menu present and visible.

    A layout may move menus around but never hides one, so Settings and Reset
    Layout stay reachable. Unknown identifiers are ignored and menus missing
    from the order keep their relative position at the end.
    """
    wanted = [menus[name] for name in order if name in menus]
    wanted.extend(menu for name, menu in menus.items() if menu not in wanted)
    actions = {menu.menuAction() for menu in wanted}
    for action in list(menubar.actions()):
        if action in actions:
            menubar.removeAction(action)
    for menu in wanted:
        menubar.addMenu(menu)


def unique_keys(*keys):
    """Distinct key sequences from text and platform standard keys."""
    sequences = []
    for key in keys:
        found = (
            QKeySequence.keyBindings(key)
            if isinstance(key, QKeySequence.StandardKey)
            else [QKeySequence(key)]
        )
        for sequence in found:
            if not sequence.isEmpty() and sequence not in sequences:
                sequences.append(sequence)
    return sequences


class MenusPart:
    """Menus: menu bar, browser menu, commands (a part of BrowserWindow)."""

    def setup_menus(self):
        menubar = self.menuBar()
        # Stable identifiers let a saved layout reorder the menu bar.
        self._layout_menus = {
            "general": menubar.addMenu("Tools"),
            "profile": menubar.addMenu("Profile"),
            "tabs": menubar.addMenu("Tabs"),
            "view": menubar.addMenu("View"),
            "cookies": menubar.addMenu("Bookmarks and history"),
            "agents": menubar.addMenu("Agents"),
        }
        general_menu = self._layout_menus["general"]
        profile_menu = self._layout_menus["profile"]
        tabs_menu = self._layout_menus["tabs"]
        view_menu = self._layout_menus["view"]
        cookies_menu = self._layout_menus["cookies"]
        agents_menu = self._layout_menus["agents"]
        new_tab_action, switch_space, home_action = self._build_tabs_menu(tabs_menu)
        search_tabs_action, palette_action, focus_address_action = (
            self._build_view_menu(view_menu)
        )
        bookmark_action = self._build_bookmarks_menu(cookies_menu)
        fill_login_action, downloads_action, layout_action, passwords_action = (
            self._build_tools_menu(general_menu)
        )
        self._build_agents_menu(agents_menu)
        self._build_profile_menu(profile_menu)
        # Commands whose shortcut tooltips and labels name (show_shortcut_keys).
        self._keyed_actions = {
            "new_tab": new_tab_action,
            "reload": self.reload_action,
            "zoom_reset": self.zoom_reset_action,
            "bookmark": bookmark_action,
            "fill_login": fill_login_action,
            "workspace": switch_space,
            "downloads": downloads_action,
            "search_tabs": search_tabs_action,
            "palette": palette_action,
            "reader": self.reader_action,
            "agents": self.agent_sidebar_action,
            "bookmarks_bar": self.bookmarks_bar_action,
        }
        self.shortcut_keys = {}
        self._native_layout_actions = {
            "new_tab": new_tab_action,
            "reload": self.reload_action,
            "home": home_action,
            "address": focus_address_action,
            "find": self.find_action,
            "zoom_in": self.zoom_in_action,
            "zoom_out": self.zoom_out_action,
            "zoom_reset": self.zoom_reset_action,
            "agents": self.agent_sidebar_action,
            "downloads": downloads_action,
            "passwords": passwords_action,
            "layout_settings": layout_action,
        }

        def register_actions(menu):
            # Hidden menu bars must not disable ordinary browsing shortcuts.
            for action in menu.actions():
                self.addAction(action)
                if action.menu() is not None:
                    register_actions(action.menu())

        from browser.menus import commands
        from browser.menus.menu_layout import arrange

        # Each command by its id from here on (its label is display text).
        commands.name(self.zoom_reset_action, "reset_zoom")
        commands.assign(self._layout_menus)
        self._apply_incognito_mode(keys=False)
        self._show_agent_access()
        # Put in Workspaces as it fills.
        commands.adopt(self.switch_workspace_action, "switch_workspace")
        arrange(self._layout_menus)
        from browser.menus import shortcuts

        self._fill_commands_menu()
        self._fill_skills_menu()
        self._fill_automations_menu()
        shortcuts.apply(self)
        for menu in self._layout_menus.values():
            register_actions(menu)
        editors = {
            "Downloads",
            "Ad blocking",
            "Settings",
            "Page style",
            "Passwords",
            "Website permissions",
            "Layout settings",
            "Customize New Tab",
            "Manage bookmarks",
            "Bookmark this page",
            "Approvals",
            "App connections",
            "Agent file library",
            "Agent connection setup",
            "New profile",
            "Switch profile",
            "Rename profile",
            "Delete profile",
            "Manage profiles",
            "Manage tab groups",
            "View cookies",
        }
        for action in self.actions():
            if commands.english(action).replace("…", "").strip() in editors:
                action.setProperty("steed_editor", True)

    def _build_tabs_menu(self, tabs_menu):
        """Tabs: new and closed tabs and windows, containers, sessions, workspaces,
        the current tab's commands, Back, Forward, Reload and Home, tab groups, site
        apps and the agent's tab tools (setup_menus)."""
        new_tab_action = QAction("New tab", self)
        new_tab_action.setShortcut(QKeySequence("Ctrl+T"))
        new_tab_action.triggered.connect(self.new_tab_from_you)
        tabs_menu.addAction(new_tab_action)
        # Tabs with their own sign-ins within this profile (browser/profiles/containers.py).
        from browser.profiles import container_tabs

        self.containers_menu = tabs_menu.addMenu("Containers")
        from browser.menus.commands import name as named_command

        named_command(self.containers_menu.menuAction(), "containers")
        # As Firefox's containers add-on: Ctrl+. and the container's letter.
        pick = self.pick_container_action = QAction("New tab in container…", self)
        pick.setShortcut(QKeySequence("Ctrl+."))
        pick.triggered.connect(lambda: container_tabs.pick(self))
        container_tabs.fill_menu(self)
        self.saved_groups_menu = tabs_menu.addMenu("Saved groups")
        self.workspaces_menu = tabs_menu.addMenu("Workspaces")
        self.workspaces_menu.aboutToShow.connect(self._fill_workspaces_menu)
        switch_space = self.switch_workspace_action = QAction("Switch workspace…", self)
        switch_space.setShortcut(QKeySequence("Ctrl+Alt+W"))
        switch_space.triggered.connect(self.choose_workspace)
        self.addAction(switch_space)
        self.saved_groups_menu.aboutToShow.connect(self._fill_saved_groups_menu)
        reopen_window = self.reopen_window_action = QAction(
            "Reopen closed window", self
        )
        reopen_window.triggered.connect(self.reopen_closed_window)
        # Greyed out with no window to bring back, as Reopen closed tab is.
        reopen_window.setEnabled(False)
        tabs_menu.addAction(reopen_window)
        # This profile's windows shown nowhere: closed, switched to another
        # profile, or from the last session; any can come back.
        self.closed_windows_menu = tabs_menu.addMenu("Recently closed windows")
        self.closed_windows_menu.aboutToShow.connect(self._fill_closed_windows_menu)
        topics_action = QAction("Group my recent history into topics…", self)
        topics_action.triggered.connect(self.history_topics)
        tabs_menu.addAction(topics_action)
        history_action = QAction("Session history…", self)
        history_action.triggered.connect(self._open_session_history)
        tabs_menu.addAction(history_action)
        # Named sessions (browser/tabs/named_sessions.py): saved and opened by you.
        save_session = QAction("Save session…", self)
        save_session.triggered.connect(lambda: self.open_sessions(save=True))
        tabs_menu.addAction(save_session)
        sessions_action = QAction("Sessions…", self)
        sessions_action.triggered.connect(lambda: self.open_sessions())
        tabs_menu.addAction(sessions_action)
        self._session_timer = QTimer(self)
        self._session_timer.setInterval(SESSION_SNAPSHOT_MS)
        self._session_timer.timeout.connect(lambda: self._record_session("snapshot"))
        self._session_timer.start()
        save_all = QAction("Save all tabs as group…", self)
        save_all.triggered.connect(lambda: self.save_all_tabs_as_group())
        tabs_menu.addAction(save_all)
        restore_tab_action = QAction("Reopen closed tab", self)
        restore_tab_action.setShortcut(QKeySequence("Ctrl+Shift+T"))
        restore_tab_action.triggered.connect(self._restore_closed_tab)
        self.restore_tab_action = restore_tab_action
        restore_tab_action.setEnabled(False)
        tabs_menu.addAction(restore_tab_action)
        close_tab_action = QAction("Close tab", self)
        close_tab_action.setShortcut(QKeySequence("Ctrl+W"))
        close_tab_action.triggered.connect(self._close_current_tab)
        tabs_menu.addAction(close_tab_action)
        # What the tab menu does to a tab, for the current one: commands in
        # the palette and the shortcut editor too, so each can take a key
        # (Tabs → More Tab Tools).
        self.duplicate_tab_action = QAction("Duplicate tab", self)
        self.duplicate_tab_action.triggered.connect(
            lambda: self._current_tab_do(self._duplicate_tab)
        )
        self.pin_tab_action = QAction("Pin tab", self)
        self.pin_tab_action.setCheckable(True)
        self.pin_tab_action.triggered.connect(
            lambda: self._current_tab_do(lambda t: self._set_pinned(t, not t.pinned))
        )
        self.mute_tab_action = QAction("Mute tab", self)
        self.mute_tab_action.setCheckable(True)
        self.mute_tab_action.triggered.connect(
            lambda: self._current_tab_do(
                lambda t: self._toggle_tab_mute(self.tabs.index(t))
            )
        )
        self.move_tab_action = QAction("Move tab to new window", self)
        self.move_tab_action.triggered.connect(
            lambda: self._current_tab_do(self._move_tab_to_new_window)
        )
        for action in (
            self.duplicate_tab_action,
            self.pin_tab_action,
            self.mute_tab_action,
            self.move_tab_action,
        ):
            tabs_menu.addAction(action)
        tabs_menu.aboutToShow.connect(self._sync_tab_commands)
        self.back_action = QAction("Back", self)
        # A key registered twice is ambiguous and fires nothing, and the
        # platform's Back key is often Alt+Left itself.
        self.back_action.setShortcuts(
            unique_keys("Alt+Left", QKeySequence.StandardKey.Back)
        )
        self.back_action.triggered.connect(self._go_back)
        tabs_menu.addAction(self.back_action)
        self.forward_action = QAction("Forward", self)
        self.forward_action.setShortcuts(
            unique_keys("Alt+Right", QKeySequence.StandardKey.Forward)
        )
        self.forward_action.triggered.connect(self._go_forward)
        tabs_menu.addAction(self.forward_action)
        self.reload_action = QAction("Reload", self)
        self.reload_action.setShortcuts([QKeySequence("Ctrl+R"), QKeySequence("F5")])
        self.reload_action.triggered.connect(self._reload)
        tabs_menu.addAction(self.reload_action)
        # Home stays reachable here even if the address bar button is hidden.
        home_action = QAction("Home", self)
        home_action.setShortcut(QKeySequence("Ctrl+Shift+H"))
        home_action.triggered.connect(self._go_home)
        tabs_menu.addAction(home_action)
        phone = QAction("Send to your phone…", self)
        phone.triggered.connect(
            lambda: self.tabs and self.send_to_phone(self.tabs[self.current_tab_index])
        )
        tabs_menu.addAction(phone)
        close_window_action = QAction("Close window", self)
        close_window_action.setShortcut(QKeySequence("Ctrl+Shift+W"))
        close_window_action.triggered.connect(self.close)
        # With New Window and Close Tab (Tools had no room for it).
        tabs_menu.addAction(close_window_action)
        new_window_action = QAction("New window", self)
        new_window_action.setShortcut(QKeySequence("Ctrl+N"))
        new_window_action.triggered.connect(self.new_window)
        tabs_menu.addAction(new_window_action)
        for label, keys, step in (
            ("Next tab", ("Ctrl+Tab", "Ctrl+PgDown"), 1),
            ("Previous tab", ("Ctrl+Shift+Tab", "Ctrl+PgUp"), -1),
        ):
            action = QAction(label, self)
            action.setShortcuts([QKeySequence(key) for key in keys])
            action.triggered.connect(lambda _=False, step=step: self._cycle_tab(step))
            tabs_menu.addAction(action)
        # Ctrl+1–8 open that tab and Ctrl+9 the last one, as in Chrome.
        for number in range(1, 10):
            action = QAction(f"Go to tab {number}", self)
            action.setShortcut(QKeySequence(f"Ctrl+{number}"))
            action.triggered.connect(lambda _=False, n=number: self._jump_to_tab(n))
            self.addAction(action)
        tabs_menu.addSeparator()
        group_menu = tabs_menu.addMenu("Tab groups")
        # Every tab at once, zoomed out and clustered, where groups are made
        # by dragging (Safari's Show All Tabs key; Ctrl+Shift+Space is
        # Dictation's). Tabs and View are full (at most 18 and 24 items).
        self.tab_map_action = QAction("Tab map", self)
        self.tab_map_action.setShortcut(QKeySequence("Ctrl+Shift+\\"))
        self.tab_map_action.triggered.connect(self.show_tab_map)
        group_menu.addAction(self.tab_map_action)
        group_menu.addSeparator()
        group_menu.addAction("Set current tab group…").triggered.connect(
            lambda: self._handle_group_rename_request(self.current_tab_index)
        )
        group_menu.addAction("Remove current tab from group").triggered.connect(
            lambda: self._clear_tab_group(self.current_tab_index)
        )
        toggle_group_action = group_menu.addAction("Collapse / expand current group")
        toggle_group_action.triggered.connect(self._toggle_current_tab_group)
        group_menu.aboutToShow.connect(
            lambda: toggle_group_action.setEnabled(
                0 <= self.current_tab_index < len(self.tabs)
                and self.tabs[self.current_tab_index].group_id
                in self.tab_manager.groups
            )
        )
        group_menu.addSeparator()
        manage_groups_action = QAction("Manage tab groups…", self)
        manage_groups_action.triggered.connect(self._manage_tab_groups)
        group_menu.addAction(manage_groups_action)
        install_app_action = QAction("Install this site as an app…", self)
        install_app_action.triggered.connect(self.install_site_app)
        tabs_menu.addAction(install_app_action)
        site_apps_action = QAction("Site apps…", self)
        site_apps_action.triggered.connect(self.manage_site_apps)
        tabs_menu.addAction(site_apps_action)
        organize_action = QAction("Organize tabs with agent…", self)
        organize_action.triggered.connect(self.organize_tabs)
        tabs_menu.addAction(organize_action)
        compare_action = QAction("Compare tabs with agent…", self)
        compare_action.triggered.connect(self.compare_tabs)
        tabs_menu.addAction(compare_action)
        # Hidden with the rest of the agent features (_apply_agent_features).
        self._agent_tab_actions = (organize_action, compare_action)
        return new_tab_action, switch_space, home_action

    def _build_view_menu(self, view_menu):
        """View: the address bar and the window's parts, split view, saving and
        screenshots, the reading list, your pages and commands, media, page style,
        bars and layout, the bookmarks bar, keyboard links, read aloud, find, zoom
        and developer tools (setup_menus)."""
        focus_address_action = QAction("Go to address bar", self)
        focus_address_action.setShortcut(QKeySequence("Ctrl+L"))
        focus_address_action.triggered.connect(lambda: self.address_bar.focus_address())
        view_menu.addAction(focus_address_action)
        # F6 moves the keyboard to the window's next part (the address bar,
        # the page, the agent sidebar, the tabs), as in Chrome and Firefox:
        # the only way to the tabs and the sidebar without a mouse.
        self.next_pane_action = QAction("Next part of the window", self)
        self.next_pane_action.setShortcut(QKeySequence("F6"))
        self.next_pane_action.triggered.connect(lambda: self._cycle_pane(1))
        view_menu.addAction(self.next_pane_action)
        self.previous_pane_action = QAction("Previous part of the window", self)
        self.previous_pane_action.setShortcut(QKeySequence("Shift+F6"))
        self.previous_pane_action.triggered.connect(lambda: self._cycle_pane(-1))
        view_menu.addAction(self.previous_pane_action)
        # The site button's menu (this site's permissions), from the keyboard.
        self.site_menu_action = QAction("This site's settings…", self)
        self.site_menu_action.triggered.connect(self._show_site_menu)
        view_menu.addAction(self.site_menu_action)
        # Ctrl+K and Ctrl+E search from the address bar, as in Chrome and
        # Firefox: an empty box whose text goes to your search engine.
        web_search_action = QAction("Web search", self)
        web_search_action.setShortcuts([QKeySequence("Ctrl+K"), QKeySequence("Ctrl+E")])
        web_search_action.triggered.connect(lambda: self.address_bar.focus_search())
        view_menu.addAction(web_search_action)
        style_action = QAction("Page style…", self)
        style_action.triggered.connect(self._open_page_style)
        view_menu.addAction(style_action)
        unsplit = QAction("Close split view", self)
        unsplit.triggered.connect(self.close_split_view)
        view_menu.addAction(unsplit)
        split = QAction("Split view with next tab", self)
        split.triggered.connect(self.split_with_next)
        view_menu.addAction(split)

        # One of the two, as the window is: split it, or close the split.
        def split_items():
            in_split = getattr(self, "split_tab", None) is not None
            unsplit.setVisible(in_split)
            split.setVisible(not in_split)

        view_menu.aboutToShow.connect(split_items)
        self.side_tabs_action = QAction("Tabs on the side", self)
        self.side_tabs_action.setCheckable(True)
        self.side_tabs_action.triggered.connect(self.set_side_tabs)
        view_menu.addAction(self.side_tabs_action)
        view_menu.aboutToShow.connect(
            lambda: self.side_tabs_action.setChecked(
                self.layout_preferences.tabs["position"] in ("left", "right")
            )
        )
        unsplit.setVisible(False)
        save_page = QAction("Save page as…", self)
        save_page.setShortcut(QKeySequence("Ctrl+S"))
        save_page.triggered.connect(lambda: self.save_page_as())
        view_menu.addAction(save_page)
        shots = view_menu.addMenu("Take screenshot")
        for label, whole, copy, key in (
            ("Save full page…", True, False, "Ctrl+Shift+S"),
            ("Save visible area…", False, False, ""),
            ("Copy full page", True, True, ""),
            ("Copy visible area", False, True, ""),
            ("Edit full page…", True, "edit", ""),
            ("Edit visible area…", False, "edit", ""),
        ):
            action = shots.addAction(label)
            if key:
                action.setShortcut(QKeySequence(key))
                self.addAction(action)
            action.triggered.connect(
                lambda _=False, whole=whole, copy=copy: self.take_screenshot(
                    whole, copy
                )
            )
        save_later = QAction("Save to reading list", self)
        save_later.triggered.connect(lambda: self.save_to_reading_list())
        view_menu.addAction(save_later)
        reading = QAction("Reading list…", self)
        reading.triggered.connect(self._open_reading_list)
        view_menu.addAction(reading)
        self.translate_action = QAction("Translate page", self)
        self.translate_action.triggered.connect(self.translate_page)
        view_menu.addAction(self.translate_action)
        # Your own commands: user scripts set to run when chosen.
        your_pages_action = QAction("Your pages…", self)
        your_pages_action.triggered.connect(self.manage_your_pages)
        view_menu.addAction(your_pages_action)
        packs_action = QAction("Packs…", self)
        packs_action.triggered.connect(self.manage_packs)
        view_menu.addAction(packs_action)
        self.commands_menu = view_menu.addMenu("Your commands")
        media_action = QAction("Play or pause media", self)
        media_action.triggered.connect(lambda: media_controls.controller().toggle())
        view_menu.addAction(media_action)
        mini_action = QAction("Mini player", self)
        mini_action.triggered.connect(lambda: self.open_mini_player())
        view_menu.addAction(mini_action)
        self.reader_action = QAction("Reader view", self)
        self.reader_action.setShortcut(QKeySequence("F9"))
        self.reader_action.triggered.connect(self._toggle_reader)
        view_menu.addAction(self.reader_action)
        self.addAction(self.reader_action)
        memory_action = QAction("Memory && performance…", self)
        # Chrome's task manager key; it works with the menus hidden too.
        memory_action.setShortcut(QKeySequence("Shift+Esc"))
        memory_action.triggered.connect(
            lambda: self._new_tab(url="steed:memory", return_tab=True)
        )
        view_menu.addAction(memory_action)
        self.addAction(memory_action)
        features_action = QAction("Engine && features…", self)
        features_action.triggered.connect(
            lambda: self._new_tab(url="steed:features", return_tab=True)
        )
        view_menu.addAction(features_action)
        reset_style = QAction("Reset page style…", self)
        reset_style.setShortcut(QKeySequence("Ctrl+Alt+Shift+R"))
        reset_style.triggered.connect(self._reset_page_style)
        view_menu.addAction(reset_style)
        self.menu_bar_action = QAction("Show top menu bar", self, checkable=True)
        self.menu_bar_action.setShortcut(QKeySequence("Ctrl+Shift+M"))
        self.menu_bar_action.triggered.connect(
            lambda checked: self._set_bar("menu_bar", checked)
        )
        self.status_bar_action = QAction("Show bottom status bar", self, checkable=True)
        self.status_bar_action.triggered.connect(
            lambda checked: self._set_bar("status_bar", checked)
        )
        self.compact_action = QAction("Compact mode", self, checkable=True)
        self.compact_action.setShortcut(QKeySequence("Ctrl+Shift+K"))
        self.compact_action.triggered.connect(
            lambda checked: self._set_bar("compact", checked)
        )
        self.addAction(self.compact_action)
        self.glass_action = QAction("Liquid glass", self, checkable=True)
        self.glass_action.triggered.connect(
            lambda checked: self._set_bar("glass", checked)
        )
        for action in (self.menu_bar_action, self.status_bar_action):
            view_menu.addAction(action)
            self.addAction(action)
        view_menu.addAction(self.glass_action)
        view_menu.addAction(self.compact_action)
        import_layout = QAction("Import layout…", self)
        import_layout.triggered.connect(self._import_layout)
        view_menu.addAction(import_layout)
        export_layout = QAction("Export layout…", self)
        export_layout.triggered.connect(self._export_layout)
        view_menu.addAction(export_layout)
        recover_layout = QAction("Recover previous layout", self)
        recover_layout.triggered.connect(self._recover_layout)
        view_menu.addAction(recover_layout)
        self.full_screen_action = QAction("Full screen", self)
        self.full_screen_action.setCheckable(True)
        self.full_screen_action.setShortcut(QKeySequence("F11"))
        self.full_screen_action.triggered.connect(self.toggle_full_screen)
        view_menu.addAction(self.full_screen_action)
        # When the bookmarks bar shows, as Firefox offers it: always, on New
        # Tab only (until you choose) or never. It showed on New Tab and in
        # incognito but not on other pages, with no setting in sight (power
        # review, round 12). Ctrl+Shift+B turns Always on and off.
        bar_menu = view_menu.addMenu("Bookmarks bar")
        self.bookmarks_bar_action = QAction("Always show bookmarks bar", self)
        self.bookmarks_bar_action.setCheckable(True)
        self.bookmarks_bar_action.setShortcut(QKeySequence("Ctrl+Shift+B"))
        self.bookmarks_bar_action.toggled.connect(self.show_bookmarks_bar)
        self.bookmarks_bar_new_tab_action = QAction(
            "Show bookmarks bar on New Tab only", self
        )
        self.bookmarks_bar_never_action = QAction("Never show bookmarks bar", self)
        for action, mode in (
            (self.bookmarks_bar_new_tab_action, "newtab"),
            (self.bookmarks_bar_never_action, "never"),
        ):
            action.setCheckable(True)
            action.triggered.connect(
                lambda _=False, mode=mode: self.set_bookmarks_bar_mode(mode)
            )
        bar_menu.addActions(
            [
                self.bookmarks_bar_action,
                self.bookmarks_bar_new_tab_action,
                self.bookmarks_bar_never_action,
            ]
        )
        self._check_bookmarks_bar_mode()
        hints_action = QAction("Follow a link with the keyboard", self)
        hints_action.setShortcut(QKeySequence("Ctrl+;"))
        hints_action.triggered.connect(lambda: self.link_hints(new_tab=False))
        view_menu.addAction(hints_action)
        hints_tab_action = QAction("Open a link in a new tab with the keyboard", self)
        hints_tab_action.setShortcut(QKeySequence("Ctrl+Shift+;"))
        hints_tab_action.triggered.connect(lambda: self.link_hints(new_tab=True))
        view_menu.addAction(hints_tab_action)
        read_aloud_action = QAction("Read aloud", self)
        read_aloud_action.setShortcut(QKeySequence("Ctrl+Shift+U"))
        read_aloud_action.triggered.connect(self.read_aloud)
        view_menu.addAction(read_aloud_action)
        read_aloud_voice_action = QAction("Read aloud voice…", self)
        read_aloud_voice_action.triggered.connect(self.open_read_aloud_settings)
        view_menu.addAction(read_aloud_voice_action)
        source_action = QAction("View page source", self)
        source_action.setShortcut(QKeySequence("Ctrl+U"))
        source_action.triggered.connect(self.view_source)
        view_menu.addAction(source_action)
        view_menu.addSeparator()
        self.find_action = QAction("Find in page…", self)
        self.find_action.setShortcut(QKeySequence("Ctrl+F"))
        self.find_action.triggered.connect(self._open_find)
        view_menu.addAction(self.find_action)
        next_match = QAction("Find next", self)
        next_match.setShortcuts([QKeySequence("F3"), QKeySequence("Ctrl+G")])
        next_match.triggered.connect(lambda: self.find_bar.find_next())
        view_menu.addAction(next_match)
        previous_match = QAction("Find previous", self)
        previous_match.setShortcuts(
            [QKeySequence("Shift+F3"), QKeySequence("Ctrl+Shift+G")]
        )
        previous_match.triggered.connect(lambda: self.find_bar.find_next(True))
        view_menu.addAction(previous_match)
        # Find as a small box over the page (as in Chrome), or as a bar across
        # the window above the page (as in Firefox).
        self.find_bar_across_action = QAction("Find bar across the page", self)
        self.find_bar_across_action.setCheckable(True)
        self.find_bar_across_action.setChecked(self.config.get("find_bar") == "bar")
        self.find_bar_across_action.setStatusTip(
            "Find in page as a bar across the window instead of a small box"
        )
        self.find_bar_across_action.toggled.connect(self._set_find_bar_across)
        view_menu.addAction(self.find_bar_across_action)
        self.app_panel_action = QAction("App panel", self)
        self.app_panel_action.setCheckable(True)
        self.app_panel_action.triggered.connect(self._toggle_app_panel)
        view_menu.addAction(self.app_panel_action)
        for label, key, mode in (
            ("Command palette…", "Ctrl+Shift+P", ""),
            ("Search tabs…", "Ctrl+Shift+E", "%"),
            ("Search history…", "Ctrl+Shift+Y", "#"),
        ):
            action = QAction(label, self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(
                lambda _=False, mode=mode: self._open_palette(mode)
            )
            view_menu.addAction(action)
            if mode == "%":
                search_tabs_action = action
            elif not mode:
                palette_action = action
        devtools_menu = view_menu.addMenu("Developer tools")
        for label, shortcuts, handler in (
            ("Toggle developer tools", ("F12", "Ctrl+Shift+I"), self._toggle_devtools),
            ("JavaScript console", ("Ctrl+Shift+J",), self._devtools_console),
            ("Inspect element", ("Ctrl+Shift+C",), self._devtools_pick),
        ):
            action = QAction(label, self)
            action.setShortcuts([QKeySequence(key) for key in shortcuts])
            action.triggered.connect(handler)
            devtools_menu.addAction(action)
            self.addAction(action)
        devtools_menu.addSeparator()
        for label, side in (
            ("Dock to right", "right"),
            ("Dock to bottom", "bottom"),
            ("Separate window", "window"),
        ):
            devtools_menu.addAction(label).triggered.connect(
                lambda _=False, side=side: self.devtools.set_side(side)
            )
        view_menu.addSeparator()
        self.zoom_in_action = QAction("Zoom in", self)
        self.zoom_in_action.setShortcuts(
            [QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")]
        )
        self.zoom_in_action.triggered.connect(lambda: self._zoom(1))
        view_menu.addAction(self.zoom_in_action)
        self.zoom_out_action = QAction("Zoom out", self)
        self.zoom_out_action.setShortcut(QKeySequence("Ctrl+-"))
        self.zoom_out_action.triggered.connect(lambda: self._zoom(-1))
        view_menu.addAction(self.zoom_out_action)
        self.zoom_reset_action = QAction("Reset zoom", self)
        self.zoom_reset_action.setShortcut(QKeySequence("Ctrl+0"))
        self.zoom_reset_action.triggered.connect(lambda: self._zoom())
        view_menu.addAction(self.zoom_reset_action)
        # Reset Layout stays in View whatever the toolbar shows, so a layout
        # can always be recovered without a visible control.
        reset_layout_action = QAction("Reset layout", self)
        reset_layout_action.triggered.connect(self.reset_layout)
        view_menu.addAction(reset_layout_action)
        return search_tabs_action, palette_action, focus_address_action

    def _build_bookmarks_menu(self, cookies_menu):
        """Bookmarks and history: finding pages you saw, history, synced tabs,
        bookmarks and cookies (setup_menus)."""
        read_action = QAction("Search what you've read…", self)
        read_action.setShortcut(QKeySequence("Ctrl+Shift+F"))
        read_action.triggered.connect(self.search_what_you_read)
        cookies_menu.addAction(read_action)
        find_action = QAction("Find a page I saw…", self)
        find_action.triggered.connect(self.find_in_history)
        cookies_menu.addAction(find_action)
        history_action = cookies_menu.addAction("Browsing history…")
        history_action.setShortcut(QKeySequence("Ctrl+H"))
        history_action.triggered.connect(lambda: self._open_management("history"))
        # Your other computers' open tabs, through sync (browser/settings/synced_tabs.py).
        self.synced_tabs_menu = cookies_menu.addMenu("Tabs from other devices")
        self.synced_tabs_menu.aboutToShow.connect(self._fill_synced_tabs_menu)
        clear_history_action = QAction("Clear browsing history…", self)
        clear_history_action.triggered.connect(self._clear_browsing_history)
        cookies_menu.addAction(clear_history_action)
        cookies_menu.addSeparator()
        bookmark_action = QAction("Bookmark this page…", self)
        bookmark_action.setShortcut(QKeySequence("Ctrl+D"))
        bookmark_action.triggered.connect(self._bookmark_current)
        cookies_menu.addAction(bookmark_action)
        manage_bookmarks_action = QAction("Manage bookmarks…", self)
        manage_bookmarks_action.setShortcut(QKeySequence("Ctrl+Shift+O"))
        manage_bookmarks_action.triggered.connect(self._manage_bookmarks)
        cookies_menu.addAction(manage_bookmarks_action)
        view_cookies_action = QAction("View cookies…", self)
        view_cookies_action.triggered.connect(self._view_cookies)
        cookies_menu.addAction(view_cookies_action)
        clear_cookies_action = QAction("Clear all cookies", self)
        clear_cookies_action.triggered.connect(self._clear_all_cookies)
        cookies_menu.addAction(clear_cookies_action)
        use_global_action = QAction("Use global cookies for this site…", self)
        use_global_action.triggered.connect(self._use_global_cookies)
        cookies_menu.addAction(use_global_action)
        return bookmark_action

    def _build_tools_menu(self, general_menu):
        """Tools: passwords, downloads, importing, dictation, extensions, clearing
        data, sync, settings, ad blocking, keyboard shortcuts, printing and Quit
        (setup_menus)."""
        passwords_action = QAction("Passwords…", self)
        passwords_action.triggered.connect(
            lambda: self._new_tab(url="steed:passwords", return_tab=True)
        )
        general_menu.addAction(passwords_action)
        bitwarden_action = QAction("Bitwarden…", self)
        bitwarden_action.triggered.connect(self._open_bitwarden)
        general_menu.addAction(bitwarden_action)
        fill_login_action = QAction("Fill login", self)
        fill_login_action.setShortcut(QKeySequence("Ctrl+Shift+L"))
        fill_login_action.triggered.connect(
            lambda: self.password_assistant.fill_current()
        )
        general_menu.addAction(fill_login_action)
        downloads_action = QAction("Downloads…", self)
        downloads_action.setShortcut(QKeySequence("Ctrl+J"))
        downloads_action.triggered.connect(lambda: self._open_management("downloads"))
        general_menu.addAction(downloads_action)
        import_action = QAction("Import from another browser…", self)
        import_action.triggered.connect(self._open_import)
        general_menu.addAction(import_action)
        dictation_menu = general_menu.addMenu("Dictation")
        self.dictate_action = QAction("Dictate", self)
        # The window's key filter handles the keys (tap to toggle, or hold).
        self.dictate_action.setShortcut(QKeySequence("Ctrl+Shift+Space"))
        self.dictate_action.triggered.connect(lambda: self.dictation.toggle())
        dictation_menu.addAction(self.dictate_action)
        dictation_settings_action = QAction("Dictation settings…", self)
        dictation_settings_action.triggered.connect(
            lambda: self.open_dictation_settings()
        )
        dictation_menu.addAction(dictation_settings_action)
        self.extensions_menu = general_menu.addMenu("Extensions")
        self.extensions_menu.aboutToShow.connect(self._fill_extensions_menu)
        clear_action = QAction("Clear browsing data…", self)
        clear_action.setShortcut(QKeySequence("Ctrl+Shift+Delete"))
        clear_action.triggered.connect(self._open_clear_data)
        general_menu.addAction(clear_action)
        crash_action = QAction("Crash log…", self)
        crash_action.triggered.connect(self._open_crash_log)
        general_menu.addAction(crash_action)
        sync_action = QAction("Sync…", self)
        sync_action.triggered.connect(self._open_sync)
        general_menu.addAction(sync_action)
        export_settings = QAction("Export settings…", self)
        export_settings.triggered.connect(self.export_settings)
        general_menu.addAction(export_settings)
        import_settings = QAction("Import settings…", self)
        import_settings.triggered.connect(lambda: self.import_settings())
        general_menu.addAction(import_settings)
        keywords_action = QAction("Search keywords…", self)
        keywords_action.triggered.connect(self._open_search_keywords)
        general_menu.addAction(keywords_action)
        scripts_action = QAction("User scripts && styles…", self)
        scripts_action.triggered.connect(
            lambda: self._new_tab(url="steed:userscripts", return_tab=True)
        )
        general_menu.addAction(scripts_action)
        adblock_action = QAction("Ad blocking…", self)
        adblock_action.triggered.connect(lambda: self._open_management("adblock"))
        general_menu.addAction(adblock_action)
        general_menu.addSeparator()
        settings_action = QAction("Settings…", self)
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.triggered.connect(self._open_settings)
        general_menu.addAction(settings_action)
        # Steed's about:config: found in the command palette (">config"),
        # kept out of the menu (menu_layout.PALETTE_ONLY); Settings →
        # Everything lists it too.
        config_action = QAction("Every setting by name (steed:config)…", self)
        config_action.triggered.connect(
            lambda: self._new_tab(url="steed:config", return_tab=True)
        )
        general_menu.addAction(config_action)
        general_menu.addAction("Customize New Tab…").triggered.connect(
            self._customize_new_tab
        )
        general_menu.addAction("Welcome to Steed").triggered.connect(
            lambda: self._new_tab(url=WELCOME)
        )
        layout_action = QAction("Layout settings…", self)
        layout_action.setToolTip(
            "Reorder or hide address bar buttons, reorder menus, and choose "
            "the agent sidebar side, width and control spacing"
        )
        layout_action.triggered.connect(self._open_layout_settings)
        general_menu.addAction(layout_action)
        general_menu.addSeparator()
        exit_action = QAction("Quit Steed", self)
        exit_action.setShortcut(QKeySequence("Ctrl+Q"))
        exit_action.triggered.connect(self.quit_steed)
        keys_action = QAction("Keyboard shortcuts…", self)
        keys_action.triggered.connect(self.edit_shortcuts)
        general_menu.addAction(keys_action)
        print_action = QAction("Print…", self)
        print_action.setShortcut(QKeySequence("Ctrl+P"))
        print_action.triggered.connect(
            lambda: self.tabs and self.print_page(self.tabs[self.current_tab_index])
        )
        general_menu.addAction(print_action)
        site_action = QAction("Website permissions…", self)
        site_action.triggered.connect(lambda: self._open_management("permissions"))
        general_menu.addAction(site_action)
        general_menu.addSeparator()
        general_menu.addAction(exit_action)
        return fill_login_action, downloads_action, layout_action, passwords_action

    def _build_agents_menu(self, agents_menu):
        """Agents: permissions and approvals, auto-approval and pause, app
        connections, local agent access, the sidebar and tab control, skills,
        automations, assistants and website chats (setup_menus)."""
        access_action = QAction("Agent permissions…", self)
        access_action.triggered.connect(
            lambda: self._new_tab(url="steed:access", return_tab=True)
        )
        agents_menu.addAction(access_action)
        task_action = QAction("Approvals…", self)
        task_action.triggered.connect(self._open_tasks)
        agents_menu.addAction(task_action)
        tour_action = QAction("What can my assistant do?", self)
        tour_action.triggered.connect(
            lambda: self._new_tab(url="steed:welcome#tour", return_tab=True)
        )
        agents_menu.addAction(tour_action)
        activity_action = QAction("Agent activity", self)
        activity_action.triggered.connect(
            lambda: self._new_tab(url="steed:activity", return_tab=True)
        )
        agents_menu.addAction(activity_action)
        # Not in the menu (the palette finds it): YOLO, as Settings → Agents
        # chooses it, after the same confirmation.
        self.auto_approval_action = QAction("Approve all agent requests (unsafe)", self)
        self.auto_approval_action.setCheckable(True)
        self.auto_approval_action.toggled.connect(self._toggle_auto_approval)
        self.pause_agents_action = QAction("Pause all agents", self)
        self.pause_agents_action.setCheckable(True)
        self.pause_agents_action.setShortcut(QKeySequence("Ctrl+Alt+P"))
        self.pause_agents_action.toggled.connect(self._toggle_agents_paused)
        agents_menu.addAction(self.pause_agents_action)
        self.auto_approval_notice = QLabel(
            "YOLO: agents don't ask (sites set to ask still do)", self
        )
        # A warning pill in the status bar (bar_stylesheet styles it).
        self.auto_approval_notice.setObjectName("WarningNotice")
        if self.profile_manager.registry._tasks is not None:
            self.profile_manager.registry._tasks.changed.connect(
                self._refresh_auto_approval
            )
        self._refresh_auto_approval()
        apps_action = QAction("App connections…", self)
        apps_action.triggered.connect(self._open_app_connections)
        agents_menu.addAction(apps_action)
        self.file_library_action = QAction("Agent file library…", self)
        self.file_library_action.triggered.connect(self._open_file_library)
        self.file_library_action.setEnabled(not self.profile_manager.is_private())
        agents_menu.addAction(self.file_library_action)
        # Says what it does, as access is now (_show_agent_access).
        self.agent_access_action = QAction("Enable local agent access", self)
        registry = self.profile_manager.registry
        registry.agent_access_changed.connect(self._show_agent_access)
        self.agent_access_action.triggered.connect(
            lambda: self._set_agent_access(
                not self.profile_manager.registry.outside_agent_access
            )
        )
        agents_menu.addAction(self.agent_access_action)
        setup_agent_action = QAction("Agent connection setup…", self)
        setup_agent_action.triggered.connect(self._open_agent_setup)
        agents_menu.addAction(setup_agent_action)
        agents_menu.addSeparator()
        self.agent_sidebar_action = QAction("Agent sidebar", self)
        self.agent_sidebar_action.setCheckable(True)
        self.agent_sidebar_action.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self.agent_sidebar_action.triggered.connect(self._toggle_agent_sidebar)
        agents_menu.addAction(self.agent_sidebar_action)
        ask_page_action = QAction("Ask about this page", self)
        ask_page_action.triggered.connect(self._ask_about_current_page)
        agents_menu.addAction(ask_page_action)
        # The sidebar's Give tab control…, and the banner's Take back tab
        # while an agent uses the tab in front: in the menu, so the palette
        # finds them too (walk r10a: ">give tab" found nothing).
        give_tab_action = QAction("Give tab control…", self)
        give_tab_action.triggered.connect(self._give_tab_control)
        agents_menu.addAction(give_tab_action)
        self.take_back_action = QAction("Take back tab", self)
        self.take_back_action.triggered.connect(self._take_back_current_tab)
        self.take_back_action.setVisible(False)
        agents_menu.addAction(self.take_back_action)
        # The rest of what agents can do is listed in Settings → Agents (and
        # found in the command palette): the menu keeps the everyday items.
        agent_settings_action = QAction("Agent settings…", self)
        agent_settings_action.triggered.connect(lambda: self._open_settings("agents"))
        agents_menu.addAction(agent_settings_action)
        # Agents → Skills: each skill is also in the command palette.
        self.skills_menu = agents_menu.addMenu("Skills")
        # Agents → Automations: likewise, each one runnable from the palette.
        self.automations_menu = agents_menu.addMenu("Automations")
        add_assistant_action = QAction("Add an assistant…", self)
        add_assistant_action.triggered.connect(self._add_assistant)
        agents_menu.addAction(add_assistant_action)
        # Routines are automations now; the old entry leads there.
        routines_action = QAction("Routines…", self)
        routines_action.triggered.connect(self.manage_automations)
        routines_action.setVisible(False)
        self.addAction(routines_action)
        watches_action = QAction("Watches…", self)
        watches_action.triggered.connect(
            lambda: self._new_tab(url="steed:watches", return_tab=True)
        )
        agents_menu.addAction(watches_action)
        self.data_panels_action = QAction("Agent dashboards", self)
        self.data_panels_action.setCheckable(True)
        self.data_panels_action.setEnabled(not self.profile_manager.is_private())
        self.data_panels_action.triggered.connect(self._toggle_data_panels)
        agents_menu.addAction(self.data_panels_action)
        agents_tab_action = QAction("Agents in a tab", self)
        agents_tab_action.triggered.connect(lambda: self._open_agent_tab())
        agents_menu.addAction(agents_tab_action)
        web_chats_menu = self.web_chats_menu = agents_menu.addMenu("Website chats")
        from browser.agents.chat.website_chats import WEB_CHATS

        for label, url in WEB_CHATS.items():
            action = yours(web_chats_menu.addAction(label))  # Their own names.
            # In the chat sidebar, beside your agent chat, as promised.
            action.triggered.connect(
                lambda checked=False, url=url: self._open_website_assistant(url)
            )
        web_chats_menu.addSeparator()
        web_chats_menu.addAction("Current tab in chat sidebar").triggered.connect(
            self._dock_web_chat
        )
        web_chats_menu.addAction("Share instructions with a chat…").triggered.connect(
            self._choose_web_chat
        )
        web_chats_menu.addAction("Chatbot relay…").triggered.connect(
            lambda: self._open_chatbot_relay()
        )

    def _build_profile_menu(self, profile_menu):
        """Profile: making, switching and managing profiles, incognito and the
        private profile, profile windows (setup_menus)."""
        new_profile_action = QAction("New profile…", self)
        new_profile_action.triggered.connect(self._create_profile)
        profile_menu.addAction(new_profile_action)
        switch_profile_action = QAction("Switch profile…", self)
        switch_profile_action.triggered.connect(self._switch_profile)
        profile_menu.addAction(switch_profile_action)
        manage_profiles = QAction("Manage profiles…", self)
        manage_profiles.triggered.connect(self._manage_profiles)
        profile_menu.addAction(manage_profiles)
        rename_profile_action = QAction("Rename profile…", self)
        rename_profile_action.triggered.connect(self._rename_profile)
        profile_menu.addAction(rename_profile_action)
        delete_profile_action = QAction("Delete profile…", self)
        delete_profile_action.triggered.connect(self._delete_profile)
        profile_menu.addAction(delete_profile_action)
        profile_menu.addSeparator()
        # Incognito, the private profile or both, as Settings → Privacy →
        # Incognito windows offers them, each with its own words and keys
        # (_apply_incognito_mode).
        pop_search_action = self.new_incognito_action = QAction(
            "New incognito window", self
        )
        pop_search_action.setShortcut(QKeySequence("Ctrl+Shift+N"))
        pop_search_action.triggered.connect(
            lambda: self._pop_out_profile_named(SEARCH_NAME)
        )
        profile_menu.addAction(pop_search_action)
        self.new_private_action = QAction("New private profile window", self)
        self.new_private_action.triggered.connect(
            lambda: self._pop_out_profile_named(PRIVATE_NAME)
        )
        profile_menu.addAction(self.new_private_action)
        search_profile_action = self.incognito_action = QAction(
            "Switch to incognito and back", self
        )
        search_profile_action.setShortcut(QKeySequence("Ctrl+Shift+0"))
        search_profile_action.triggered.connect(lambda: self.toggle_incognito())
        profile_menu.addAction(search_profile_action)
        self.private_switch_action = QAction("Switch to private profile and back", self)
        self.private_switch_action.triggered.connect(
            lambda: self.toggle_incognito(PRIVATE_NAME)
        )
        profile_menu.addAction(self.private_switch_action)
        self.forget_private_action = QAction("Forget private profile", self)
        self.forget_private_action.triggered.connect(self.forget_private_profile)
        profile_menu.addAction(self.forget_private_action)
        # On while there is a private profile to forget.
        registry = self.profile_manager.registry
        for signal in (registry.private_profile_made, registry.profile_usage_changed):
            signal.connect(self._forget_private_shown)
        self.rename_profile_action = rename_profile_action
        self.delete_profile_action = delete_profile_action
        profile_menu.aboutToShow.connect(self._profile_menu_showing)
        # Quick shortcuts submenu
        self.profile_shortcuts_menu = QMenu("Quick switch", self)
        profile_menu.addMenu(self.profile_shortcuts_menu)
        # Any profile in a window of its own, beside this one, as Ctrl+Shift+N
        # does for incognito; this window keeps its profile.
        self.profile_windows_menu = QMenu("Open profile in new window", self)
        self.profile_windows_menu.aboutToShow.connect(self._fill_profile_windows_menu)
        profile_menu.addMenu(self.profile_windows_menu)
        new_profile_window = QAction("New profile in new window…", self)
        new_profile_window.setShortcut(QKeySequence("Ctrl+Alt+N"))
        new_profile_window.triggered.connect(self._new_profile_window)
        profile_menu.addAction(new_profile_window)
        # Three ways to a profile's window, each saying which it is.
        for action, text in (
            (
                manage_profiles,
                "All your profiles in Settings: switch, open one in a new window, "
                "rename or delete (its data is kept)",
            ),
            (
                self.profile_windows_menu.menuAction(),
                "Open one of your profiles in a window of its own; this window "
                "keeps its profile",
            ),
            (
                new_profile_window,
                "Make a new profile and open it in a window of its own; this "
                "window keeps its profile",
            ),
            (
                delete_profile_action,
                "Delete a profile in Settings; its data is kept, so it can be "
                "recovered",
            ),
        ):
            action.setStatusTip(text)
            action.setToolTip(text)
        profile_menu.setToolTipsVisible(True)

    def _apply_menu_order(self, order) -> None:
        """Reorder the menu bar and the ☰ menu's sub-menus (where people look
        with the menu bar hidden, the default), keeping every menu visible."""
        menus = getattr(self, "_layout_menus", {})
        reorder_menus(self.menuBar(), menus, order)
        browser_menu = getattr(self, "browser_menu", None)
        if browser_menu is not None:
            reorder_menus(browser_menu, menus, order)
            self._browser_menu_tail()

    def _browser_menu_tail(self) -> None:
        """Quit at the very end of the ☰ menu, after its sub-menus (moved
        menus are added after it), with a line above it."""
        menu, last = self.browser_menu, getattr(self, "_browser_menu_last", [])
        if not last:
            return
        if getattr(self, "_browser_menu_line", None) is None:
            self._browser_menu_line = QAction(self)
            self._browser_menu_line.setSeparator(True)
        for action in (self._browser_menu_line, *last):
            menu.removeAction(action)
            menu.addAction(action)

    def _fill_commands_menu(self):
        """View → Your Commands: one entry per command script, so each is
        also in the command palette and can take a shortcut."""
        from browser.menus import shortcuts

        menu = getattr(self, "commands_menu", None)
        if menu is None or getattr(self, "_closing", False):
            return
        menu.clear()
        name = self.profile_manager.current_profile_name
        scripts = (
            None
            if self.profile_manager.is_private()
            else self.profile_manager.registry.user_scripts(name)
        )
        if scripts is not None and not getattr(scripts, "_menu_hooked", None):
            scripts._menu_hooked = True
            scripts.changed.connect(self._commands_changed)
        entries = scripts.commands() if scripts is not None else []
        for entry in entries:
            action = yours(menu.addAction(entry["name"]))
            action.setProperty("steed_command", "command:" + entry["id"])
            action.triggered.connect(
                lambda _=False, identity=entry["id"]: self.run_command(identity)
            )
        if not entries:
            placeholder(
                menu,
                tr("No commands yet: add a user script set to run when you choose it"),
            )
        menu.addSeparator()
        menu.addAction(
            tr("Manage commands…"),
            lambda: self._new_tab(url="steed:userscripts", return_tab=True),
        )
        shortcuts.apply(self)

    def _commands_changed(self):
        from PyQt6.QtWidgets import QApplication

        for window in QApplication.topLevelWidgets():
            if hasattr(window, "_fill_commands_menu") and not getattr(
                window, "_closing", True
            ):
                window._fill_commands_menu()

    def run_command(self, identity):
        from browser.custom.user_scripts import run_command

        if self._closing or self.profile_manager.is_private():
            return
        scripts = self.profile_manager.registry.user_scripts(
            self.profile_manager.current_profile_name
        )
        entry = scripts.get(identity)
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        if entry is None or tab is None or tab.page() is None:
            return
        run_command(entry, tab.page())

    # ---------- Asking your agent from anywhere ----------

    def _add_search_item(self, menu, tab, request):
        """Search <engine> for "the selection", in a tab beside this one."""
        selection = " ".join((request.selectedText() or "").split()) if request else ""
        if not selection:
            return
        shown = selection if len(selection) <= 30 else selection[:29] + "…"
        action = QAction(
            fill(
                tr("Search {engine} for “{words}”"),
                engine=search_engine_name(self.config),
                words=shown,
            ),
            menu,
        )
        engine = self.config.get("search_engine", DEFAULT_SEARCH_ENGINE)
        target = engine + quote(selection[:1000], safe="")
        action.triggered.connect(
            lambda: (
                self._new_tab(url=target, index=self.tabs.index(tab) + 1)
                if tab in self.tabs
                else self._new_tab(url=target)
            )
        )
        # Right after Copy (the engine's, found by what it does), as in Chrome;
        # otherwise first.
        actions = menu.actions()
        copy = webengine.menu_action(tab.page(), "copy")
        if copy in actions:
            after = actions.index(copy) + 1
            menu.insertAction(actions[after] if after < len(actions) else None, action)
            return
        first = actions[0] if actions else None
        menu.insertAction(first, action)
        menu.insertSeparator(first)

    def _chrome_menu_items(self, menu, tab, request):
        """The page menu's own items as Chrome has them: Chrome's names; a
        page's Save Page As… (Steed's, with its formats), Print… and Select
        All; Copy first over a selection; and over a link or an image only
        what is about it (no Back or Reload). The agent's items had crowded
        the usual ones out (round 9 reviews)."""
        from browser.menus.menu_layout import tidy_separators

        page = tab.page()
        link = request.linkUrl() if request is not None else QUrl()
        media = request.mediaUrl() if request is not None else QUrl()
        # The engine's items found by what they do, not by their (English)
        # names: a translated menu kept none of them.
        beside = webengine.menu_action(page, "open_link_new_window")
        if (
            beside in menu.actions()
            and link.scheme() in ("http", "https")
            and not self.profile_manager.is_private()
        ):
            # As in Chrome (the everyday review missed it, round 10): each
            # kind Settings → Privacy offers, in its own words.
            address = link.toString()
            actions = menu.actions()
            after = actions.index(beside) + 1
            anchor = actions[after] if after < len(actions) else None
            for kind in offered_kinds(self.config):
                private = QAction(
                    tr("Open link in incognito window")
                    if kind == SEARCH_NAME
                    else tr("Open link in private profile window"),
                    menu,
                )
                private.triggered.connect(
                    lambda _=False, k=kind: self.open_in_incognito(address, k)
                )
                menu.insertAction(anchor, private)
            from browser.profiles import container_tabs

            # After it: a tab of one of this profile's containers.
            choices = container_tabs.link_menu(self, menu, tab, link)
            if choices is not None:
                actions = menu.actions()
                after = actions.index(private) + 1
                menu.insertMenu(
                    actions[after] if after < len(actions) else None, choices
                )
        editable = request is not None and request.isContentEditable()
        selection = (request.selectedText() or "").strip() if request else ""
        navigation = [
            webengine.menu_action(page, name)
            for name in ("back", "forward", "reload", "save_page")
        ]
        for engine, direction in zip(navigation[:2], (-1, 1), strict=True):
            if engine in menu.actions():
                # Steed's Back and Forward: to a Steed page the tab showed,
                # never the empty page under it (steed_history).
                ours = QAction(engine.text(), menu)
                ours.setEnabled(self._history_step(tab, direction) is not None)
                ours.triggered.connect(
                    lambda _=False, d=direction: (
                        tab in self.tabs and self._step_history(tab, d)
                    )
                )
                menu.insertAction(engine, ours)
                menu.removeAction(engine)
                navigation[navigation.index(engine)] = ours
        save = navigation[-1]
        if (link.isValid() and not link.isEmpty()) or (
            media.isValid() and not media.isEmpty()
        ):
            # A link's or an image's menu is about it.
            for action in navigation:
                if action in menu.actions():
                    menu.removeAction(action)
        elif not editable and save in menu.actions():
            ours = QAction(tr("Save page as…"), menu)
            ours.triggered.connect(lambda: self.save_page_as())
            menu.insertAction(save, ours)
            menu.removeAction(save)
            printing = QAction(tr("Print…"), menu)
            printing.triggered.connect(lambda: self.print_page(tab))
            actions = menu.actions()
            after = actions.index(ours) + 1
            following = actions[after] if after < len(actions) else None
            menu.insertAction(following, printing)
            if not selection:
                select_all = webengine.menu_action(page, "select_all")
                select_all.setText(tr("Select all"))
                menu.insertSeparator(following)
                menu.insertAction(following, select_all)
        if selection and not editable:
            copy = webengine.menu_action(page, "copy")
            actions = menu.actions()
            if copy in actions:
                menu.removeAction(copy)
            first = menu.actions()[0] if menu.actions() else None
            menu.insertAction(first, copy)
            menu.insertSeparator(first)
        tidy_separators(menu)

    def _fit_browser_menu(self):
        """The ☰ menu lists one new private window, what Ctrl+Shift+N opens:
        with both, New private profile window is in Profile only (with its
        keys), so the ☰ menu fits an 800-pixel-high window in every mode (a
        fourth row made it scroll: the walk after round 20)."""
        menu = getattr(self, "browser_menu", None)
        if menu is None or sip.isdeleted(menu):
            return
        action = self.new_private_action
        listed = action in menu.actions()
        if incognito_mode(self.config) == "both":
            if listed:
                menu.removeAction(action)
            return
        if not listed:
            actions = menu.actions()
            after = actions.index(self.new_incognito_action) + 1
            menu.insertAction(actions[after] if after < len(actions) else None, action)

    def _show_browser_menu(self):
        """The toolbar's ☰: Steed's menu under the button, as tall as its
        rows and scrolling within the screen; a plain Qt menu in the plain
        interface. Another click on ☰ closes it."""
        from browser.surfaces.interface_mode import native

        if self._closing:
            return None
        button = self.address_bar.menu_btn
        if native():
            # Qt's own button menu from now on: it opens below (or above)
            # the button, scrolls past the screen, and ☰ closes it.
            button.setMenu(self.browser_menu)
            button.showMenu()
            return self.browser_menu
        from browser.surfaces.html_menu import WIDTH

        corner = button.rect().bottomLeft()
        if button.mapTo(self, button.rect().center()).x() > self.width() // 2:
            # A ☰ moved to the right: the menu's right edge on the button's.
            corner = button.rect().bottomRight() - QPoint(WIDTH - 1, 0)
        popup = self._show_html_menu(
            self.browser_menu, button.mapToGlobal(corner), trigger=button
        )
        return popup

    def _prepare_menu(self):
        """Make the next menu's page ahead, so it opens at once (Memory:
        Menus, Keep one ready); Memory saver frees it instead."""
        from browser.surfaces.html_menu import ReadyMenu
        from browser.surfaces.interface_mode import native

        if self._closing or sip.isdeleted(self):
            return
        if native() or not self._memory.get("keep_menu_ready"):
            if self._ready_menu is not None:
                self._ready_menu.dispose()
            return
        if self._ready_menu is None:
            self._ready_menu = ReadyMenu(self)
        self._ready_menu.prepare()

    def _show_html_menu(
        self, menu, anchor, *, context=False, beside=None, trigger=None
    ):
        from browser.surfaces.html_menu import HtmlMenu

        if self._closing:
            return
        if self._html_menu is not None:
            self._html_menu.close()
        from browser.surfaces.interface_mode import native

        if native():
            # Plain Qt menu; a one-off right-click menu is freed once it closes.
            if context:
                menu.aboutToHide.connect(
                    menu.deleteLater, Qt.ConnectionType.QueuedConnection
                )
            self._keys_through_menus(menu)
            menu.popup(anchor)
            return menu
        popup = HtmlMenu(
            menu, self, anchor, context=context, beside=beside, trigger=trigger
        )
        if context:
            # One-off right-click menus live only as long as their popup.
            popup.finished.connect(lambda _: menu.deleteLater())
        self._html_menu = popup
        popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        popup.finished.connect(
            lambda _: (
                setattr(self, "_html_menu", None) if self._html_menu is popup else None
            )
        )
        popup.show()
        return popup
