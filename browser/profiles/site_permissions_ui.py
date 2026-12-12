"""Readable website approval and saved-choice management."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from browser.incognito import PRIVATE_NAME, SEARCH_NAME
from browser.profiles.site_permissions import FEATURES
from browser.surfaces.html_dialog import HtmlSettingsDialog, needs_selection
from browser.surfaces.prompts import MessageBox as QMessageBox


def plain_label(text):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class SitePermissionDialog(HtmlSettingsDialog):
    """A site asks to use something: a small bubble under the address bar,
    as in other browsers. Block is remembered for the site, so it is not
    asked again; Allow lasts this time, or every time on this site.
    choice: "block", "once" or "always" (None when closed unanswered)."""

    # Where it opens (set by the window: under the address bar) and its size.
    popup_anchor = None
    popup_size = (420, 460)
    # Shown beside what you are doing: the keyboard stays where it is.
    takes_keyboard = False

    def __init__(self, origin, feature, *, private=False, parent=None, who=None):
        super().__init__(parent)
        from urllib.parse import urlsplit

        from browser.profiles.site_permissions import ASKS

        self.choice = None
        site = who or (urlsplit(origin).hostname or origin).removeprefix("www.")
        self.setWindowTitle(f"{site} wants to")
        self.resize(*self.popup_size)
        layout = QVBoxLayout(self)
        asked = plain_label(ASKS[feature])
        asked.setProperty("role", "quote")
        layout.addWidget(asked)
        buttons = QHBoxLayout()
        block = QPushButton("Block")
        block.setToolTip("Don't allow it, and don't ask again on this site")
        block.clicked.connect(lambda: self._answer("block"))
        buttons.addWidget(block)
        # Notifications come later, so allowing them once means nothing.
        if feature != "Notifications":
            once = QPushButton("Allow this time")
            once.setAutoDefault(False)
            once.clicked.connect(lambda: self._answer("once"))
            buttons.addWidget(once)
        always = QPushButton("Allow" if feature == "Notifications" else "Always allow")
        always.setAutoDefault(False)
        always.setToolTip(
            "Allow it on this site until Steed closes"
            if private
            else "Allow it every time on this site"
        )
        always.clicked.connect(lambda: self._answer("always"))
        buttons.addWidget(always)
        layout.addLayout(buttons)
        self.details_button = QPushButton("Details")
        self.details_button.setAutoDefault(False)
        self.details_button.clicked.connect(self._toggle_details)
        layout.addWidget(self.details_button)
        kept = "your choice" if feature == "Notifications" else "Block and Always allow"
        lines = [
            f"Steed remembers {kept} for {site}"
            + (
                " until it closes (incognito)."
                if private
                else ": change it from the icon beside the address, under "
                "Website permissions."
            ),
            "This is for the website only: your assistants still ask you before "
            "using it.",
        ]
        if feature.startswith("Desktop"):
            lines.append("You still choose which screen or window to share.")
        self.details = plain_label("\n".join(lines))
        self.details.setProperty("role", "note")
        self.details.hide()
        layout.addWidget(self.details)

    def _toggle_details(self):
        shown = self.details.isHidden()
        self.details.setVisible(shown)
        self.details_button.setText("Hide details" if shown else "Details")

    def _answer(self, choice):
        self.choice = choice
        if choice == "block":
            self.reject()
        else:
            self.accept()


class Question:
    """One website question waiting for you: what is asked, by which page and
    profile, and whom to tell (several when a page asked again meanwhile)."""

    def __init__(self, origin, feature, page, answer, profile, context):
        self.origin, self.feature, self.page = origin, feature, page
        self.answers = [answer]
        self.profile, self.context = profile, context
        self.dialog = None

    def same(self, origin, feature, page):
        return (self.origin, self.feature, self.page) == (origin, feature, page)


class PermissionBubbles:
    """A window's website questions, each in a bubble under the address bar
    that never blocks the window or takes the keyboard. One at a time: a tab
    shows its first question, later ones wait their turn, and the same
    question asked again shares its answer. Switching tabs hides a tab's
    bubble until you come back to it (as in Chrome); a tab that loads another
    page or closes, or a window that closes, takes its questions with it,
    refused this time and nothing saved."""

    def __init__(self, window):
        self.window = window
        self.waiting = []

    def ask(self, origin, feature, page, answer, *, profile, context):
        for question in self.waiting:
            if question.same(origin, feature, page):
                question.answers.append(answer)
                return
        question = Question(origin, feature, page, answer, profile, context)
        self.waiting.append(question)
        if page is not None:
            from PyQt6.QtCore import QTimer

            question.moved_on = lambda *_: self.drop(question)
            page.loadStarted.connect(question.moved_on)
            # Gone without the window saying so: once it is fully gone.
            question.gone = lambda *_: QTimer.singleShot(0, question.moved_on)
            page.destroyed.connect(question.gone)
        self.update()

    def shown_page(self):
        window = self.window
        if window._closing or not window.tabs:
            return None
        return window.tabs[window.current_tab_index].page()

    def update(self):
        """Show the current tab's first question, while its window is the
        one you are using; hide the others."""
        from PyQt6 import sip

        if sip.isdeleted(self.window):
            return
        current = self.shown_page()
        chosen = (
            next((q for q in self.waiting if q.page is None or q.page is current), None)
            if self.window.isActiveWindow()
            else None
        )
        for question in self.waiting:
            if question is not chosen and question.dialog is not None:
                question.dialog.hide()
        if chosen is not None and not self.window._closing:
            self._show(chosen)

    def _show(self, question):
        window = self.window
        field = window.address_bar.address_input
        if question.dialog is None:
            question.dialog = SitePermissionDialog(
                question.origin.toString(),
                question.feature,
                private=question.context["private"],
                parent=window,
                who=window._extension_name(question.origin),
            )
            question.dialog.finished.connect(lambda _: self._answered(question))
            question.dialog.finished.connect(question.dialog.deleteLater)
        dialog = question.dialog
        # Under the address bar, wherever the window is now.
        dialog.popup_anchor = field.mapToGlobal(field.rect().bottomLeft())
        host = dialog.presentation_host()
        if host is not None:
            host.move(dialog.popup_anchor)
            if not host.isVisible():
                host.show()
        elif dialog.isVisible():  # Shown as it is (the simpler interface).
            dialog.move(dialog.popup_anchor)
        else:
            window._present_bubble(dialog)

    def _answered(self, question):
        if question not in self.waiting:
            return  # Dropped already (its page moved on).
        self._forget(question)
        self.window._permission_chosen(question, question.dialog.choice)
        self.update()

    def drop(self, question):
        """Its page moved on or closed: refused this time, nothing saved."""
        if question not in self.waiting:
            return
        self._forget(question)  # Its bubble closing below answers nothing.
        dialog, question.dialog = question.dialog, None
        if dialog is not None:
            from PyQt6 import sip

            if not sip.isdeleted(dialog):
                dialog.reject()
        self.window._permission_chosen(question, None)
        self.update()

    def page_gone(self, page):
        for question in [q for q in self.waiting if q.page is page]:
            self.drop(question)

    def close_all(self):
        for question in list(self.waiting):
            self.drop(question)

    def _forget(self, question):
        from PyQt6 import sip

        self.waiting.remove(question)
        page = question.page
        if page is not None and not sip.isdeleted(page):
            for signal, slot in (
                (page.loadStarted, question.moved_on),
                (page.destroyed, question.gone),
            ):
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass


def describe_site_settings(values):
    """Changed settings in words, such as "JavaScript blocked · zoom 125%"."""
    from browser.profiles.site_settings import LABELS

    parts = [f"{LABELS[key]} blocked" for key in LABELS if values.get(key) == "block"]
    if values.get("third_party_cookies") == "allow":
        parts.append("third-party cookies allowed")
    from browser.profiles.site_settings import live_grants

    grants = live_grants(values.get("storage_access"))
    if grants:
        from datetime import date

        from browser import i18n
        from browser.i18n import fill, tr

        # Each frame's grant ends 30 days after you allowed it.
        parts.append(
            fill(
                tr("cookies allowed for {sites}"),
                sites=", ".join(
                    fill(
                        tr("{site} until {date}"),
                        site=site,
                        date=i18n.date(date.fromtimestamp(until)),
                    )
                    for site, until in grants.items()
                ),
            )
        )
    if "zoom" in values:
        parts.append(f"zoom {round(values['zoom'] * 100)}%")
    return " · ".join(parts)


class SitePermissionsDialog(HtmlSettingsDialog):
    def __init__(self, store, parent=None, site_settings=None, profile=""):
        super().__init__(parent)
        self.store = store
        self.site_settings = site_settings
        self.setWindowTitle("Website permissions")
        self.resize(760, 560)
        layout = QVBoxLayout(self)
        layout.addWidget(
            plain_label(
                "What you allowed or blocked websites from using. Forget one and "
                "the site asks again."
            )
        )
        self.table = QTableWidget(0, 3)
        # One empty state while nothing is kept at all (two near-identical
        # empty boxes, one for each list: design review); see _fit.
        self.table.setProperty("empty_title", "No website permissions yet")
        self.table.setProperty(
            "empty",
            "Sites ask before using your camera, microphone or location. What "
            "you allow or block, and what you change from the icon beside an "
            "address, shows here.",
        )
        self.table.setProperty("empty_icon", "permissions")
        self.table.setHorizontalHeaderLabels(["Site", "Capability", "Applies to"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        forget = QPushButton("Forget selected permission")
        forget.clicked.connect(self.forget)
        layout.addWidget(forget)
        needs_selection(self.table, [forget])
        self.sites = None
        if site_settings is not None:
            where = (
                "this incognito window"
                if profile == SEARCH_NAME
                else "the private profile"
                if profile == PRIVATE_NAME
                else profile
            )
            self.sites_label = plain_label(
                f"Site settings in {where}: zoom, JavaScript, autoplay and pop-ups "
                "you changed from the site icon in the address bar."
            )
            layout.addWidget(self.sites_label)
            self.sites = QTableWidget(0, 2)
            self.sites.setProperty(
                "empty",
                "No site settings changed. Use the icon beside the address to change "
                "a site's zoom, JavaScript or pop-ups.",
            )
            self.sites.setHorizontalHeaderLabels(["Site", "Settings"])
            self.sites.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            self.sites.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            self.sites.horizontalHeader().setStretchLastSection(True)
            layout.addWidget(self.sites)
            self.reset = reset = QPushButton("Reset selected site")
            reset.clicked.connect(self.reset_site)
            layout.addWidget(reset)
            needs_selection(self.sites, [reset])
            site_settings.changed.connect(self.refresh_sites)
            self.refresh_sites()
        self.refresh()

    def refresh_sites(self, *_):
        from browser.profiles.site_settings import live_grants

        # Not a site whose only setting was a frame's grant that has ended.
        hosts = sorted(
            host
            for host, values in self.site_settings.sites.items()
            if set(values) != {"storage_access"}
            or live_grants(values["storage_access"])
        )
        self.sites.setRowCount(len(hosts))
        for row, host in enumerate(hosts):
            self.sites.setItem(row, 0, QTableWidgetItem(host))
            self.sites.setItem(
                row,
                1,
                QTableWidgetItem(
                    describe_site_settings(self.site_settings.sites[host])
                ),
            )
        self.sites.resizeColumnsToContents()
        self._fit()

    def _fit(self):
        """Only the lists with something in them; with nothing kept at all,
        the first one's empty state says it for both."""
        sites = self.sites is not None and self.sites.rowCount() > 0
        self.table.setVisible(self.table.rowCount() > 0 or not sites)
        if self.sites is not None:
            for widget in (self.sites_label, self.sites, self.reset):
                widget.setVisible(sites)

    def reset_site(self):
        row = self.sites.currentRow()
        if row >= 0:
            self.site_settings.clear(self.sites.item(row, 0).text())

    def done(self, result):
        if self.site_settings is not None:
            try:
                self.site_settings.changed.disconnect(self.refresh_sites)
            except TypeError:
                pass
        super().done(result)

    def refresh(self):
        try:
            self.rules = self.store.rules()
        except (OSError, ValueError):
            QMessageBox.warning(
                self, "Website permissions", "Could not read saved website permissions."
            )
            self.rules = []
        self.table.setRowCount(len(self.rules))
        for row, rule in enumerate(self.rules):
            where = (
                "Private session"
                if rule["private"]
                else "All regular profiles"
                if rule["mode"] == "global"
                else rule["profile"]
            )
            what = FEATURES[rule["feature"]][0]
            if rule.get("decision") == "block":
                what += " (blocked)"
            for column, value in enumerate((rule["origin"], what, where)):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        self._fit()

    def forget(self):
        row = self.table.currentRow()
        if row < 0:
            return
        try:
            self.store.forget(self.rules[row]["id"])
        except (OSError, ValueError):
            QMessageBox.warning(
                self,
                "Website permissions",
                "Could not remove the saved website permission.",
            )
        self.refresh()
