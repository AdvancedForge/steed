"""The window's part for its tabs: opening, closing, switching and
restoring them, where a new tab goes, containers, pinned tabs, and Steed's
pages shown in place of another."""

from time import monotonic

from PyQt6 import sip
from PyQt6.QtCore import QPoint, QTimer, QUrl
from PyQt6.QtWidgets import QApplication

from browser import webengine
from browser.extensions import extension_copies
from browser.newtab.start_pages import (
    NEW_TAB,
    display_url,
    page_name,
    workspace_name,
    workspace_section,
)
from browser.page_tools import media_controls
from browser.tabs.tab_manager import TabState
from browser.window.tab import BrowserTab


class TabsPart:
    """Tabs: open, close, switch, restore (a part of BrowserWindow)."""

    # ---------- Tab handling ----------
    def new_tab_from_you(self):
        """Ctrl+T or +: a New Tab at the end of the strip, as in other
        browsers, with the cursor in the address bar to type at once."""
        self._new_tab(index=len(self.tabs))
        self.address_bar.focus_address()
        # Once the page is shown, the address bar still has the keyboard.
        QTimer.singleShot(0, self.address_bar.focus_address)

    def _new_tab(
        self,
        url: str | None = None,
        title: str | None = None,
        return_tab: bool = False,
        index: int | None = None,
        defer: bool = False,
        scroll: list[float] | None = None,
        container: str = "",
        background: bool = False,
    ):
        """Open a tab; defer=True waits to load it until it is selected;
        container: the container it opens in (browser/profiles/containers.py), "" for
        none. Steed's own pages are in none. background: a web page's tab
        added behind the tab in front, which never leaves the front, not even
        for a moment (an agent's page as it works: round 22)."""
        if not url:
            url = self.config.get("new_tab_page", NEW_TAB) or NEW_TAB
        section = workspace_section(url)
        if section:
            # steed:layout: Style, at its Layout section.
            opened = self._new_tab(
                url="steed:" + workspace_name(url),
                title=title,
                return_tab=True,
                index=index,
                defer=defer,
                scroll=scroll,
            )
            self._show_section(opened, section)
            return opened if return_tab else None

        workspace = workspace_name(url)
        agent_panel = workspace == "agents"
        if workspace and workspace != "agents":
            home = self._settings_tab()
            if (
                home is not None
                and index is None
                and not self._restoring_tabs
                and (workspace == "settings" or self._opened_from is home)
            ):
                # Opened from Settings, or from a page shown in its tab, a
                # page takes its place there, as in Chrome's settings (Back
                # returns to it). Settings itself keeps its one tab.
                self._switch_tab(self.tabs.index(home))
                self._show_workspace_in(home, workspace)
                self._focus_tab_content(home, field=True)
                return home if return_tab else None
            # Opened on its own (a menu, a shortcut, New Tab…): a tab of its
            # own, the one already showing it if there is one. Tabs restored
            # show what they showed, two of one page too (Settings has one).
            existing = next(
                (
                    t
                    for t in self.tabs
                    if t.workspace_name == workspace
                    and (not self._restoring_tabs or workspace == "settings")
                ),
                None,
            )
            if existing is not None:
                self._switch_tab(self.tabs.index(existing))
                self._focus_tab_content(existing, field=True)
                return existing if return_tab else None
            blank = self._new_tab_page_in_front()
            if blank is not None and index is None and not self._restoring_tabs:
                # As in Chrome: opened from New Tab, a Steed page takes its
                # place (Back returns to it) instead of adding another tab.
                # A tip about New Tab or its address bar goes with it, as it
                # does when you switch tabs.
                tip = getattr(self, "_tip", None)
                if tip is not None and not sip.isdeleted(tip):
                    tip.dismiss()
                self._navigate_tab_to_url(blank, url)
                self._focus_tab_content(blank, field=True)
                return blank if return_tab else None
        source_tab = self.tabs[self.current_tab_index] if self.tabs else None
        if source_tab is not None and (
            source_tab.workspace_name or getattr(source_tab, "agent_panel", False)
        ):
            source_tab = next(
                (
                    t
                    for t in reversed(self.tabs)
                    if not t.workspace_name and not getattr(t, "agent_panel", False)
                ),
                None,
            )
        if agent_panel and self.agent_tab in self.tabs:
            self._switch_tab(self.tabs.index(self.agent_tab))
            return self.agent_tab if return_tab else None
        qurl = self._text_to_qurl("about:blank" if workspace else url)

        profile = self.profile_manager.current_profile
        engine = None if workspace or agent_panel else self._container_engine(container)
        tab = BrowserTab(engine or profile, self.tab_container, self)
        tab.container = container if engine is not None else ""
        # Before its first page draws: Steed's colour under New Tab and
        # Steed's pages (a new window flashed white first in a dark theme).
        self._paint_page_base(tab, QUrl("steed:" + workspace) if workspace else qurl)
        tab.agent_source = source_tab if workspace else None
        self.tab_layout.addWidget(tab)
        self._connect_tab(tab)
        # Determine insertion index
        if index is None:
            index = self.current_tab_index + 1
        # Ordinary tabs never open inside the pinned block at the start.
        index = max(self._pinned_count(), min(index, len(self.tabs)))
        # Between two tabs of one group a tab would split it under two
        # headers. Steed's own pages open after the group; a web page joins
        # it (as in Chrome), unless the group is folded away.
        inside = None if self._restoring_tabs else self._group_between(index)
        if inside is not None and (workspace or agent_panel or inside.collapsed):
            while (
                index < len(self.tabs) and self.tabs[index].group_id == inside.group_id
            ):
                index += 1
            inside = None
        if inside is not None:
            tab.group, tab.group_id = inside.name, inside.group_id

        self.tabs.insert(index, tab)
        self.tab_bar.insert_tab(index, title or "New tab")
        if tab.container:
            from browser.profiles import container_tabs

            container_tabs.mark(self, tab)
        if background and not workspace and not agent_panel and len(self.tabs) > 1:
            # Selecting it and back left full screen, closed what you were
            # typing in the address bar and moved the keyboard.
            if index <= self.current_tab_index:
                self.current_tab_index += 1
            tab.setVisible(False)
            self.tab_bar.set_current_tab(self.current_tab_index)
        else:
            self._switch_tab(index)
        self._sync_tab_group_labels()

        if scroll:
            self._restore_scroll(tab, qurl, scroll)
        # Start loading only after signals and tab bookkeeping are ready.
        if defer and not workspace and not agent_panel:
            tab.pending_url = qurl
            tab.pending_title = title or qurl.toString()
        elif extension_copies.reaches(qurl) and extension_copies.loading(
            tab.page().profile()
        ):
            # Its engine profile just made (a container's, or a profile's
            # bringing in extensions from your others): it loads once those
            # copies have (at once when none is loading).
            tab.pending_url = qurl
            tab.pending_title = title or qurl.toString()
            tab.load_pending()
        else:
            self.navigation.navigate(tab, qurl)
        if agent_panel:
            self._embed_agent_sidebar(tab)
        elif workspace:
            self._embed_workspace(tab, workspace)
            if not self._restoring_tabs:
                # Opened (Ctrl+H, a menu…): typing goes to the page at once,
                # on its search box when it has one.
                self._focus_tab_content(tab, field=True)

        if not self._restoring_tabs:
            self._save_current_tabs()
            self._offer_side_tabs()
        if return_tab:
            return tab

    def _containers_changed(self, profile):
        if not self._closing and profile == self.profile_manager.current_profile_name:
            from browser.profiles import container_tabs

            container_tabs.refresh(self)

    def _container_label_clicked(self):
        from browser.profiles import container_tabs

        container_tabs.label_menu(self)

    def _container_engine(self, key):
        """The engine profile of this window's profile's container key, made
        when a tab first uses it; None for no container, one that is gone, an
        incognito window or a site app's."""
        if not key or self.app_url or self.profile_manager.is_private():
            return None
        return self.profile_manager.registry.containers.engine(
            self.profile_manager.current_profile_name, key
        )

    def _settings_tab(self):
        """The Settings tab: the one showing Settings, or a page opened from
        it in its place (Back or Forward leads to Settings); None if none."""
        for tab in self.tabs:
            steps = (
                *getattr(tab, "workspace_back", ()),
                *getattr(tab, "workspace_forward", ()),
            )
            if tab.workspace_name and "settings" in (tab.workspace_name, *steps):
                return tab
        return None

    def _open_from(self, source, opener):
        """Call opener, which opens one of Steed's pages, as asked from source
        (a tab, or the controller of the Steed page in one). From Settings,
        or a page shown in its tab, the page shows there in place; from
        anywhere else it opens on its own, in a tab of its own."""
        tab = next(
            (t for t in self.tabs if source is t or t.workspace_controller is source),
            None,
        )
        previous, self._opened_from = self._opened_from, tab
        try:
            return opener()
        finally:
            self._opened_from = previous

    def _show_workspace_in(self, tab, name):
        """Show Steed's page name in tab, in place of the Steed page there;
        Back returns to that one, Forward comes back here."""
        current = tab.workspace_name
        if current == name:
            return
        if current:
            tab.workspace_back = [*getattr(tab, "workspace_back", []), current][-50:]
        tab.workspace_forward = []
        self._detach_workspace(tab, keep_page=False)
        self._embed_workspace(tab, name)
        self._schedule_tab_save()

    def _step_workspace(self, tab, back):
        """Back or Forward between Steed's pages shown in place in tab; False
        when there is no such step (the tab's own history takes it)."""
        if not tab.workspace_name:
            return False
        source = "workspace_back" if back else "workspace_forward"
        other = "workspace_forward" if back else "workspace_back"
        steps = list(getattr(tab, source, []))
        if not steps:
            return False
        name = steps.pop()
        setattr(tab, source, steps)
        setattr(tab, other, [*getattr(tab, other, []), tab.workspace_name])
        self._detach_workspace(tab, keep_page=False)
        self._embed_workspace(tab, name)
        self._focus_tab_content(tab, field=True)
        self._schedule_tab_save()
        return True

    def _open_in_new_tab(self, controller):
        """Open in new tab, on a page shown in place of another (opened from
        Settings): it moves to a tab of its own, beside, and its tab goes
        back to the page it came from."""
        tab = next((t for t in self.tabs if t.workspace_controller is controller), None)
        if tab is None or not getattr(tab, "workspace_back", None):
            return None
        name = tab.workspace_name
        self._step_workspace(tab, back=True)
        # Forward no longer leads to it there: it has a tab of its own.
        tab.workspace_forward = tab.workspace_forward[:-1]
        self._update_history_buttons()
        return self._new_tab(url="steed:" + name, return_tab=True)

    def _new_tab_page_in_front(self):
        """The tab in front when it shows New Tab (a Steed page opened from
        there replaces it), else None."""
        tab = self._current_browser_tab()
        if (
            tab is None
            or tab.workspace_name
            or getattr(tab, "agent_panel", False)
            or tab.pinned
            or page_name(QUrl(self._tab_url(tab))) != "newtab"
        ):
            return None
        return tab

    def _background_tab_index(self, opener):
        """Where a background tab opened from opener goes: after the tabs
        opener already opened in a row (five links middle-clicked left to
        right line up in that order), else just after opener."""
        if opener not in self.tabs:
            return None
        index = self.tabs.index(opener) + 1
        run = self._opened_run
        if run is not None and run[0] is opener:
            while index < len(self.tabs) and self.tabs[index] in run[1]:
                index += 1
        return index

    def _remember_opened(self, opener, tab):
        if opener not in self.tabs or tab not in self.tabs:
            return
        run = self._opened_run
        if run is None or run[0] is not opener:
            run = self._opened_run = (opener, [])
        run[1].append(tab)

    def _group_between(self, index):
        """The group whose tabs are on both sides of index, or None."""
        if not 0 < index < len(self.tabs):
            return None
        left, right = self.tabs[index - 1].group_id, self.tabs[index].group_id
        if left is None or left != right or self.tab_manager is None:
            return None
        return self.tab_manager.groups.get(left)

    def _close_tab(self, index: int, remember: bool = True):
        if not 0 <= index < len(self.tabs):
            return
        if len(self.tabs) == 1:
            # Closing the last tab closes the window and its profile session,
            # as in other browsers; the last window closing quits Steed.
            QTimer.singleShot(0, self.close)
            return
        from browser.engine import memory_trim

        memory_trim.schedule()
        active = self.tabs[self.current_tab_index]
        tab = self.tabs.pop(index)
        if self.split_pair and tab in self.split_pair:
            self.split_pair = None  # Closing either side ends the split.
        left, kept_in = tab.url().host(), getattr(tab, "container", "")
        QTimer.singleShot(0, lambda: self._site_left(left, container=kept_in))
        state = TabState(
            "steed:agents"
            if getattr(tab, "agent_panel", False)
            else (
                "steed:" + tab.workspace_name
                if tab.workspace_name
                else tab.url().toString() or tab.page().requestedUrl().toString()
            ),
            tab.title() or self.tab_bar.tab_text(index),
            tab.group,
            tab.tab_id,
            tab.group_id,
            tab.pinned,
            getattr(tab, "keep_loaded", False),
            container=tab.container,
        )
        held = self.focusWidget()
        had_keyboard = held is not None and tab.isAncestorOf(held)
        profile_name = self.profile_manager.current_profile_name
        # An agent's page (browser/agents/chat/agent_pages) is its own, not one of your tabs.
        remember = remember and getattr(tab, "agent_page", None) is None
        if remember and not self._blank_new_tab(tab, typing=tab is active):
            # Its Back and Forward come back with it (Ctrl+Shift+T).
            pages = self._kept_history(tab)
            self.closed_tabs.push(
                profile_name, state, index, pages, self._steed_kept(tab)
            )
            if self._closed_tabs_shown(profile_name):
                self._start_page_changed(profile_name)
        self.tab_bar.remove_tab(index)
        self._dispose_tab(tab)
        self._settings_maybe_unused()
        self.current_tab_index = (
            self.tabs.index(active) if active in self.tabs else max(0, index - 1)
        )
        self._switch_tab(self.current_tab_index)
        if had_keyboard:  # Ctrl+W: typing goes on in the tab now shown.
            self._focus_tab_content(self.tabs[self.current_tab_index])
        self._save_current_tabs()
        self._sync_tab_group_labels()
        self._closed_tabs_changed()

    def _blank_new_tab(self, tab, *, typing=False):
        """A New Tab closed as it opened: it went nowhere, and nothing was
        typed for it (typing: its address bar is the one shown). As in Chrome
        and Firefox it is not kept in Recently closed, which listed a blank
        "New Tab" (design review, 2026-12-02)."""
        if (
            tab.workspace_name
            or getattr(tab, "agent_panel", False)
            or getattr(tab, "workspace_back", None)
            or getattr(tab, "workspace_forward", None)
            or page_name(QUrl(self._tab_url(tab))) != "newtab"
            or tab.history().count() > 1
        ):
            return False
        field = self.address_bar.address_input
        return not (typing and field.editing() and field.text().strip())

    def _closed_tabs_changed(self):
        """Reopen Closed Tab (Ctrl+Shift+T) follows the profile's closed tabs
        and windows in each of its windows: a tab closed in one can be
        reopened from any, and a closed window when no tab closed since.
        Reopen Closed Window is on only while there is a window to reopen."""
        window_back = self._window_to_reopen() is not None
        available = (
            self.closed_tabs.available(self.profile_manager.current_profile_name)
            or window_back
        )
        for window in (self, *self._same_profile_windows()):
            window.restore_tab_action.setEnabled(available)
            window.reopen_window_action.setEnabled(window_back)
        # Extensions asking for recently closed tabs hear of it (onChanged).
        extensions = getattr(self.profile_manager.registry, "extensions", None)
        if extensions is not None:
            extensions.bridges.data.sessions_changed(
                self.profile_manager.current_profile_name
            )

    def _profile_windows_changed(self, profile):
        """A window of profile closed or switched away: its other windows'
        Ctrl+Shift+T can bring it back now."""
        from browser.window.browser_window import BrowserWindow

        for window in QApplication.topLevelWidgets():
            if (
                isinstance(window, BrowserWindow)
                and window is not self
                and not sip.isdeleted(window)
                and not window._closing
                and window.profile_manager.current_profile_name == profile
            ):
                window._closed_tabs_changed()
                return

    def _close_current_tab(self):
        self._close_tab(self.current_tab_index)

    def _restore_closed_tab(self, tab_id=None):
        profile = self.profile_manager.current_profile_name
        if not isinstance(tab_id, str):
            # As in Chrome: whichever closed last, a tab or a window (one
            # switched to another profile too: its tabs left this profile).
            window = self._window_to_reopen()
            last = self.closed_tabs.last(profile)
            if window is not None and (last is None or window["when"] > last.closed_at):
                self.reopen_window_entry(window["id"])
                return
        closed = (
            self.closed_tabs.pop_id(profile, tab_id)
            if isinstance(tab_id, str)
            else self.closed_tabs.pop(profile)
        )
        if closed is not None:
            state = closed.state
            before = list(self.tabs)
            tab = self._new_tab(
                url="about:blank" if closed.history else state.url,
                title=state.title,
                index=closed.index,
                return_tab=True,
                container=state.container,
            )
            if closed.history:
                self._load_history(tab, closed.history)
            if tab is not None and tab not in before:
                self._steed_restored(tab, closed.steed)
            tab.group = state.group
            tab.group_id = state.group_id
            tab.tab_id = state.tab_id
            if state.pinned:
                self._set_pinned(tab, True)
            if state.keep_loaded:
                self._set_keep_loaded(tab, True)
            # A collapsed group hides its tabs; restoring into one would
            # keep the new tab invisible, so expand it deliberately.
            group = self.tab_manager.groups.get(state.group_id)
            if group is not None and group.collapsed:
                group.collapsed = False
                self.tab_manager.save_groups()
            self._sync_tab_group_labels()
            self._save_current_tabs()
        self._closed_tabs_changed()
        if self._closed_tabs_shown(profile):
            self._start_page_changed(profile)

    def _on_tab_moved(self, from_idx: int, to_idx: int):
        tab = self.tabs.pop(from_idx)
        self.tabs.insert(to_idx, tab)
        self.current_tab_index = self.tab_bar.get_current_index()
        self._save_current_tabs()
        self._sync_tab_group_labels()

    def _regroup_dropped(self, index: int):
        """A tab you dropped between two tabs of a group joins the group, and
        one dragged out of its group's run leaves it, as in Chrome."""
        if not 0 <= index < len(self.tabs) or self.tabs[index].pinned:
            return
        tab = self.tabs[index]
        left = self.tabs[index - 1] if index > 0 else None
        right = self.tabs[index + 1] if index + 1 < len(self.tabs) else None
        beside = {t.group_id for t in (left, right) if t is not None and t.group_id}
        joined = (
            left is not None
            and right is not None
            and left.group_id
            and left.group_id == right.group_id
            and left.group_id != tab.group_id
        )
        if joined:
            group = self.tab_manager.groups.get(left.group_id)
            if group is None:
                return
            tab.group, tab.group_id = group.name, group.group_id
        elif tab.group_id and tab.group_id not in beside:
            if not any(t.group_id == tab.group_id for t in self.tabs if t is not tab):
                return  # Its group's only tab: the group goes where it goes.
            tab.group = tab.group_id = None
        else:
            return
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def _switch_tab(self, index: int):
        if not (0 <= index < len(self.tabs)):
            return
        previous = (
            self.tabs[self.current_tab_index]
            if 0 <= self.current_tab_index < len(self.tabs)
            else None
        )
        if self._opened_run is not None and self._opened_run[0] is not self.tabs[index]:
            # Another tab chosen: tabs opened next go beside it afresh.
            self._opened_run = None
        # The keyboard was in the tab being left (Ctrl+Tab, Ctrl+H from a
        # page…): it goes to the one shown, not to whatever Qt picks next
        # once that tab hides (the tab strip).
        held = self.focusWidget()
        follow = (
            previous is not None
            and previous is not self.tabs[index]
            and held is not None
            and previous.isAncestorOf(held)
        )
        if (
            getattr(self.tabs[index], "agent_panel", False)
            and previous is not self.tabs[index]
            and not getattr(previous, "agent_panel", False)
            and not getattr(previous, "workspace_name", None)
        ):
            self.tabs[index].agent_source = previous
        if (
            previous is not None
            and previous is not self.tabs[index]
            and previous.isVisible()
            and getattr(self, "_lumen", False)
        ):
            from browser.look import lumen
            from browser.look.lumen_widgets import Dissolve

            if lumen.level(self.config) == "full":
                Dissolve(self.tab_container, self.tab_container.grab())
        # Another tab: the video in full screen leaves it.
        if getattr(self, "_was_fullscreen", False) and (
            self._fullscreen_view(self._fullscreen_page) is not self.tabs[index]
        ):
            self._leave_fullscreen()
        self.current_tab_index = index
        folded = (
            self.tab_manager.groups.get(self.tabs[index].group_id)
            if self.tab_manager is not None and self.tabs[index].group_id
            else None
        )
        if folded is not None and folded.collapsed:
            # A tab of a folded group chosen (tab search, Ctrl+1…, a link
            # to it): its group opens, as in Chrome.
            folded.collapsed = False
            self.tab_manager.save_groups()
            self._sync_tab_group_labels()
        # What was typed for the tab being left: its suggestions go with it.
        if previous is not self.tabs[index]:
            self.address_bar.close_suggestions()

        for touched in (previous, self.tabs[index]):
            if touched is not None:
                touched.last_active = monotonic()
        # A frozen tab resumes; an unloaded one reloads its page (showing it
        # as you last saw it meanwhile); a restored one loads for the first time.
        # The empty page under one of Steed's pages stays let go.
        if not self.tabs[index].page_released and not self.tabs[index].load_pending():
            if webengine.tab_state(self.tabs[index].page()) == webengine.UNLOADED:
                self.tabs[index].cover_while_waking()
            webengine.wake(self.tabs[index].page())
        if self.web_chat_dock and self.web_chat_dock.view is self.tabs[index]:
            self.web_chat_dock.release()
        self.password_assistant.tab_changed()
        self.handoff_bar.tab_changed()
        self.store_bar.update_for(self.tabs[index].url())
        self.page_access_bar.update_for(self.tabs[index].url())
        self.keyword_bar.update_for(self.tabs[index])
        self._fit_bookmarks_bar()
        self.passkey_bar.tab_changed(self.tabs[index])
        if (
            previous is not self.tabs[index]
            and media_controls.controller().window is self
        ):
            # Paused media in the tab behind: its button goes quiet.
            self._media_changed()
        self._update_reader_button()
        if self.address_bar.extension_pins:
            self._refresh_extension_pins()  # Badges can differ per tab.
        self.tab_bar.set_current_tab(index)
        self.devtools.show_for(self.tabs[index])
        from browser.profiles import container_tabs

        container_tabs.show_in_front(self)

        # A picture of the tab being left: a small one for hover previews,
        # and the whole page to show if it is unloaded and comes back.
        if (
            previous is not None
            and previous is not self.tabs[index]
            and not previous.workspace_name
            and not getattr(previous, "agent_panel", False)
        ):
            from browser.tabs.tab_preview import frames

            small, whole = frames(previous)
            previous.last_frame = whole or previous.last_frame
            if self.config.get("tab_previews", True):
                previous.preview = small
        self._hide_tab_preview()
        # A tab's website question shows while you are on that tab.
        self.permission_bubbles.update()
        # Selecting a tab shown in the Mini Player brings it back; another
        # tab's place no longer says it plays there.
        for t in self.tabs:
            mini = getattr(t, "mini_player", None)
            if mini is None or sip.isdeleted(mini):
                continue
            if t is self.tabs[index] and t is not previous:
                mini.close()
            elif t is not self.tabs[index]:
                mini.leave_place()
        # Show the chosen tab, and in split view the other tab of its pair.
        if self.split_pair and any(t not in self.tabs for t in self.split_pair):
            self.split_pair = None
        beside = self.split_tab
        if beside is not None and not beside.load_pending():
            webengine.wake(beside.page())
        self._show_stale_steed_page(self.tabs[index])
        self._show_stale_steed_page(beside)
        self._arrange_split(beside)
        self._mark_split_tabs()
        for i, t in enumerate(self.tabs):
            if getattr(t, "mini_player", None) is not None:
                continue
            t.setVisible(
                i == index
                or t is beside
                or bool(self.web_chat_dock and self.web_chat_dock.view is t)
            )
        if self.tabs[index].page_released:
            # Its Steed page woke as it was shown: no longer marked unloaded.
            self._on_tab_lifecycle(self.tabs[index])
        # Update address bar and navigation buttons
        cur = self.tabs[index]
        self._update_page_actions()
        self._update_zoom()
        if getattr(cur, "agent_panel", False):
            self.address_bar.set_url("steed:agents")
        elif getattr(cur, "agent_page", None) is not None:
            from browser.agents.chat import agent_pages

            agent_pages.update_tab(cur.agent_page)
        elif cur.workspace_name:
            self.address_bar.set_url("steed:" + cur.workspace_name)
        else:
            self.address_bar.set_url(
                display_url(cur.url()), self._asked_address(cur, cur.url())
            )
            self.address_bar.set_failed(getattr(cur, "load_error", False))
        self._update_history_buttons()
        self._update_window_title(cur.url())
        if follow:
            self._focus_tab_content(cur)
        self.status_bar.showMessage(f"Tab {index + 1} of {len(self.tabs)}")
        self._refresh_live_control()
        self._agents_follow_page()
        self._update_loading_indicator()
        self._refresh_light()
        # A tip about the page left behind goes with it.
        tip = getattr(self, "_tip", None)
        if tip is not None and not sip.isdeleted(tip) and previous is not cur:
            tip.dismiss()
        # One card or two (split view): the corners follow once laid out,
        # and the light marks the side you are on.
        QTimer.singleShot(0, self._place_card_corners)
        self.update()

    def _visible_tab_indexes(self):
        return [i for i in range(len(self.tabs)) if self.tab_bar.is_tab_visible(i)]

    def _cycle_tab(self, step):
        indexes = self._visible_tab_indexes()
        if len(indexes) < 2:
            return
        position = (
            indexes.index(self.current_tab_index)
            if self.current_tab_index in indexes
            else 0
        )
        self._switch_tab(indexes[(position + step) % len(indexes)])

    def _jump_to_tab(self, number):
        indexes = self._visible_tab_indexes()
        if not indexes:
            return
        if number == 9:
            self._switch_tab(indexes[-1])
        elif number <= len(indexes):
            self._switch_tab(indexes[number - 1])

    def _pinned_count(self):
        return sum(1 for tab in self.tabs if tab.pinned)

    def _set_pinned(self, tab, pinned):
        """Pinned tabs stay together at the start and never belong to a group."""
        if tab not in self.tabs or tab.pinned == pinned:
            return
        index = self.tabs.index(tab)
        target = self._pinned_count() - (0 if pinned else 1)
        tab.pinned = pinned
        if pinned:
            tab.group = tab.group_id = None
        self.tab_bar.set_tab_state(index, pinned=pinned)
        if target != index:
            self.tab_bar.move_tab(index, target)
        else:
            self._sync_tab_group_labels()
            self._save_current_tabs()

    def _reload_tab(self, tab):
        if tab in self.tabs:
            if tab is self.tabs[self.current_tab_index]:
                self._reload()
            elif not tab.workspace_name:
                tab.reload()

    def _duplicate_tab(self, tab):
        if tab not in self.tabs:
            return
        index = self.tabs.index(tab)
        copy = self._new_tab(
            url=self._tab_url(tab),
            title=tab.title(),
            index=index + 1,
            return_tab=True,
            container=tab.container,
        )
        if copy is not None and tab.group and copy in self.tabs:
            self._set_tab_group_existing(self.tabs.index(copy), tab.group)

    def _close_tab_object(self, tab):
        if tab in self.tabs:
            self._close_tab(self.tabs.index(tab))

    def _close_tabs_except(self, keep):
        for tab in list(self.tabs):
            if tab is not keep:
                self._close_tab_object(tab)

    def _close_tabs_after(self, anchor):
        if anchor in self.tabs:
            for tab in list(self.tabs[self.tabs.index(anchor) + 1 :]):
                self._close_tab_object(tab)

    def _beside_tab(self, tab, width=420):
        """Where a small box about a tab (width wide) opens, as Chrome's group
        editor does: under the tab strip at the tab (beside side tabs), not
        wherever the menu that asked for it was, and inside the page area,
        never over a panel docked beside it (the agent sidebar)."""
        strip = self.tab_bar
        clicked = getattr(self, "_tab_menu_point", None)
        point = clicked[1] if clicked is not None and clicked[0] is tab else None
        corner = strip.mapToGlobal(QPoint(0, 0))
        if getattr(strip, "vertical", False):
            return QPoint(
                corner.x() + strip.width() + 6,
                (point.y() if point is not None else corner.y() + 40) - 16,
            )
        area = self.tab_container
        right = area.mapToGlobal(QPoint(area.width(), 0)).x() - 8
        left = area.mapToGlobal(QPoint(0, 0)).x() + 8
        x = point.x() - 40 if point is not None else corner.x() + strip.width() // 2
        if point is None:
            x -= width // 2
        return QPoint(
            max(left, min(x, right - width)),
            corner.y() + strip.height() + 4,
        )
