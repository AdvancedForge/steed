"""Address bar widget."""

from PyQt6 import sip
from PyQt6.QtCore import (
    QEvent,
    QModelIndex,
    QPointF,
    QRect,
    QSize,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QIcon, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (
    QCompleter,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QWidget,
)

from browser.history.browsing_history import HistoryEntry
from browser.i18n import N_, fill, tr
from browser.look.chrome_style import (
    avatar,
    chrome_colors,
    icon,
    mix,
    popup_stylesheet,
    toolbar_stylesheet,
)
from browser.look.layout_preferences import TOOLBAR_ORDER, clean_toolbar_order
from browser.menus.shortcuts import with_keys

TITLE_ROLE = Qt.ItemDataRole.UserRole + 1
KIND_ROLE = Qt.ItemDataRole.UserRole + 2
KEY_ROLE = Qt.ItemDataRole.UserRole + 3
KIND_ICONS = {
    "ask": "go",
    "search": "search",
    "suggest": "search",
    "go": "go",
    "tab": "tab",
    "bookmark": "star",
    "history": "history",
}
# Shown as an empty box (the address New Tab has; browser.newtab.start_pages.NEW_TAB).
NEW_TAB_ADDRESS = "steed:newtab"
LIMITS = {"suggest": 4, "tab": 3, "bookmark": 4, "history": 8}
MAX_SUGGESTIONS = 10


def ask_rows(text, agents):
    """What "@…" offers: [(token, name, question)] for the assistant named
    right after "@" ("@codex …"), else for each of them; with none set up,
    one row for your assistant."""
    body = text[1:]
    lower = body.lower()
    named = [
        (token, name)
        for token, name in agents
        if lower == token or lower.startswith(token + " ")
    ]
    if named:
        token, name = named[0]
        return [(token, name, body[len(token) :].strip())]
    if not agents:
        return [("", "your assistant", body.strip())]
    return [(token, name, body.strip()) for token, name in agents]


def agent_token(name):
    """How you name an assistant after "@": its first word, in lower case."""
    word = "".join(c for c in (name.split() or [""])[0] if c.isalnum())
    return word.lower()


def looks_like_address(text):
    from browser.navigation.navigation_service import TYPED_SCHEMES

    text = text.strip()
    if text.lower().startswith(TYPED_SCHEMES):
        return True  # data:text/html,<h1>Hi there</h1>, spaces and all.
    if not text or " " in text:
        return False
    if "://" in text or text.startswith(("steed:", "about:", "localhost")):
        return True
    host = text.split("/", 1)[0]
    return "." in host and not host.startswith(".") and not host.endswith(".")


def site_of(url):
    """The site of a web address without "www." ("" for other addresses)."""
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    return parts.hostname.lower().removeprefix("www.")


def matches(words, *fields):
    haystack = " ".join(fields).lower()
    return all(word in haystack for word in words)


BUTTON_ICONS = {
    "back": "back",
    "forward": "forward",
    "reload": "reload",
    "home": "home",
    "passwords": "key",
    "extensions": "puzzle",
    "menu": "menu",
}

# The media button's text at most (pixels): the start of the title. It took
# a big part of the toolbar at 120 (everyday review, r11).
MEDIA_TEXT_WIDTH = 100
# The downloads button's icon (pixels): the same in every state (a ring
# round it for progress, a tick when done), so the button never changes size
# and the toolbar never moves under the pointer ("↓ 40%", "↓ Done" and then
# an icon alone did: everyday review, round 12).
DOWNLOAD_ICON = 22
# The bookmark star's pop when a page is bookmarked (milliseconds).
STAR_POP_MS = 200


def download_icon(ink, accent, progress=None, done=False, size=DOWNLOAD_ICON):
    """The downloads icon; with progress (0-1, or -1 when unknown) a ring
    round it fills as a download goes on, as in Chrome; done: a tick."""
    from PyQt6.QtCore import QByteArray, QRectF
    from PyQt6.QtGui import QPainter, QPen, QPixmap
    from PyQt6.QtSvg import QSvgRenderer

    from browser.look.chrome_style import ICONS

    result = QIcon()
    glyph = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{ink}" stroke-width="2.2" stroke-linecap="round" '
        f'stroke-linejoin="round">{ICONS["download"]}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(glyph.encode()))
    for scale in (1, 2):
        pixmap = QPixmap(QSize(size * scale, size * scale))
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        inset = size * 0.2
        renderer.render(
            painter, QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
        )
        ring = QRectF(1.2, 1.2, size - 2.4, size - 2.4)
        if progress is not None:
            track = QColor(ink)
            track.setAlphaF(0.22)
            painter.setPen(QPen(track, 1.8))
            painter.drawEllipse(ring)
            painter.setPen(QPen(QColor(accent), 1.8, cap=Qt.PenCapStyle.RoundCap))
            # Unknown size: a quarter of the ring.
            share = 0.25 if progress < 0 else max(0.03, min(1.0, progress))
            painter.drawArc(ring, 90 * 16, -round(share * 360 * 16))
        elif done:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(accent))
            badge = size * 0.42
            painter.drawEllipse(QRectF(size - badge, size - badge, badge, badge))
            painter.setPen(QPen(QColor("#ffffff"), 1.4, cap=Qt.PenCapStyle.RoundCap))
            x, y = size - badge, size - badge
            painter.drawPolyline(
                *(
                    QPointF(x + badge * a, y + badge * b)
                    for a, b in ((0.27, 0.52), (0.44, 0.69), (0.74, 0.34))
                )
            )
        painter.end()
        result.addPixmap(pixmap)
    return result


# The key button says what it is: it was taken for agent permissions.
PASSWORDS_TIP = N_("Passwords: fill, copy or save a login for this site")

# Spacing per density; the address input always keeps its width.
DENSITY_METRICS = {
    "compact": {"margin": 3, "spacing": 2},
    "comfortable": {"margin": 6, "spacing": 4},
    "airy": {"margin": 9, "spacing": 6},
}


class HistoryCompleter(QCompleter):
    """Display titles and URLs, but always complete to a URL."""

    def pathFromIndex(self, index):
        return index.data(Qt.ItemDataRole.UserRole) or ""


class SuggestionDelegate(QStyledItemDelegate):
    """Two-line history suggestions: page title above its address."""

    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar

    def sizeHint(self, option, index):
        height = option.fontMetrics.height()
        return QSize(option.rect.width(), height * 2 + 14)

    def paint(self, painter, option, index):
        colors = self.bar.colors
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors["hover"]))
            painter.drawRoundedRect(option.rect.adjusted(2, 1, -2, -1), 8, 8)
        metrics = option.fontMetrics
        line = metrics.height()
        left = option.rect.left() + 34
        width = option.rect.width() - 44
        kind = index.data(KIND_ROLE) or "history"
        icon(KIND_ICONS.get(kind, "history"), colors["muted"], 16).paint(
            painter,
            QRect(option.rect.left() + 10, option.rect.top() + line - 1, 16, 16),
        )
        title = index.data(TITLE_ROLE) or index.data(Qt.ItemDataRole.UserRole) or ""
        url = index.data(Qt.ItemDataRole.UserRole) or ""
        if kind == "tab":
            url = fill(tr("Switch to tab · {address}"), address=url)
        elif kind in ("search", "go", "suggest", "ask"):
            url = index.data(Qt.ItemDataRole.ToolTipRole) or ""
        painter.setPen(QColor(colors["ink"]))
        painter.drawText(
            QRect(left, option.rect.top() + 6, width, line),
            Qt.AlignmentFlag.AlignVCenter,
            metrics.elidedText(title, Qt.TextElideMode.ElideRight, width),
        )
        painter.setPen(QColor(colors["accent"]))
        painter.drawText(
            QRect(left, option.rect.top() + 6 + line, width, line),
            Qt.AlignmentFlag.AlignVCenter,
            metrics.elidedText(url, Qt.TextElideMode.ElideMiddle, width),
        )
        painter.restore()


def bookmarked_address(saved, *addresses) -> str:
    """The first of the saved bookmark addresses naming one of these pages (a
    trailing slash aside), checked in the order given; "" if none does.

    A page a site redirected to counts as bookmarked when the address it was
    asked for is (a bookmark of theguardian.com that lands on /international),
    so the star fills for the bookmark you opened."""
    for address in addresses:
        if not address:
            continue
        for url in saved:
            if url.rstrip("/") == address.rstrip("/"):
                return url
    return ""


class AddressInput(QLineEdit):
    """Keep the user's typing, and its undo/redo history, while pages update."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.page_url = ""
        self.committed = False
        # Sites you visit, most often first, for completing what you type.
        self.hosts: list[str] = []
        self.autocomplete = True
        self._typed = ""
        self._select_on_release = False
        # A key pressed or a click here since the address was last entered.
        self.touched = False
        # Web Search (Ctrl+K, Ctrl+E): what is typed is searched, never taken
        # for an address, until it is entered or you leave the box.
        self.search_only = False
        self.textEdited.connect(lambda _: setattr(self, "committed", False))
        self.textEdited.connect(self._complete_inline)

    def _complete_inline(self, text: str) -> None:
        """Typing the start of a site you visit fills in the rest, selected."""
        previous, self._typed = self._typed, text
        if (
            not self.autocomplete
            or self.search_only
            or len(text) < 2
            or " " in text
            or "/" in text
            or not text.startswith(previous)
            or len(text) <= len(previous)
            or self.cursorPosition() != len(text)
        ):
            return
        typed = text.lower()
        bare = typed.removeprefix("www.")
        for host in self.hosts:
            if host.startswith(bare) and host != bare:
                completed = text + host[len(bare) :]
                self.setText(completed)
                self.setSelection(len(text), len(completed) - len(text))
                return

    def show_page_url(self, url: str) -> None:
        self.page_url = url
        # setText clears undo/redo; a page changing its URL (redirects, SPAs)
        # must not replace what the user is editing.
        if self.search_only or (self.hasFocus() and self.editing()):
            return
        if self.text() != url:
            self.setText(url)
        if not self.hasFocus():
            self.show_start()

    def show_start(self) -> None:
        """A long address shows its start, the site, not its end (setText
        leaves the cursor, and the view, at the end)."""
        self.setCursorPosition(0)

    def editing(self) -> bool:
        # Undoing back to the original text clears isModified() but keeps redo.
        # An empty Web Search box stays empty while the page moves on.
        return self.search_only or (
            not self.committed
            and (self.isModified() or self.isUndoAvailable() or self.isRedoAvailable())
        )

    def start_search(self, engine: str) -> None:
        """Web Search: an empty box that says what it does."""
        if not self.search_only:
            self.address_placeholder = self.placeholderText()
        self.search_only = True
        self.setPlaceholderText(fill(tr("Search {engine}"), engine=engine))
        self.clear()

    def end_search(self) -> None:
        """Back to the address bar (Enter, Escape, or leaving the box)."""
        if self.search_only:
            self.search_only = False
            self.setPlaceholderText(getattr(self, "address_placeholder", ""))

    def keyPressEvent(self, event):
        # Enter itself clears this again (AddressBar._on_return_pressed).
        self.touched = True
        if event.key() == Qt.Key.Key_Escape:
            # Escape closes the suggestions and puts the page's address back.
            popup = self.completer().popup() if self.completer() else None
            open_list = popup is not None and popup.isVisible()
            if open_list:
                popup.hide()
            if self.search_only:
                self.end_search()
                self.setText(self.page_url)
                self.selectAll()
                return
            if self.editing():
                self.setText(self.page_url)
                self.selectAll()
                return
            if open_list:
                return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        # The click that brings the keyboard here selects the whole address,
        # as in other browsers, so typing replaces it; later clicks place the
        # cursor and a double-click selects a word.
        self._select_on_release = event.reason() == Qt.FocusReason.MouseFocusReason

    def mousePressEvent(self, event):
        self.touched = True
        if event.button() != Qt.MouseButton.LeftButton:
            self._select_on_release = False  # A middle-click paste stays put.
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self._select_on_release:
            self._select_on_release = False
            # Dragging across part of the address keeps that selection.
            if not self.hasSelectedText():
                self.selectAll()

    # A page that couldn't load: its address's scheme is drawn in quiet
    # instead of ink (inks: (ink, quiet)), as its "https://" beside a lock
    # read as a secure site (design review, 2026-12-02). AddressBar.set_failed.
    quiet_prefix = 0
    inks = ("", "")

    def paintEvent(self, event):
        super().paintEvent(event)
        count, text = self.quiet_prefix, self.text()
        ink, quiet = (QColor(color) for color in self.inks)
        if (
            not count
            or not ink.isValid()
            or not quiet.isValid()
            or text != self.page_url
            or self.hasSelectedText()
        ):
            return
        from PyQt6.QtGui import QPainter

        # Where the scheme is drawn, from where the caret is.
        metrics = self.fontMetrics()
        caret = self.cursorRect().center().x()
        start = caret - metrics.horizontalAdvance(text[: self.cursorPosition()])
        width = metrics.horizontalAdvance(text[:count])
        area = self.contentsRect()
        box = QRect(start, area.top(), width, area.height()).intersected(area)
        if box.isEmpty():
            return
        # Each glyph's ink becomes the quiet colour and the field around it
        # stays as it is, on any fill (lighter ink on a light field, darker
        # on a dark one).
        painter = QPainter(self)
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_Lighten
            if ink.lightness() < quiet.lightness()
            else QPainter.CompositionMode.CompositionMode_Darken
        )
        painter.fillRect(box, quiet)
        painter.end()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self.end_search()  # What was typed stays, as any edit does.
        if not self.editing():
            if self.text() != self.page_url:
                self.setText(self.page_url)
            # A menu (right-click Copy) or another window keeps the selection.
            if event.reason() not in (
                Qt.FocusReason.PopupFocusReason,
                Qt.FocusReason.ActiveWindowFocusReason,
            ):
                self.show_start()


class AddressBar(QWidget):
    """Address bar with navigation buttons."""

    url_changed = pyqtSignal(str)  # Emitted when URL is entered
    back_requested = pyqtSignal()
    forward_requested = pyqtSignal()
    reload_requested = pyqtSignal()
    home_requested = pyqtSignal()
    # The Agents paused pill's Resume.
    resume_agents_requested = pyqtSignal()
    passwords_requested = pyqtSignal()
    reset_zoom_requested = pyqtSignal()
    zoom_offer_accepted = pyqtSignal()
    site_menu_requested = pyqtSignal()
    bookmark_requested = pyqtSignal()
    reader_requested = pyqtSignal()
    downloads_requested = pyqtSignal()
    media_requested = pyqtSignal()
    extensions_requested = pyqtSignal()
    tab_switch_requested = pyqtSignal(str)
    # The container label after the address was clicked.
    container_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SteedToolbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.colors = chrome_colors("#eef1f6", False)
        self.setup_ui()
        self.apply_style(self.colors)

    def setup_ui(self) -> None:
        """Set up the UI."""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Navigation buttons
        self.back_btn = QPushButton()
        self.back_btn.setAccessibleName(tr("Back"))
        self.back_btn.setToolTip(tr("Back"))
        self.back_btn.clicked.connect(self.back_requested.emit)

        self.forward_btn = QPushButton()
        self.forward_btn.setAccessibleName(tr("Forward"))
        self.forward_btn.setToolTip(tr("Forward"))
        self.forward_btn.clicked.connect(self.forward_requested.emit)

        # The shortcuts the window's commands have now (show_keys).
        self.keys = {}
        self.reload_btn = QPushButton()
        self.reload_btn.setAccessibleName(tr("Reload"))
        self.reload_btn.setToolTip(tr("Reload"))
        self.reload_btn.clicked.connect(self.reload_requested.emit)

        self.home_btn = QPushButton()
        self.home_btn.setAccessibleName(tr("Home"))
        self.home_btn.setToolTip(tr("Home"))
        self.home_btn.clicked.connect(self.home_requested.emit)

        # Address bar
        self.address_input = AddressInput()
        # What a screen reader calls it (the placeholder is only its hint).
        self.address_input.setAccessibleName(tr("Address and search bar"))
        self.address_input.setPlaceholderText(tr("Enter URL or search..."))
        self.address_input.returnPressed.connect(self._on_return_pressed)
        # Enter pressed on a row of the list (see _on_return_pressed).
        self._list_takes_enter = False
        self.history_model = QStandardItemModel(self)
        self.completer = HistoryCompleter(self.history_model, self)
        # Suggestions are ranked here, so the completer shows them unfiltered.
        self.completer.setCompletionMode(
            QCompleter.CompletionMode.UnfilteredPopupCompletion
        )
        self.completer.setMaxVisibleItems(MAX_SUGGESTIONS)
        self.address_input.setCompleter(self.completer)
        self.completer.activated[QModelIndex].connect(self._on_suggestion)
        self.completer.popup().installEventFilter(self)
        self.address_input.textEdited.connect(self._suggest)
        self.history_entries = []
        self.history_hosts = []
        self.bookmark_entries = []
        self.tab_source = lambda: []
        # [(token, name)]: the assistants "@" offers ("@codex …" asks Codex).
        self.agent_source = lambda: []
        # What goes with an "@" question when it names other tabs ("your
        # rtings.com tab"), or "" for the page in front.
        self.ask_pages_source = lambda _question: ""
        # Off with Settings → Agents → Agent features: "@…" is a search.
        self.ask_agents = True
        self.search_name = "the web"
        self.completer.popup().setItemDelegate(SuggestionDelegate(self))
        self.site_action = self.address_input.addAction(
            icon("search", "#5d6c83", 16), QLineEdit.ActionPosition.LeadingPosition
        )
        self.site_action.setToolTip(tr("Search or enter an address"))
        self.site_action.setText(tr("Search"))
        self.site_action.triggered.connect(self.site_menu_requested.emit)
        # The star: filled when this page is bookmarked; click to save or edit.
        self.bookmarked = False
        # The address the page was asked for, before the site redirected.
        self.requested_url = ""
        self.star_action = self.address_input.addAction(
            icon("star", "#5d6c83", 16), QLineEdit.ActionPosition.TrailingPosition
        )
        self.star_action.triggered.connect(self.bookmark_requested.emit)
        self.star_action.setVisible(False)
        # Reader View's book, beside the star when the page reads as an
        # article (as in Firefox's address bar): click to open or leave it.
        self.reader_readable = self.reader_open = False
        self.reader_action = self.address_input.addAction(
            icon("book", "#5d6c83", 16), QLineEdit.ActionPosition.TrailingPosition
        )
        self.reader_action.triggered.connect(self.reader_requested.emit)
        self.reader_action.setVisible(False)
        # Open, the book becomes a pill reading "Reader" in the accent (its
        # faint tint said nothing: design review); a click on it leaves.
        self.reader_pill = QPushButton(tr("Reader"), self.address_input)
        self.reader_pill.setObjectName("ReaderPill")
        self.reader_pill.setAccessibleName(tr("Leave reader view"))
        self.reader_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reader_pill.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.reader_pill.clicked.connect(self.reader_requested.emit)
        self.reader_pill.hide()
        self.address_input.installEventFilter(self)
        self.site_kind = "search"
        self.passwords_btn = QPushButton()
        self.passwords_btn.setAccessibleName(tr("Passwords"))
        self.passwords_btn.setToolTip(tr(PASSWORDS_TIP))
        self.passwords_btn.clicked.connect(self.passwords_requested.emit)
        self.zoom_btn = QPushButton("100%")
        self.zoom_btn.setObjectName("TextButton")
        self.zoom_btn.setToolTip(tr("Reset page zoom"))
        self.zoom_btn.clicked.connect(self._zoom_clicked)
        self.zoom_shown = False  # Only when a page is zoomed in or out.
        # Or offering a zoom (percent) for a page whose text is small.
        self.zoom_offer = 0
        # Appears only while something downloads, and briefly afterwards.
        self.downloads_btn = QPushButton()
        self.downloads_btn.setObjectName("TextButton")
        self.downloads_btn.setAccessibleName(tr("Downloads"))
        self.downloads_btn.setToolTip(tr("Downloads"))
        self.downloads_btn.clicked.connect(self.downloads_requested.emit)
        self.downloads_btn.setIconSize(QSize(DOWNLOAD_ICON, DOWNLOAD_ICON))
        self.downloads_shown = False
        # (progress or None, done): what its icon shows now.
        self.downloads_state = (None, False)
        # Appears while a tab plays media: a chip with room around it, so it
        # reads as a button (the everyday review found "▶ Sony WH-1000X…"
        # squeezed between two icons).
        self.media_btn = QPushButton()
        self.media_btn.setObjectName("MediaButton")
        self.media_btn.setAccessibleName(tr("Media controls"))
        self.media_btn.setToolTip(tr("Media controls"))
        self.media_btn.clicked.connect(self.media_requested.emit)
        self.media_btn.installEventFilter(self)
        self.media_shown = False
        self.media_playing = True
        # What plays, and whether the pointer is on the button: paused, its
        # title comes back while you point at it (show_media).
        self.media_title = ""
        self.media_quiet = False
        self.media_hovered = False
        # Hidden in incognito windows, which have no extensions.
        # Pinned extensions' buttons, then the puzzle button listing them all.
        self.extensions_box = QWidget(self)
        self.extensions_box.setObjectName("ToolbarGroup")
        pins = QHBoxLayout(self.extensions_box)
        pins.setContentsMargins(0, 0, 0, 0)
        pins.setSpacing(2)
        self.extension_pins = []
        self.extensions_btn = QPushButton(self.extensions_box)
        self.extensions_btn.setAccessibleName(tr("Extensions"))
        self.extensions_btn.setToolTip(tr("Extensions"))
        self.extensions_btn.clicked.connect(self.extensions_requested.emit)
        pins.addWidget(self.extensions_btn)
        self.extensions_shown = True
        # Which workspace this window is in, when you have more than one.
        self.workspace_btn = QPushButton(self)
        self.workspace_btn.hide()
        self.workspace_btn.setObjectName("TextButton")
        self.workspace_btn.setAccessibleName(tr("Workspace"))
        self.workspace_btn.setToolTip(tr("Switch workspace"))
        self.workspace_shown = False
        # The container of the tab in front (browser/profiles/containers.py), after
        # the address as in Firefox: its name, with a dot of its colour.
        self.container_btn = QPushButton(self)
        self.container_btn.hide()
        self.container_btn.setObjectName("TextButton")
        self.container_btn.setAccessibleName(tr("Container"))
        self.container_btn.clicked.connect(self.container_requested.emit)
        self.container_shown = ("", "")
        # Which profile this window shows, when you have more than one; in
        # incognito always, as a badge (Steed's own menu opens from it).
        self.profile_btn = QPushButton(self)
        self.profile_btn.setObjectName("TextButton")
        self.profile_btn.setAccessibleName(tr("Profile"))
        self.profile_btn.hide()
        self.profile_shown = False
        self.profile_private = False
        self.profile_until_quit = False

        # Stable identifiers let a saved layout reorder or hide individual
        # buttons without depending on widget names.
        self.buttons = {
            "back": self.back_btn,
            "forward": self.forward_btn,
            "reload": self.reload_btn,
            "home": self.home_btn,
            "zoom": self.zoom_btn,
            "passwords": self.passwords_btn,
            "downloads": self.downloads_btn,
            "media": self.media_btn,
            "extensions": self.extensions_box,
            "profile": self.profile_btn,
        }
        self.menu_btn = QPushButton()
        self.menu_btn.setToolTip(tr("Browser menu"))
        self.menu_btn.setAccessibleName(tr("Browser menu"))
        self.buttons["menu"] = self.menu_btn
        # Pause All Agents is on: a pill beside the menu says what that stops,
        # and a click resumes.
        self.paused_btn = QPushButton(tr("⏸ Agents paused · Resume"))
        self.paused_btn.setObjectName("PausedBadge")
        self.paused_btn.setToolTip(
            tr(
                "All agents are paused: chats, tasks, automations and tab control "
                "are stopped, and messages you send wait. Click to resume."
            )
        )
        self.paused_btn.setAccessibleName(tr("Agents paused. Resume agents"))
        self.paused_btn.clicked.connect(self.resume_agents_requested)
        self.paused_btn.hide()
        self.paused_shown = False
        self.toolbar_order = list(TOOLBAR_ORDER)
        self.hidden_toolbar: list[str] = []
        self.density = "comfortable"
        self._apply_toolbar()

    def _apply_toolbar(self) -> None:
        """Place controls around the mandatory address field and hide omissions."""
        layout = self.layout()
        for widget in list(self.buttons.values()) + [
            self.address_input,
            self.workspace_btn,
            self.container_btn,
            self.paused_btn,
        ]:
            layout.removeWidget(widget)
        for name, button in self.buttons.items():
            if button.parent() is not self:
                button.setParent(self)
            button.setVisible(
                name not in self.hidden_toolbar
                and (name != "downloads" or self.downloads_shown)
                and (name != "zoom" or self.zoom_shown)
                and (name != "media" or self.media_shown)
                and (name != "extensions" or self.extensions_shown)
                and (name != "profile" or self.profile_shown)
            )
        # Incognito is marked even when the layout hides the profile button.
        self.profile_btn.setVisible(
            self.profile_private
            or (self.profile_shown and "profile" not in self.hidden_toolbar)
        )
        for name in self.toolbar_order:
            if name == "address":
                # With more than one workspace, its name sits before the address.
                if self.workspace_shown:
                    layout.addWidget(self.workspace_btn)
                self.address_input.show()
                layout.addWidget(self.address_input, 1)
                if self.container_shown[0]:
                    layout.addWidget(self.container_btn)
            elif name not in self.hidden_toolbar or (
                name == "profile" and self.profile_private
            ):
                layout.addWidget(self.buttons[name])
                if name == "menu" and self.paused_shown:
                    layout.addWidget(self.paused_btn)

    def show_zoom(self, percent: int, offer: int = 0) -> None:
        """The zoom level beside the address, only when it is not 100%; at
        100%, offer: a zoom to offer for a page whose text is small."""
        self.zoom_offer = offer if percent == 100 else 0
        self.zoom_shown = percent != 100 or bool(self.zoom_offer)
        if self.zoom_offer:
            # Why it is there, then what it does (an offer: nothing changes
            # until you click it).
            self.zoom_btn.setText(
                fill(tr("Small text: zoom to {percent}%?"), percent=offer)
            )
            reset = self.keys.get("zoom_reset", "")
            self.zoom_btn.setToolTip(
                fill(
                    tr(
                        "The text on this page is small. Click to zoom this site "
                        "to {percent}%; {keys} goes back."
                    ),
                    percent=offer,
                    keys=reset,
                )
                if reset
                else fill(
                    tr(
                        "The text on this page is small. Click to zoom this site "
                        "to {percent}%."
                    ),
                    percent=offer,
                )
            )
        else:
            self.zoom_btn.setText(fill(tr("{percent}%"), percent=percent))
            self.zoom_btn.setToolTip(
                with_keys(tr("Reset page zoom"), self.keys.get("zoom_reset", ""))
            )
        self.zoom_btn.setVisible(self.zoom_shown and "zoom" not in self.hidden_toolbar)

    def _zoom_clicked(self) -> None:
        if self.zoom_offer:
            self.zoom_offer_accepted.emit()
        else:
            self.reset_zoom_requested.emit()

    def show_workspace(self, name: str | None) -> None:
        """Show the workspace's name, or hide the switcher with only one."""
        self.workspace_shown = bool(name)
        self.workspace_btn.setText(name or "")
        self._apply_toolbar()
        self.workspace_btn.setVisible(self.workspace_shown)

    def show_container(self, name: str, color: str = "") -> None:
        """The container the tab in front is in (its name and colour), or
        nothing when it is in none."""
        if (name, color) == self.container_shown:
            return
        self.container_shown = (name, color)
        button = self.container_btn
        button.setText(name)
        if name:
            from PyQt6.QtGui import QPainter, QPixmap

            dot = QPixmap(24, 24)
            dot.fill(Qt.GlobalColor.transparent)
            painter = QPainter(dot)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color or "#8f8f9d"))
            painter.drawEllipse(4, 4, 16, 16)
            painter.end()
            button.setIcon(QIcon(dot))
            button.setIconSize(QSize(12, 12))
            button.setToolTip(
                fill(
                    tr(
                        "This tab is in the {name} container: its own cookies and "
                        "site data, with this profile's bookmarks, history and "
                        "passwords. Click for containers."
                    ),
                    name=name,
                )
            )
            button.setAccessibleName(fill(tr("Container: {name}"), name=name))
        self._apply_toolbar()
        button.setVisible(bool(name))

    def show_profile(
        self,
        title: str,
        *,
        private: bool,
        shown: bool,
        bookmarks: str = "",
        until_quit: bool = False,
    ) -> None:
        """The window's profile: its letter and name, or the incognito badge
        (bookmarks: the profile whose bookmarks an incognito window shows);
        until_quit: the private profile's badge, which says so."""
        self.profile_private = private
        self.profile_until_quit = private and until_quit
        self.profile_shown = shown or private
        button = self.profile_btn
        badge = tr("Private profile") if until_quit else tr("Incognito")
        button.setText(badge if private else title)
        if private:
            from browser.newtab.start_pages import (
                BOOKMARKS_FROM,
                INCOGNITO_KEEPS,
                PRIVATE_KEEPS,
                incognito_bookmarks,
            )

            button.setIcon(
                icon("private", "#e0fbf6", 18)
                if until_quit
                else icon("incognito", "#efe6ff", 18)
            )
            button.setToolTip(
                (
                    tr(
                        "Private profile: its windows share its sign-ins and site"
                        " data until Steed quits or you forget it; Steed keeps no"
                        " history of it on disk."
                    )
                    + "\n"
                    + tr(PRIVATE_KEEPS)
                    if until_quit
                    else tr(
                        "Incognito window: Steed keeps no history here and forgets"
                        " its cookies and site data when you close this window and"
                        " those opened from it."
                    )
                    + "\n"
                    + tr(INCOGNITO_KEEPS)
                )
                # Whose bookmarks, once: that profile named when known.
                + "\n"
                + (incognito_bookmarks(bookmarks) if bookmarks else tr(BOOKMARKS_FROM))
            )
        else:
            from browser.newtab.start_pages import profiles_explained

            button.setIcon(avatar(title))
            button.setToolTip(
                fill(tr("Profile: {name} · switch or manage profiles"), name=title)
                + "\n"
                + profiles_explained()
            )
        button.setAccessibleName(
            badge if private else fill(tr("Profile: {name}"), name=title)
        )
        button.setIconSize(QSize(self._icon_px(18), self._icon_px(18)))
        name = (
            ("PrivateBadge" if until_quit else "IncognitoBadge")
            if private
            else "TextButton"
        )
        if button.objectName() != name:
            button.setObjectName(name)
            button.style().unpolish(button)
            button.style().polish(button)
        self._apply_toolbar()

    def show_downloads(
        self, tooltip: str, progress: float | None = None, done: bool = False
    ) -> None:
        """The downloads button, one size in every state: a ring round its
        icon filling with progress (0-1, -1 when the size is unknown), a
        tick when done, then the icon alone, where it settles after a
        download; the tooltip says how far it has got."""
        self.downloads_state = (progress, done)
        self.downloads_btn.setText("")
        self._draw_downloads()
        self.downloads_btn.setToolTip(tooltip)
        self.downloads_btn.setAccessibleDescription(tooltip)
        self.downloads_shown = True
        self.downloads_btn.setVisible("downloads" not in self.hidden_toolbar)

    def _draw_downloads(self) -> None:
        progress, done = self.downloads_state
        colors = self.colors
        self.downloads_btn.setIcon(
            download_icon(
                colors["ink"], colors.get("accent") or colors["ink"], progress, done
            )
        )

    def hide_downloads(self) -> None:
        self.downloads_shown = False
        self.downloads_btn.hide()

    def show_media(
        self, text: str, tooltip: str, playing: bool = True, quiet: bool = False
    ) -> None:
        """A media control: a pause (or play) icon first, then what plays,
        cut to a short width (the tooltip has it whole) so a long title
        never pushes the other buttons aside. A glyph before a cut title
        ("▶ The Dreamer / 3…") didn't read as one (everyday review, r10).
        Paused, it says so in a word: the title stayed as if still playing
        (everyday review, r11). quiet (paused a while, or in a tab behind):
        its play icon alone, as Chrome's media button. Paused, its title
        comes back while you point at it: a bare play icon didn't say what
        it would play (everyday review, r13)."""
        self.media_playing = playing
        self.media_title = text
        self.media_quiet = quiet and not playing
        # A pointer that left while the button was away isn't on it now.
        self.media_hovered = self.media_hovered and self.media_btn.underMouse()
        self.media_btn.setIcon(
            icon("pause" if playing else "play", self.colors["ink"], 16)
        )
        self.media_btn.setIconSize(QSize(self._icon_px(16), self._icon_px(16)))
        self._label_media()
        self.media_btn.setToolTip(tooltip)
        self.media_btn.setAccessibleDescription(tooltip)
        self.media_shown = True
        self.media_btn.setVisible("media" not in self.hidden_toolbar)

    def _label_media(self) -> None:
        text = (
            self.media_title
            if self.media_playing or self.media_hovered
            else ""
            if self.media_quiet
            else tr("Paused")
        )
        self.media_btn.setText(
            self.media_btn.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, MEDIA_TEXT_WIDTH
            )
        )

    def hide_media(self) -> None:
        self.media_shown = False
        self.media_btn.hide()

    def set_extension_pins(self, pins) -> None:
        """Pinned extensions: [(icon, name, clicked)], left of the puzzle."""
        layout = self.extensions_box.layout()
        for button in self.extension_pins:
            layout.removeWidget(button)
            button.deleteLater()
        self.extension_pins = []
        for index, (button_icon, name, clicked) in enumerate(pins):
            button = QPushButton(self.extensions_box)
            button.setIcon(button_icon)
            button.setToolTip(name)
            button.setAccessibleName(name)
            button.clicked.connect(clicked)
            layout.insertWidget(index, button)
            self.extension_pins.append(button)

    def show_extensions(self, shown: bool) -> None:
        self.extensions_shown = shown
        self.extensions_box.setVisible(
            shown and "extensions" not in self.hidden_toolbar
        )

    def apply_toolbar(self, order, hidden) -> None:
        """Show and hide address bar buttons according to a layout.

        An order that omits a button still shows it, in today's default
        position, so a layout written against an older build cannot make a
        control unreachable.
        """
        self.toolbar_order = clean_toolbar_order(order)
        self.hidden_toolbar = [
            name for name in hidden if name in self.buttons and name != "menu"
        ]
        self._apply_toolbar()

    def apply_density(self, density: str) -> None:
        """Use compact, comfortable or airy spacing for the address bar."""
        metrics = DENSITY_METRICS.get(density, DENSITY_METRICS["comfortable"])
        self.density = density if density in DENSITY_METRICS else "comfortable"
        layout = self.layout()
        margin = metrics["margin"]
        layout.setContentsMargins(margin * 2, margin, margin * 2, margin)
        layout.setSpacing(metrics["spacing"])
        self.setStyleSheet(toolbar_stylesheet(self.colors, self.density))

    def focus_search(self) -> None:
        """Web Search (Ctrl+K, Ctrl+E, as in Chrome and Firefox): an empty
        box whose text goes to your search engine, even an address."""
        self.address_input.start_search(self.search_name)
        self.address_input.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def search_address(self, text: str) -> str:
        """The search engine's address for text ("" without an engine)."""
        from urllib.parse import quote

        engine = getattr(self, "search_url", "")
        return f"{engine}{quote(text, safe='')}" if engine else ""

    def _on_return_pressed(self) -> None:
        """Handle return key press."""
        if self._list_takes_enter:
            # Enter on a row of the list: the list takes that row next (the
            # box sent its text too, so an "@" question went twice).
            self._list_takes_enter = False
            return
        text = self.address_input.text().strip()
        self.close_suggestions()
        if self.address_input.search_only:
            self.address_input.end_search()
            text = self.search_address(text) or text if text else ""
        if text:
            # The edit is committed; later page URLs may replace it again.
            self.address_input.committed = True
            self.address_input.touched = False
            self.url_changed.emit(text)

    def eventFilter(self, watched, event):
        """Enter on the suggestions: the list hands it to the box first (its
        returnPressed), then takes the highlighted row itself. The pointer on
        the media button: paused, it shows its title (show_media)."""
        # Both checked by name: a bar being torn down has lost its attributes
        # while its button still hears of it.
        completer = getattr(self, "completer", None)
        if (
            watched is getattr(self, "address_input", None)
            and event.type() == QEvent.Type.Resize
            and getattr(self, "reader_open", False)
        ):
            self._place_reader_pill()
        elif watched is getattr(self, "media_btn", None):
            if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
                self.media_hovered = event.type() == QEvent.Type.Enter
                if self.media_shown and not self.media_playing:
                    self._label_media()
        elif (
            completer is not None
            and watched is completer.popup()
            and event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            self._list_takes_enter = (
                watched.isVisible() and watched.currentIndex().isValid()
            )
        return super().eventFilter(watched, event)

    def _suggestion_done(self, kind) -> None:
        """After the list has put the row's text in the box: an "@" question
        loads nothing, so the box shows the page's address again."""
        field = self.address_input
        if kind == "ask" and field.committed:
            field.setText(field.page_url)
            if not field.hasFocus():
                field.show_start()

    def close_suggestions(self) -> None:
        """Gone once you go (or switch tabs): and search suggestions still on
        their way must not open the list again over the page."""
        self.completer.popup().hide()
        if hasattr(self, "remote"):
            self.remote.cancel()

    def _on_suggestion(self, index) -> None:
        self.close_suggestions()
        self.address_input.committed = True
        self.address_input.touched = False
        kind = index.data(KIND_ROLE)
        QTimer.singleShot(
            0, lambda: None if sip.isdeleted(self) else self._suggestion_done(kind)
        )
        if kind == "tab":
            self.address_input.setText(self.address_input.page_url)
            self.tab_switch_requested.emit(index.data(KEY_ROLE))
            return
        self.url_changed.emit(index.data(Qt.ItemDataRole.UserRole) or "")

    def set_bookmarks(self, entries) -> None:
        """(title, url) pairs from the current profile's bookmarks. The page
        shown just bookmarked: its star pops (fills as it swells, 200 ms), as
        the "Saved to your bookmarks" note did less well (design review)."""
        url = getattr(self.address_input, "page_url", "") or ""
        before = self.bookmarked
        self.bookmark_entries = list(entries)
        self._update_hosts()
        self._update_star()
        if (
            self.bookmarked
            and not before
            and url == (getattr(self.address_input, "page_url", "") or "")
        ):
            self._pop_star()

    def _pop_star(self) -> None:
        """The star fills and swells to 1.15 and back (STAR_POP_MS); with
        less motion (Minimal effects, or liquid glass's still chrome) it
        simply fills."""
        from PyQt6.QtCore import QAbstractAnimation, QEasingCurve, QVariantAnimation

        if not self.colors.get("glide"):
            return
        self._star_colors = (self.colors["accent"], self.colors["muted"])
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(STAR_POP_MS)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        # Bound methods, not closures: they go with the bar (a closure over
        # it outlived a bar torn down mid-pop and crashed).
        animation.valueChanged.connect(self._star_frame)
        animation.finished.connect(self._update_star)
        self.star_animation = animation
        animation.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    def _star_frame(self, value) -> None:
        from browser.look.chrome_style import star_frame

        accent, muted = self._star_colors
        self.star_action.setIcon(star_frame(accent, muted, float(value)))

    def _update_star(self) -> None:
        url = getattr(self.address_input, "page_url", "") or ""
        web = QUrl(url).scheme() in ("http", "https")
        self.star_action.setVisible(web)
        if not web:
            return
        self.bookmarked = bool(
            bookmarked_address(
                [saved for _, saved in self.bookmark_entries],
                url,
                self.requested_url,
            )
        )
        colors = self.colors
        self.star_action.setIcon(
            icon(
                "starred" if self.bookmarked else "star",
                colors["accent"] if self.bookmarked else colors["muted"],
                16,
            )
        )
        words = (
            tr("Edit this bookmark") if self.bookmarked else tr("Bookmark this page")
        )
        self.star_action.setText(words)  # Its name for a screen reader.
        self.star_action.setToolTip(with_keys(words, self.keys.get("bookmark", "")))

    def set_reader(self, readable: bool, open_: bool = False) -> None:
        """Show Reader View's button for a readable page (or one open in it)."""
        self.reader_readable, self.reader_open = bool(readable), bool(open_)
        self._update_reader()

    def _update_reader(self) -> None:
        shown = self.reader_readable or self.reader_open
        self.reader_action.setVisible(shown and not self.reader_open)
        self.reader_pill.setVisible(self.reader_open)
        self._place_reader_pill()
        if not shown:
            return
        colors = self.colors
        self.reader_action.setIcon(icon("book", colors["muted"], 16))
        self.reader_pill.setIcon(icon("book", colors.get("on_accent") or "#ffffff", 14))
        self.reader_pill.setIconSize(QSize(14, 14))
        tip = with_keys(
            tr("Leave reader view") if self.reader_open else tr("Reader view"),
            getattr(self, "keys", {}).get("reader", ""),
        )
        self.reader_action.setToolTip(tip)
        self.reader_action.setText(tr("Reader view"))
        self.reader_pill.setToolTip(tip)

    def _place_reader_pill(self) -> None:
        """The Reader pill inside the field, left of its icons (the star);
        the text stops short of it."""
        from PyQt6.QtWidgets import QToolButton

        field, pill = self.address_input, self.reader_pill
        if not self.reader_open:
            field.setTextMargins(0, 0, 0, 0)
            return
        pill.ensurePolished()
        # Its icon, the word in its own (bold) font, and the padding.
        words = pill.fontMetrics().horizontalAdvance(pill.text())
        width = max(pill.sizeHint().width(), words + 14 + 6 + 18) + 4
        height = max(18, field.height() - 10)
        # Round ends whatever the field's height (density).
        radius = f"border-radius: {height // 2}px;"
        if pill.styleSheet() != radius:
            pill.setStyleSheet(radius)
        right = field.width() - 6
        for button in field.findChildren(QToolButton):  # The field's icons.
            if not button.isHidden() and button.x() > field.width() // 2:
                right = min(right, button.x())
        pill.setGeometry(
            right - width - 2, (field.height() - height) // 2, width, height
        )
        pill.raise_()
        field.setTextMargins(0, 0, width + 6, 0)

    def show_keys(self, keys: dict) -> None:
        """Tooltips name the shortcuts the window's commands have now ("" for
        a command without one)."""
        self.keys = dict(keys)
        self.reload_btn.setToolTip(with_keys(tr("Reload"), keys.get("reload", "")))
        filling = keys.get("fill_login", "")
        self.passwords_btn.setToolTip(
            fill(tr("{tip} ({keys} fills one)"), tip=tr(PASSWORDS_TIP), keys=filling)
            if filling
            else tr(PASSWORDS_TIP)
        )
        if not self.zoom_offer:
            self.zoom_btn.setToolTip(
                with_keys(tr("Reset page zoom"), keys.get("zoom_reset", ""))
            )
        self.workspace_btn.setToolTip(
            with_keys(tr("Switch workspace"), keys.get("workspace", ""))
        )
        self._update_star()
        self._update_reader()

    def set_search_name(self, name: str) -> None:
        self.search_name = name or "the web"

    def set_search_suggestions(self, search_url: str, enabled: bool) -> None:
        """Ask the search engine for suggestions while typing, when enabled."""
        self.search_url = search_url
        self.remote_enabled = bool(enabled)
        if not enabled and hasattr(self, "remote"):
            self.remote.cancel()

    def _remote_ready(self, query, found):
        field = self.address_input
        # What was typed: a site completed after it is still that.
        typed = field.text()
        if field.hasSelectedText() and field.selectionEnd() == len(typed):
            typed = typed[: field.selectionStart()]
        if (
            self.remote_enabled
            and field.hasFocus()
            and not getattr(field, "committed", False)
            and typed.strip() == query
        ):
            self._suggest(query)

    def _suggest(self, text: str) -> None:
        """Rank the typed action, then your own open tabs, bookmarks and
        history, then the search engine's suggestions; a site completed in
        the field leads."""
        text = text.strip()
        self.history_model.clear()
        if not text:
            self.completer.popup().hide()
            return
        words = text.lower().split()
        rows, seen = [], set()
        # Search suggestions go after your own pages, whenever they arrive.
        suggested = []

        def add(kind, title, url, key="", hint=""):
            if kind in LIMITS:
                found = rows + suggested
                if url in seen or sum(r[0] == kind for r in found) >= LIMITS[kind]:
                    return
                seen.add(url)
            (suggested if kind == "suggest" else rows).append(
                (kind, title, url, key, hint)
            )

        keyword = getattr(self, "keyword_source", lambda _: None)(text)
        searching = self.address_input.search_only
        if searching:
            # Web Search: the text is searched, whatever it looks like.
            add(
                "search",
                fill(
                    tr("Search {engine} for “{words}”"),
                    engine=self.search_name,
                    words=text,
                ),
                self.search_address(text) or text,
            )
        elif text.startswith("@") and self.ask_agents and self.profile_private:
            # Agents are off in incognito: "@question" is searched like any
            # other text (BrowserWindow._navigate_tab_to_url), and says so.
            question = text.lstrip("@").strip()
            if question:
                add(
                    "search",
                    fill(
                        tr("Search {engine} for “{words}”"),
                        engine=self.search_name,
                        words=question,
                    ),
                    question,
                    hint=tr("Agents are off in the private profile")
                    if self.profile_until_quit
                    else tr("Agents are off in incognito"),
                )
        elif text.startswith("@") and self.ask_agents:
            # "@question" or "@name question": your assistants, first. A web
            # page goes with it; New Tab and Steed's own pages have none.
            page = self.site_kind in ("lock", "unlocked")
            for token, name, question in ask_rows(text, self.agent_source()):
                pages = self.ask_pages_source(question) if question else ""
                add(
                    "ask",
                    fill(tr("Ask {name}: “{question}”"), name=name, question=question)
                    if question
                    else fill(tr("Ask {name} about this page"), name=name)
                    if page
                    else fill(tr("Ask {name}"), name=name),
                    f"@{token} {question}".rstrip() if token else text,
                    hint=fill(tr("Your assistant answers, with {pages}"), pages=pages)
                    if pages
                    else tr("Your assistant answers, with this page")
                    if page
                    else tr("Your assistant answers"),
                )
            # Enter asks too; a question for your assistant is never sent
            # ahead to the search engine as you type.
        elif keyword is not None:
            _, name, rest = keyword
            add(
                "search",
                fill(tr("Search {engine} for “{words}”"), engine=name, words=rest),
                text,
                hint=tr("Search keyword"),
            )
        elif looks_like_address(text):
            add("go", text, text, hint=tr("Go to this address"))
        else:
            add(
                "search",
                fill(
                    tr("Search {engine} for “{words}”"),
                    engine=self.search_name,
                    words=text,
                ),
                text,
            )
            if getattr(self, "remote_enabled", False):
                if not hasattr(self, "remote"):
                    from browser.navigation.search_suggestions import SearchSuggestions

                    self.remote = SearchSuggestions(self)
                    self.remote.ready.connect(self._remote_ready)
                for suggestion in self.remote.request(text, self.search_url):
                    add(
                        "suggest",
                        suggestion,
                        suggestion,
                        hint=fill(tr("{engine} suggestion"), engine=self.search_name),
                    )
        for title, url, key in self.tab_source():
            if url != self.address_input.page_url and matches(words, title, url):
                add("tab", title or url, url, key)
        for title, url in self.bookmark_entries:
            if matches(words, title, url):
                add("bookmark", title or url, url)
        for entry in self.history_entries:
            if len(rows) >= MAX_SUGGESTIONS:  # Long histories: enough found.
                break
            if matches(words, entry.title, entry.url):
                add("history", entry.title or entry.url, entry.url)
        completed = None if searching else self._completed_site(text)
        if completed:
            # The site filled in as you typed is where Enter goes: it leads,
            # as your own page when you have one there.
            own = next(
                (r for r in rows if r[0] != "tab" and site_of(r[2]) == completed),
                None,
            )
            if own is not None:
                rows.remove(own)
            rows.insert(
                0, own or ("go", completed, completed, "", tr("Go to this site"))
            )
        # Your own pages first, but some room is kept for search suggestions.
        room = MAX_SUGGESTIONS - min(len(suggested), 2)
        rows = rows[:room] + suggested
        for kind, title, url, key, hint in rows[:MAX_SUGGESTIONS]:
            item = QStandardItem(title)
            item.setData(url, Qt.ItemDataRole.UserRole)
            item.setData(title, TITLE_ROLE)
            item.setData(kind, KIND_ROLE)
            item.setData(key, KEY_ROLE)
            item.setData(hint, Qt.ItemDataRole.ToolTipRole)
            self.history_model.appendRow(item)
        self.completer.setCompletionPrefix("")
        self.completer.complete()

    def _completed_site(self, typed: str) -> str:
        """The site the field filled in after what was typed, or ""."""
        field = self.address_input
        text = field.text()
        if (
            not field.hasSelectedText()
            or field.selectionEnd() != len(text)
            or text[: field.selectionStart()].strip() != typed
        ):
            return ""
        return text.lower().removeprefix("www.")

    def set_url(self, url: str, requested: str = "") -> None:
        """Show the current page URL unless the user is editing the field.
        requested: the address the page was asked for, when the site
        redirected (the star counts a bookmark of either)."""
        if url == NEW_TAB_ADDRESS:
            # New Tab leaves the box empty to type in, as in Chrome and
            # Firefox; the tab's address stays steed:newtab underneath.
            url = ""
        self.address_input.show_page_url(url)
        self.requested_url = requested
        self.set_failed(False)
        self._update_star()

    def set_failed(self, failed: bool) -> None:
        """Whether the page shown couldn't load (an error page): a warning
        sign in place of the lock, and the address's scheme quieter. On an
        unreachable site the bar showed https:// and a lock as if all was
        well (design review, 2026-12-02)."""
        field = self.address_input
        scheme = QUrl(field.page_url).scheme()
        failed = failed and scheme in ("http", "https")
        field.quiet_prefix = (
            len(scheme) + 3
            if failed and field.page_url.startswith(scheme + "://")
            else 0
        )
        field.update()
        kind = (
            "warning"
            if failed
            else {"https": "lock", "http": "unlocked", "steed": "internal"}.get(
                scheme, "search"
            )
        )
        if kind != self.site_kind:
            self.site_kind = kind
            self._update_site_icon()

    def set_requested(self, requested: str) -> None:
        """The address the page shown was asked for (known once it loaded)."""
        if requested != self.requested_url:
            self.requested_url = requested
            self._update_star()

    def _update_site_icon(self):
        tips = {
            "lock": N_(
                "Connection is encrypted (HTTPS). Click for this site's settings"
            ),
            "unlocked": N_(
                "Connection is not encrypted. Click for this site's settings"
            ),
            "internal": N_("Steed page"),
            "search": N_("Search or enter an address"),
            "warning": N_("This page couldn't load. Click for this site's settings"),
        }
        color = (
            "#c4683c"
            if self.site_kind in ("unlocked", "warning")
            else self.colors["muted"]
        )
        self.site_action.setIcon(icon(self.site_kind, color, 16))
        self.site_action.setToolTip(tr(tips[self.site_kind]))
        # Its name for a screen reader; the tip is its description.
        self.site_action.setText(
            tr("Steed page")
            if self.site_kind == "internal"
            else tr("Search")
            if self.site_kind == "search"
            else tr("Site information")
        )

    def apply_style(self, colors) -> None:
        """Repaint the toolbar to match the tab strip's colours."""
        self.colors = colors
        # The quiet scheme of a page that couldn't load: fainter than muted.
        self.address_input.inks = (
            colors["ink"],
            mix(colors["muted"], colors.get("field") or colors["toolbar"], 0.35),
        )
        self.setStyleSheet(toolbar_stylesheet(colors, self.density))
        self._apply_glide(colors)
        self.completer.popup().setStyleSheet(popup_stylesheet(colors))
        for name, button in self.buttons.items():
            if name == "extensions":
                button = self.extensions_btn
            if name in BUTTON_ICONS:
                button.setIcon(
                    icon(
                        BUTTON_ICONS[name],
                        colors["ink"],
                        self._icon_px(20),
                        disabled=mix(colors["ink"], colors["toolbar"], 0.62),
                    )
                )
                button.setIconSize(QSize(self._icon_px(18), self._icon_px(18)))
        self.profile_btn.setIconSize(QSize(self._icon_px(18), self._icon_px(18)))
        self.downloads_btn.setIconSize(
            QSize(self._icon_px(DOWNLOAD_ICON), self._icon_px(DOWNLOAD_ICON))
        )
        self.media_btn.setIconSize(QSize(self._icon_px(16), self._icon_px(16)))
        if self.downloads_shown:
            self._draw_downloads()
        if self.media_shown:
            self.media_btn.setIcon(
                icon("pause" if self.media_playing else "play", colors["ink"], 16)
            )
        self._update_site_icon()
        self._update_star()
        self._update_reader()

    def _icon_px(self, pixels):
        """An icon's size at a chosen Text size (Follow the desktop: its
        own)."""
        return round(
            pixels * (getattr(self, "colors", None) or {}).get("icon_scale", 1.0)
        )

    def _apply_glide(self, colors) -> None:
        """Lumen motion on the toolbar (none in Minimal effects or glass)."""
        from browser.look.lumen_widgets import Glide

        glide = getattr(self, "glide", None)
        if not colors.get("glide"):
            if glide is not None:
                glide.detach()
            return
        if glide is None:
            glide = self.glide = Glide(self)
        glide.attach_field(self.address_input)
        glide.set_colors(colors)
        for button in self.findChildren(QPushButton):
            if button.objectName() not in (
                "WarningBadge",
                "IncognitoBadge",
                "PrivateBadge",
                "ReaderPill",
            ):
                glide.attach(button)

    def show_paused(self, paused: bool) -> None:
        """The Agents paused pill (with Resume) beside the menu, or not."""
        if paused != self.paused_shown:
            self.paused_shown = paused
            self._apply_toolbar()
        self.paused_btn.setVisible(paused)

    def set_menu_badge(self, text: str) -> None:
        """Show a short label beside the menu icon (for example YOLO mode)."""
        self.menu_btn.setText(text)
        # A warning pill (styled as WarningBadge in chrome_style), not plain text.
        self.menu_btn.setObjectName("WarningBadge" if text else "")
        self.menu_btn.style().unpolish(self.menu_btn)
        self.menu_btn.style().polish(self.menu_btn)

    def set_history(self, entries: list[HistoryEntry]) -> None:
        from collections import Counter

        # Each visited page counts once for its site; ties keep recency order.
        counts, order = Counter(), {}
        for index, entry in enumerate(entries):
            host = site_of(entry.url)
            if not host:
                continue
            counts[host] += 1
            order.setdefault(host, index)
        self.history_hosts = sorted(counts, key=lambda h: (-counts[h], order[h]))
        self.history_entries = list(entries)
        self._update_hosts()

    def _update_hosts(self) -> None:
        """Sites typing completes: those you visit, most often first, then
        those you bookmarked."""
        hosts = list(self.history_hosts)
        known = set(hosts)
        for _, url in self.bookmark_entries:
            host = site_of(url)
            if host and host not in known:
                known.add(host)
                hosts.append(host)
        self.address_input.hosts = hosts

    def focus_address(self) -> None:
        self.address_input.setFocus()
        self.address_input.selectAll()

    def set_back_enabled(self, enabled: bool) -> None:
        """Enable/disable back button."""
        self.back_btn.setEnabled(enabled)

    def set_forward_enabled(self, enabled: bool) -> None:
        """Enable/disable forward button."""
        self.forward_btn.setEnabled(enabled)
