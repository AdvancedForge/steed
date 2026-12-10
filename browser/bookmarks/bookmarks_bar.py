"""The bookmarks bar under the toolbar (View → Bookmarks Bar, Ctrl+Shift+B).

Bookmarks in the order you keep them; a folder is one button that opens its
bookmarks. What does not fit goes under » at the end. As in Chrome, a click
opens a bookmark in this tab, a middle-click or Ctrl+click in a tab behind
this one (with Shift, in front), and Shift+click in a new window: on the bar
and in its folders' menus alike.
"""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QMenu, QToolButton, QWidget

MAX_TEXT = 26


def _short(text):
    text = " ".join((text or "").split())
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"


def how_to_open(button, modifiers):
    """Where a click on a bookmark opens it, as in Chrome: "here" (this
    tab), "background" (a new tab behind this one), "tab" (a new tab in
    front) or "window" (a new window)."""
    control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
    shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
    if button == Qt.MouseButton.MiddleButton or control:
        return "tab" if shift else "background"
    return "window" if shift else "here"


class BookmarkMenu(QMenu):
    """A folder's bookmarks. A menu chooses an item on any button's release
    (a middle-click loaded BBC News over the page: everyday review, round
    10), so it remembers which button did."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.button = Qt.MouseButton.LeftButton
        self.modifiers = Qt.KeyboardModifier.NoModifier

    def mouseReleaseEvent(self, event):
        self.button, self.modifiers = event.button(), event.modifiers()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        # Enter chooses as a click does.
        self.button, self.modifiers = Qt.MouseButton.LeftButton, event.modifiers()
        super().keyPressEvent(event)

    def add_bookmark(self, title, url, opened):
        """An item opening url as its click asks (opened: url, how)."""
        action = QAction(_short(title), self)
        action.setToolTip(url)
        action.triggered.connect(
            lambda _=False: opened.emit(url, how_to_open(self.button, self.modifiers))
        )
        self.addAction(action)
        return action


def items_of(bookmarks):
    """[("link", title, url)] and [("folder", name, [(title, url)])], in order:
    a folder stands where its first bookmark is."""
    items, folders = [], {}
    for bookmark in bookmarks:
        url = bookmark.get("url") or ""
        title = bookmark.get("title") or url
        folder = (bookmark.get("folder") or "").strip()
        if not url:
            continue
        if not folder:
            items.append(("link", title, url))
        elif folder in folders:
            folders[folder][2].append((title, url))
        else:
            folders[folder] = ("folder", folder, [(title, url)])
            items.append(folders[folder])
    return items


class LinkButton(QToolButton):
    """A bookmark: click opens here, middle-click or Ctrl+click in a tab
    behind this one, Shift+click in a new window (how_to_open)."""

    def __init__(self, title, url, bar):
        super().__init__(bar)
        self.url, self.bar = url, bar
        self.setText(_short(title))
        self.setToolTip(f"{title}\n{url}")
        self.setAutoRaise(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.modifiers = None  # Those of the click being released.
        self.clicked.connect(self._clicked)

    def _clicked(self):
        modifiers = self.modifiers
        if modifiers is None:  # The keyboard pressed it.
            modifiers = QApplication.keyboardModifiers()
        self.bar.opened.emit(
            self.url, how_to_open(Qt.MouseButton.LeftButton, modifiers)
        )

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.bar.opened.emit(
                self.url, how_to_open(event.button(), event.modifiers())
            )
            return
        self.modifiers = event.modifiers()
        try:
            super().mouseReleaseEvent(event)
        finally:
            self.modifiers = None


class BookmarksBar(QWidget):
    opened = pyqtSignal(str, str)  # url, how (how_to_open)
    import_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BookmarksBar")
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(8, 0, 8, 4)
        self.row.setSpacing(2)
        self.buttons = []
        self.more = QToolButton(self)
        self.more.setText("»")
        self.more.setToolTip("More bookmarks")
        self.more.setAutoRaise(True)
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_menu = BookmarkMenu(self.more)
        self.more.setMenu(self.more_menu)
        self.empty = QToolButton(self)
        self.empty.setEnabled(False)
        self.empty.setAutoRaise(True)
        # Empty, as in Chrome: where bookmarks come from, and a way to bring
        # yours from another browser.
        self.import_button = QToolButton(self)
        self.import_button.setText("Import bookmarks…")
        self.import_button.setAutoRaise(True)
        self.import_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_button.clicked.connect(self.import_requested.emit)
        self.on_new_tab_only = False
        self.can_import = True  # Not in incognito: nothing is imported there.
        self.keys = {}
        self.show_keys({})
        self.items = []

    def show_keys(self, keys):
        """The empty bar says, in a few words, how to bookmark a page (with
        the shortcut Bookmark This Page has now); the rest is its tooltip.
        A whole sentence there read as a wordy help line (ai review, r11)."""
        from browser.menus.shortcuts import with_keys

        self.keys = dict(keys)
        key = keys.get("bookmark", "")
        self.empty.setText(
            f"Press {key} to bookmark a page"
            if key
            else "Bookmark a page with the star in the address bar"
        )
        tip = "Bookmarks you add appear here."
        if self.on_new_tab_only:
            # Shown on New Tab only (not yet chosen): how to keep it.
            tip += (
                " "
                + with_keys("View → Bookmarks bar", keys.get("bookmarks_bar", ""))
                + " shows the bar on every page."
            )
        self.empty.setToolTip(tip)

    def set_new_tab_only(self, only):
        if only != self.on_new_tab_only:
            self.on_new_tab_only = only
            self.show_keys(self.keys)

    def set_bookmarks(self, bookmarks):
        self.items = items_of(bookmarks)
        for button in self.buttons:
            button.deleteLater()
        self.buttons = []
        while self.row.count():
            self.row.takeAt(0)
        for kind, title, value in self.items:
            if kind == "link":
                button = LinkButton(title, value, self)
            else:
                button = QToolButton(self)
                button.setText(_short(title) + " ▾")
                button.setAutoRaise(True)
                button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                button.setMenu(self._menu(value, button))
            self.buttons.append(button)
            self.row.addWidget(button)
        self.row.addWidget(self.empty)
        self.row.addWidget(self.import_button)
        self.row.addStretch(1)
        self.row.addWidget(self.more)
        self.empty.setVisible(not self.items)
        self.import_button.setVisible(not self.items and self.can_import)
        self._fit()

    def _menu(self, links, parent):
        menu = BookmarkMenu(parent)
        for title, url in links:
            menu.add_bookmark(title, url, self.opened)
        return menu

    def _fit(self):
        """Show the buttons that fit; the rest go under »."""
        room = self.width() - 40
        used, hidden = 0, []
        for button, item in zip(self.buttons, self.items, strict=True):
            width = button.sizeHint().width() + self.row.spacing()
            fits = used + width <= room and not hidden
            button.setVisible(fits)
            if fits:
                used += width
            else:
                hidden.append(item)
        self.more_menu.clear()
        for kind, title, value in hidden:
            if kind == "link":
                self.more_menu.add_bookmark(title, value, self.opened)
            else:
                sub = self._menu(value, self.more_menu)
                sub.setTitle(_short(title))
                self.more_menu.addMenu(sub)
        self.more.setVisible(bool(hidden))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()
