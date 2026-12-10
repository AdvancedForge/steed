"""The window's part for bookmarks: the bookmarks bar, bookmarking pages, and
importing, exporting and syncing."""

from pathlib import Path

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QMenu

from browser.incognito import is_private
from browser.newtab.start_pages import page_name, profile_title
from browser.surfaces.prompts import MessageBox as QMessageBox


class BookmarksPart:
    """Bookmarks, import, export and sync (a part of BrowserWindow)."""

    def show_bookmarks_bar(self, shown):
        """Every window's bookmarks bar, on or off (kept for next time):
        Always Show (Ctrl+Shift+B) on, or off: Never Show."""
        self.set_bookmarks_bar_mode("always" if shown else "never")

    def set_bookmarks_bar_mode(self, mode):
        """When every window's bookmarks bar shows (kept for next time):
        "always", "newtab" (on New Tab only) or "never". Incognito windows
        follow it too."""
        from browser.window.browser_window import BrowserWindow

        if mode not in ("always", "newtab", "never"):
            return
        self.config.set(
            "bookmarks_bar",
            True if mode == "always" else False if mode == "never" else "newtab",
        )
        for window in QApplication.topLevelWidgets():
            if isinstance(window, BrowserWindow) and not window._closing:
                bar = getattr(window, "bookmarks_bar", None)
                if bar is None:
                    continue
                window._check_bookmarks_bar_mode()
                if mode != "newtab":
                    bar.setVisible(mode == "always")
                window._refresh_bookmarks_bar()
                window._fit_bookmarks_bar()

    def _check_bookmarks_bar_mode(self):
        """View → Bookmarks Bar ticks the choice in force."""
        mode = self._bookmarks_bar_mode()
        for action, value in (
            (self.bookmarks_bar_action, "always"),
            (getattr(self, "bookmarks_bar_new_tab_action", None), "newtab"),
            (getattr(self, "bookmarks_bar_never_action", None), "never"),
        ):
            if action is not None:
                action.blockSignals(True)
                action.setChecked(mode == value)
                action.blockSignals(False)

    def _bookmarks_bar_mode(self):
        """always (Always Show), never (Never Show), or newtab: on New Tab
        only, chosen or not chosen yet (as in Chrome and Firefox, so people
        find it: with nothing imported it was simply missing)."""
        chosen = self.config.get("bookmarks_bar", None)
        if chosen is None or chosen == "newtab":
            return "newtab"
        return "always" if chosen is True else "never"

    def _fit_bookmarks_bar(self):
        """On New Tab only (the default): shown while a New Tab is in front."""
        bar = getattr(self, "bookmarks_bar", None)
        if bar is None or self._closing or getattr(self, "app_url", None):
            return
        mode = self._bookmarks_bar_mode()
        bar.set_new_tab_only(mode == "newtab")
        if mode != "newtab" or getattr(self, "_was_fullscreen", False):
            return
        tab = self._current_browser_tab() if self.tabs else None
        compact = getattr(self, "compact", None)
        shown = (
            tab is not None
            and not tab.workspace_name
            and page_name(tab.url()) == "newtab"
            # Compact mode gives the page the whole window.
            and not (compact is not None and compact.active)
        )
        if shown != (not bar.isHidden()):
            bar.setVisible(shown)
            if shown:
                self._refresh_bookmarks_bar()

    def _bookmarks_bar_menu(self):
        menu = QMenu(self)
        menu.addAction("Manage bookmarks…", self._manage_bookmarks)
        menu.addSeparator()
        menu.addActions(
            [
                self.bookmarks_bar_action,
                self.bookmarks_bar_new_tab_action,
                self.bookmarks_bar_never_action,
            ]
        )
        return menu

    def _show_bookmarks_bar_menu(self, position):
        self._show_html_menu(
            self._bookmarks_bar_menu(),
            self.bookmarks_bar.mapToGlobal(position),
            context=True,
        )

    def bookmarks_imported(self, added):
        """After an import brings bookmarks in, the bookmarks bar shows them,
        as in Chrome, unless you have turned it off yourself."""
        if added and self.config.get("bookmarks_bar") is None:
            self.show_bookmarks_bar(True)

    def _style_bookmarks_bar(self):
        """Quiet buttons in the toolbar's own colours, like its other parts."""
        bar = getattr(self, "bookmarks_bar", None)
        colors = getattr(getattr(self, "address_bar", None), "colors", None) or {}
        if bar is None:
            return
        ink = colors.get("ink", "palette(text)")
        hover = colors.get("hover", "palette(midlight)")
        muted = colors.get("muted", "palette(mid)")
        bar.setStyleSheet(
            "#BookmarksBar { background: transparent; }"
            f"#BookmarksBar QToolButton {{ background: transparent; border: none;"
            f" border-radius: 8px; padding: 3px 9px; color: {ink};"
            # At Text size (Settings → View), as the window's other parts.
            f" font-size: {12.5 * colors.get('text_scale', 1.0):g}px; }}"
            f"#BookmarksBar QToolButton:hover {{ background: {hover}; }}"
            # What the empty bar says, readable on the toolbar (glass too).
            f"#BookmarksBar QToolButton:disabled {{ color: {muted}; }}"
            "#BookmarksBar QToolButton::menu-indicator { image: none; width: 0; }"
        )

    def _bookmarks_profile(self):
        """Whose bookmarks the bookmarks bar shows and Ctrl+D saves to: this
        profile's, and in incognito those of the profile it was opened from
        (incognito's own would not be kept)."""
        name = self.profile_manager.current_profile_name
        if not is_private(name):
            return name
        profiles = self.profile_manager.list_profiles()
        back = getattr(self, "_before_incognito", None)
        if back in profiles:
            return back
        return "global" if "global" in profiles else (profiles or [None])[0]

    def _refresh_bookmarks_bar(self):
        self._style_bookmarks_bar()
        bar = getattr(self, "bookmarks_bar", None)
        # Off, that is (not merely in a window that is not shown yet).
        if bar is None or bar.isHidden():
            return
        source = self._bookmarks_profile()
        private = self.profile_manager.is_private()
        bar.can_import = not private
        # Incognito shows the bookmarks of the profile it came from: say whose.
        bar.setToolTip(
            f"{profile_title(source)}'s bookmarks: the profile this "
            + ("incognito" if self.profile_manager.is_search_profile() else "private")
            + " window was opened from"
            if private and source
            else ""
        )
        try:
            bookmarks = (
                self.profile_manager.registry.start_pages.state(source).get(
                    "bookmarks", []
                )
                if source
                else []
            )
        except (OSError, ValueError, KeyError, TypeError):
            bookmarks = []
        bar.set_bookmarks(bookmarks)

    def _open_bookmark(self, url, how="here"):
        """A bookmark opened as its click asks (bookmarks_bar.how_to_open),
        as in Chrome: "here" in this tab, "background" in a tab at the end
        of the strip with this one staying in front, "tab" in a tab in
        front, "window" in a new window."""
        if self._closing:
            return
        if how == "window":
            window = self._open_window(
                self.profile_manager.current_profile_name, states=[]
            )
            if window is not None and window.tabs:
                window._navigate_tab_to_url(window.tabs[0], url)
            return
        if how in ("background", "tab") or not self.tabs:
            current = self.tabs[self.current_tab_index] if self.tabs else None
            self._new_tab(url=url, index=len(self.tabs))
            if how == "background" and current in self.tabs:
                self._switch_tab(self.tabs.index(current))
            return
        self._navigate_tab_to_url(self.tabs[self.current_tab_index], url)

    def _open_import(self):
        from browser.bookmarks.import_dialog import ImportDialog

        if self.profile_manager.is_private():
            QMessageBox.information(
                self, "Import", "Switch to a regular profile to import into it."
            )
            return None
        dialog = ImportDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def import_bookmarks_file(self, path=None):
        """Bookmarks from a file (a browser's HTML export, a Chrome-family
        "Bookmarks" file or Firefox's places.sqlite) into this profile, chosen
        with the file chooser unless given; returns a summary, or None."""
        from browser.bookmarks import browser_import
        from browser.bookmarks.bookmark_format import MAX_BOOKMARK_HTML_BYTES

        if self.profile_manager.is_private():
            QMessageBox.information(
                self, "Import", "Switch to a regular profile to import into it."
            )
            return None
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, "Import a bookmarks file", "", browser_import.BOOKMARK_FILES
            )
            if not path:
                return None
        pages = self.profile_manager.registry.start_pages
        profile = self.profile_manager.current_profile_name
        try:
            entries = browser_import.bookmark_file(Path(path))
            if entries is None:
                with Path(path).open("rb") as source:
                    content = source.read(MAX_BOOKMARK_HTML_BYTES + 1)
                result = pages.import_bookmarks(profile, content)
            else:
                result = pages.import_entries(profile, entries)
        except (OSError, ValueError) as error:
            summary = f"Nothing was imported. {str(error).rstrip('.')}."
        else:
            self.bookmarks_imported(result["added"])
            summary = (
                f"Imported {result['added']} bookmarks"
                + (
                    f"; {result['duplicates']} were already here"
                    if result["duplicates"]
                    else ""
                )
                + (f"; skipped {result['skipped']}" if result["skipped"] else "")
                + "."
            )
        self.status_bar.showMessage(summary, 8000)
        return summary

    def import_from_browser(self, source, *, bookmarks=True, history=True, tabs=True):
        """Bring another browser's data into this profile; returns a summary."""
        from uuid import uuid4

        from browser.bookmarks import browser_import
        from browser.tabs.tab_manager import TabGroup

        data = browser_import.read_source(
            source, bookmarks=bookmarks, history=history, tabs=tabs
        )
        profile = self.profile_manager.current_profile_name
        parts = []
        if bookmarks:
            try:
                result = self.profile_manager.registry.start_pages.import_entries(
                    profile, data["bookmarks"]
                )
                self.bookmarks_imported(result["added"])
                parts.append(
                    f"{result['added']} bookmarks added"
                    + (
                        f", {result['duplicates']} already there"
                        if result["duplicates"]
                        else ""
                    )
                )
            except ValueError as error:
                parts.append(str(error))
        if history and self.history is not None:
            # Oldest first, so the newest pages end up most recent here too.
            for entry in reversed(data["history"]):
                self.history.record(entry["url"], entry["title"])
            parts.append(f"{len(data['history'])} history pages")
        if tabs and data["tabs"]:
            name = f"Open tabs from {source['browser']}"
            try:
                self.tab_manager.save_closed_group(
                    TabGroup(uuid4().hex, name), data["tabs"]
                )
                parts.append(
                    f"{len(data['tabs'])} open tabs saved as “{name}” (Tabs → Saved groups)"
                )
            except ValueError as error:
                parts.append(str(error))
        summary = (
            "Imported: " + "; ".join(parts) + "." if parts else "Nothing was chosen."
        )
        self.status_bar.showMessage(summary, 8000)
        return summary

    def _fill_synced_tabs_menu(self):
        from browser.settings.synced_tabs import fill_menu

        return fill_menu(self, self.synced_tabs_menu)

    def export_settings(self):
        """Tools → Import and sync → Export settings…"""
        from browser.settings.settings_transfer_dialog import ExportSettingsDialog

        if self.profile_manager.is_private():
            QMessageBox.information(
                self, "Export settings", "Switch to a regular profile to export it."
            )
            return None
        return self._present_dialog(ExportSettingsDialog(self), modal=False)

    def import_settings(self, path=None):
        """Tools → Import and sync → Import settings…: a file's changes to tick."""
        from browser.settings.settings_transfer_dialog import FILTER, open_file

        if self.profile_manager.is_private():
            QMessageBox.information(
                self,
                "Import settings",
                "Switch to a regular profile to import into it.",
            )
            return None
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Import settings", "", FILTER)
            if not path:
                return None
        review = open_file(self, path)
        if isinstance(review, str):
            QMessageBox.warning(self, "Import settings", review)
            return None
        self._present_dialog(review, modal=False)
        return review

    def _open_sync(self):
        from browser.settings.sync_dialog import SyncDialog

        dialog = SyncDialog(self.profile_manager.registry.sync, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def _open_search_keywords(self):
        from browser.navigation.search_keywords_dialog import SearchKeywordsDialog

        dialog = SearchKeywordsDialog(
            self.config,
            self,
            # Settings lists them too, and the address bar uses them.
            on_change=self.profile_manager.registry.settings_changed.emit,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def _bookmark_current(self):
        if not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        saved = self._saved_bookmark(tab)
        added = False
        if saved is None:
            # Saved at once, as Chrome's and Firefox's star does: the star
            # fills (and pops), and its popover names it, files it or
            # removes it. Escape keeps it.
            profile = self._bookmarks_profile()
            if profile is None:
                return
            try:
                self.profile_manager.registry.start_pages.add_bookmark(
                    profile, tab.url().toString(), tab.title()
                )
                saved = self._saved_bookmark(tab)
            except (OSError, ValueError):
                saved = None
            if saved is None:
                # An address that can't be kept as it is (a page of Steed's
                # own): the full editor, where it can be changed first.
                from browser.bookmarks.bookmarks_dialog import BookmarkDialog

                self._edit_bookmark(
                    tab.url().toString(),
                    tab.title(),
                    anchor=self._star_anchor(BookmarkDialog.popup_size[0]),
                )
                return
            added = True
            if self.profile_manager.is_private():
                # Incognito keeps none: where it went is worth a word.
                self.status_bar.showMessage(
                    f"Saved to {profile_title(profile)}'s bookmarks.", 3000
                )
        # Already bookmarked (the star is filled): that bookmark, its name and
        # folder as they are, rather than saved again as new.
        self._edit_bookmark(
            saved["url"],
            saved["title"],
            identity=saved["id"],
            folder=saved.get("folder", ""),
            anchor=self._star_anchor(),
            bubble=True,
            added=added,
        )

    def _star_anchor(self, width=None):
        """Where the bookmark bubble opens: under the address bar's star, its
        right edge with the star's, as Chrome's does; None with the address
        bar hidden (full screen, compact mode), so it opens over the page."""
        from browser.bookmarks.bookmarks_dialog import BUBBLE_SIZE

        field = getattr(self.address_bar, "address_input", None)
        if field is None or not field.isVisible():
            return None
        corner = field.mapToGlobal(QPoint(field.width(), field.height()))
        return QPoint(corner.x() - (width or BUBBLE_SIZE[0]), corner.y() + 6)

    def _saved_bookmark(self, tab):
        """The bookmark the star shows for a tab (its address, or the one it
        was asked for before the site redirected), or None."""
        from browser.navigation.address_bar import bookmarked_address

        source = self._bookmarks_profile()
        try:
            bookmarks = (
                self.profile_manager.registry.start_pages.state(source)["bookmarks"]
                if source
                else []
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None
        address = bookmarked_address(
            [bookmark["url"] for bookmark in bookmarks],
            tab.url().toString(),
            self._asked_address(tab, tab.url()),
        )
        return next((b for b in bookmarks if address and b["url"] == address), None)

    def _edit_bookmark(
        self,
        url="",
        title="",
        *,
        identity=None,
        folder="",
        anchor=None,
        bubble=False,
        added=False,
    ):
        from browser.bookmarks.bookmarks_dialog import BookmarkDialog

        # In incognito, to the profile it came from (its bookmarks bar shows
        # them): incognito's own are never kept. Firefox keeps bookmarks made
        # in private windows too.
        profile = self._bookmarks_profile()
        if profile is None:
            return
        dialog = BookmarkDialog(
            self.profile_manager.registry.start_pages,
            profile,
            self,
            url,
            title,
            identity=identity,
            folder=folder,
            bubble=bubble,
            added=added,
        )
        dialog.popup_anchor = anchor
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.bubble:
            return  # The star says it (it fills, or empties on Remove).
        if accepted and not self._closing:
            # Saved: the star fills (bookmarks changed) and this says so.
            where = (
                f"{profile_title(profile)}'s bookmarks"
                if self.profile_manager.is_private()
                else "your bookmarks"
            )
            # Brief (it stayed too long: AI review, round 9); a click
            # anywhere takes it away sooner.
            self.status_bar.showMessage(f"Saved to {where}.", 2000)

    def _manage_bookmarks(self):
        return self._open_management("bookmarks")
