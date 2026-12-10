"""Profile-scoped bookmark search, folders, editing and portable HTML files."""

from pathlib import Path

from PyQt6.QtCore import QIODevice, QSaveFile, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QComboBox,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from browser.bookmarks.bookmark_format import MAX_BOOKMARK_HTML_BYTES
from browser.i18n import N_, fill, tr, trn
from browser.incognito import is_private
from browser.surfaces.html_dialog import HtmlSettingsDialog, needs_rows, needs_selection
from browser.surfaces.prompts import MessageBox as QMessageBox

# Nested folders are kept as one name, each level joined by this (as imports
# from other browsers write them: "Work / Research").
FOLDER_STEP = " / "
# Where the bookmarks in no folder are, by Chrome's name for them.
OTHER = N_("Other bookmarks")


def profile_identity(pages, profile):
    return None if is_private(profile) else pages.profile_key(profile, create=True)


def check_profile(pages, profile, identity):
    if not is_private(profile) and pages.profile_key(profile) != identity:
        raise ValueError(
            "The profile changed or was recreated. Reopen Bookmarks in the current profile."
        )


# The star's popover (design review): this wide, glass, under the star; it
# fits its height to what it holds (HtmlDialogHost._fit), at most this.
BUBBLE_SIZE = (280, 360)


class BookmarkDialog(HtmlSettingsDialog):
    # A small bubble (under the star for Ctrl+D), as in Chrome, not a big
    # dialog over the page and the agent sidebar.
    popup_size = (420, 440)
    popup_compact = True

    def __init__(
        self,
        pages,
        profile,
        parent=None,
        url="",
        title="",
        *,
        identity=None,
        folder="",
        bubble=False,
        added=False,
    ):
        super().__init__(parent)
        self.pages, self.profile, self.identity = pages, profile, identity
        self.profile_identity = profile_identity(pages, profile)
        # The star's popover: the page is already saved (added: just now, as
        # the star's click does in Chrome and Firefox); its name and folder,
        # then Done or Remove. The address is the page's.
        self.bubble = bubble and bool(identity)
        self.removed = False
        if self.bubble:
            self.popup_size = BUBBLE_SIZE
            self.popup_popover = True
            # Sentence case, as its labels and Chrome's bubble.
            self.setWindowTitle(tr("Bookmark added") if added else tr("Edit bookmark"))
        else:
            self.setWindowTitle(
                tr("Edit bookmark") if identity else tr("Save bookmark")
            )
        self.resize(540, 220)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.title, self.url = QLineEdit(title), QLineEdit(url)
        self.title.setMaxLength(200)
        self.url.setPlaceholderText("https://example.org")
        self.folder = QComboBox()
        self.folder.setEditable(True)
        self.folder.addItem("")
        self.folder.addItems(
            sorted(
                {b.get("folder", "") for b in pages.state(profile)["bookmarks"]} - {""}
            )
        )
        self.folder.setCurrentText(folder)
        self.folder.lineEdit().setMaxLength(200)
        self.folder.lineEdit().setPlaceholderText(tr("Folder (optional)"))
        self.folder.setToolTip(tr("Choose a folder, or type a name for a new one"))
        form.addRow(tr("Name"), self.title)
        if not self.bubble:
            form.addRow(tr("Address"), self.url)
        form.addRow(tr("Folder"), self.folder)
        layout.addLayout(form)
        if self.bubble:
            buttons = QDialogButtonBox()
            remove = buttons.addButton(
                tr("Remove"), QDialogButtonBox.ButtonRole.DestructiveRole
            )
            remove.clicked.connect(self.remove)
            done = buttons.addButton(tr("Done"), QDialogButtonBox.ButtonRole.AcceptRole)
            done.setDefault(True)
            done.setProperty("primary", True)
        else:
            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Save
                | QDialogButtonBox.StandardButton.Cancel
            )
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def remove(self):
        """The popover's Remove: the bookmark goes (the star empties)."""
        try:
            check_profile(self.pages, self.profile, self.profile_identity)
            self.pages.remove_bookmark(self.profile, self.identity)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Could not remove bookmark"), str(error))
            return
        self.removed = True
        self.accept()

    def save(self):
        try:
            check_profile(self.pages, self.profile, self.profile_identity)
            if self.identity:
                self.pages.update_bookmark(
                    self.profile,
                    self.identity,
                    self.url.text(),
                    self.title.text(),
                    self.folder.currentText(),
                )
            else:
                self.pages.add_bookmark(
                    self.profile,
                    self.url.text(),
                    self.title.text(),
                    folder=self.folder.currentText(),
                )
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Could not save bookmark"), str(error))
            return
        self.accept()


class BookmarkList(QListWidget):
    """The manager's bookmarks. A middle-click opens one in a tab behind
    this one (with Shift, in front), as in Chrome's bookmark manager; in
    Steed's page Ctrl+click does too, and Shift+Enter or Shift+double-click
    opens it in a new window (dialog.js sends them as "open")."""

    open_as = pyqtSignal(object, str)  # item, how (bookmarks_bar.how_to_open)

    def mouseReleaseEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.MiddleButton and item is not None:
            from browser.bookmarks.bookmarks_bar import how_to_open

            self.setCurrentItem(item)
            self.open_as.emit(item, how_to_open(event.button(), event.modifiers()))
            return
        super().mouseReleaseEvent(event)


class FolderTree(QTreeWidget):
    """The manager's folders, as in Chrome's: All bookmarks, each folder (a
    folder inside another under it), then Other bookmarks (in no folder, as
    Chrome calls them). A bookmark dragged from
    the list and dropped on one moves into it (received)."""

    received = pyqtSignal(object, object)  # folder item, bookmark item

    def folder(self, item=None):
        """The folder of item (the current one): None for All bookmarks, ""
        for Other bookmarks, else its name."""
        item = item if item is not None else self.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None


def in_folder(bookmark, folder):
    """Whether bookmark is in folder or a folder inside it (None: any)."""
    if folder is None:
        return True
    own = bookmark.get("folder", "")
    return own == folder or bool(folder) and own.startswith(folder + FOLDER_STEP)


class BookmarksDialog(HtmlSettingsDialog):
    def __init__(
        self, pages, profile, parent=None, *, open_url=None, close_on_open=True
    ):
        super().__init__(parent)
        self.pages, self.profile = pages, profile
        self.open_url = open_url
        self.close_on_open = close_on_open
        self.profile_identity = profile_identity(pages, profile)
        self.setWindowTitle(tr("Bookmarks"))
        self.resize(820, 520)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search names, addresses and folders"))
        self.search.setAccessibleName(tr("Search bookmarks"))
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip(tr("Press Enter to open the first matching bookmark."))
        layout.addWidget(self.search)
        self.search.setFocus()  # Opening Bookmarks lands here.
        # Folders on the left, their bookmarks with their sites' icons on the
        # right, as in Chrome's manager (a flat list with an "All folders"
        # box: everyday review, round 12).
        panes = QWidget()
        panes.setProperty("role", "panes")
        beside = QHBoxLayout(panes)
        beside.setContentsMargins(0, 0, 0, 0)
        self.folders = FolderTree()
        self.folders.setHeaderLabels([tr("Folders")])
        self.folders.setAccessibleName(tr("Bookmark folders"))
        self.folders.setToolTip(tr("Drag a bookmark onto a folder to move it there."))
        self.folders.received.connect(self._dropped)
        beside.addWidget(self.folders, 1)
        self.items = BookmarkList()
        self.items.setProperty("row_icons", True)
        self.items.setProperty("drags", True)
        self.site_icons = {}
        self.items.setProperty("empty_title", tr("No bookmarks yet"))
        self.items.setProperty("empty", tr("Press Ctrl+D on a page to keep it here."))
        self.items.setProperty("empty_icon", "bookmarks")
        self.items.setProperty("empty_action", tr("Import bookmarks…"))
        self.items.empty_action = self.import_any
        self.items.open_as.connect(
            lambda item, how: self.open_url is not None and self.open_selected(how=how)
        )
        self.items.itemDoubleClicked.connect(
            lambda _: self.open_selected() if self.open_url else self.edit()
        )
        self.items.setToolTip(
            tr(
                "Use the arrow keys to select a bookmark, then Enter to open. "
                "Middle-click or Ctrl+click opens one in a new tab. Drag one onto "
                "a folder to move it. Right-click one for more."
            )
        )
        self.items.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.items.customContextMenuRequested.connect(self.row_menu)
        for key in ("Return", "Enter"):
            shortcut = QShortcut(QKeySequence(key), self.items)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.setEnabled(self.open_url is not None)
            shortcut.activated.connect(self.open_selected)
        beside.addWidget(self.items, 3)
        layout.addWidget(panes)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        chosen, whole = [], []
        for label, callback in (
            (N_("Open"), self.open_selected),
            (N_("Add…"), self.add),
            (N_("Edit…"), self.edit),
            (N_("Remove"), self.remove),
            (N_("Import…"), self.import_any),
            (N_("Export HTML…"), self.export_html),
        ):
            button = QPushButton(tr(label))
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            if label in ("Open", "Edit…", "Remove"):
                chosen.append(button)
            elif label == "Export HTML…":
                whole.append(button)
            row.addWidget(button)
        layout.addLayout(row)
        open_button, *edits = chosen
        needs_selection(self.items, edits)
        needs_selection(
            self.items, [open_button], also=lambda: self.open_url is not None
        )
        needs_rows(self.items, whole)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close = buttons.button(QDialogButtonBox.StandardButton.Close)
        close.setAutoDefault(False)
        close.setText(tr("Close"))  # Steed's word, as its other Close buttons.
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.search.textChanged.connect(self.filter_items)
        self.search.returnPressed.connect(self.open_first_match)
        self.folders.currentItemChanged.connect(lambda *_: self.filter_items())
        pages.changed.connect(self._changed)
        self.refresh()

    def _changed(self, profile):
        if profile == self.profile:
            self.refresh()

    def refresh(self):
        try:
            check_profile(self.pages, self.profile, self.profile_identity)
            self.bookmarks = self.pages.state(self.profile)["bookmarks"]
        except (OSError, ValueError):
            self.bookmarks = []
            self.items.clear()
            self.status.setText(
                tr("Profile unavailable; reopen Bookmarks in the current profile.")
            )
            return
        self.fill_folders()
        self.filter_items()

    def fill_folders(self):
        """All bookmarks, each folder under the one it is in, then Other bookmarks,
        each with how many bookmarks it holds; the folder chosen and those
        opened stay so."""
        tree = self.folders
        chosen = tree.folder()
        opened, seen = set(), {None}
        stack = [tree.invisibleRootItem()]
        while stack:
            parent = stack.pop()
            for i in range(parent.childCount()):
                item = parent.child(i)
                seen.add(tree.folder(item))
                if item.isExpanded():
                    opened.add(tree.folder(item))
                stack.append(item)
        names = sorted(
            {b.get("folder", "") for b in self.bookmarks} - {""}, key=str.casefold
        )
        tree.blockSignals(True)
        tree.clear()

        def count(folder):
            return sum(in_folder(b, folder) for b in self.bookmarks)

        def entry(parent, label, folder):
            item = QTreeWidgetItem(parent, [f"{label} ({count(folder)})"])
            item.setData(0, Qt.ItemDataRole.UserRole, folder)
            return item

        root = entry(tree, tr("All bookmarks"), None)
        made = {}
        for name in names:
            parts = name.split(FOLDER_STEP)
            for depth in range(len(parts)):
                path = FOLDER_STEP.join(parts[: depth + 1])
                if path not in made:
                    parent = made.get(FOLDER_STEP.join(parts[:depth]), root)
                    made[path] = entry(parent, parts[depth], path)
        # Those in no folder, by Chrome's name for them ("Unfiled": design
        # review).
        unfiled = entry(root, tr(OTHER), "")
        root.setExpanded(True)
        for path, item in made.items():
            # Folders opened before stay open; new ones show their folders.
            item.setExpanded(path in opened or path not in seen)
        current = (
            root
            if chosen is None
            else unfiled
            if chosen == ""
            else made.get(chosen, root)
        )
        tree.setCurrentItem(current)
        tree.blockSignals(False)

    def select_folder(self, folder):
        """Show folder (None: all bookmarks, "": Other bookmarks)."""
        stack = [self.folders.invisibleRootItem()]
        while stack:
            parent = stack.pop()
            for i in range(parent.childCount()):
                item = parent.child(i)
                if self.folders.folder(item) == folder:
                    self.folders.setCurrentItem(item)
                    return True
                stack.append(item)
        return False

    def filter_items(self):
        previous = self.items.currentItem()
        identity = previous.data(Qt.ItemDataRole.UserRole) if previous else None
        self.items.clear()
        query, folder = self.search.text().casefold().strip(), self.folders.folder()
        for bookmark in self.bookmarks:
            # Two lines: the name, then the address and its folder.
            label = bookmark["title"] + "\n" + bookmark["url"]
            if bookmark.get("folder"):
                label += "  ·  " + bookmark["folder"]
            if not in_folder(bookmark, folder) or (
                query and query not in label.casefold()
            ):
                continue
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, bookmark["id"])
            item.setIcon(self.site_icon(bookmark["url"]))
            self.items.addItem(item)
            if bookmark["id"] == identity:
                self.items.setCurrentItem(item)
        self.status.setText(
            fill(
                trn(
                    "{shown} of {n} bookmark",
                    "{shown} of {n} bookmarks",
                    len(self.bookmarks),
                ),
                shown=self.items.count(),
                n=len(self.bookmarks),
            )
            if self.profile == "global"
            else fill(
                trn(
                    "{shown} of {n} bookmark in this profile",
                    "{shown} of {n} bookmarks in this profile",
                    len(self.bookmarks),
                ),
                shown=self.items.count(),
                n=len(self.bookmarks),
            )
        )

    def site_icon(self, url):
        """The icon the site showed in a tab (kept for New Tab's top sites),
        else a quiet globe, as in Chrome's manager."""
        from browser.newtab.start_pages import site_host
        from browser.surfaces.management_pages import globe_icon, png_icon

        site = site_host(url)
        if site not in self.site_icons:
            data = ""
            try:
                data = self.pages.icons(self.profile).get(site, "")
            except (AttributeError, OSError, ValueError):
                pass
            icon = png_icon(data)
            self.site_icons[site] = globe_icon() if icon.isNull() else icon
        return self.site_icons[site]

    def _dropped(self, folder_item, bookmark_item):
        """A bookmark dragged onto a folder: it moves there."""
        if bookmark_item.listWidget() is not self.items:
            return
        folder = self.folders.folder(folder_item)
        if folder is None:
            return  # All bookmarks: it is already there.
        self.move_to(bookmark_item.data(Qt.ItemDataRole.UserRole), folder)

    def move_to(self, identity, folder):
        """Move the bookmark identity into folder ("": Other bookmarks)."""
        bookmark = next((b for b in self.bookmarks if b["id"] == identity), None)
        if bookmark is None or bookmark.get("folder", "") == folder:
            return
        try:
            check_profile(self.pages, self.profile, self.profile_identity)
            self.pages.update_bookmark(
                self.profile, identity, bookmark["url"], bookmark["title"], folder
            )
        except (OSError, ValueError) as error:
            self.status.setText(
                fill(tr("Could not move the bookmark: {error}"), error=error)
            )
            return
        self.refresh()
        self.status.setText(
            fill(
                tr("Moved “{bookmark}” to {folder}."),
                bookmark=bookmark["title"],
                folder=folder or tr(OTHER),
            )
        )

    def row_menu(self, pos=None):
        """Right-click on a bookmark: open, edit, copy or remove it."""
        bookmark = self.selected()
        if bookmark is None:
            return
        from PyQt6.QtGui import QCursor
        from PyQt6.QtWidgets import QApplication, QMenu

        menu = QMenu(self)
        if self.open_url is not None:
            menu.addAction(tr("Open"), self.open_selected)
            menu.addAction(
                tr("Open in new tab"), lambda: self.open_selected(how="background")
            )
            menu.addAction(
                tr("Open in new window"), lambda: self.open_selected(how="window")
            )
        menu.addAction(tr("Edit…"), self.edit)
        # Moving without dragging: the folders, as in the tree.
        move = menu.addMenu(tr("Move to folder"))
        targets = sorted(
            {b.get("folder", "") for b in self.bookmarks} - {""}, key=str.casefold
        )
        for target in [*targets, ""]:
            action = move.addAction(
                target or tr(OTHER),
                lambda target=target: self.move_to(bookmark["id"], target),
            )
            action.setEnabled(target != bookmark.get("folder", ""))
        menu.addAction(
            tr("Copy address"),
            lambda: QApplication.clipboard().setText(bookmark["url"]),
        )
        menu.addSeparator()
        menu.addAction(tr("Remove"), self.remove)
        from browser.surfaces.html_menu import show_context_menu

        self.menu = menu
        show_context_menu(
            menu,
            self,
            self.items.viewport().mapToGlobal(pos)
            if pos is not None
            else QCursor.pos(),
        )

    def selected(self):
        item = self.items.currentItem()
        identity = item.data(Qt.ItemDataRole.UserRole) if item else None
        return next((b for b in self.bookmarks if b["id"] == identity), None)

    def add(self):
        folder = self.folders.folder() or ""
        BookmarkDialog(self.pages, self.profile, self, folder=folder).exec()
        self.refresh()

    def edit(self):
        item = self.selected()
        if item:
            BookmarkDialog(
                self.pages,
                self.profile,
                self,
                item["url"],
                item["title"],
                identity=item["id"],
                folder=item.get("folder", ""),
            ).exec()
            self.refresh()

    def open_first_match(self):
        if self.items.count():
            self.items.setCurrentRow(0)
            self.open_selected()

    def open_selected(self, new_tab=False, how=None):
        """Open the chosen bookmark: here, or as how asks ("background",
        "tab" or "window", as bookmarks_bar.how_to_open says)."""
        item = self.selected()
        if item is None or self.open_url is None:
            return
        how = how or ("tab" if new_tab else "here")
        try:
            check_profile(self.pages, self.profile, self.profile_identity)
            if how == "here":
                self.open_url(item["url"])
            else:
                self.open_url(item["url"], new_tab=True, how=how)
        except (OSError, ValueError):
            self.status.setText(
                tr(
                    "Could not open this bookmark; reopen Bookmarks in the current profile."
                )
            )
            return
        # Opened behind it, the list stays to open more.
        if self.close_on_open and how != "background":
            self.accept()

    def remove(self):
        item = self.selected()
        if item:
            try:
                check_profile(self.pages, self.profile, self.profile_identity)
                self.pages.remove_bookmark(self.profile, item["id"])
            except (OSError, ValueError) as error:
                self.status.setText(
                    fill(tr("Could not remove bookmark: {error}"), error=error)
                )

    def import_any(self):
        """Import…: the full importer, the one Settings → General → Import
        from another browser opens (bookmarks from Chrome, Firefox and the
        like on this computer, or a bookmarks file from any browser). Without
        a window to open it in, a bookmarks HTML file."""
        window = self.presentation_owner()
        if window is not None and hasattr(window, "_open_import"):
            window._open_import()
        else:
            self.import_html()

    def import_html(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, tr("Import bookmarks"), "", "Bookmark HTML (*.html *.htm)"
        )
        if not filename:
            return
        try:
            check_profile(self.pages, self.profile, self.profile_identity)
            with Path(filename).open("rb") as source:
                result = self.pages.import_bookmarks(
                    self.profile, source.read(MAX_BOOKMARK_HTML_BYTES + 1)
                )
        except (OSError, ValueError) as error:
            self.status.setText(
                fill(
                    tr("Import failed; existing bookmarks were kept. {error}"),
                    error=error,
                )
            )
            return
        self.status.setText(
            fill(
                tr(
                    "Imported {added} bookmarks; kept {duplicates} existing/duplicate "
                    "links; skipped {skipped} invalid links."
                ),
                added=result["added"],
                duplicates=result["duplicates"],
                skipped=result["skipped"],
            )
        )
        window = self.presentation_owner()
        if window is not None and hasattr(window, "bookmarks_imported"):
            window.bookmarks_imported(result["added"])

    def export_html(self):
        filename, _ = QFileDialog.getSaveFileName(
            self,
            tr("Export all profile bookmarks"),
            "steed-bookmarks.html",
            "Bookmark HTML (*.html)",
        )
        if not filename:
            return
        output = QSaveFile(filename)
        try:
            check_profile(self.pages, self.profile, self.profile_identity)
            content = self.pages.export_bookmarks(self.profile)
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())
            if output.write(content) != len(content) or not output.commit():
                raise OSError(output.errorString())
        except (OSError, ValueError) as error:
            output.cancelWriting()
            self.status.setText(fill(tr("Export failed: {error}"), error=error))
            return
        self.status.setText(
            fill(
                tr("Exported all {count} profile bookmarks."), count=len(self.bookmarks)
            )
        )
