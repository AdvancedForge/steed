"""The window's part for profiles: switching profiles and what a switch
changes, incognito and the private profile, site apps and app mode, and
opening, finding and raising windows."""

import json

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import QApplication, QMenu

from browser import webengine
from browser.i18n import fill, tr, trn
from browser.incognito import PRIVATE_NAME, SEARCH_NAME, is_private
from browser.incognito import commands as incognito_commands
from browser.incognito import mode as incognito_mode
from browser.incognito import offered as offered_kinds
from browser.newtab.start_pages import page_name, profile_title
from browser.surfaces.prompts import InputDialog as QInputDialog
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.window.tab import yours

# The notes a window shows about its profile (a new profile's window, a
# profile open in another window): gone when the window switches again.
PROFILE_NOTE = "profile"


class ProfilesPart:
    """Profiles and incognito, site apps, windows (a part of BrowserWindow)."""

    def _on_profile_changed(self, profile_name: str):
        self._fill_commands_menu()
        from browser.profiles import container_tabs

        container_tabs.fill_menu(self)  # This profile's containers.
        self.address_bar.show_extensions(self._extensions_here())
        self._refresh_extension_pins()
        self._refresh_extension_shortcuts()
        for host in list(self._html_dialogs):
            host.reject()
        if self._html_menu is not None:
            self._html_menu.close()
        self._apply_page_style()
        self.apply_dark_mode()
        self._update_window_title()
        self._update_profile_shortcuts()
        self.file_library_action.setEnabled(not is_private(profile_name))
        self.data_panels_action.setEnabled(not is_private(profile_name))
        if self.data_panels_dock is not None:
            self.data_panels_dock.refresh()
            if is_private(profile_name):
                self.data_panels_dock.hide()

        if self.agent_sidebar is not None:
            self.agent_sidebar.set_private(is_private(profile_name))
            # This profile's chats, not the last one's.
            self.agent_sidebar.refresh()

    def _update_window_title(self, url=None):
        profile_name = self.profile_manager.current_profile_name
        label = profile_title(profile_name)
        title = f"Steed - {label}"
        from browser.config import own_data_dir

        if own_data_dir():
            # A second Steed on its own data: say which, so they're told apart.
            title += f" [{self.config.config_dir.name}]"
        if getattr(self, "tab_manager", None) is not None:
            self._workspaces()  # Loads which workspace these tabs are.
        space = getattr(self, "workspace", None)
        if space and space != "Main":
            title += f" ({space})"
        if url is None and 0 <= self.current_tab_index < len(self.tabs):
            url = self.tabs[self.current_tab_index].url()
        # Desktop password managers' auto-type can match this host. Page titles must not
        # be able to masquerade as another site's window-title association.
        if url is not None and url.scheme() in ("http", "https") and url.host():
            title += f" - {url.host()}"
        self.setWindowTitle(title)

    def _switch_profile(self):
        self._open_settings("profile", intent="switch")

    def _private_place(self):
        """Where an incognito or private profile window is, as messages say
        it: "incognito" or "the private profile"."""
        if self.profile_manager.current_profile_name == PRIVATE_NAME:
            return "the private profile"
        return "incognito"

    def _private_windows(self):
        """ "Incognito windows" or "Private profile windows", for messages."""
        if self.profile_manager.current_profile_name == PRIVATE_NAME:
            return "Private profile windows"
        return "Incognito windows"

    def _nothing_to_clear(self):
        """What Clear browsing data says in incognito or the private profile."""
        if self.profile_manager.current_profile_name == PRIVATE_NAME:
            return (
                "The private profile keeps nothing on disk: Profile → Forget"
                " private profile forgets it now."
            )
        return "Incognito windows keep nothing to clear."

    def _extensions_here(self):
        """Whether this window shows extensions: never incognito, and the
        private profile only once extensions are brought into it."""
        name = self.profile_manager.current_profile_name
        if name == PRIVATE_NAME:
            return self.profile_manager.registry.extensions.available(name)
        return name != SEARCH_NAME

    def toggle_incognito(self, kind=SEARCH_NAME):
        """Into incognito (kind: or the private profile), or back to the
        profile you were using before."""
        current = self.profile_manager.current_profile_name
        if current == kind:
            back = getattr(self, "_before_incognito", None)
            profiles = self.profile_manager.list_profiles()
            if back not in profiles:
                back = "global" if "global" in profiles else profiles[0]
            self._switch_to_profile(back)
        else:
            if not is_private(current):
                self._before_incognito = current
            self._switch_to_profile(kind)

    def _apply_incognito_mode(self, keys=True):
        """Settings → Privacy & security → Private browsing: the menus offer incognito,
        the private profile or both, each under its own words, with Steed's
        keys for that choice (yours replace them: keys applies them now)."""
        from browser.menus import commands

        actions = {
            "new_incognito_window": self.new_incognito_action,
            "switch_to_incognito": self.incognito_action,
            "new_private_window": self.new_private_action,
            "switch_to_private": self.private_switch_action,
            "forget_private_profile": self.forget_private_action,
        }
        for command, (offered, defaults) in incognito_commands(self.config).items():
            action = actions[command]
            commands.name(action, command)
            action.setVisible(offered)
            # Neither listed in Keyboard shortcuts nor the palette meanwhile.
            action.setProperty("steed_not_offered", not offered)
            action.setProperty("steed_default_shortcuts", defaults)
            if not keys:
                action.setShortcuts([QKeySequence(k) for k in defaults])
        if keys:
            from browser.menus import shortcuts

            shortcuts.apply(self)
        self._incognito_mode = incognito_mode(self.config)
        self._fit_browser_menu()
        self._profile_menu_showing()

    def _forget_private_shown(self, *_):
        """Forget private profile: on while there is one, and offered while
        there is one even once Settings no longer offers the private profile
        (its windows still open, or kept until Steed quits)."""
        if getattr(self, "_closing", False) or sip.isdeleted(
            self.forget_private_action
        ):
            return
        exists = self.profile_manager.registry.private_profile is not None
        self.forget_private_action.setVisible(
            exists or PRIVATE_NAME in offered_kinds(self.config)
        )
        self.forget_private_action.setEnabled(exists)

    def forget_private_profile(self, say=True):
        """Profile → Forget private profile (and Settings → Privacy): its
        windows close (asked first while any is open) and it is forgotten
        once they are gone; its next window starts empty. It says so once:
        in this window (say: unless Settings says it, where its button
        is), or, when this window was one of the private profile's, in a
        window that remains."""
        from browser.window.browser_window import BrowserWindow

        registry = self.profile_manager.registry
        windows = [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow)
            and not sip.isdeleted(w)
            and not w._closing
            and w.profile_manager.current_profile_name == PRIVATE_NAME
        ]
        if registry.private_profile is None and not windows:
            self.status_bar.showMessage(
                tr("The private profile keeps nothing now."), 4000
            )
            return False
        if windows:
            # Its buttons say what they do: Forget, or Cancel (Enter).
            if not QMessageBox.confirm(
                self,
                tr("Forget private profile"),
                fill(
                    trn(
                        "Close the private profile's window and forget its sign-ins,"
                        " history and site data now?",
                        "Close the private profile's {n} windows and forget its"
                        " sign-ins, history and site data now?",
                        len(windows),
                    ),
                    n=len(windows),
                ),
                tr("Forget"),
            ):
                return False
            for window in windows:
                window.close()
        if not registry.forget_private_profile():
            return False  # A window of it stayed open.
        note = self.private_forgotten_note()
        if not self._closing:
            if say:
                self.status_bar.showMessage(note, 5000)
        else:
            remaining = self._window_still_open()
            if remaining is not None:
                remaining.status_bar.showMessage(note, 5000)
        return True

    def _window_still_open(self):
        """Another window of Steed's still open, the one used last first."""
        from browser.window.browser_window import BrowserWindow

        registry = self.profile_manager.registry
        last = getattr(registry, "last_active_owner", None)
        windows = [last.parent()] if last is not None else []
        windows += QApplication.topLevelWidgets()
        return next(
            (
                w
                for w in windows
                if isinstance(w, BrowserWindow)
                and w is not self
                and not sip.isdeleted(w)
                and not w._closing
                and w.isVisible()
            ),
            None,
        )

    def private_forgotten_note(self):
        """What Forget private profile says once done: its next window only
        where a key or menu still opens one."""
        if PRIVATE_NAME in offered_kinds(self.config):
            return tr("The private profile is forgotten: its next window starts empty.")
        return tr("The private profile is forgotten.")

    def _switch_to_profile(self, profile_name: str):
        """Show profile_name in this window; returns how many of the old
        profile's tabs are kept for switching back (0: none, or incognito's)."""
        self._workspace_store = None  # Workspaces belong to each profile.
        self.workspace = "Main"
        try:
            self.profile_manager.registry.check_user_profile(profile_name)
        except ValueError as error:
            QMessageBox.warning(self, "Profile in use", str(error))
            return 0
        self.find_bar.close_find(clear_query=True)
        self.find_bar.set_page(None)
        # Notes about the profile it showed are old news now.
        from browser.desktop.notifications import dismiss_toasts

        dismiss_toasts(self, PROFILE_NOTE)
        # Save current tabs, then leave that profile's session: they stay in
        # it, kept for when this window switches back.
        leaving = self.profile_manager.current_profile_name
        kept = 0
        if self.tab_manager:
            self._save_current_tabs()
            if self._only_new_tabs(self.tab_manager.tab_states):
                # Nothing to come back to (as Chrome keeps no closed window
                # of New Tabs alone): not listed as a window to reopen.
                self.tab_manager.release()
            else:
                # Each tab's Back and Forward stay with it, as Reopen Closed
                # Tab keeps them (in memory only).
                kept = self.tab_manager.park(
                    {
                        tab.tab_id: (self._kept_history(tab), self._steed_kept(tab))
                        for tab in self.tabs
                        if getattr(tab, "agent_page", None) is None
                    }
                )
        # Switch profile
        self.profile_manager.switch_to_profile(profile_name)
        # Reinitialize managers for new profile
        self._initialize_profile(profile_name)
        # Clean current tabs UI
        for tab in self.tabs:
            self._dispose_tab(tab)
        self.tabs.clear()
        self.tab_bar.clear_all_tabs()
        # Restore tabs for new profile
        shown = self._restore_tabs()
        self._closed_tabs_changed()
        self._profile_menu_showing()
        self._record_open_profiles()
        if shown == "beside":
            self._say_open_beside(profile_name)
        if kept:
            self._profile_windows_changed(leaving)
            keys = self._quick_switch_keys(leaving)
            if is_private(profile_name):
                # Back from incognito (or the private profile) is its own
                # item's key, not the profile's quick switch (Ctrl+Shift+0
                # there, where the note said Ctrl+Shift+1: the walk after
                # round 20).
                from browser.menus.shortcuts import keys_text

                keys = keys_text(
                    self.incognito_action
                    if profile_name == SEARCH_NAME
                    else self.private_switch_action
                )
            many = kept != 1
            self.status_bar.showMessage(
                f"{profile_title(leaving)}'s {kept} tab{'s' * many} "
                + ("are" if many else "is")
                + " kept for this window: switch back"
                + (f" ({keys})" if keys else "")
                + (" to see them again." if many else " to see it again."),
                8000,
            )
        return kept

    @staticmethod
    def _only_new_tabs(states):
        """Whether a window's tabs are New Tabs, Welcome and blank pages alone."""
        from browser.newtab.start_pages import NEW_TAB, page_name

        return all(
            state.url in ("", "about:blank", NEW_TAB, "steed:welcome")
            or page_name(QUrl(state.url)) is not None
            for state in states
        )

    def _profile_menu_showing(self):
        """In incognito (or the private profile) the same item (and shortcut)
        takes you back, and Rename and Delete, which never apply to it, are
        not offered (design review, 2026-12-02); Manage Profiles… still has
        them. Forget private profile is on once there is one."""
        name = self.profile_manager.current_profile_name
        kinds = offered_kinds(self.config)
        # A window of a kind Settings no longer offers can still leave it.
        self.incognito_action.setVisible(SEARCH_NAME in kinds or name == SEARCH_NAME)
        self.private_switch_action.setVisible(
            PRIVATE_NAME in kinds or name == PRIVATE_NAME
        )
        self._forget_private_shown()
        private = is_private(name)
        self.rename_profile_action.setVisible(not private)
        self.delete_profile_action.setVisible(not private)

    def _keys_through_menus(self, menu=None):
        """The window's shortcuts work while its Qt menus are open (menu and
        its sub-menus, or every menu the window has)."""
        from browser.menus.menu_keys import MenuKeys

        keys = getattr(self, "_menu_keys", None)
        if keys is None:
            keys = self._menu_keys = MenuKeys(self)
        menus = [menu] if menu is not None else []
        for found in (menu if menu is not None else self).findChildren(QMenu):
            menus.append(found)
        for each in menus:
            keys.install(each)

    def _say_open_beside(self, profile):
        """Switched to a profile another window shows: its tabs are there,
        and a click brings that window forward (one opened over this one
        looked like this window having lost them: power review, round 13)."""
        others = self._same_profile_windows()
        if not others:
            return
        from browser.desktop.notifications import show_toast

        other = others[-1]

        def show():
            if sip.isdeleted(other) or other._closing:
                return
            if other.isMinimized():
                other.showNormal()
            other.raise_()
            other.activateWindow()

        show_toast(
            self,
            f"{profile_title(profile)} is open in another window too",
            "Its tabs are there; this window starts with a new tab. "
            "Click to show that window.",
            on_click=show,
            about=PROFILE_NOTE,
        )

    def _quick_switch_keys(self, profile):
        """The keys that switch this window to profile ("Ctrl+Shift+1"), or ""."""
        title = profile_title(profile)
        for action in self.profile_shortcuts_menu.actions():
            if action.text() == title and not action.shortcut().isEmpty():
                return action.shortcut().toString(
                    QKeySequence.SequenceFormat.NativeText
                )
        return ""

    def _create_profile(self):
        self._open_settings("profile", intent="create")

    def _rename_profile(self):
        self._open_settings("profile", intent="rename")

    def _delete_profile(self):
        self._open_settings("profile", intent="archive")

    def _manage_profiles(self):
        self._open_settings("profile")

    def _fill_profile_windows_menu(self):
        menu = self.profile_windows_menu
        menu.clear()
        current = self.profile_manager.current_profile_name
        for name in self.profile_manager.list_profiles():
            action = yours(
                menu.addAction(
                    fill(
                        tr("{profile} (this window's profile)"),
                        profile=profile_title(name),
                    )
                    if name == current
                    else profile_title(name)
                )
            )
            action.triggered.connect(
                lambda _=False, n=name: self._pop_out_profile_named(n)
            )
        menu.addSeparator()
        for kind in offered_kinds(self.config):
            action = menu.addAction(
                tr("Incognito") if kind == SEARCH_NAME else tr("Private profile")
            )
            action.triggered.connect(
                lambda _=False, k=kind: self._pop_out_profile_named(k)
            )
            # New incognito (or private profile) window, again: Keyboard
            # shortcuts lists that one, not a bare "Incognito" beside it.
            action.setProperty("steed_alias", True)

    def _new_profile_window(self):
        """Make a profile and open it in a new window straight away."""
        name, ok = QInputDialog.getText(
            self, "New profile in a new window", "Name for the new profile:"
        )
        if not ok or not name.strip():
            return
        from browser.utils import sanitize_profile_name

        clean = sanitize_profile_name(name.strip())
        if not self.profile_manager.create_profile(name.strip()):
            QMessageBox.information(
                self,
                "New profile",
                "That name is taken or cannot be used. Choose another name.",
            )
            return
        # As this window looks, bringing in its extensions (Settings → Profile
        # offers Steed's look, and copies of them or none, instead). Copies
        # came without a word of choice, listed as its own: round 21's walk.
        here = self.profile_manager.current_profile_name
        self.profile_manager.start_like(clean, here)
        from browser.extensions import extensions_from

        added = (
            extensions_from.bring_in_all(self.profile_manager.registry, clean, here)
            if not is_private(here)
            else []
        )
        self._update_profile_shortcuts()
        window = self._pop_out_profile_named(clean)
        if window is not None:
            window.come_forward()
        self._opened_new_profile(window, clean)
        if added and window is not None:
            window.status_bar.showMessage(
                fill(
                    tr(
                        "{profile} brings in {source}'s extensions: {names}, each "
                        "its own copy. Manage extensions stops using any of them."
                    ),
                    profile=clean,
                    source=profile_title(here),
                    names=", ".join(added),
                ),
                10000,
            )

    def _opened_new_profile(self, window, name):
        """A new profile's window, opened over this one, says so: one in front
        of this window looked like this window switching and losing its tabs
        (power review, round 13). A click brings this window forward."""
        if window is None:
            return
        from browser.desktop.notifications import show_toast

        def show():
            if sip.isdeleted(self) or self._closing:
                return
            if self.isMinimized():
                self.showNormal()
            self.raise_()
            self.activateWindow()

        here = profile_title(self.profile_manager.current_profile_name)
        show_toast(
            window,
            f"{profile_title(name)} opened in a new window",
            f"Your {here} window is still open with its tabs. Click to show it.",
            on_click=show,
            about=PROFILE_NOTE,
        )

    def _pop_out_profile_named(self, profile: str):
        try:
            self.profile_manager.registry.check_user_profile(profile)
        except ValueError as error:
            QMessageBox.warning(self, "Profile in use", str(error))
            return None
        # A new incognito window starts empty, even opened from one.
        return self._open_window(profile, fresh=True)

    @staticmethod
    def _incognito_window(kind=SEARCH_NAME):
        """The incognito window (kind: or private profile window) you used
        last, or None when none is open."""
        from browser.window.browser_window import BrowserWindow

        windows = [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow)
            and not sip.isdeleted(w)
            and not w._closing
            and not w.app_url
            and w.profile_manager.current_profile_name == kind
        ]
        return max(windows, key=lambda w: w.profile_manager.active_at, default=None)

    def open_in_incognito(self, url, kind=SEARCH_NAME):
        """Open Link in Incognito Window (kind: or Private Profile Window): a
        new tab in front in the one you used last, else a new window, as in
        Chrome."""
        if self._closing or not url:
            return None
        target = self._incognito_window(kind)
        if target is None:
            target = self._open_window(kind, states=[], fresh=True)
            if target is not None and target.tabs:
                target._navigate_tab_to_url(target.tabs[0], url)
            return target
        target._new_tab(url=url, index=len(target.tabs))
        target.raise_()
        target.activateWindow()
        return target

    # -- site apps (site_apps.py)

    def _enter_app_mode(self):
        """One site, no tab strip or address bar; the site's name and icon."""
        self.tab_bar.hide()
        self.address_bar.hide()
        self.bookmarks_bar.hide()
        tab = self.tabs[0] if self.tabs else None
        if tab is None:
            return
        tab.iconChanged.connect(
            lambda icon: not icon.isNull() and self.setWindowIcon(icon)
        )

    def regular_window(self):
        """A normal window of this profile (opened if there is none)."""
        from browser.window.browser_window import BrowserWindow

        profile = self.profile_manager.current_profile_name
        for window in QApplication.topLevelWidgets():
            if (
                isinstance(window, BrowserWindow)
                and not window._closing
                and not window.app_url
                and window.isVisible()
                and window.profile_manager.same_profile(self.profile_manager)
            ):
                return window
        return self._open_window(profile)

    def open_site_app(self, url):
        """A site app's window, in this profile."""
        return self._open_window(
            self.profile_manager.current_profile_name, states=None, app_url=url
        )

    def install_site_app(self):
        """Tabs → Install This Site as an App…"""
        from browser.desktop.site_apps import SiteApps

        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        url = tab.url()
        if url.scheme() not in ("http", "https"):
            self.status_bar.showMessage("Only websites can be installed as apps.", 5000)
            return
        name, ok = QInputDialog.getText(
            self,
            "Install as app",
            "Name in your applications menu:",
            text=(tab.title() or url.host())[:80],
        )
        if not ok:
            return
        try:
            app = SiteApps(self.config.config_dir).install(
                url.toString(), name, tab.icon()
            )
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "Install as app", str(error))
            return
        self.open_site_app(app["url"])
        self.status_bar.showMessage(
            f"{app['name']} is in your applications menu.", 6000
        )

    def _remember_page(self, tab):
        """Keep the page's text for Search What You've Read (page_memory)."""
        from browser.history.page_memory import READ, excluded

        if (
            self._closing
            or tab not in self.tabs
            or tab.workspace_name
            or self.profile_manager.is_private()
            or self.history is None
            or tab.url().scheme() not in ("http", "https")
        ):
            return
        sites = [
            s.strip().lower()
            for s in str(self.config.get("remember_pages_except", "")).split(",")
            if s.strip()
        ]
        url = tab.url()
        if excluded(url.host(), sites):
            return
        history = self.history

        def got(raw):
            try:
                data = json.loads(raw) if isinstance(raw, str) else {}
            except ValueError:
                return
            if (
                sip.isdeleted(tab)
                or tab.url() != url
                or not isinstance(data, dict)
                or data.get("password")  # Sign-in pages are not kept.
            ):
                return
            history.memory.remember(url.toString(), tab.title(), data.get("text") or "")

        webengine.run_script(tab.page(), READ, got, world=webengine.STEED_WORLD)

    def _open_window(self, profile, states=None, app_url=None, frame=None, fresh=False):
        """Open a window this one owns; states restores specific tabs, and
        frame (a saved window's) puts it where it was. An incognito window
        opened from an incognito window shares its profile, unless fresh (a
        new incognito window: Ctrl+Shift+N)."""
        from browser.window.browser_window import BrowserWindow

        joining = None
        if profile == "search" and not fresh:
            joining = self.profile_manager.incognito_profile
        win = BrowserWindow(
            profile_name=profile,
            restore_states=states,
            app_url=app_url,
            incognito=joining,
        )
        win._apply_frame(frame)
        win._opener = self
        if is_private(profile):
            # Incognito (or the private profile) from here: its bookmarks bar
            # shows this profile's, and Leave Incognito comes back to it.
            here = self.profile_manager.current_profile_name
            win._before_incognito = (
                here
                if not is_private(here)
                else getattr(self, "_before_incognito", None)
            )
            win._refresh_bookmarks_bar()
            win._show_profile_button()  # Its badge names whose bookmarks.
        # Free a closed pop-out now instead of when its opener closes.
        win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # The size of the window it came from, as in other browsers: opened at
        # another size and then fitted (by a window manager that maximizes or
        # tiles), its first page showed a moment at the old width.
        if win._framed:
            win.show()  # A restored window: where it was, maximized if it was.
        elif self.isMaximized() or self.isFullScreen():
            win.showMaximized()
        else:
            win.resize(self.size())
            win.show()
        win.focus_opened()
        self._child_windows = [w for w in self._child_windows if not sip.isdeleted(w)]
        self._child_windows.append(win)
        return win

    def come_forward(self):
        """In front of Steed's other windows and active, as a window you just
        opened is in Chrome; again once what was closing meanwhile (the
        dialog that asked for it, giving its own window the keyboard back) is
        gone, so the window you came from never ends up in front of it."""

        def forward():
            if sip.isdeleted(self) or self._closing or not self.isVisible():
                return
            if self.isMinimized():
                self.showNormal()
            self.raise_()
            self.activateWindow()

        forward()
        QTimer.singleShot(0, forward)

    def focus_opened(self):
        """A window just shown: the keyboard goes to the address bar on a New
        Tab (Ctrl+N, Ctrl+Shift+N), as Ctrl+T does, and otherwise to the
        page; never to the first toolbar button, where typing went nowhere."""

        def focus():
            if self._closing or not self.tabs:
                return
            if page_name(self.tabs[self.current_tab_index].url()) == "newtab":
                self.address_bar.focus_address()
            else:
                self._focus_page()

        focus()
        # Once the window and its page are shown, the keyboard is still there.
        QTimer.singleShot(0, focus)

    def _show_profile_button(self):
        """The toolbar names the window's profile when there is more than one,
        and marks incognito windows."""
        bar = getattr(self, "address_bar", None)
        if bar is None:
            return
        name = self.profile_manager.current_profile_name
        private = is_private(name)
        source = self._bookmarks_profile() if private else None
        bar.show_profile(
            profile_title(name),
            private=private,
            until_quit=name == PRIVATE_NAME,
            shown=len(self.profile_manager.list_profiles()) > 1,
            bookmarks=profile_title(source) if source else "",
        )

    def _update_profile_shortcuts(self):
        self._show_profile_button()
        for action in self.profile_shortcuts_menu.actions():
            self.removeAction(action)
            action.deleteLater()
        self.profile_shortcuts_menu.clear()
        profiles = self.profile_manager.quick_switch_profiles()
        current = self.profile_manager.current_profile_name
        for i, name in enumerate(profiles[:9]):
            action = yours(QAction(profile_title(name), self))
            action.setShortcut(QKeySequence(f"Ctrl+Shift+{i + 1}"))
            # The profile this window shows is checked; choosing it again
            # keeps it (and its tabs) as they are.
            action.setCheckable(True)
            action.setChecked(name == current)
            action.triggered.connect(
                lambda checked, n=name, a=action: (
                    a.setChecked(True)
                    if n == self.profile_manager.current_profile_name
                    else self._switch_to_profile(n)
                )
            )
            self.profile_shortcuts_menu.addAction(action)
            self.addAction(action)

    # -- profiles for sites

    def site_profile(self, host):
        """The profile a site always opens in, if it has a rule."""
        from browser.privacy import privacy

        rules = self.config.get("site_profiles", {}) or {}
        site = privacy.site_of(host)
        while site:
            if site in rules:
                return rules[site]
            site = site.partition(".")[2] if "." in site else ""
        return None

    def set_site_profile(self, host, profile):
        from browser.privacy import privacy

        rules = dict(self.config.get("site_profiles", {}) or {})
        site = privacy.site_of(host)
        if profile:
            rules[site] = profile
        else:
            rules.pop(site, None)
        self.config.set("site_profiles", rules)

    def follow_site_rule(self, tab, url):
        """Open url in its site's profile; True when it went there."""
        profile = self.site_profile(url.host())
        current = self.profile_manager.current_profile_name
        if (
            not profile
            or profile == current
            or is_private(current)
            or profile not in self.profile_manager.list_profiles()
        ):
            return False
        window = self._window_for_profile(profile)
        window._new_tab(url=url.toString())
        window.raise_()
        window.activateWindow()
        self.status_bar.showMessage(f"Opened in the {profile} profile.", 5000)
        # A new or blank tab, opened only for this page, has nothing left to show.
        shown = tab.url().scheme() if tab in self.tabs else ""
        if shown not in ("http", "https", "file") and len(self.tabs) > 1:
            QTimer.singleShot(0, lambda: self._close_tab_object(tab))
        return True

    def _window_for_profile(self, profile):
        from browser.window.browser_window import BrowserWindow

        if is_private(profile):
            # Incognito (or the private profile): its window you used last,
            # else a new one.
            return self._incognito_window(profile) or self._open_window(
                profile, fresh=True
            )
        target = next(
            (
                w
                for w in QApplication.topLevelWidgets()
                if isinstance(w, BrowserWindow)
                and w is not self
                and not w._closing
                and w.profile_manager.current_profile_name == profile
            ),
            None,
        )
        return target or self._open_window(profile)

    def send_tab_to_profile(self, tab, profile):
        """Open the page in another profile (its own sign-ins), and close it here."""
        if tab not in self.tabs or profile == self.profile_manager.current_profile_name:
            return None
        url, title = tab.url().toString(), tab.title()
        target = self._window_for_profile(profile)
        opened = target._new_tab(url=url, title=title, return_tab=True)
        target.raise_()
        target.activateWindow()
        if len(self.tabs) > 1:
            self._close_tab_object(tab)
        return opened

    def _use_global_cookies(self):
        if not self.tabs or self.profile_manager.current_profile_name in (
            "global",
            "search",
        ):
            return
        domain = self.tabs[self.current_tab_index].url().host()
        if not domain:
            return
        reply = QMessageBox.question(
            self,
            "Use global cookies",
            f"Use your Global profile's cookies for {domain} in this profile? "
            "They replace this profile's own for the site, so you may be signed "
            "in to a different account there. Reload the page afterwards.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.profile_manager.use_global_cookies(domain)
