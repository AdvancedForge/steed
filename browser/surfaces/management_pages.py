"""Internal management pages backed by the existing owner-side controllers."""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from browser.i18n import N_, fill, tr
from browser.incognito import is_private
from browser.surfaces.html_dialog import (
    HEADING_ROLE,
    HtmlSettingsDialog,
    needs_rows,
    needs_selection,
)

PAGES = {
    "cookies": N_("Cookies"),
    "downloads": N_("Downloads"),
    "bookmarks": N_("Bookmarks"),
    "history": N_("History"),
    "library": N_("File library"),
    "connections": N_("App connections"),
    "tasks": N_("Approvals"),
    "activity": N_("Agent activity"),
    "panels": N_("Agent dashboards"),
    "passwords": N_("Passwords"),
    "newtab-settings": N_("Customize start pages"),
    "tab-groups": N_("Tab groups"),
    "permissions": N_("Website permissions"),
    "agent-setup": N_("Agent setup"),
    "adblock": N_("Ad blocking"),
    "services": N_("Add a service"),
    "watches": N_("Watches"),
    "pages": N_("Your pages"),
    "automations": N_("Automations"),
    "skills": N_("Skills"),
    "packs": N_("Packs"),
}

# Steed's other own pages, by the names people see.
TITLES = {
    "settings": N_("Settings"),
    "agents": N_("Agents"),
    "style": N_("Style"),
    "memory": N_("Memory & performance"),
    "features": N_("Engine & features"),
    "userscripts": N_("User scripts"),
    "access": N_("Agent permissions"),
    "apps": N_("Panel apps"),
    "config": N_("Every setting"),
}


# The Settings section with a card for the page (the rest are listed under
# Settings → Everything): where a page's Settings link leads.
SETTINGS_SECTIONS = {
    **dict.fromkeys(("cookies", "adblock", "permissions", "passwords"), "privacy"),
    **dict.fromkeys(("style", "layout"), "view"),
    "newtab-settings": "tabs",
    **dict.fromkeys(
        ("skills", "panels", "connections", "library", "access", "tasks"), "agents"
    ),
    "agent-setup": "agents",
}


def page_title(name):
    """The name of one of Steed's own pages, as its tab shows it, in the
    language Steed is shown in."""
    if name == "settings":
        return tr("Settings")
    known = PAGES.get(name) or TITLES.get(name)
    return tr(known) if known else name.replace("-", " ").capitalize()


# Pages whose Save closes their form: in a tab, Save keeps the page open,
# showing what was saved, as Settings does. Any other action that closes a
# page's form (running a skill…) keeps it too; Cancel and Close leave it.
SAVE_STAYS = frozenset(("newtab-settings", "adblock"))

# Places of their own, not settings (as in Chrome and Firefox): no "‹ Settings"
# above their titles, unless shown in the Settings tab, opened from there
# (design review: History framed as a settings page).
PLACES = frozenset(("history", "downloads", "bookmarks"))

# Pages someone may keep open beside their browsing: shown in the Settings
# tab (opened from Settings), they offer Open in new tab.
OPEN_IN_TAB = frozenset(
    (
        "history",
        "bookmarks",
        "downloads",
        "library",
        "activity",
        "watches",
        "tab-groups",
        "panels",
    )
)

SHARED_PAGES = frozenset(
    (
        "downloads",
        "library",
        "connections",
        "tasks",
        "activity",
        "permissions",
        "agent-setup",
        "adblock",
        "services",
    )
)


class WatchesDialog(HtmlSettingsDialog):
    """Pages Steed keeps an eye on: what you asked about, what the page shows
    now (the price against yours), whether each is on, when it last looked,
    what it found, and the chosen watch's last looks."""

    def __init__(self, service, parent, open_url):
        super().__init__(parent)
        import time

        from browser.watches.background_watches import how_it_looks
        from browser.watches.keep_checking import KeepChecking
        from browser.watches.watches import (
            FOUND_SHOWN,
            INTERVAL_LABELS,
            at_word,
            now_shown,
        )

        self.time, self.labels, self.now_shown = time, INTERVAL_LABELS, now_shown
        self.shown = lambda text: at_word(text, FOUND_SHOWN)
        self.service, self.open_url = service, open_url
        self.setWindowTitle(tr("Watches"))
        body = QVBoxLayout(self)
        config = service.registry.config
        how = QLabel(how_it_looks(config))
        how.setWordWrap(True)
        how.setProperty("role", "warning")
        body.addWidget(how)
        from browser.surfaces import terms

        body.addWidget(
            QLabel(
                tr(terms.line("watches"))
                + " "
                + tr(
                    "To add one, right-click a page (or a part you selected) and "
                    "choose Watch with agent."
                )
            )
        )
        # Until there is one: what one looks like in use.
        self.picture = terms.picture("watches")
        body.addWidget(self.picture)
        self.items = QTableWidget(0, 8)
        self.items.setProperty(
            "empty",
            tr("No watches yet. Right-click a page and choose Watch with agent."),
        )
        self.items.setHorizontalHeaderLabels(
            [
                tr("Page"),
                tr("Tell me"),
                tr("Now"),
                tr("Then"),
                tr("How often"),
                tr("Status"),
                tr("Last looked"),
                tr("What it found"),
            ]
        )
        self.items.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.items.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.items.itemDoubleClicked.connect(lambda _: self.open_selected())
        body.addWidget(self.items)
        # The chosen watch's last looks: when, what it found, the value then.
        self.history = QLabel("")
        self.history.setWordWrap(True)
        self.history.setTextFormat(Qt.TextFormat.PlainText)
        self.history.setProperty("role", "note")
        body.addWidget(self.history)
        # What Look now is doing, then what it found.
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setProperty("htmlStatus", True)
        body.addWidget(self.status)
        row = QHBoxLayout()
        chosen = []
        self.pause_button = None
        for text, callback in (
            (N_("Open"), self.open_selected),
            (N_("Look now"), self.check_selected),
            (N_("Edit…"), self.edit_selected),
            (N_("Pause"), self.pause_selected),
            (N_("Remove"), self.remove_selected),
        ):
            button = QPushButton(tr(text))
            button.clicked.connect(callback)
            row.addWidget(button)
            chosen.append(button)
            if text == "Pause":
                self.pause_button = button
        body.addLayout(row)
        needs_selection(self.items, chosen)
        # Settings → Watches: whether they are checked while Steed is closed.
        self.keep_checking = KeepChecking(
            config, self, on_change=lambda: how.setText(how_it_looks(config))
        )
        body.addWidget(self.keep_checking)
        self.items.itemSelectionChanged.connect(self._pause_label)
        self.items.itemSelectionChanged.connect(self._show_history)
        self.looking = None  # The watch you asked to look at now.
        service.changed.connect(self.refresh)
        service.looked.connect(self._looked)
        self.finished.connect(lambda _: self._disconnect())
        self.refresh()

    def _disconnect(self):
        self.service.changed.disconnect(self.refresh)
        self.service.looked.disconnect(self._looked)

    def when(self, stamp):
        if not stamp:
            return tr("Not yet")
        local = self.time.localtime(stamp)
        if local[:3] == self.time.localtime()[:3]:
            return fill(tr("Today {time}"), time=self.time.strftime("%H:%M", local))
        return self.time.strftime("%b %d %H:%M", local)

    def status_of(self, watch):
        state = self.service.state(watch["id"])
        if state == "looking":
            return tr("Looking now…")
        if state == "waiting":
            return tr("Looking next…")
        if watch["paused"]:
            return (
                tr("Paused (couldn't read the page)")
                if watch.get("failures", 0) >= 5
                else tr("Paused")
            )
        if watch.get("signed_out"):
            return tr("On: sign in again")
        return tr("On")

    def refresh(self):
        selected = self.selected()
        self.items.setRowCount(0)
        self.picture.setVisible(not self.service.list())
        # Now: only once a watch has a value to show (a price, a part's text).
        self.items.setColumnHidden(
            2, not any(w.get("now") for w in self.service.list())
        )
        for watch in self.service.list():
            row = self.items.rowCount()
            self.items.insertRow(row)
            found = watch.get("last_result") or (
                watch["last_summary"] if watch["last_change"] else tr("Nothing yet")
            )
            for column, value in enumerate(
                (
                    watch["title"],
                    watch["instruction"] or tr("Any change"),
                    self.now_shown(watch),
                    self.then_label(watch),
                    self.labels.get(watch["every"], watch["every"]),
                    self.status_of(watch),
                    self.last_looked(watch),
                    found,
                )
            ):
                # What it found: cut at a word, the whole of it on hover and
                # under the table once the watch is chosen.
                shown = self.shown(value) if column == 7 else value
                item = QTableWidgetItem(shown)
                if shown != value:
                    item.setToolTip(value)
                item.setData(Qt.ItemDataRole.UserRole, watch["id"])
                self.items.setItem(row, column, item)
            if watch["id"] == selected:
                self.items.selectRow(row)
        if self.items.currentRow() < 0 and self.items.rowCount():
            # A watch is always chosen, so its buttons are there to see.
            self.items.selectRow(0)
        self._pause_label()
        self._show_history()

    def last_looked(self, watch):
        """When it last looked, and whether Steed was closed then."""
        when = self.when(watch.get("last_looked") or 0)
        last = (watch.get("history") or [{}])[-1]
        if last.get("closed") and last.get("at") == watch.get("last_looked"):
            return fill(tr("{when} (Steed was closed)"), when=when)
        return when

    def _show_history(self):
        """The chosen watch's earlier looks, newest first: the last one is
        in the table already (Last looked, What it found), so it isn't said
        again here."""
        watch = self._watch()
        looks = list(reversed((watch or {}).get("history") or []))[1:]
        found = (watch or {}).get("last_result") or ""
        lines = (
            # Cut short in the table: the whole of it here.
            [fill(tr("What it found: {found}"), found=found)]
            if self.shown(found) != found
            else []
        )
        if looks:
            lines.append(fill(tr("Earlier looks at {page}:"), page=watch["title"]))
            lines.extend(
                f"{self.when(look.get('at') or 0)}: {look.get('found', '')}"
                + (f" ({look['now']})" if look.get("now") else "")
                + (tr(", while Steed was closed") if look.get("closed") else "")
                for look in looks
            )
        self.history.setText("\n".join(lines))

    def _pause_label(self):
        """Pause or Resume: what the button will do to the chosen watch."""
        watch = self._watch()
        self.pause_button.setText(
            tr("Resume") if watch and watch["paused"] else tr("Pause")
        )

    @staticmethod
    def then_label(watch):
        then = watch.get("then", "")
        if not then:
            return tr("Just tell me")
        return (
            fill(tr("{then} (at once)"), then=then)
            if watch.get("then_mode") == "now"
            else then
        )

    def selected(self):
        item = self.items.item(self.items.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _watch(self):
        found = self.selected()
        return next((w for w in self.service.list() if w["id"] == found), None)

    def open_selected(self):
        if watch := self._watch():
            self.open_url(watch["url"])

    def check_selected(self):
        if watch := self._watch():
            self.looking = watch["id"]
            self.status.setText(fill(tr("Looking at {page}…"), page=watch["title"]))
            self.service.check_now(watch["id"])

    def _looked(self, watch, result):
        if watch["id"] != self.looking:
            return
        self.looking = None
        # The same clock time as the table's Last looked; what it found is
        # in the table's What it found, not said a second time here.
        stamp = self.time.localtime(watch.get("last_looked") or self.time.time())
        self.status.setText(
            fill(
                tr("Looked at {page} at {time}."),
                page=watch["title"],
                time=self.time.strftime("%H:%M", stamp),
            )
        )

    def edit_selected(self):
        from browser.watches.watch_dialog import WatchDialog

        if watch := self._watch():
            dialog = WatchDialog(
                self.service,
                watch["url"],
                watch["profile"],
                watch["title"],
                watch.get("selector"),
                "",
                parent=self,
                editing=watch,
            )
            dialog.watched.connect(
                lambda saved: self.status.setText(
                    fill(tr("Saved {page}."), page=saved["title"])
                )
            )
            owner = self.presentation_owner()
            if owner is not None:
                owner._present_dialog(dialog, modal=False)
            else:
                dialog.show()
            return dialog

    def pause_selected(self):
        if watch := self._watch():
            self.service.pause(watch["id"], not watch["paused"])
            self.status.setText(
                fill(tr("{page} is on again."), page=watch["title"])
                if watch["paused"]
                else fill(
                    tr("{page} is paused: Steed won't look."), page=watch["title"]
                )
            )

    def remove_selected(self):
        if watch := self._watch():
            self.service.remove(watch["id"])
            self.status.setText(fill(tr("Removed {page}."), page=watch["title"]))


def describe_label(window):
    """History's way to find a page from a description, named for who reads
    the titles: your agent, or the embeddings service you chose for it."""
    config = getattr(window, "config", None)
    mode = config.get("find_page_with", "assistant") if config is not None else ""
    if mode == "embeddings":
        return tr("Ask your search service to find a page…")
    return tr("Ask your agent to find a page…")


class HistoryDialog(HtmlSettingsDialog):
    def __init__(self, history, parent, open_url):
        super().__init__(parent)
        self.history, self.open_url = history, open_url
        self.setWindowTitle(tr("Browsing history"))
        body = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search page names and addresses"))
        self.search.setAccessibleName(tr("Search history"))
        self.search.textChanged.connect(self.refresh)
        body.addWidget(self.search)
        self.search.setFocus()  # Opening History lands here.
        self.items = QTableWidget(0, 3)
        self.items.setProperty("empty_title", tr("No history yet"))
        self.items.setProperty("empty", tr("Pages you visit appear here, by day."))
        self.items.setProperty("empty_icon", "history")
        self.items.setHorizontalHeaderLabels([tr("Time"), tr("Page"), tr("Site")])
        # Each page with its site's icon, title and site, under a heading for
        # its day, at its time on a spine (a bare table: AI review, round 9;
        # "Time / Page / Address" felt dated: design review).
        self.items.setProperty("row_icons", True)
        self.items.setProperty("icon_column", 1)
        self.items.setProperty("variant", "timeline")
        # What a page offers as you point at it, in place: buttons that
        # appeared once a row was chosen moved the page (design review).
        self.items.setProperty(
            "row_actions", [tr("Open"), tr("Copy address"), tr("Remove")]
        )
        self.items.row_action = self.row_action
        self.site_icons = {}
        self.items.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.items.customContextMenuRequested.connect(self.row_menu)
        self.items.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.items.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.items.itemDoubleClicked.connect(lambda _: self.open_selected())
        body.addWidget(self.items)
        row = QHBoxLayout()
        made = []
        for text, callback in (
            (tr("Clear history…"), parent._clear_browsing_history),
            (describe_label(parent), parent.find_in_history),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            row.addWidget(button)
            made.append(button)
        # Neutral: its own step asks, in red, before anything goes (a red
        # button at rest alarmed: design review).
        made[0].setProperty("tone", "neutral")
        # Round 11 (everyday): "Describe it instead…" sent page titles to an
        # agent without saying so. The button names who reads them; the
        # window it opens says what goes and has the switch.
        service = (
            getattr(parent, "config", None) is not None
            and parent.config.get("find_page_with", "assistant") == "embeddings"
        )
        made[-1].setToolTip(
            tr(
                "Find a page from a description, such as “that heat pump article "
                "last week”. Your embeddings service gets the titles, sites and "
                "dates of your last month's pages (no page text) and picks the "
                "ones that match."
            )
            if service
            else tr(
                "Find a page from a description, such as “that heat pump article "
                "last week”. Your agent gets the titles, sites and dates of your "
                "last month's pages (no page text) and picks the ones that match."
            )
        )
        body.addLayout(row)
        needs_rows(self.items, made)
        history.changed.connect(self.refresh)
        self.finished.connect(lambda _: history.changed.disconnect(self.refresh))
        self.refresh()

    def refresh(self):
        selected = self.selected()
        query = self.search.text().casefold().strip()
        entries = [
            entry
            for entry in self.history.entries()
            if query in (entry.title + " " + entry.url).casefold()
        ]
        self.items.setRowCount(0)
        day = None
        for entry in entries:
            heading = day_heading(entry.time)
            if heading != day:
                day = heading
                row = self.items.rowCount()
                self.items.insertRow(row)
                item = QTableWidgetItem(heading)
                item.setData(HEADING_ROLE, True)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.items.setItem(row, 0, item)
                self.items.setSpan(row, 0, 1, self.items.columnCount())
            row = self.items.rowCount()
            self.items.insertRow(row)
            shown = (time_of_day(entry.time), entry.title, site_name(entry.url))
            for column, value in enumerate(shown):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, entry.url)
                if column == 1:
                    item.setIcon(self.site_icon(entry.url))
                if column:
                    # The whole address on hover.
                    item.setToolTip(short_address(entry.url, 200))
                self.items.setItem(row, column, item)
            if entry.url == selected:
                self.items.selectRow(row)

    def site_icon(self, url):
        """The icon the site showed in a tab (kept for New Tab's top sites),
        else a plain globe, as Chrome shows for a site without one."""
        from browser.newtab.start_pages import site_host

        site = site_host(url)
        if site not in self.site_icons:
            window = self.parent()
            data = ""
            try:
                manager = window.profile_manager
                data = manager.registry.start_pages.icons(
                    manager.current_profile_name
                ).get(site, "")
            except (AttributeError, OSError, ValueError):
                pass
            icon = png_icon(data)
            self.site_icons[site] = globe_icon() if icon.isNull() else icon
        return self.site_icons[site]

    def selected(self):
        item = self.items.item(self.items.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def row_action(self, item, index):
        """A row's own Open, Copy address or Remove (row_actions)."""
        self.items.selectRow(item.row())
        (self.open_selected, self.copy_selected, self.remove_selected)[index]()

    def open_selected(self):
        if url := self.selected():
            self.open_url(url)

    def copy_selected(self):
        if url := self.selected():
            QApplication.clipboard().setText(url)

    def remove_selected(self):
        if url := self.selected():
            self.history.remove(url)

    def row_menu(self, pos=None):
        """Right-click on a page: open it, copy it or remove it."""
        url = self.selected()
        if not url:
            return
        from PyQt6.QtGui import QCursor
        from PyQt6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.addAction(tr("Open"), self.open_selected)
        window = self.parent()
        if hasattr(window, "open_in_background"):
            menu.addAction(tr("Open in new tab"), lambda: window._new_tab(url=url))
        menu.addAction(tr("Copy address"), self.copy_selected)
        menu.addSeparator()
        menu.addAction(tr("Remove from history"), self.remove_selected)
        from browser.surfaces.html_menu import show_context_menu

        self.menu = menu
        show_context_menu(
            menu,
            self,
            self.items.viewport().mapToGlobal(pos)
            if pos is not None
            else QCursor.pos(),
        )


def site_name(url):
    """The site a history row shows: its host without www. (a file's name,
    or the address itself, where there is no host)."""
    from PyQt6.QtCore import QUrl

    found = QUrl(url)
    host = found.host().removeprefix("www.")
    return host or found.fileName() or short_address(url, 40)


def short_address(url, room=64):
    """An address as a history row shows it: without https://, and past room
    characters its middle elided, so a shop's tracking address is one line
    or two, not twelve. Search, open and Copy address use the whole one."""
    text = url.removeprefix("https://").removeprefix("www.")
    if len(text) <= room:
        return text
    head = room * 2 // 3
    return text[:head] + "…" + text[-(room - head - 1) :]


def day_heading(seconds):
    """A day as History heads it: Today, Yesterday, Monday 24 November (or
    24 November 2025 in another year)."""
    import time as clock

    if not seconds:
        return tr("Earlier")
    moment = clock.localtime(seconds)
    today = clock.localtime()
    days = (
        clock.mktime(today[:3] + (0, 0, 0, 0, 0, -1))
        - clock.mktime(moment[:3] + (0, 0, 0, 0, 0, -1))
    ) // 86400
    if days == 0:
        return tr("Today")
    if days == 1:
        return tr("Yesterday")
    # Day and month names in the language Steed is shown in (QLocale).
    if moment.tm_year == today.tm_year:
        return _local_date(moment, "dddd d MMMM")
    return _local_date(moment, "d MMMM yyyy")


def _local_date(moment, pattern):
    """A struct_time's date in a QLocale pattern, in the language's words."""
    from PyQt6.QtCore import QDate, QLocale

    return QLocale().toString(
        QDate(moment.tm_year, moment.tm_mon, moment.tm_mday), pattern
    )


def time_of_day(seconds):
    """A visit's time under its day's heading: 14:32."""
    import time as clock

    return clock.strftime("%H:%M", clock.localtime(seconds)) if seconds else ""


def png_icon(data):
    """A QIcon from a PNG data URL ("" or anything else: a null icon)."""
    import base64
    import binascii

    from PyQt6.QtGui import QIcon, QPixmap

    prefix = "data:image/png;base64,"
    if not isinstance(data, str) or not data.startswith(prefix):
        return QIcon()
    pixmap = QPixmap()
    try:
        pixmap.loadFromData(base64.b64decode(data[len(prefix) :], validate=True), "PNG")
    except (binascii.Error, ValueError):
        return QIcon()
    return QIcon(pixmap) if not pixmap.isNull() else QIcon()


_GLOBE = []


def globe_icon():
    """A quiet globe, drawn once, for sites without an icon of their own."""
    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

    if not _GLOBE:
        pixmap = QPixmap(32, 32)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#7b8494"), 2.2))
        painter.drawEllipse(QRectF(5, 5, 22, 22))
        painter.drawEllipse(QRectF(11.5, 5, 9, 22))
        painter.drawLine(5, 16, 27, 16)
        painter.end()
        _GLOBE.append(QIcon(pixmap))
    return _GLOBE[0]


def when(seconds):
    """Today 14:32, Yesterday 09:10, Mon 24 Nov 18:00, or 3 Mar 2025."""
    import time as clock

    if not seconds:
        return ""
    moment = clock.localtime(seconds)
    today = clock.localtime()
    hour = clock.strftime("%H:%M", moment)
    days = (
        clock.mktime(today[:3] + (0, 0, 0, 0, 0, -1))
        - clock.mktime(moment[:3] + (0, 0, 0, 0, 0, -1))
    ) // 86400
    if days == 0:
        return fill(tr("Today {time}"), time=hour)
    if days == 1:
        return fill(tr("Yesterday {time}"), time=hour)
    if days < 7:
        return _local_date(moment, "ddd d MMM") + " " + hour
    if moment.tm_year == today.tm_year:
        return _local_date(moment, "d MMM") + " " + hour
    return _local_date(moment, "d MMM yyyy")


def controller(window, name, source_tab=None):
    """Build a fresh controller; opening a page never enables agent access."""
    registry = window.profile_manager.registry
    profile = window.profile_manager.current_profile_name

    def open_url(url, how=None):
        if window._closing or window.profile_manager.current_profile_name != profile:
            raise ValueError("The display profile changed. Reopen this page.")
        if how in ("background", "tab", "window"):
            # A bookmark middle-clicked, Ctrl+clicked or Shift+clicked.
            window._open_bookmark(url, how)
        else:
            window._new_tab(url=url)

    def opener(page):
        """Open a page from History or Bookmarks as other browsers do: the
        tab showing the list goes to it (a new tab when asked, or when the
        list is not in a tab)."""

        def open_(url, new_tab=False, how=None):
            def showing(tab):
                return getattr(tab.workspace_controller, "source", None) is page

            tab = next((t for t in window.tabs if showing(t)), None)
            if tab is None or new_tab:
                open_url(url, how)
                return
            if (
                window._closing
                or window.profile_manager.current_profile_name != profile
            ):
                raise ValueError("The display profile changed. Reopen this page.")
            # After this click's turn: going there closes this page.
            QTimer.singleShot(
                0,
                lambda: (
                    showing(tab)
                    and tab in window.tabs
                    and window._navigate_tab_to_url(tab, url)
                ),
            )

        return open_

    if is_private(profile) and name in (
        "library",
        "newtab-settings",
        "panels",
        "pages",
        "automations",
        "skills",
        "packs",
    ):
        result = HtmlSettingsDialog(window)
        result.setWindowTitle(tr(PAGES[name]))
        QVBoxLayout(result).addWidget(
            QLabel(tr("Switch to a regular profile to use this page."))
        )
        return result
    if name == "panels":
        from browser.agents.panels.data_panels_ui import DataPanelController

        return DataPanelController(registry.tasks, window)
    if name == "history":
        page = HistoryDialog(window.history, window, None)
        page.open_url = opener(page)
        return page
    if name == "watches":
        return WatchesDialog(registry.watches, window, open_url)
    if name == "cookies":
        from browser.profiles.cookie_dialog import CookieDialog

        return CookieDialog(
            window.cookie_manager,
            window,
            window.profile_manager.protect_cookie_deletion,
        )
    if name == "downloads":
        from browser.downloads.download_dialog import DownloadDialog

        # The agent library is unavailable from incognito and private windows.
        private = window.profile_manager.is_private()
        return DownloadDialog(
            window.download_manager,
            window,
            tasks=None if private else lambda: registry.tasks,
            page_for=window._download_page,
            profiles=window.profile_manager.list_profiles,
            engine=window.profile_manager.current_profile,
        )
    if name == "bookmarks":
        from browser.bookmarks.bookmarks_dialog import BookmarksDialog

        page = BookmarksDialog(
            registry.start_pages,
            profile,
            window,
            open_url=open_url,
            close_on_open=False,
        )
        page.open_url = opener(page)
        return page
    if name == "library":
        from browser.agents.tasks.file_library_ui import FileLibraryDialog

        result = FileLibraryDialog(registry.tasks, window)
        window.file_library_dialog = result
        result.finished.connect(lambda _: setattr(window, "file_library_dialog", None))
        return result
    if name == "connections":
        from browser.agents.connectors.app_connections_ui import AppConnectionsDialog

        return AppConnectionsDialog(registry.app_connections, window)
    if name == "tasks":
        from browser.agents.approvals.task_dialog import TaskDialog

        return TaskDialog(registry.tasks, window)
    if name == "activity":
        from browser.agents.chat.activity_page import ActivityDialog

        return ActivityDialog(
            registry.tasks, window, config=window.config, registry=registry
        )
    if name == "newtab-settings":
        from browser.newtab.start_page_dialog import StartPageDialog

        return StartPageDialog(registry.start_pages, profile, window)
    if name == "tab-groups":
        from browser.tabs.group_dialog import GroupDialog

        return GroupDialog(window)
    if name == "permissions":
        from browser.profiles.site_permissions_ui import SitePermissionsDialog

        profile = window.profile_manager.current_profile_name
        return SitePermissionsDialog(
            registry.site_permissions,
            window,
            site_settings=registry.site_settings(
                profile, window.profile_manager.current_profile
            ),
            profile=profile,
        )
    if name == "agent-setup":
        from browser.agents.gateway.agent_setup import AgentSetupDialog

        result = AgentSetupDialog(registry, window)
        result.enable_requested.connect(lambda: window._set_agent_access(True))
        result.disable_requested.connect(lambda: window._set_agent_access(False))
        window.agent_setup_dialog = result
        result.finished.connect(lambda _: setattr(window, "agent_setup_dialog", None))
        return result
    if name == "adblock":
        from browser.privacy.adblock_dialog import AdBlockDialog

        return AdBlockDialog(window.adblock, window)
    if name == "pages":
        from browser.custom.your_pages import YourPagesDialog

        return YourPagesDialog(window)
    if name == "automations":
        from browser.automation.automations_dialog import AutomationsDialog

        return AutomationsDialog(window)
    if name == "skills":
        from browser.automation.skills_dialog import SkillsDialog

        return SkillsDialog(window)
    if name == "packs":
        from browser.custom.packs_dialog import PacksDialog

        return PacksDialog(window)
    if name == "services":
        from browser.agents.connectors.bundled_recipes_ui import BundledRecipesDialog

        return BundledRecipesDialog(registry.app_connections, window)
    raise ValueError("Unknown management page")
