"""The window's part for its events: keys, the window's own events and event
filter, closing the window, and full screen."""

from time import monotonic

from PyQt6 import sip
from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QDockWidget, QWidget

from browser import webengine
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.window.tab import BrowserTab

# When the desktop's look may have changed (its high contrast): a theme
# change (QEvent::ThemeChange, 210, which PyQt6 doesn't name), a new
# palette, or coming back to the window.
DESKTOP_LOOK_EVENTS = (
    QEvent.Type(210),
    QEvent.Type.ApplicationPaletteChange,
    QEvent.Type.ApplicationFontChange,
    QEvent.Type.WindowActivate,
)


class EventsPart:
    """Keys and events, closing and full screen (a part of BrowserWindow)."""

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress):
            # Imported here, not above: every event of the application passes.
            from browser.window.browser_window import BrowserWindow

            BrowserWindow.input_at = monotonic()
        if kind in (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
        ) and watched is getattr(self, "dock_host", None):
            self._dock_edge_mouse(event)
        if (
            kind in (QEvent.Type.Resize, QEvent.Type.Move)
            and watched is getattr(self, "tab_container", None)
            and getattr(self, "find_bar", None) is not None
            and self.find_bar.floating
        ):
            # The pages' area moved (a sidebar opened): the find box follows.
            QTimer.singleShot(0, self._place_find_box)
        if (
            kind in (QEvent.Type.Resize, QEvent.Type.Move)
            and watched is getattr(self, "tab_container", None)
            and getattr(self, "live_bar", None) is not None
            and not self.live_bar.isHidden()
        ):
            QTimer.singleShot(0, self._place_live_bar)
        if kind in (QEvent.Type.Resize, QEvent.Type.Move) and watched is getattr(
            self, "tab_container", None
        ):
            # A tip over the page follows it (TipBubble.follow): the sidebar
            # dragged wider ran under one that stayed put (walk, round 19).
            tip = getattr(self, "_tip", None)
            if tip is not None and not sip.isdeleted(tip) and hasattr(tip, "follow"):
                QTimer.singleShot(0, tip.follow)
        if (
            kind
            in (
                QEvent.Type.Resize,
                QEvent.Type.Move,
                QEvent.Type.Show,
                QEvent.Type.Hide,
            )
            and getattr(self, "_lumen", False)
            and (
                watched is getattr(self, "content_area", None)
                or (
                    isinstance(watched, QDockWidget)
                    and watched.parentWidget()
                    in (self, getattr(self, "dock_host", None))
                )
                or (
                    self.split_tab is not None
                    and isinstance(watched, QWidget)
                    and watched.parentWidget() is getattr(self, "tab_container", None)
                )
            )
        ):
            if isinstance(watched, QDockWidget) and kind == QEvent.Type.Show:
                self._card_dock(watched, not getattr(self, "_was_fullscreen", False))
            self._place_card_corners()
            self.update()
            QTimer.singleShot(0, self._refresh_light)
        if (
            kind in self._KEY_EVENTS
            and isinstance(watched, QWidget)
            and not sip.isdeleted(self)
            and not self._closing
            # Not watched.window(): some panels keep a .window attribute.
            and QWidget.window(watched) is self
            and (
                self._fullscreen_key(event)
                or self._dictation_key(event)
                or self._shifted_key(event)
            )
        ):
            return True
        if (
            kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
            and event.button()
            in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton)
            and isinstance(watched, QWidget)
            and not sip.isdeleted(self)
            and not self._closing
            and QWidget.window(watched) is self
        ):
            if kind == QEvent.Type.MouseButtonRelease:
                if event.button() == Qt.MouseButton.BackButton:
                    self._go_back()
                else:
                    self._go_forward()
            return True
        return super().eventFilter(watched, event)

    _KEY_EVENTS = (
        QEvent.Type.ShortcutOverride,
        QEvent.Type.KeyPress,
        QEvent.Type.KeyRelease,
    )

    def _fullscreen_key(self, event):
        """Esc leaves a page's full screen, whichever part of the page has
        the keyboard (the page itself never passes it on). True when the key
        was taken."""
        if event.key() != Qt.Key.Key_Escape or not getattr(
            self, "_was_fullscreen", False
        ):
            return False
        # Accepting the override turns a shortcut on Esc into a key press.
        event.accept()
        if event.type() == QEvent.Type.KeyPress:
            self._leave_fullscreen()
        return True

    def _shifted_key(self, event):
        """A shortcut with Shift whose key arrived as its shifted character
        (Ctrl+Shift+\\ as Ctrl+Shift+|, from a key sent by a program, which
        carries no key code for Qt to match): it runs, once. True when the key
        was taken."""
        if event.type() == QEvent.Type.KeyRelease:
            return False
        from browser.menus.menu_keys import shifted_shortcut

        run = shifted_shortcut(self, event)
        if run is None:
            return False
        # Accepting the override turns the shortcut into a key press here.
        event.accept()
        if event.type() == QEvent.Type.KeyPress:
            run()
        return True

    def event(self, event):
        if event.type() in DESKTOP_LOOK_EVENTS and hasattr(self, "_desktop_contrast"):
            # Settings → View → Contrast: Follow the desktop (its high
            # contrast turned on or off while Steed runs; looked at again
            # when you come back to the window too).
            QTimer.singleShot(0, self._desktop_contrast_changed)
        if event.type() == QEvent.Type.WindowActivate and hasattr(
            self, "profile_manager"
        ):
            manager = self.profile_manager
            if not manager._closed:
                manager.registry.last_active_owner = manager
                manager.active_at = monotonic()
        if event.type() in (
            QEvent.Type.WindowActivate,
            QEvent.Type.WindowDeactivate,
            QEvent.Type.Move,
            QEvent.Type.Resize,
        ) and hasattr(self, "permission_bubbles"):
            # A website's bubble stays with its window: under the address bar,
            # and out of sight while you use another window.
            self.permission_bubbles.update()
        if event.type() in (
            QEvent.Type.Move,
            QEvent.Type.Resize,
            QEvent.Type.WindowStateChange,
        ):
            self._frame_changed()
        return super().event(event)

    def _dock_edge_mouse(self, event):
        """A press on the dock host itself, not on the pages or a panel, is
        on a panel's edge (the dock host's separator), held to drag it; let
        go, a dragged sidebar's width is remembered (_sidebar_dragged)."""
        if event.type() == QEvent.Type.MouseButtonPress:
            self._edge_held = (
                event.button() == Qt.MouseButton.LeftButton
                and self.dock_host.childAt(event.position().toPoint()) is None
            )
        elif getattr(self, "_edge_held", False):
            self._edge_held = False
            QTimer.singleShot(0, self._sidebar_dragged)

    def focus_leaving(self, view, next):
        """The keyboard leaves a page with Tab or Shift+Tab (webengine.View):
        Tab past the last control of the page in front, or Shift+Tab past the
        agent sidebar's first, lands on the sidebar's grip, between the two
        (the window's own order went from one straight to the other).
        Anywhere else the grip is not on the way. None when there is no grip
        to mind (the window's Tab order applies)."""
        sidebar = getattr(self, "agent_sidebar", None)
        grip = getattr(sidebar, "grip", None)
        if (
            self._closing
            or grip is None
            or sip.isdeleted(grip)
            or not grip.isVisible()
            or sip.isdeleted(view)
        ):
            return None
        if view is sidebar.surface.view and not next:
            grip.setFocus(Qt.FocusReason.BacktabFocusReason)
            return True
        if next and self.tab_container.isAncestorOf(view) and view.isVisible():
            grip.setFocus(Qt.FocusReason.TabFocusReason)
            return True
        # On past it otherwise: Tab past the sidebar's last control, Shift+
        # Tab past the page's first (the grip may follow either in Qt's own
        # order, and went back and forth with them).
        grip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        try:
            return view.default_focus_step(next)
        finally:
            grip.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def page_view_in_front(self):
        """The view of the page in front (a website, or Steed's page in its
        tab), for the keyboard; None without one."""
        if self._closing or not self.tabs:
            return None
        tab = self.tabs[self.current_tab_index]
        if tab.workspace_name:
            surface = getattr(tab.workspace_controller, "surface", None)
        else:
            panel = tab.native_panel or tab.reader_panel
            surface = getattr(panel, "surface", None)
        view = getattr(surface, "view", None)
        return view if view is not None and view.isVisible() else tab

    # ---------- Close handling ----------
    def closeEvent(self, event):
        if self._closing:
            event.accept()
            return
        from browser.engine import memory_trim

        memory_trim.schedule()
        # Downloads are shared by every window on this registry, so the decision is
        # "will closing this window cancel live downloads?" That is true exactly
        # when every owner is being closed; otherwise the remaining window keeps
        # them running and there is nothing to confirm.
        # Closing a window closes only that window (windows it opened stay).
        closing_owners = {self.profile_manager}
        if (
            self.profile_manager.registry.owners <= closing_owners
            and self.download_manager.active()
        ):
            reply = QMessageBox.question(
                self,
                "Active downloads",
                "Closing will cancel active downloads. Close anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # An extension just installed or switched on may still be starting its
        # background; Qt WebEngine crashes if the profile goes before then.
        # Wait for it (a second close goes ahead anyway).
        extensions = getattr(self.profile_manager.registry, "extensions", None)
        if (
            extensions is not None
            and self.profile_manager.registry.owners <= closing_owners
            and not getattr(self, "_waited_for_extensions", False)
        ):
            starting = extensions.unsettled()
            if starting:
                self._waited_for_extensions = True
                event.ignore()
                self.status_bar.showMessage(
                    f"Finishing setting up {', '.join(starting)}… Steed closes "
                    "when it is ready (close again to quit now).",
                    0,
                )
                extensions.settled.connect(
                    lambda: (
                        None
                        if sip.isdeleted(self) or self._closing
                        else QTimer.singleShot(0, self.close)
                    ),
                    Qt.ConnectionType.SingleShotConnection,
                )
                return
        # Let sites save state before their pages are destroyed below.
        from browser.engine.page_unload import run_unload_handlers_now

        run_unload_handlers_now([tab.page() for tab in self.tabs])
        if self._closing or sip.isdeleted(self):
            event.accept()
            return
        self._closing = True
        if self.__dict__.get("_margin_notes") is not None:
            self._margin_notes.close()  # Their questions stop.
        if self._dictation is not None:
            self._dictation.cancel()
        if self._web_speech is not None:
            self._web_speech.abort()
        if self._html_menu is not None:
            self._html_menu.close()
        for host in list(self._html_dialogs):
            host.reject()
        self.permission_bubbles.close_all()
        if self.settings_dialog is not None:
            self.settings_dialog.reject()
        if self.data_panels_dock is not None:
            self.data_panels_dock.refresh()
            self.data_panels_dock.dispose()
        if self.app_panel is not None:
            self.app_panel.dispose()
        if self.web_chat_dock is not None:
            self.web_chat_dock.dispose()
        if self.file_library_dialog is not None:
            self.file_library_dialog.reject()
        if self.agent_sidebar is not None:
            self.agent_sidebar.detach()
        self.find_bar.close_find(clear_query=True)
        self.find_bar.set_page(None)
        self.tab_bar.dispose()
        self.devtools.dispose()
        if self._palette is not None:
            self._palette.dispose()
        if self._tab_map is not None:
            self._tab_map.dispose()
        if self._ready_menu is not None:
            self._ready_menu.dispose()
        if self.history is not None:
            self.history.changed.disconnect(self._refresh_address_history)

        self._save_current_tabs()
        # Quitting, or the desktop session ending (logging out closes each
        # window in turn): every window stays in the session to restore.
        app = QApplication.instance()
        if app is not None and app.isSavingSession():
            self._keep_session = True
        if not self._keep_session:
            # The profiles still open: a window closed now does not come back.
            self._record_open_profiles(closing=True)
        # Before leaving the session: a window closed while others stay open
        # can be reopened; quitting records the whole session once more.
        others_open = self.tab_manager is not None and self.tab_manager.others_open()
        self._record_session(
            "closed_window" if others_open and not self._keep_session else "snapshot"
        )
        self.config.update(
            {"window_width": self.width(), "window_height": self.height()}
        )

        # Windows this one opened carry on by themselves.
        for win in list(self._child_windows):
            if not sip.isdeleted(win) and win._opener is self:
                win._opener = None
        self._child_windows = []
        if self.tab_manager is not None and not self.profile_manager.is_private():
            # Kept for next start when quitting, or when it is the profile's
            # last window; otherwise it is a closed window (Reopen Closed Window).
            self.tab_manager.release(keep=self._keep_session or not others_open)
            if others_open and not self._keep_session:
                self._profile_windows_changed(self.profile_manager.current_profile_name)

        from browser.agents.approvals.task_watch import TaskWatchDialog

        for watcher in self.findChildren(TaskWatchDialog):
            watcher.close()

        for host, kept_in in {
            (tab.url().host(), getattr(tab, "container", "")) for tab in self.tabs
        }:
            self._site_left(host, closing=True, container=kept_in)
        self._clear_on_exit()
        if self.cookie_manager is not None:
            self.cookie_manager.close()
            self.cookie_manager = None
        # On a real screen each page gives back its graphics surface as it is
        # destroyed (tens of milliseconds a tab); go away first, then clean up.
        self.hide()
        for tab in list(self.tabs):
            # Their unload handlers already ran above.
            self._dispose_tab(tab, unload=False)

        self.tabs.clear()
        self.current_tab_index = 0
        # Qt requires pages to be destroyed before their profiles. Profile
        # destruction also flushes the engine's persistent cookies and storage.
        # Include tabs already awaiting deferred deletion after a profile switch.
        # Explicit destruction here also works while a nested dialog is closing.
        for tab in self.tab_container.findChildren(BrowserTab):
            sip.delete(tab)
        page = getattr(self, "_retry_page", None)
        if page is not None and not sip.isdeleted(page):
            sip.delete(page)
        # Extension popups, open or awaiting deferred deletion, likewise.
        from browser.extensions.extension_popup import ExtensionPopup, PopupPage

        for popup in self.findChildren(ExtensionPopup):
            popup.close()
        for page in self.findChildren(PopupPage):
            sip.delete(page)
        # Clearing jobs still running (or awaiting deletion) likewise.
        from browser.profiles.site_data import SiteDataJob

        for job in self.findChildren(SiteDataJob):
            job.dispose()
            for page in job.findChildren(webengine.Page):
                sip.delete(page)
        self.profile_manager.close()

        event.accept()

    def _on_fullscreen_requested(self, request, page=None):
        # toggleOn describes the requested state, not whether to invert ours.
        entering = request.toggleOn()
        request.accept()
        if entering:
            self._enter_fullscreen(page)
        else:
            self._exit_fullscreen()

    def _fullscreen_view(self, page=None):
        """The view of the page asking for full screen (the current tab when
        it is not known)."""
        view = webengine.view_for(page) if page is not None else None
        if view is None and 0 <= self.current_tab_index < len(self.tabs):
            view = self.tabs[self.current_tab_index]
        return view

    def _beside_fullscreen(self, view):
        """Everything shown around a page: the tab strip, toolbar, bookmarks
        bar and other bars, docked panels (the agent chat…), DevTools, the
        other side of a split view, and the menu and status bars."""
        # The find box too, floating over the page outside the layouts.
        widgets = [self.menuBar(), self.statusBar(), self.tab_bar, self.find_bar]
        for layout, page in (
            (self.chrome_layout, self._page_block()),
            (self.tab_layout, view),
        ):
            for index in range(layout.count()):
                widget = layout.itemAt(index).widget()
                if widget is not page:
                    widgets.append(widget)
        widgets.extend(
            self.content_area.widget(index)
            for index in range(self.content_area.count())
            if self.content_area.widget(index) is not self.tab_container
        )
        widgets.extend(
            dock
            for host in (self, self._docks())
            if host is not None
            for dock in host.findChildren(
                QDockWidget, options=Qt.FindChildOption.FindDirectChildrenOnly
            )
            if not dock.isFloating()
        )
        return [widget for widget in dict.fromkeys(widgets) if widget is not None]

    def _enter_fullscreen(self, page=None):
        if self._was_fullscreen:
            return
        self._was_fullscreen = True
        view = self._fullscreen_view(page)
        self._fullscreen_page = view.page() if view is not None else page

        self._saved_window_state = self.windowState()
        self._saved_geometry = self.geometry()
        # Only the page shows, over the whole screen; what is hidden here
        # comes back on leaving. The keyboard goes to the page first, so it
        # never lands in what hides (the other side of a split would take
        # over as the current tab).
        if view is not None:
            view.setFocus()
        self._fullscreen_hidden = [
            widget for widget in self._beside_fullscreen(view) if widget.isVisible()
        ]
        for widget in self._fullscreen_hidden:
            widget.hide()
        compact = getattr(self, "compact", None)
        if compact is not None:
            compact.overlay.hide()
        self._card_shown(False)  # The video fills the screen, edge to edge.

        self.showFullScreen()
        # Shown over the page while the status bar is hidden.
        self.status_bar.showMessage("Press Esc to exit full screen", 4000)

    def _leave_fullscreen(self):
        """Esc, F11 or another tab: the page leaves full screen too."""
        page = getattr(self, "_fullscreen_page", None)
        if page is not None and not sip.isdeleted(page):
            webengine.trigger(page, "exit_fullscreen")
        self._exit_fullscreen()

    def _exit_fullscreen(self):
        if not self._was_fullscreen:
            return
        self._was_fullscreen = False
        self._fullscreen_page = None

        self.showNormal()
        self._card_shown(getattr(self, "_lumen", False))

        if self._saved_window_state is not None:
            self.setWindowState(self._saved_window_state)
        if self._saved_geometry is not None:
            self.setGeometry(self._saved_geometry)

        hidden, self._fullscreen_hidden = self._fullscreen_hidden, []
        for widget in hidden:
            if not sip.isdeleted(widget):
                widget.show()
        self.find_bar.page_loaded()
        self.status_bar.clearMessage()
        self._apply_page_style()

    def keyPressEvent(self, event):
        if self._was_fullscreen and event.key() == Qt.Key.Key_Escape:
            self._leave_fullscreen()
            event.accept()
            return
        super().keyPressEvent(event)
