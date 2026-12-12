"""The window's part for what you do to tabs: the tab and group menus, tab
groups and saved groups, side tabs, moving tabs between windows (drag, move,
tear off), and split view."""

from PyQt6 import sip
from PyQt6.QtCore import QPoint
from PyQt6.QtWidgets import QApplication, QDialog, QMenu, QSizePolicy

from browser import webengine
from browser.i18n import fill, tr, trn
from browser.incognito import PRIVATE_NAME, SEARCH_NAME
from browser.incognito import offered as offered_kinds
from browser.look.layout_preferences import LayoutConflict, preferences_from_config
from browser.surfaces.prompts import InputDialog as QInputDialog
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.tabs.tab_manager import (
    GROUP_COLORS,
    TabState,
    group_color_hex,
    group_color_value,
)
from browser.window.tab import placeholder, yours

# Tabs along the top narrower than this on average (pixels): their titles
# are cut to a word, and a tip offers tabs down the side, once.
NARROW_TABS = 130


# One-time tokens for tabs being dragged out of a strip: token -> (window, tab).
# Another window's strip can only claim a tab through a token issued here.
_TAB_DRAGS: dict = {}


class TabMenuPart:
    """Tab menu, groups, drag, move and tear-off, split view (a part of
    BrowserWindow)."""

    def _show_tab_menu(self, index, position):
        """Right-click actions for one tab, in Chrome's familiar order."""
        if not 0 <= index < len(self.tabs):
            return
        tab = self.tabs[index]
        # Where it was right-clicked: a box about the tab opens there.
        self._tab_menu_point = (tab, QPoint(position))
        web = tab.url().scheme() in ("http", "https")
        menu = QMenu(self)
        # Side tabs run downwards: "below", as in Edge's vertical tabs.
        after = "below" if self.tab_bar.vertical else "to the right"
        menu.addAction(f"New tab {after}", lambda: self._new_tab(index=index + 1))
        from browser.profiles import container_tabs

        container_tabs.add_tab_menu(self, menu, tab, index)
        menu.addSeparator()
        menu.addAction("Reload", lambda: self._reload_tab(tab))
        menu.addAction("Duplicate", lambda: self._duplicate_tab(tab))
        menu.addAction(
            "Unpin tab" if tab.pinned else "Pin tab",
            lambda: self._set_pinned(tab, not tab.pinned),
        )
        muted = tab.page().isAudioMuted()
        menu.addAction(
            "Unmute tab" if muted else "Mute tab",
            lambda: tab in self.tabs and self._toggle_tab_mute(self.tabs.index(tab)),
        )

        def keep_loaded(target):
            keep = target.addAction(
                "Keep this tab loaded",
                lambda checked=False: self._set_keep_loaded(tab, checked),
            )
            keep.setCheckable(True)
            keep.setChecked(getattr(tab, "keep_loaded", False))

        # Memory saver freezes background tabs within minutes: keeping one
        # running is then an everyday choice, beside Mute, not under More.
        from browser.engine import memory_modes

        keep_here = memory_modes.tabs_go_soon(self._memory)
        if keep_here:
            keep_loaded(menu)
        copy = menu.addAction(
            "Copy link address",
            lambda: QApplication.clipboard().setText(tab.url().toString()),
        )
        copy.setEnabled(not tab.url().isEmpty())
        menu.addSeparator()
        # As in Chrome: a new group straight from the tab, named and coloured
        # in one box; the groups there are, in a sub-menu once there are any.
        fresh = menu.addAction(
            "Add tab to new group…",
            lambda: self._handle_group_rename_request(index, new=True),
        )
        fresh.setEnabled(not tab.pinned)
        names = sorted(group.name for group in self.tab_manager.groups.values())
        groups = menu.addMenu("Add tab to group")
        groups.setEnabled(not tab.pinned)
        groups.menuAction().setVisible(bool(names))
        for name in names:
            action = groups.addAction(
                name, lambda n=name: self._set_tab_group_existing(index, n)
            )
            action.setCheckable(True)
            action.setChecked(tab.group == name)
        if tab.group:
            menu.addAction("Remove from group", lambda: self._clear_tab_group(index))
            menu.addAction(
                "Collapse / expand group",
                lambda: self._toggle_named_group(tab.group),
            )
        movable = len(self.tabs) > 1
        move = menu.addMenu("Move tab to window")
        move.setEnabled(movable)
        move.addAction("New window", lambda: self._move_tab(tab))
        others = self._same_profile_windows()
        if others:
            move.addSeparator()
        for other in others:
            current = other.tabs[other.current_tab_index] if other.tabs else None
            label = (current.title() if current else "") or "Window"
            count = len(other.tabs)
            move.addAction(
                fill(
                    trn("{name} ({n} tab)", "{name} ({n} tabs)", count),
                    name=label[:40],
                    n=count,
                ),
                lambda other=other: self._move_tab(tab, other),
            )
        if self.split_pair and tab in self.split_pair:
            menu.addAction("Close split view", self.close_split_view)
        menu.addSeparator()
        single = len(self.tabs) <= 1
        menu.addAction(
            "Close window" if single else "Close tab",
            lambda: self._close_tab_object(tab),
        )
        menu.addAction(
            "Close other tabs", lambda: self._close_tabs_except(tab)
        ).setEnabled(not single)
        menu.addAction(
            f"Close tabs {after}", lambda: self._close_tabs_after(tab)
        ).setEnabled(index < len(self.tabs) - 1)
        menu.addSeparator()
        # Less everyday: one level down, so Close stays in view.
        more = menu.addMenu("More")
        if not keep_here:
            keep_loaded(more)
        more.addAction(
            "Save to reading list", lambda: self.save_to_reading_list(tab)
        ).setEnabled(web)
        more.addAction(
            "Duplicate with history", lambda: self.duplicate_with_history(tab)
        ).setEnabled(not tab.workspace_name)
        more.addAction("Copy clean link", lambda: self.copy_clean_link(tab)).setEnabled(
            web
        )
        more.addAction(
            "Send to your phone…", lambda: self.send_to_phone(tab)
        ).setEnabled(web)
        destinations = [
            name
            for name in self.profile_manager.list_profiles()
            if name != self.profile_manager.current_profile_name
        ]
        # Incognito, the private profile or both, as Settings offers them.
        destinations += [
            kind
            for kind in offered_kinds(self.config)
            if kind != self.profile_manager.current_profile_name
        ]
        send = more.addMenu("Send tab to profile")
        send.setEnabled(bool(destinations) and not tab.workspace_name and web)
        for name in destinations:
            send.addAction(
                "Incognito window"
                if name == SEARCH_NAME
                else "Private profile window"
                if name == PRIVATE_NAME
                else name,
                lambda name=name: self.send_tab_to_profile(tab, name),
            )
        sessions = not self.tab_manager.private
        more.addAction(
            "Save window as session…", lambda: self._save_window_as_session()
        ).setEnabled(sessions)
        more.addAction("Sessions…", lambda: self.open_sessions()).setEnabled(sessions)
        beside = more.addAction(
            "Show beside current tab", lambda: self.show_beside(tab)
        )
        beside.setEnabled(
            tab is not self.tabs[self.current_tab_index] and not tab.workspace_name
        )
        reopen = menu.addAction("Reopen closed tab", self._restore_closed_tab)
        reopen.setEnabled(self.restore_tab_action.isEnabled())
        self._show_html_menu(menu, position, context=True)

    def _show_group_menu(self, name, position):
        group = self.tab_manager.ensure_group(name)
        members = [tab for tab in self.tabs if tab.group_id == group.group_id]
        menu = QMenu(self)
        menu.addAction("Rename group…", lambda: self._rename_group_prompt(group))
        menu.addAction(
            "Expand group" if group.collapsed else "Collapse group",
            lambda: self.toggle_group(group.group_id),
        )
        menu.addAction(
            "New tab in group",
            lambda: self._new_tab_in_group(group, members),
        )
        from browser.profiles.container_tabs import dot

        # Each colour with its dot (a ring for Automatic), then your own.
        colors = menu.addMenu("Colour")
        colors.setProperty("steed_images", True)
        automatic = colors.addAction("Automatic")
        automatic.setProperty("steed_icon", "ring")
        automatic.setCheckable(True)
        automatic.setChecked(not group.color)
        automatic.triggered.connect(lambda: self.set_group_color(group.group_id, ""))
        for key, value in GROUP_COLORS.items():
            action = colors.addAction(key.title())
            action.setIcon(dot(value))
            action.setCheckable(True)
            action.setChecked(group.color == key)
            action.triggered.connect(
                lambda _=False, key=key: self.set_group_color(group.group_id, key)
            )
        own = colors.addAction(tr("Your own colour…"))
        if group.color.startswith("#"):
            own.setIcon(dot(group.color))
            own.setCheckable(True)
            own.setChecked(True)
        else:
            own.setProperty("steed_icon", "brush")
        own.triggered.connect(lambda: self._ask_group_color(group.group_id))
        menu.addSeparator()
        save = menu.addAction(
            "Save and close group", lambda: self.save_and_close_group(group.group_id)
        )
        save.setEnabled(not self.tab_manager.private)
        menu.addAction("Ungroup", lambda: self.delete_group(group.group_id))
        close = menu.addAction(
            "Close group", lambda: [self._close_tab_object(t) for t in members]
        )
        close.setEnabled(len(members) < len(self.tabs))
        menu.addSeparator()
        menu.addAction("Manage tab groups…", self._manage_tab_groups)
        self._show_html_menu(menu, position, context=True)

    def _rename_group_prompt(self, group):
        name, ok = QInputDialog.getText(
            self, "Tab group", "Group name:", text=group.name
        )
        if ok and name.strip():
            self.rename_group(group.group_id, name.strip())

    def _new_tab_in_group(self, group, members):
        index = (
            self.tabs.index(members[-1]) + 1
            if members and members[-1] in self.tabs
            else None
        )
        tab = self._new_tab(index=index, return_tab=True)
        if tab is not None and tab in self.tabs:
            self._set_tab_group_existing(self.tabs.index(tab), group.name)

    def _offer_side_tabs(self):
        """So many tabs along the top that their titles are cut to a word
        ("Sir Michael…"): once, a tip offers them down the side, where
        titles fit, or groups (everyday review, r11: nothing offered either
        at ten tabs). Not now, or a choice, and it never comes back."""
        from browser.window import tips

        bar = self.tab_bar
        if self._closing or bar.vertical or not bar.isVisible():
            return None
        count = sum(1 for tab in self.tabs if not getattr(tab, "pinned", False))
        if count < 6 or bar.width() / count >= NARROW_TABS:
            return None
        return tips.offer(
            self,
            "side_tabs",
            bar,
            action=("Put tabs on the side", lambda: self.set_side_tabs(True)),
            bar=True,
        )

    def set_side_tabs(self, side):
        """View → Tabs on the Side: tabs in a list on the left (with their
        groups, which collapse), or back along the top. Every window."""
        saved = preferences_from_config(self.config)
        edited = saved.copy()
        edited.set_tabs({"position": "left" if side else "top"})
        try:
            self.profile_manager.registry.commit_layout(edited, base=saved)
        except LayoutConflict:
            self.apply_layout(preferences_from_config(self.config))

    def _commit_tab_width(self, width):
        """Save a dragged side-tab width for every window."""
        saved = preferences_from_config(self.config)
        edited = saved.copy()
        edited.set_tabs({"vertical_width": width})
        try:
            self.profile_manager.registry.commit_layout(edited, base=saved)
        except LayoutConflict:
            self.apply_layout(preferences_from_config(self.config))

    # Signals one window owns on each of its tabs; moved tabs are rewired.
    TAB_SIGNALS = (
        "urlChanged",
        "titleChanged",
        "loadProgress",
        "loadStarted",
        "loadFinished",
        "iconChanged",
    )

    PAGE_SIGNALS = (
        "loadingChanged",
        "webAuthUxRequested",
        "windowCloseRequested",
        "lifecycleStateChanged",
        "recentlyAudibleChanged",
        "audioMutedChanged",
        "zoomFactorChanged",
        "permissionRequested",
        "desktopMediaRequested",
        "fullScreenRequested",
    )

    def _connect_tab(self, tab):
        self._connect_page_signals(tab.page())
        tab.urlChanged.connect(lambda u: self._on_tab_url_changed(tab, u))
        tab.titleChanged.connect(lambda t: self._on_tab_title_changed(tab, t))
        # A new document names itself (its address, until its title) as it
        # commits: the moment a page entered in the address bar takes over.
        tab.titleChanged.connect(
            lambda _: tab.is_loading and self._focus_committed(tab)
        )
        tab.loadProgress.connect(lambda p: self._on_load_progress(tab, p))
        tab.loadStarted.connect(lambda: self._on_load_started(tab))
        tab.loadFinished.connect(lambda ok: self._on_load_finished(tab, ok))
        tab.iconChanged.connect(lambda icon: self._on_tab_icon(tab, icon))
        tab.page().recentlyAudibleChanged.connect(lambda _: self._on_tab_audio(tab))
        tab.page().lifecycleStateChanged.connect(lambda _: self._on_tab_lifecycle(tab))
        tab.page().webAuthUxRequested.connect(self._security_key)
        tab.page().windowCloseRequested.connect(lambda: self._page_closed_itself(tab))
        tab.page().renderProcessTerminated.connect(
            lambda status, code: self._tab_crashed(tab, status, code)
        )
        webengine.on_load_failed(
            tab.page(), lambda *failed: self._load_failed(tab, *failed)
        )
        self._cover_errors(tab)
        tab.page().audioMutedChanged.connect(lambda _: self._on_tab_audio(tab))
        if hasattr(tab.page(), "zoomFactorChanged"):
            tab.page().zoomFactorChanged.connect(lambda _: self._update_zoom())

    def _disconnect_tab(self, tab):
        for owner, names in ((tab, self.TAB_SIGNALS), (tab.page(), self.PAGE_SIGNALS)):
            for name in names:
                signal = getattr(owner, name, None)
                if signal is None:
                    continue
                try:
                    signal.disconnect()
                except TypeError:
                    pass

    def _live_movable(self, tab):
        """Whether the page itself, with its history and state, can move."""
        delegated = self._live_tasks is not None and (
            tab.agent_tab_id in self._live_tasks.live_tabs.offers
        )
        return (
            not tab.workspace_name
            and not getattr(tab, "agent_panel", False)
            and tab.native_panel is None
            and webengine.devtools_of(tab.page()) is None
            and not delegated
            and not (self.web_chat_dock and self.web_chat_dock.view is tab)
        )

    def _release_tab(self, tab):
        """Take a tab out of this window without destroying its page."""
        index = self.tabs.index(tab)
        active = self.tabs[self.current_tab_index]
        self._disconnect_tab(tab)
        self.tabs.pop(index)
        self.tab_bar.remove_tab(index)
        self.tab_layout.removeWidget(tab)
        split_ended = bool(self.split_pair and tab in self.split_pair)
        if split_ended:
            self.split_pair = None
        if active is tab:
            self.current_tab_index = min(index, len(self.tabs) - 1)
            self._switch_tab(self.current_tab_index)
        else:
            self.current_tab_index = self.tabs.index(active)
            if split_ended:  # The side left behind shows alone.
                self._switch_tab(self.current_tab_index)
            else:
                self.tab_bar.set_current_tab(self.current_tab_index)
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def _adopt_tab(self, tab, state, index=None):
        """Show a live tab released by another window of this profile."""
        tab.setParent(self.tab_container)
        tab.browser_window = self
        self.tab_layout.addWidget(tab)
        self._connect_tab(tab)
        if index is None:
            index = len(self.tabs)
        index = max(self._pinned_count(), min(index, len(self.tabs)))
        self.tabs.insert(index, tab)
        self.tab_bar.insert_tab(index, tab.title() or state.title)
        self.tab_bar.set_tab_icon(index, tab.icon())
        self.tab_bar.set_tab_state(index, url=self._tab_url(tab))
        from browser.profiles import container_tabs

        container_tabs.mark(self, tab)
        tab.group = tab.group_id = None
        tab.pinned = False
        if state.pinned:
            self._set_pinned(tab, True)
        if state.keep_loaded:
            self._set_keep_loaded(tab, True)
        elif state.group:
            self._set_tab_group_existing(self.tabs.index(tab), state.group)
        self._switch_tab(self.tabs.index(tab))
        tab.show()
        self._save_current_tabs()

    def _same_profile_windows(self):
        from browser.window.browser_window import BrowserWindow

        return [
            widget
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, BrowserWindow)
            and widget is not self
            and not sip.isdeleted(widget)
            and not widget._closing
            and widget.isVisible()
            and widget.profile_manager.same_profile(self.profile_manager)
        ]

    def _tab_state(self, tab):
        return TabState(
            self._tab_url(tab),
            tab.title() or "New tab",
            tab.group,
            tab.tab_id,
            tab.group_id,
            tab.pinned,
            getattr(tab, "keep_loaded", False),
            container=tab.container,
        )

    def _move_tab(self, tab, target=None, index=None):
        """Reopen a tab in another window of this profile, then remove it here."""
        if tab not in self.tabs or len(self.tabs) <= 1:
            return None
        if target is not None and (
            target is self
            or not target.profile_manager.same_profile(self.profile_manager)
        ):
            return None
        if getattr(tab, "agent_page", None) is not None:
            return None  # An agent's page stays where its chat showed it.
        state = self._tab_state(tab)
        if self._live_movable(tab):
            # Move the page itself, keeping its history, scroll and form state.
            self._release_tab(tab)
            if target is None:
                target = self._open_window(
                    self.profile_manager.current_profile_name, []
                )
                placeholder = target.tabs[0] if target.tabs else None
                target._adopt_tab(tab, state)
                if placeholder is not None and placeholder is not tab:
                    target._close_tab(target.tabs.index(placeholder), remember=False)
            else:
                target._adopt_tab(tab, state, index)
        else:
            if target is None:
                target = self._open_window(
                    self.profile_manager.current_profile_name, [state]
                )
            else:
                target._receive_tab(state, index)
            # A move is not a close: it never enters Reopen Closed Tab.
            self._close_tab(self.tabs.index(tab), remember=False)
        target.raise_()
        target.activateWindow()
        return target

    def _receive_tab(self, state, index=None):
        if index is None:
            index = len(self.tabs)
        tab = self._new_tab(
            url=state.url,
            title=state.title,
            index=index,
            return_tab=True,
            container=state.container,
        )
        if tab is None or tab not in self.tabs:
            return
        tab.tab_id = state.tab_id
        if state.keep_loaded:
            self._set_keep_loaded(tab, True)
        if state.pinned:
            self._set_pinned(tab, True)
        elif state.group:
            self._set_tab_group_existing(self.tabs.index(tab), state.group)
        self._save_current_tabs()

    def _tab_drag_started(self, token, index):
        if 0 <= index < len(self.tabs):
            while len(_TAB_DRAGS) >= 8:
                _TAB_DRAGS.pop(next(iter(_TAB_DRAGS)))
            _TAB_DRAGS[token] = (self, self.tabs[index])

    def _tab_dropped_here(self, token, index):
        source, tab = _TAB_DRAGS.pop(token, (None, None))
        if source is None or sip.isdeleted(source) or source is self:
            return
        source._move_tab(tab, self, index)

    def _tear_off_tab(self, index):
        from PyQt6.QtGui import QCursor

        point = QCursor.pos()
        # Released over this window (or a cancelled drag): nothing to do.
        if self.frameGeometry().contains(point):
            return
        if 0 <= index < len(self.tabs):
            window = self._move_tab(self.tabs[index])
            if window is not None and not (
                window.isMaximized() or window.isFullScreen()
            ):
                window.move(self._torn_off_place(window, point))

    def _torn_off_place(self, window, point):
        """Where a window torn off at point goes, as in Chrome and Firefox:
        its tab under the pointer, and the whole window on the screen there.
        Put with its corner at the pointer, a tab let go near the screen's
        edge opened a window mostly off the screen."""
        from PyQt6.QtGui import QGuiApplication

        strip = self.tab_bar  # Laid out as the new window's will be.
        grab = strip.mapTo(self, QPoint(0, 0)) + QPoint(
            min(60, strip.width() // 2), min(18, strip.height() // 2)
        )
        grab += self.geometry().topLeft() - self.frameGeometry().topLeft()
        place = point - grab
        screen = QGuiApplication.screenAt(point) or self.screen()
        if screen is None:
            return place
        area = screen.availableGeometry()
        size = window.frameGeometry().size()
        return QPoint(
            max(area.left(), min(place.x(), area.right() + 1 - size.width())),
            max(area.top(), min(place.y(), area.bottom() + 1 - size.height())),
        )

    def copy_clean_link(self, tab):
        from browser.privacy.link_cleaning import clean_link

        link = clean_link(tab.url().toString(), self.config)
        QApplication.clipboard().setText(link)
        self.status_bar.showMessage(f"Copied {link}", 4000)
        return link

    @staticmethod
    def _saved_history(tab) -> bytes:
        """The tab's Back and Forward pages, for _load_history."""
        from PyQt6.QtCore import QByteArray, QDataStream, QIODevice

        data = QByteArray()
        QDataStream(data, QIODevice.OpenModeFlag.WriteOnly) << tab.history()
        return bytes(data)

    def _kept_history(self, tab) -> bytes:
        """The Back and Forward pages a tab keeps when it closes (Reopen
        Closed Tab) or its window switches to another profile: none for
        Steed's own pages and the agents' panel; a tab not loaded yet keeps
        those it was given, if any."""
        if tab.workspace_name or getattr(tab, "agent_panel", False):
            return b""
        if tab.pending_url is not None:
            return tab.pending_history
        return self._saved_history(tab)

    @staticmethod
    def _load_history(tab, pages: bytes) -> None:
        """Give the tab saved Back and Forward pages; it shows the current one."""
        from PyQt6.QtCore import QByteArray, QDataStream, QIODevice

        data = QByteArray(pages)
        QDataStream(data, QIODevice.OpenModeFlag.ReadOnly) >> tab.history()

    def duplicate_with_history(self, tab):
        """A copy of the tab whose Back and Forward lead where the original's do."""
        if tab not in self.tabs or tab.workspace_name:
            return None
        pages = self._saved_history(tab)
        copy = self._new_tab(
            url="about:blank",
            title=tab.title(),
            index=self.tabs.index(tab) + 1,
            return_tab=True,
            container=tab.container,
        )
        if copy is None:
            return None
        self._load_history(copy, pages)
        copy.steed_places = dict(tab.steed_places)
        if tab.group and copy in self.tabs:
            self._set_tab_group_existing(self.tabs.index(copy), tab.group)
        return copy

    # -- split view

    def split_with_next(self):
        """Split view from the menu: the next tab beside this one."""
        web = [t for t in self.tabs if not getattr(t, "agent_panel", False)]
        if len(web) < 2:
            self.status_bar.showMessage(
                "Open another tab to show it beside this one.", 5000
            )
            return
        index = self.current_tab_index
        other = self.tabs[(index + 1) % len(self.tabs)]
        if other is self.tabs[index]:
            other = self.tabs[index - 1]
        self.show_beside(other)

    def show_beside(self, tab):
        """Split view: this tab beside the current one. The two stay paired:
        selecting either shows both, selecting another tab shows it alone."""
        current = self.tabs[self.current_tab_index] if self.tabs else None
        if tab not in self.tabs or tab is current:
            return
        self.split_pair = [current, tab]
        self.split_share = 0.5  # A new split starts even.
        self._switch_tab(self.current_tab_index)

    def _arrange_split(self, beside):
        """The pair side by side, as paired, with the divider between them.
        They share the width as chosen (evenly at first), never by the width
        each page last had: that once squashed a side, or hid it."""
        divider = self.split_divider
        if beside is None or any(
            # A side playing in the Mini Player or docked beside the agent
            # chat stays there.
            tab.parentWidget() is not self.tab_container
            for tab in self.split_pair
        ):
            if divider is not None:
                divider.hide()
            return
        if divider is None:
            from browser.tabs.split_view import SplitDivider

            divider = self.split_divider = SplitDivider(self)
        layout = self.tab_layout
        for position, widget in enumerate(
            (self.split_pair[0], divider, self.split_pair[1])
        ):
            if layout.indexOf(widget) != position:
                layout.removeWidget(widget)
                layout.insertWidget(position, widget)
            policy = widget.sizePolicy()
            if widget is not divider and policy.horizontalPolicy() != (
                QSizePolicy.Policy.Ignored
            ):
                policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
                widget.setSizePolicy(policy)
        divider.apply_style(getattr(self, "_shown_colors", None) or {})
        # As wide as the space around the page card (Style → Lumen), so each
        # side is a card of its own, and never too thin to grab.
        divider.setFixedWidth(max(8, getattr(self, "_card_margin", 0)))
        divider.show()
        self._apply_split_share()

    def _mark_split_tabs(self):
        """The tab strip marks the two tabs of a split, shown or not."""
        pair = self.split_pair or (None, None)
        for index, tab in enumerate(self.tabs):
            side = "left" if tab is pair[0] else "right" if tab is pair[1] else ""
            self.tab_bar.set_tab_state(index, split=side)

    def set_split_share(self, share):
        """The left side's share of the width (0.5: even)."""
        self.split_share = max(0.0, min(1.0, float(share)))
        self._apply_split_share()

    def _apply_split_share(self):
        if self.split_pair:
            left = round(1000 * self.split_share)
            self.tab_layout.setStretchFactor(self.split_pair[0], left)
            self.tab_layout.setStretchFactor(self.split_pair[1], 1000 - left)

    @property
    def split_tab(self):
        """The tab shown beside the current one, or None when the current tab
        is not in the split (it shows alone)."""
        pair = getattr(self, "split_pair", None)
        tabs = getattr(self, "tabs", None)
        if not pair or not tabs or not 0 <= self.current_tab_index < len(tabs):
            return None
        current = tabs[self.current_tab_index]
        if current not in pair:
            return None
        other = pair[1] if current is pair[0] else pair[0]
        return other if other in tabs else None

    def close_split_view(self):
        if self.split_pair:
            self.split_pair = None
            self._switch_tab(self.current_tab_index)

    def _handle_group_rename_request(self, tab_index: int, new: bool = False):
        """A tab's group, named and coloured in one small box at the tab: a
        new name makes a group, another group's name joins it. new (Add Tab
        to New Group…): a group of its own even if left unnamed."""
        if not 0 <= tab_index < len(self.tabs):
            return
        tab = self.tabs[tab_index]
        current = None if new else self.tab_manager.groups.get(tab.group_id)
        answer = self._ask_group(tab, current)
        if answer is None or tab not in self.tabs:
            return
        name, color = answer
        tab_index = self.tabs.index(tab)
        if not name and not new:
            self._clear_tab_group(tab_index)
            return
        taken = {group.name for group in self.tab_manager.groups.values()}
        if not name:
            name = next(
                f"Group {n}" if n > 1 else "Group"
                for n in range(1, len(taken) + 2)
                if (f"Group {n}" if n > 1 else "Group") not in taken
            )
        joining = name in taken and (current is None or current.name != name)
        self._set_tab_group_existing(tab_index, name)
        group = self.tab_manager.ensure_group(name)
        if not joining and group.color != color:
            # A group of its own (or this one) takes the colour chosen;
            # joining another keeps that group's.
            self.set_group_color(group.group_id, color)

    def _ask_group(self, tab, current):
        """The group box at tab, filled in from current (a group, or None):
        (name, colour key) as answered, or None when cancelled."""
        from browser.tabs.group_dialog import GroupNameDialog

        box = GroupNameDialog(
            self,
            GROUP_COLORS,
            current.name if current else "",
            current.color if current else "",
        )
        box.popup_anchor, box.popup_size = self._beside_tab(tab), (420, 340)
        try:
            if box.exec() != QDialog.DialogCode.Accepted:
                return None
            return box.name.text().strip(), box.chosen_color()
        finally:
            box.deleteLater()

    def _ask_group_color(self, group_id):
        """The group menu's Your own colour…: any colour, as #rrggbb (as a
        container takes one); the tab strip keeps it readable."""
        from browser.surfaces.prompts import InputDialog

        group = self.tab_manager.groups.get(group_id)
        if group is None:
            return
        text, ok = InputDialog.getText(
            self,
            tr("Group colour"),
            tr("Your own colour, as #rrggbb:"),
            text=group.color if group.color.startswith("#") else "",
        )
        if not ok or group_id not in self.tab_manager.groups:
            return
        color = group_color_value(text)
        if not color.startswith("#"):
            self.status_bar.showMessage(tr("Choose a colour like #336699."), 5000)
            return
        self.set_group_color(group_id, color)

    def _set_tab_group_existing(self, tab_index: int, group_name: str):
        if 0 <= tab_index < len(self.tabs) and self.tabs[tab_index].pinned:
            self.status_bar.showMessage("Unpin the tab before adding it to a group.")
            return
        if 0 <= tab_index < len(self.tabs):
            group = self.tab_manager.ensure_group(group_name)
            group.collapsed = False
            tab = self.tabs[tab_index]
            tab.group = group.name
            tab.group_id = group.group_id
            self.tab_manager.save_groups()
            self._join_group(tab)
            self._sync_tab_group_labels()
            self._save_current_tabs()

    def _join_group(self, tab):
        """A tab put in a group goes beside the group's other tabs, as in other
        browsers, so the group stays one run of tabs under one name."""
        members = [
            i
            for i, other in enumerate(self.tabs)
            if other.group_id == tab.group_id and other is not tab
        ]
        index = self.tabs.index(tab)
        if not members or index - 1 in members or index + 1 in members:
            return
        last = members[-1]
        self.tab_bar.move_tab(index, last if index < last else last + 1)

    def _clear_tab_group(self, tab_index: int):
        if not 0 <= tab_index < len(self.tabs):
            return
        self.tabs[tab_index].group = None
        self.tabs[tab_index].group_id = None
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def _sync_tab_group_labels(self):
        dirty = self._normalize_groups()
        self.tab_bar.available_groups = [
            group.name for group in self.tab_manager.groups.values()
        ]
        visible_indices = []
        for i, tab in enumerate(self.tabs):
            self.tab_bar.set_tab_group(i, tab.group)
            group = self.tab_manager.groups.get(tab.group_id)
            # A folded group shows only its chip, as in Chrome (it kept its
            # first tab, so folding a group of one changed nothing but the
            # chip: everyday review, round 12).
            visible = not (group and group.collapsed)
            self.tab_bar.set_tab_visible(i, visible)
            if visible:
                visible_indices.append(i)
        self.tab_bar.set_collapsed_groups(
            group.name for group in self.tab_manager.groups.values() if group.collapsed
        )
        self.tab_bar.set_group_colors(
            {
                group.name: group_color_hex(group.color)
                for group in self.tab_manager.groups.values()
                if group_color_hex(group.color)
            }
        )
        if (
            self.tabs
            and visible_indices
            and self.current_tab_index not in visible_indices
        ):
            # The nearest tab shown, after it first.
            self._switch_tab(
                min(
                    visible_indices,
                    key=lambda i: (
                        i < self.current_tab_index,
                        abs(i - self.current_tab_index),
                    ),
                )
            )
        if dirty:
            # Only write when something actually changed: this runs on every
            # label refresh, and an fsync per navigation is needless I/O.
            self.tab_manager.save_groups()

    def _normalize_groups(self):
        """Reconcile tab labels with stored groups; report whether it changed.

        This runs on a read path, so it must not write to disk unless a group
        was actually created, renamed, or dropped.
        """
        changed = False
        for tab in self.tabs:
            if tab.group_id in self.tab_manager.groups:
                name = self.tab_manager.groups[tab.group_id].name
                if tab.group != name:
                    tab.group = name
                    changed = True
            elif tab.group_id is not None:
                tab.group = None
                tab.group_id = None
                changed = True
            elif tab.group:
                tab.group_id = self.tab_manager.ensure_group(tab.group).group_id
                changed = True
        return changed

    def rename_group(self, group_id, name):
        if any(
            group.name == name and group.group_id != group_id
            for group in self.tab_manager.groups.values()
        ):
            QMessageBox.warning(
                self, "Tab group", "Another group already has that name."
            )
            return False
        self.tab_manager.groups[group_id].name = name
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()
        self._save_current_tabs()
        return True

    def delete_group(self, group_id):
        self.tab_manager.groups.pop(group_id, None)
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def set_group_color(self, group_id, color):
        # One of the nine by name, or your own as #rrggbb.
        if group_id not in self.tab_manager.groups or (
            color and not group_color_value(color)
        ):
            return
        self.tab_manager.groups[group_id].color = group_color_value(color)
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()

    def save_and_close_group(self, group_id):
        """Keep a group's pages to reopen later, then close its tabs."""
        group = self.tab_manager.groups.get(group_id)
        if group is None or self.tab_manager.private:
            return None
        members = [tab for tab in self.tabs if tab.group_id == group_id]
        pages = [
            {"url": tab.url().toString(), "title": tab.title()}
            | ({"container": tab.container} if tab.container else {})
            for tab in members
            if tab.url().scheme() in ("http", "https", "file")
        ]
        try:
            saved = self.tab_manager.save_closed_group(group, pages)
        except ValueError as error:
            QMessageBox.warning(self, "Save group", str(error))
            return None
        if len(members) == len(self.tabs):
            # The window keeps a tab of its own.
            self._new_tab()
        for tab in members:
            self._close_tab_object(tab)
        self.tab_manager.groups.pop(group_id, None)
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()
        self._save_current_tabs()
        self.status_bar.showMessage(
            f"Saved “{group.name}” — reopen it from Tabs → Saved groups", 6000
        )
        return saved

    def _fill_saved_groups_menu(self):
        menu = self.saved_groups_menu
        menu.clear()
        saved = self.tab_manager.saved_groups() if self.tab_manager else []
        if not saved:
            placeholder(
                menu, tr("No saved groups (right-click a group → Save and close group)")
            )
            return
        for group in saved:
            count = len(group["tabs"])
            entry = menu.addMenu(
                fill(
                    trn("{name} ({n} tab)", "{name} ({n} tabs)", count),
                    name=group["name"],
                    n=count,
                )
            )
            yours(entry.menuAction())
            entry.addAction(
                tr("Open"), lambda gid=group["group_id"]: self.open_saved_group(gid)
            )
            entry.addAction(
                tr("Delete"),
                lambda gid=group["group_id"]: self.tab_manager.delete_saved_group(gid),
            )

    def toggle_group(self, group_id):
        """Fold a group away (all its tabs, as in Chrome) or open it again.
        Folding the group of the tab in front shows the nearest tab outside
        it first, the next one after the group, else the one before; with
        no other tab, a new one."""
        group = self.tab_manager.groups[group_id]
        if not group.collapsed and 0 <= self.current_tab_index < len(self.tabs):
            if self.tabs[self.current_tab_index].group_id == group_id:
                outside = self._nearest_tab_outside(group_id)
                if outside is None:
                    self._new_tab(index=len(self.tabs))
                else:
                    self._switch_tab(outside)
        group.collapsed = not group.collapsed
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()

    def _nearest_tab_outside(self, group_id):
        """The index of the tab nearest the current one that is shown and
        not in group_id, after it first; None if there is none."""
        current = self.current_tab_index

        def shown(i):
            tab = self.tabs[i]
            group = self.tab_manager.groups.get(tab.group_id)
            return tab.group_id != group_id and not (group and group.collapsed)

        after = [i for i in range(current + 1, len(self.tabs)) if shown(i)]
        before = [i for i in range(current - 1, -1, -1) if shown(i)]
        return (after or before or [None])[0]

    def _toggle_current_tab_group(self):
        if 0 <= self.current_tab_index < len(self.tabs):
            group_id = self.tabs[self.current_tab_index].group_id
            if group_id in self.tab_manager.groups:
                self.toggle_group(group_id)

    def _toggle_named_group(self, name):
        group = self.tab_manager.ensure_group(name)
        self.toggle_group(group.group_id)

    def move_group(self, group_id, position=0):
        members = [tab.tab_id for tab in self.tabs if tab.group_id == group_id]
        for offset, tab_id in enumerate(members):
            index = next(i for i, tab in enumerate(self.tabs) if tab.tab_id == tab_id)
            self.tab_bar.move_tab(index, min(position + offset, len(self.tabs) - 1))
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def _manage_tab_groups(self):
        return self._open_management("tab-groups")

    # ---------- Tab Bar group display updates ----------
    def _refresh_all_tab_bar_groups(self):
        # Live tabs are the source of truth for labels; saved state can lag
        # behind the window that most recently wrote it.
        self._sync_tab_group_labels()
