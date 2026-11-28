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

from services.site_permissions import FEATURES
from ui.html_dialog import HtmlSettingsDialog, needs_selection
from ui.prompts import MessageBox as QMessageBox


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

    def __init__(self, origin, feature, *, private=False, parent=None, who=None):
        super().__init__(parent)
        from urllib.parse import urlsplit

        from services.site_permissions import ASKS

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
                "Website Permissions."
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


def describe_site_settings(values):
    """Changed settings in words, such as "JavaScript blocked · zoom 125%"."""
    from browser.site_settings import LABELS

    parts = [f"{LABELS[key]} blocked" for key in LABELS if values.get(key) == "block"]
    if values.get("third_party_cookies") == "allow":
        parts.append("third-party cookies allowed")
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
        self.table.setProperty(
            "empty",
            "Nothing allowed yet. Sites ask before using your camera, microphone "
            "or location.",
        )
        self.table.setHorizontalHeaderLabels(["Site", "Capability", "Applies to"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        forget = QPushButton("Forget Selected Permission")
        forget.clicked.connect(self.forget)
        layout.addWidget(forget)
        needs_selection(self.table, [forget])
        if site_settings is not None:
            where = "this incognito session" if profile == "search" else profile
            layout.addWidget(
                plain_label(
                    f"Site settings in {where}: zoom, JavaScript, autoplay and pop-ups "
                    "you changed from the site icon in the address bar."
                )
            )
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
            reset = QPushButton("Reset Selected Site")
            reset.clicked.connect(self.reset_site)
            layout.addWidget(reset)
            needs_selection(self.sites, [reset])
            site_settings.changed.connect(self.refresh_sites)
            self.refresh_sites()
        self.refresh()

    def refresh_sites(self, *_):
        hosts = sorted(self.site_settings.sites)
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
                self, "Website Permissions", "Could not read saved website permissions."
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

    def forget(self):
        row = self.table.currentRow()
        if row < 0:
            return
        try:
            self.store.forget(self.rules[row]["id"])
        except (OSError, ValueError):
            QMessageBox.warning(
                self,
                "Website Permissions",
                "Could not remove the saved website permission.",
            )
        self.refresh()
