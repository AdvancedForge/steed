"""The window's part for keeping tabs: saving and restoring a window's tabs
(and their frames), sessions, workspaces and saved tab groups."""

import logging

from PyQt6 import sip
from PyQt6.QtCore import QRect, Qt, QTimer
from PyQt6.QtWidgets import QApplication

from browser import webengine
from browser.i18n import fill, tr, trn
from browser.incognito import PRIVATE_NAME
from browser.newtab.start_pages import NEW_TAB, profile_title
from browser.surfaces.prompts import InputDialog as QInputDialog
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.tabs.tab_manager import TabState, group_color_value
from browser.window.tab import placeholder, yours

logger = logging.getLogger(__name__)

# Enough to merge a redirect chain or a SPA's boot sequence into one write.
TAB_SAVE_DEBOUNCE_MS = 750


class SessionsPart:
    """Tab persistence, sessions, workspaces and saved groups (a part of
    BrowserWindow)."""

    def _schedule_tab_save(self):
        """Coalesce the per-navigation save into one write per burst.

        Every finished page load used to fsync tabs.json; a redirect chain or a
        SPA's initial load chain would write several times for no benefit.
        """
        if self._tab_save_pending or self._closing:
            return
        self._tab_save_pending = True
        QTimer.singleShot(TAB_SAVE_DEBOUNCE_MS, self._flush_tab_save)

    def _flush_tab_save(self):
        self._tab_save_pending = False
        self._save_current_tabs()

    def _save_current_tabs(self):
        # A site app's window is not part of the profile's session.
        if self._restoring_tabs or self.app_url or self.profile_manager.is_private():
            return
        states = []
        if self._normalize_groups():
            self.tab_manager.save_groups()
        for index, tab in enumerate(self.tabs):
            if getattr(tab, "agent_page", None) is not None:
                continue  # An agent's page (browser/agents/chat/agent_pages): never restored.
            group = tab.group
            url = tab.url().toString() or tab.page().requestedUrl().toString()
            if getattr(tab, "agent_panel", False):
                url = "steed:agents"
            elif tab.workspace_name:
                url = "steed:" + tab.workspace_name
            if not url:
                url = self.config.get("new_tab_page", NEW_TAB) or NEW_TAB
            # A Steed page's title is its name ("Tab groups"): BrowserTab.title.
            title = tab.title() or "New tab"
            if getattr(tab, "agent_panel", False):
                title = "Agents"
            if not title or title == "about:blank":
                title = "New tab"

            states.append(
                TabState(
                    url=url,
                    title=title,
                    group=group,
                    tab_id=tab.tab_id,
                    group_id=tab.group_id,
                    pinned=tab.pinned,
                    keep_loaded=getattr(tab, "keep_loaded", False),
                    scroll=self._tab_scroll(tab),
                    active=index == self.current_tab_index,
                    icon=self._saved_icon(tab),
                    container=tab.container,
                )
            )

        self.tab_manager.set_frame(self._current_frame())
        self.tab_manager.save_tabs(states)

    def _current_frame(self):
        """Where this window is and its size, to come back there after a
        restart (its size before maximizing, and that it was maximized);
        None while hidden, minimized or full screen (the last one stays)."""
        if not self.isVisible() or self.isMinimized() or self.isFullScreen():
            return None
        maximized = self.isMaximized()
        rect = self.normalGeometry() if maximized else self.geometry()
        if rect.width() < 100 or rect.height() < 100:
            rect = self.geometry()
        return {
            "x": rect.x(),
            "y": rect.y(),
            "width": rect.width(),
            "height": rect.height(),
            "maximized": maximized,
        }

    def _apply_frame(self, frame):
        """Put a window about to be shown where a saved one was, at its size
        and maximized if it was, as far as the screens there now and the
        platform allow (Wayland lets the compositor choose where)."""
        if not frame or self.isVisible():
            return
        from PyQt6.QtGui import QGuiApplication

        rect = QRect(frame["x"], frame["y"], frame["width"], frame["height"])

        def shown(screen):
            part = screen.availableGeometry().intersected(rect)
            return part.width() * part.height()

        screens = QGuiApplication.screens()
        screen = max(screens, key=shown, default=None)
        if screen is None:
            return
        if not shown(screen):
            # Its screen is gone: its size, where the window manager puts it.
            screen = QGuiApplication.primaryScreen() or screen
            self.resize(rect.size().boundedTo(screen.availableGeometry().size()))
        else:
            available = screen.availableGeometry()
            self.setGeometry(
                QRect(rect.topLeft(), rect.size().boundedTo(available.size()))
            )
        if frame.get("maximized"):
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
        self._framed = True

    def _last_open_profiles(self):
        """The profiles that had a window open when Steed last ran, that are
        still there (not renamed or deleted since)."""
        from browser.profiles.profile_storage import ProfileStorage
        from browser.tabs.tab_manager import last_open_profiles
        from browser.utils import get_profile_path, sanitize_profile_name

        try:
            storage = ProfileStorage(self.config)
            names = last_open_profiles(self.config.config_dir)
        except (OSError, ValueError):
            return []
        return [
            name
            for name in names
            if name == "global"
            or (
                sanitize_profile_name(name) == name
                and storage.active(
                    name, get_profile_path(self.config.profiles_dir, name)
                )
            )
        ]

    def _record_open_profiles(self, closing=False):
        """Keep which profiles have a window open (never incognito, nor site
        apps), as it changes: the next start reopens their windows, after
        quitting and after a crash or the system stopping Steed alike. A window
        closing (closing) leaves it, unless it is the last one."""
        from browser.window.browser_window import BrowserWindow

        registry = self.profile_manager.registry
        if getattr(registry, "reopening", False):
            return  # The first window records them once all are open.
        names = []
        for window in QApplication.topLevelWidgets():
            if (
                not isinstance(window, BrowserWindow)
                or sip.isdeleted(window)
                or window.app_url
                or getattr(window, "_closing", True)
                or (closing and window is self)
            ):
                continue
            manager = getattr(window, "profile_manager", None)
            if manager is None or manager.registry is not registry:
                continue
            if manager.current_profile_name is not None and not manager.is_private():
                names.append(manager.current_profile_name)
        if closing and not names:
            return  # The last window: what it showed comes back.
        from browser.tabs.tab_manager import record_open_profiles

        try:
            record_open_profiles(self.config.config_dir, names)
        except OSError:
            logger.exception("Could not record the open profiles")

    @staticmethod
    def _saved_icon(tab):
        """The tab's site icon as a small PNG to save with the session, so the
        tab shows it when restored without loading; "" when it has none."""
        if tab.pending_url is not None:
            return getattr(tab, "pending_icon", "")
        icon = tab.icon()
        if icon.isNull():
            return ""
        cached = getattr(tab, "_saved_icon_data", None)
        if cached is None or cached[0] != icon.cacheKey():
            from browser.tabs.tab_manager import MAX_SAVED_ICON
            from browser.tabs.tab_strip import icon_data

            data = icon_data(icon)
            cached = (icon.cacheKey(), data if len(data) <= MAX_SAVED_ICON else "")
            tab._saved_icon_data = cached
        return cached[1]

    @staticmethod
    def _tab_scroll(tab):
        if tab.pending_url is not None:
            return tab.pending_scroll
        if tab.workspace_name or webengine.tab_state(tab.page()) == webengine.UNLOADED:
            return getattr(tab, "pending_scroll", None)
        position = tab.page().scrollPosition()
        if position.x() <= 0 and position.y() <= 0:
            return None
        return [round(position.x()), round(position.y())]

    def _restore_scroll(self, tab, url, scroll):
        """Scroll a restored tab back once its saved page has loaded."""
        tab.pending_scroll = scroll

        def loaded(ok):
            tab.loadFinished.disconnect(loaded)
            if not ok or sip.isdeleted(tab) or tab.url() != url:
                tab.pending_scroll = None
                return
            # Pages that build their content late get a second try.
            source = f"window.scrollTo({float(scroll[0])}, {float(scroll[1])})"
            for delay in (0, 500):
                QTimer.singleShot(
                    delay,
                    lambda: (
                        sip.isdeleted(tab)
                        or webengine.run_script(
                            tab.page(), source, world=webengine.STEED_WORLD
                        )
                    ),
                )
            tab.pending_scroll = None

        tab.loadFinished.connect(loaded)

    def _restore_tabs(self, reopen_windows=False):
        if self.profile_manager.is_private():
            self._new_tab()
            return
        parked = self.tab_manager.take_parked()
        if parked:
            # This window's own tabs, kept when it switched away.
            self._restore_states(parked)
            return
        if self.tab_manager.others_open():
            # Another window already shows this profile's session; a second
            # window starts fresh instead of duplicating every saved tab.
            self._new_tab()
            self._save_current_tabs()
            return "beside"
        windows = self.tab_manager.claim_saved()
        self._restore_states(windows[0] if windows else None)
        if reopen_windows:
            # A new window (not one switching profile): where it was.
            self._apply_frame(self.tab_manager.frame())
            profile = self.profile_manager.current_profile_name
            for index, states in enumerate(windows[1:], 1):
                frame = self.tab_manager.frame(f"saved:{index}")
                self.tab_manager.drop_saved(index)
                self._open_window(profile, states, frame=frame)

    def _restore_states(self, saved):
        from browser.engine import memory_modes

        lazy = memory_modes.values(self.config)["restore_tabs_lazily"]
        self._restoring_tabs = True
        selected = None
        try:
            if saved:
                for state in saved:
                    # Kept with its Back and Forward (a switch of profile):
                    # it has them again, now or once selected.
                    kept = self.tab_manager.take_pages(state.tab_id)
                    pages = kept[0] if kept else b""
                    count = len(self.tabs)
                    self._new_tab(
                        url=state.url,
                        title=state.title,
                        index=len(self.tabs),
                        defer=lazy or bool(pages),
                        scroll=state.scroll,
                        container=state.container,
                    )
                    if kept and len(self.tabs) > count:
                        tab = self.tabs[-1]
                        if tab.pending_url is not None:
                            tab.pending_history = pages
                            if not lazy:
                                tab.load_pending()
                        self._steed_restored(tab, kept[1])
                    self.tabs[-1].group = state.group
                    self.tabs[-1].tab_id = state.tab_id
                    self.tabs[-1].group_id = state.group_id
                    if state.pinned:
                        self.tabs[-1].pinned = True
                        self.tab_bar.set_tab_state(len(self.tabs) - 1, pinned=True)
                    if state.keep_loaded:
                        self._set_keep_loaded(self.tabs[-1], True)
                    if state.active:
                        selected = self.tabs[-1]
                    if state.icon and self.tabs[-1].pending_url is not None:
                        # Not loaded yet: the site's icon from last time, not
                        # a blank globe.
                        from browser.tabs.tab_strip import icon_from_data

                        self.tabs[-1].pending_icon = state.icon
                        self.tab_bar.set_tab_icon(
                            len(self.tabs) - 1, icon_from_data(state.icon)
                        )
            else:
                self._new_tab(url=self._startup_page(), index=len(self.tabs))
        finally:
            self._restoring_tabs = False
        # The tab you were on, not the first one.
        self._switch_tab(self.tabs.index(selected) if selected in self.tabs else 0)
        self._sync_tab_group_labels()
        # Register this window's entry in the session right away.
        self._save_current_tabs()

    def _session_history(self):
        from browser.tabs.session_history import SessionHistory

        if self.tab_manager is None:
            return None
        return SessionHistory(self.tab_manager.profile_dir)

    def _record_session(self, kind):
        """Snapshot every window of this profile, or this window as closed."""
        if self.app_url and kind == "closed":
            return None
        history = self._session_history()
        if history is None or history.private:
            return None
        from dataclasses import asdict

        if kind == "closed_window":
            windows = [self.tab_manager.tab_states]
        else:
            windows = [w for w in self.tab_manager._windows().values() if w]
        groups = [asdict(g) for g in self.tab_manager.groups.values()]
        try:
            return history.record(kind, windows, groups)
        except OSError:
            logger.exception("Could not record the session")
            return None

    def restore_session_entry(self, entry_id):
        """Open an entry's windows (tabs load when selected); a closed window
        leaves the list once reopened."""
        history = self._session_history()
        entry = next((e for e in history.entries() if e["id"] == entry_id), None)
        if entry is None:
            return []
        # Groups the entry's tabs belong to come back too.
        from browser.tabs.tab_manager import TabGroup

        groups = self.tab_manager.groups
        for group in entry["groups"]:
            if group["group_id"] not in groups:
                taken = {g.name for g in groups.values()}
                name, number = group["name"], 2
                while name in taken:
                    name, number = f"{group['name']} {number}", number + 1
                groups[group["group_id"]] = TabGroup(
                    group["group_id"], name, group["collapsed"], group["color"]
                )
        self.tab_manager.save_groups()
        if entry["kind"] == "closed_window":
            history.remove(entry_id)
        profile = self.profile_manager.current_profile_name
        return [self._open_window(profile, states) for states in entry["windows"]]

    def reopen_closed_window(self):
        entry = self._window_to_reopen()
        if entry is None:
            self.status_bar.showMessage("No closed windows to reopen.", 4000)
            return []
        return self.reopen_window_entry(entry["id"])

    def closed_windows(self):
        """This profile's windows shown nowhere, newest first (Tabs → Recently
        Closed Windows): closed while another stayed open, switched to another
        profile (their tabs kept in this profile's session), or from the last
        session and not reopened yet. Each is {id, why, when, tabs}."""
        if self.tab_manager is None or self.tab_manager.private or self.app_url:
            return []
        from datetime import datetime

        found = []
        history = self._session_history()
        for entry in history.entries() if history is not None else []:
            if entry["kind"] != "closed_window":
                continue
            try:
                when = datetime.fromisoformat(entry["saved_at"]).timestamp()
            except ValueError:
                when = 0.0
            found.append(
                {
                    "id": "closed:" + entry["id"],
                    "why": "closed",
                    "when": when,
                    "tabs": [s for w in entry["windows"] for s in w],
                }
            )
        for key, states, when in self.tab_manager.kept_windows():
            why = "away" if key.startswith("away:") else "saved"
            found.append({"id": key, "why": why, "when": when, "tabs": states})
        found.sort(key=lambda entry: entry["when"], reverse=True)
        return found

    def _window_to_reopen(self):
        """The window Ctrl+Shift+T and Reopen Closed Window bring back: the
        last closed, or switched to another profile (not the last session's,
        which Recently Closed Windows lists)."""
        return next((e for e in self.closed_windows() if e["why"] != "saved"), None)

    def reopen_window_entry(self, entry_id):
        """Open a window of Recently Closed Windows; it leaves the list."""
        if entry_id.startswith("closed:"):
            opened = self.restore_session_entry(entry_id.removeprefix("closed:"))
        else:
            # The last session's windows come back where they were (a window
            # switched away is still open there itself).
            frame = (
                self.tab_manager.frame(entry_id)
                if self.tab_manager and entry_id.startswith("saved:")
                else None
            )
            states = self.tab_manager.take_kept(entry_id) if self.tab_manager else None
            profile = self.profile_manager.current_profile_name
            opened = [self._open_window(profile, states, frame=frame)] if states else []
        self._closed_tabs_changed()
        return opened

    def _window_with_id(self, window_id):
        from browser.window.browser_window import BrowserWindow

        return next(
            (
                w
                for w in QApplication.topLevelWidgets()
                if isinstance(w, BrowserWindow)
                and not sip.isdeleted(w)
                and not w._closing
                and w.browser_window_id == window_id
            ),
            None,
        )

    def _closed_window_label(self, entry):
        """ "Horse - Wikipedia and 9 more · switched to Work"."""
        tabs = entry["tabs"]
        shown = next((s for s in tabs if s.active), tabs[0])
        title = " ".join((shown.title or tr("New tab")).split())
        title = title if len(title) <= 40 else title[:39] + "…"
        if len(tabs) > 1:
            more = len(tabs) - 1
            title = fill(
                trn("{title} and {n} more", "{title} and {n} more", more),
                title=title,
                n=more,
            )
        if entry["why"] == "away":
            window = self._window_with_id(entry["id"].removeprefix("away:"))
            why = (
                fill(
                    tr("switched to {profile}"),
                    profile=profile_title(window.profile_manager.current_profile_name),
                )
                if window is not None
                else tr("its window switched profile")
            )
        elif entry["why"] == "saved":
            why = tr("from your last session")
        else:
            from datetime import datetime

            when = datetime.fromtimestamp(entry["when"])
            today = when.date() == datetime.now().date()
            why = fill(
                tr("closed {time}"),
                time=when.strftime("%H:%M" if today else "%b %d %H:%M"),
            )
        return f"{title} · {why}"

    def _fill_closed_windows_menu(self):
        menu = self.closed_windows_menu
        menu.clear()
        entries = self.closed_windows()[:20]
        for entry in entries:
            action = yours(menu.addAction(self._closed_window_label(entry)))
            action.setToolTip("\n".join(s.title or s.url for s in entry["tabs"][:15]))
            action.triggered.connect(
                lambda _=False, key=entry["id"]: self.reopen_window_entry(key)
            )
        if not entries:
            menu.addAction(tr("No closed windows")).setEnabled(False)

    def _open_session_history(self):
        from browser.tabs.session_history_dialog import SessionHistoryDialog

        if self.tab_manager is None or self.tab_manager.private:
            QMessageBox.information(
                self,
                "Session history",
                f"{self._private_windows()} keep no session history.",
            )
            return None
        dialog = SessionHistoryDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def _save_window_as_session(self, name=None):
        from browser.tabs.named_sessions_dialog import save_window

        return save_window(self, name)

    def open_sessions(self, save=False):
        """Tabs → More tab tools → Sessions…: this profile's named sessions;
        save opens it ready to name a new one (Save session…)."""
        from browser.tabs.named_sessions_dialog import NamedSessionsDialog

        if self.tab_manager is None or self.tab_manager.private:
            QMessageBox.information(
                self, "Sessions", f"{self._private_windows()} keep no sessions."
            )
            return None
        dialog = NamedSessionsDialog(self, save=save)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def save_all_tabs_as_group(self, name=None):
        """Keep this window's web pages as a saved group; the tabs stay open."""
        from datetime import datetime
        from uuid import uuid4

        from browser.tabs.tab_manager import TabGroup

        if self.tab_manager is None or self.tab_manager.private:
            self.status_bar.showMessage(
                f"{self._private_windows()} do not save groups.", 5000
            )
            return None
        if name is None:
            default = "Tabs " + datetime.now().strftime("%b %d %H:%M")
            name, accepted = QInputDialog.getText(
                self, "Save all tabs", "Name the saved group:", text=default
            )
            if not accepted:
                return None
        name = " ".join(str(name).split())[:100] or "Saved tabs"
        pages = [
            {"url": tab.url().toString(), "title": tab.title()}
            | ({"container": tab.container} if tab.container else {})
            for tab in self.tabs
            if tab.url().scheme() in ("http", "https", "file")
            and not tab.workspace_name
        ]
        try:
            saved = self.tab_manager.save_closed_group(
                TabGroup(uuid4().hex, name), pages
            )
        except ValueError as error:
            QMessageBox.warning(self, "Save all tabs", str(error))
            return None
        self.status_bar.showMessage(
            f"Saved {len(saved['tabs'])} tabs as “{name}” (Tabs → Saved groups)", 6000
        )
        return saved

    def open_saved_group(self, group_id):
        """Reopen a saved group; its tabs load when first selected."""
        saved = self.tab_manager.take_saved_group(group_id)
        if saved is None:
            return None
        names = {g.name for g in self.tab_manager.groups.values()}
        name, number = saved["name"], 2
        while name in names:
            name, number = f"{saved['name']} {number}", number + 1
        group = self.tab_manager.ensure_group(name)
        group.color = group_color_value(saved["color"])
        self.tab_manager.save_groups()
        opened = []
        self._restoring_tabs = True
        try:
            for page in saved["tabs"]:
                tab = self._new_tab(
                    url=page["url"],
                    title=page["title"] or page["url"],
                    index=len(self.tabs),
                    return_tab=True,
                    defer=True,
                    container=page.get("container", ""),
                )
                if tab is not None:
                    tab.group, tab.group_id = group.name, group.group_id
                    opened.append(tab)
        finally:
            self._restoring_tabs = False
        self._sync_tab_group_labels()
        if opened:
            self._switch_tab(self.tabs.index(opened[0]))
        self._save_current_tabs()
        return group

    def _workspaces(self):
        from browser.tabs.workspaces import Workspaces

        if self.tab_manager is None or self.tab_manager.private:
            return None
        folder = self.tab_manager.tabs_file.parent
        cached = getattr(self, "_workspace_store", None)
        if cached is None or cached.path.parent != folder:
            cached = self._workspace_store = Workspaces(folder)
            # The open tabs belong to the workspace last switched to.
            self.workspace = cached.current
        return cached

    def _fill_workspaces_menu(self):
        menu = self.workspaces_menu
        menu.clear()
        store = self._workspaces()
        if store is None:
            placeholder(
                menu,
                tr("Not in the private profile")
                if self.profile_manager.current_profile_name == PRIVATE_NAME
                else tr("Not in incognito"),
            )
            return
        for name in store.names():
            action = yours(menu.addAction(name))
            action.setCheckable(True)
            action.setChecked(name == self.workspace)
            action.triggered.connect(lambda _=False, n=name: self.switch_workspace(n))
        menu.addSeparator()
        menu.addAction(tr("New workspace…")).triggered.connect(self.new_workspace)
        menu.addAction(self.switch_workspace_action)
        current = menu.addAction(tr("Rename this workspace…"))
        current.setEnabled(self.workspace != "Main")
        current.triggered.connect(self.rename_workspace)
        agents = menu.addMenu(tr("Agents in this workspace"))
        rule = store.agents(self.workspace)
        for value, label in (
            ("allowed", tr("As my settings say")),
            ("ask", tr("Ask me about everything")),
            ("never", tr("Not allowed")),
        ):
            choice = agents.addAction(label)
            choice.setCheckable(True)
            choice.setChecked(rule == value)
            choice.triggered.connect(
                lambda _=False, v=value: self.set_workspace_agents(v)
            )
        keep = menu.addAction(tr("Keep this tab in every workspace"))
        keep.setCheckable(True)
        current_url = (
            self.tabs[self.current_tab_index].url().toString() if self.tabs else ""
        )
        keep.setChecked(current_url in store.everywhere)
        keep.setEnabled(current_url.startswith("http"))
        keep.triggered.connect(lambda: store.toggle_everywhere(current_url))
        remove = menu.addAction(tr("Delete this workspace…"))
        remove.setEnabled(self.workspace != "Main")
        remove.triggered.connect(self.delete_workspace)

    def choose_workspace(self):
        """Type to find a workspace among many, or a new name to make one."""
        store = self._workspaces()
        if store is None:
            return
        names = store.names()
        name, ok = QInputDialog.getItem(
            self,
            "Switch workspace",
            "Workspace (type a new name to make one):",
            names,
            names.index(self.workspace) if self.workspace in names else 0,
            True,
        )
        if not ok or not name.strip():
            return
        if name.strip() not in names:
            try:
                name = store.create(name)
            except ValueError as error:
                QMessageBox.information(self, "Workspaces", str(error))
                return
        self.switch_workspace(name.strip())

    def new_workspace(self):
        store = self._workspaces()
        if store is None:
            return
        name, ok = QInputDialog.getText(self, "New workspace", "Name it:")
        if not ok:
            return
        try:
            name = store.create(name)
        except ValueError as error:
            QMessageBox.information(self, "Workspaces", str(error))
            return
        self.switch_workspace(name)
        self._show_workspace()

    def switch_workspace(self, name):
        """Put this window's web tabs away under the current workspace and
        open the other workspace's tabs (each loads when you look at it)."""
        store = self._workspaces()
        if store is None or name == self.workspace or name not in store.spaces:
            return
        leaving = [
            tab
            for tab in self.tabs
            if tab.url().scheme() in ("http", "https", "file")
            and not tab.workspace_name
            and tab.url().toString() not in store.everywhere
        ]
        store.put_away(
            self.workspace,
            [
                {"url": t.url().toString(), "title": t.title()}
                | ({"container": t.container} if t.container else {})
                for t in leaving
            ],
        )
        opening = store.take(name)
        self.workspace = store.current = name
        store.put_away(name, [])
        self._restoring_tabs = True
        try:
            first = None
            for page in opening:
                tab = self._new_tab(
                    url=page["url"],
                    title=page["title"] or page["url"],
                    index=len(self.tabs),
                    return_tab=True,
                    defer=True,
                    container=page.get("container", ""),
                )
                first = first or tab
            if first is None:
                first = self._new_tab(return_tab=True)
        finally:
            self._restoring_tabs = False
        for tab in leaving:
            if tab in self.tabs:
                self._close_tab(self.tabs.index(tab), remember=False)
        if first in self.tabs:
            self._switch_tab(self.tabs.index(first))
        self._save_current_tabs()
        self._update_window_title()
        self.status_bar.showMessage(f"Workspace: {name}", 3000)
        self._show_workspace()

    def _show_workspace(self):
        """The switcher beside the address: shown once there are two or more."""
        store = self._workspaces()
        if not hasattr(self, "address_bar"):
            return
        many = store is not None and len(store.spaces) > 1
        self.address_bar.show_workspace(self.workspace if many else None)

    def workspace_agents(self):
        """What agents may do in this window's workspace."""
        store = self._workspaces()
        return store.agents(self.workspace) if store is not None else "allowed"

    def set_workspace_agents(self, rule):
        store = self._workspaces()
        if store is not None:
            store.set_agents(self.workspace, rule)
            if self.agent_sidebar is not None:
                self.agent_sidebar.refresh()

    def rename_workspace(self):
        store = self._workspaces()
        if store is None or self.workspace == "Main":
            return
        name, ok = QInputDialog.getText(
            self, "Rename workspace", "New name:", text=self.workspace
        )
        if not ok:
            return
        try:
            self.workspace = store.current = store.rename(self.workspace, name)
            store.put_away(self.workspace, store.spaces[self.workspace]["tabs"])
        except ValueError as error:
            QMessageBox.information(self, "Workspaces", str(error))
            return
        self._update_window_title()

    def delete_workspace(self):
        """Delete this workspace: its open tabs move to Main."""
        store = self._workspaces()
        if store is None or self.workspace == "Main":
            return
        gone = self.workspace
        self.workspace = store.current = "Main"
        main = store.take("Main")
        self._restoring_tabs = True
        try:
            for page in main:
                self._new_tab(
                    url=page["url"],
                    title=page["title"] or page["url"],
                    index=len(self.tabs),
                    defer=True,
                )
        finally:
            self._restoring_tabs = False
        store.delete(gone)
        self._show_workspace()
        self._save_current_tabs()
        self._update_window_title()
