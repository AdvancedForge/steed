"""The window's part for downloads: the toolbar's downloads button and menu,
downloads Steed starts for local pages, and what a finished download shows."""

from PyQt6 import sip
from PyQt6.QtCore import QPoint, Qt, QUrl
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QApplication

from browser import webengine
from browser.menus.shortcuts import with_keys


class DownloadsPart:
    """Downloads (a part of BrowserWindow)."""

    def _local_download_actions(self, menu, page, request):
        """Save Link/Image/Media As on a local page, started by Steed instead.

        The engine refuses downloads that a local (steed: or file:) page starts.
        """
        for name, target in (
            ("download_link", request.linkUrl()),
            ("download_image", request.mediaUrl()),
            ("download_media", request.mediaUrl()),
        ):
            action = webengine.menu_action(page, name)
            if action not in menu.actions():
                continue
            replacement = QAction(action.text(), menu)
            url = QUrl(target)
            replacement.triggered.connect(
                lambda _=False, url=url: self._download_url(url)
            )
            menu.insertAction(action, replacement)
            menu.removeAction(action)

    def _download_url(self, url):
        """Download a web address in this window's profile; asks where to save."""
        if self._closing or url.scheme() not in ("http", "https", "data"):
            return False
        self._blank_download_page().download(url)
        return True

    def _download_page(self, profile):
        """A page of an open window in that profile, to start a download from."""
        from browser.window.browser_window import BrowserWindow

        windows = [self, *self._same_profile_windows()]
        windows += [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow) and w not in windows and not w._closing
        ]
        for window in windows:
            if window.profile_manager.current_profile_name != profile:
                continue
            # A Steed page (New Tab, Welcome) cannot start a second download.
            for tab in window.tabs:
                if tab.url().scheme() in ("http", "https") and not tab.workspace_name:
                    return tab.page()
        for window in windows:
            if window.profile_manager.current_profile_name == profile:
                return window._blank_download_page()
        return None

    def _blank_download_page(self):
        """A hidden blank page of this window's profile, for starting downloads."""
        page = getattr(self, "_retry_page", None)
        profile = self.profile_manager.current_profile
        if page is None or sip.isdeleted(page) or page.profile() is not profile:
            if page is not None and not sip.isdeleted(page):
                sip.delete(page)
            page = webengine.Page(profile, self)
            self._retry_page = page
        return page

    def _downloads_changed(self):
        """Toolbar progress: shown while downloading and briefly afterwards."""
        if self._closing:
            return
        count, fraction = self.download_manager.progress()
        if count:
            self._downloads_recent.stop()
            self._downloads_settle.stop()
            done = f", {round(fraction * 100)}% done" if fraction is not None else ""
            self.address_bar.show_downloads(
                with_keys(
                    f"{count} download{'s' if count > 1 else ''} in progress{done}",
                    self.shortcut_keys.get("downloads", ""),
                ),
                progress=fraction if fraction is not None else -1,
            )
        elif not self._downloads_recent.isActive():
            self.address_bar.hide_downloads()

    def _download_finished(self, key):
        record = self.download_manager.records.get(key)
        if record is None or self._closing:
            return
        self.status_bar.showMessage(f"Downloaded {record.name}", 8000)
        if not self.download_manager.active():
            self.address_bar.show_downloads(
                with_keys(
                    f"Downloaded {record.name} — open Downloads",
                    self.shortcut_keys.get("downloads", ""),
                ),
                done=True,
            )
            self._downloads_recent.start()
            self._downloads_settle.start()

    def _downloads_settled(self):
        """Its tick has been seen: the downloads icon stays on its own."""
        if not self._closing and self._downloads_recent.isActive():
            self.address_bar.show_downloads(self.address_bar.downloads_btn.toolTip())

    def _show_downloads_menu(self):
        """The toolbar's ↓: the latest downloads in a small popover under it,
        as Chrome's (it opened the whole Downloads page: ai review, round
        13), each with how far it has got, a click to open it and Show in
        folder; All Downloads opens the page."""
        from PyQt6.QtWidgets import QMenu

        from browser.surfaces.html_menu import WIDTH
        from browser.surfaces.interface_mode import native

        if self._closing:
            return
        menu = QMenu(self)
        menu.setTitle("Downloads")
        menu.setProperty("steed_titled", True)
        menu.setProperty("steed_plain", True)
        menu.steed_rows = {}
        self.downloads_menu = menu
        self._fill_downloads_menu(menu)

        def refresh():
            if not sip.isdeleted(menu):
                self._fill_downloads_menu(menu)

        self.download_manager.changed.connect(refresh)

        def gone(*_):
            try:
                self.download_manager.changed.disconnect(refresh)
            except TypeError:
                pass
            if not sip.isdeleted(menu):
                menu.deleteLater()

        button = self.address_bar.downloads_btn
        corner = button.rect().bottomLeft()
        if (
            not native()
            and button.mapTo(self, button.rect().center()).x() > self.width() // 2
        ):
            # At the toolbar's right end: the popover's right edge on the button's.
            corner = button.rect().bottomRight() - QPoint(WIDTH - 1, 0)
        popup = self._show_html_menu(menu, button.mapToGlobal(corner), trigger=button)
        if popup is None:
            gone()
        elif popup is menu:
            menu.aboutToHide.connect(gone, Qt.ConnectionType.QueuedConnection)
        else:
            popup.finished.connect(gone)

    # The downloads popover lists this many, newest first.
    DOWNLOADS_SHOWN = 5

    def _fill_downloads_menu(self, menu):
        """The popover's rows, updated in place as downloads go on (the open
        popover shows each change)."""
        from pathlib import Path

        from PyQt6.QtGui import QAction, QDesktopServices

        from browser.downloads.download_dialog import reveal_file, size

        manager = self.download_manager
        engine = self.profile_manager.current_profile
        records = [
            (key, record)
            for key, record in reversed(list(manager.records.items()))
            # An incognito window's downloads are its own to list.
            if manager.shown_in(key, engine)
        ][: self.DOWNLOADS_SHOWN]
        rows = menu.steed_rows
        wanted = [key for key, _ in records] or ["empty"]
        if list(rows) != wanted:
            menu.clear()
            rows.clear()
            for key in wanted:
                rows[key] = QAction(menu)
                menu.addAction(rows[key])
            menu.addSeparator()
            every = QAction("All downloads", menu)
            every.setProperty("steed_icon", "download")
            keys = self._keyed_actions["downloads"].shortcut()
            every.setShortcut(keys)
            every.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            every.triggered.connect(lambda: self._open_management("downloads"))
            menu.addAction(every)
        if not records:
            empty = rows["empty"]
            empty.setText("No downloads yet")
            empty.setProperty("steed_header", True)
            empty.setProperty("steed_icon", "download")
            from browser.downloads.download_manager import download_folder

            empty.setProperty("steed_detail", f"Files go to {download_folder()}")
            empty.setEnabled(False)
            return
        for key, record in records:
            action = rows[key]
            share = None
            state = record.state
            running = key in manager.active()
            done = state == "DownloadCompleted"
            there = done and Path(record.path).exists()
            amount = (
                f"{size(record.received)} of {size(record.total)}"
                if record.total > 0
                else f"{size(record.received)} (size unknown)"
            )
            if running:
                share = record.received / record.total if record.total > 0 else -1
                detail = ("Paused · " if record.paused else "") + (
                    f"{round(share * 100)}% · {amount}" if share >= 0 else amount
                )
            elif done:
                detail = size(record.total or record.received) + (
                    "" if there else " · moved or deleted"
                )
            elif state == "DownloadCancelled":
                detail = "Cancelled"
            else:
                detail = "Failed" + (f": {record.error}" if record.error else "")
            action.setText(record.name)
            action.setProperty("steed_icon", "file")
            action.setProperty("steed_detail", detail)
            action.setProperty("steed_progress", share)
            action.setStatusTip(record.path if done else "")

            def reveal(path=record.path):
                reveal_file(path)

            def control(what, key=key):
                return lambda: manager.control(key, what)

            buttons = []
            if running:
                buttons.append(
                    ("play", "Resume", control("resume"), True)
                    if record.paused
                    else ("pause", "Pause", control("pause"), True)
                )
                buttons.append(("close", "Cancel", control("cancel"), True))
            elif there:
                buttons.append(("folder", "Show in folder", reveal, False))
            action.setProperty("steed_buttons", buttons)
            # A click opens the file once it is there; until then, the page.
            try:
                action.triggered.disconnect()
            except TypeError:
                pass
            if there:
                url = manager.file_url(record)
                action.triggered.connect(
                    lambda _=False, url=url: QDesktopServices.openUrl(url)
                )
            else:
                action.triggered.connect(lambda: self._open_management("downloads"))
