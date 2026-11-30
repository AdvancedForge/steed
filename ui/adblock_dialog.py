"""Explicit filtering settings and update diagnostics."""

from PyQt6.QtWidgets import (
    QCheckBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from browser.ad_blocker import (
    LIMITS,
    MAX_OWN_LISTS,
    MAX_OWN_RULES,
    extra_sources,
    list_address,
    own_lists,
    own_rules,
)
from ui.html_dialog import HtmlSettingsDialog


class AdBlockDialog(HtmlSettingsDialog):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self.setWindowTitle("Ad blocking")
        self.resize(620, 460)
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox("Block ads and trackers")
        self.enabled.setChecked(service.config.get("adblock_enabled", True))
        layout.addWidget(self.enabled)
        # Off by default: sites' own pop-ups and promotions, which EasyList
        # and EasyPrivacy leave alone.
        self.annoyances = QCheckBox("Also hide annoyances: sites' own pop-ups")
        self.annoyances.setChecked(
            service.config.get("adblock_annoyances", False) is True
        )
        layout.addWidget(self.annoyances)
        about = QLabel(
            "Fanboy's Annoyance List, from easylist.to: a site's own promotions "
            "and pop-ups, newsletter boxes, cookie notices and social buttons. "
            "Steed downloads it with EasyList and EasyPrivacy."
        )
        about.setWordWrap(True)
        about.setProperty("role", "note")
        layout.addWidget(about)
        layout.addWidget(
            QLabel(
                f"Other lists to download, by address (https, up to {MAX_OWN_LISTS},"
                " separate with commas)"
            )
        )
        self.lists = QLineEdit(", ".join(own_lists(service.config)))
        self.lists.setPlaceholderText("https://example.org/filters.txt")
        layout.addWidget(self.lists)
        self.list_error = QLabel()
        self.list_error.setWordWrap(True)
        self.list_error.setProperty("role", "warning")
        self.list_error.hide()
        layout.addWidget(self.list_error)
        layout.addWidget(QLabel("Sites to leave alone (separate with commas)"))
        self.exceptions = QLineEdit(
            ", ".join(service.config.get("adblock_exceptions", []))
        )
        layout.addWidget(self.exceptions)
        layout.addWidget(
            QLabel(f"Your own rules, one per line (up to {MAX_OWN_RULES:,})")
        )
        self.rules = QPlainTextEdit("\n".join(own_rules(service.config)))
        self.rules.setPlaceholderText(
            "||ads.example.com^   blocks a site's requests\n"
            "example.com##.newsletter-popup   hides something on a site\n"
            "@@||example.com^   lets a site through\n"
            "! a line starting with ! is a note"
        )
        layout.addWidget(self.rules, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        limits = QLabel(LIMITS)
        limits.setWordWrap(True)
        layout.addWidget(limits)
        update = QPushButton("Download / Update EasyList and EasyPrivacy")
        self.update_button = update
        update.clicked.connect(service.update)
        layout.addWidget(update)
        save = QPushButton("Save")
        save.clicked.connect(self.save)
        layout.addWidget(save)
        service.changed.connect(self.refresh)
        self.finished.connect(lambda: service.changed.disconnect(self.refresh))
        self.refresh()

    def refresh(self):
        state = "on" if self.service.applies_now() else "off"
        self.status.setText(
            f"Blocking is {state}. {self.service.status}\n{self.service.summary()}"
        )
        self.update_button.setEnabled(
            not self.service.updating and not self.service.compiling
        )

    def save(self):
        entered = [text.strip() for text in self.lists.text().split(",")]
        entered = [text for text in entered if text]
        wrong = [text for text in entered if not list_address(text)]
        if wrong:
            self.list_error.setText(
                f"{wrong[0]} isn't a list Steed can download: give its https address."
            )
            self.list_error.show()
            return
        lists = list(dict.fromkeys(list_address(text) for text in entered))
        if len(lists) > MAX_OWN_LISTS:
            self.list_error.setText(f"Add at most {MAX_OWN_LISTS} lists of your own.")
            self.list_error.show()
            return
        self.list_error.hide()
        before = extra_sources(self.service.config)
        hosts = sorted(
            {
                host.strip().lower().lstrip(".")
                for host in self.exceptions.text().split(",")
                if host.strip()
            }
        )
        rules = [line.strip() for line in self.rules.toPlainText().splitlines()]
        changed = own_rules({"adblock_rules": rules}) != own_rules(self.service.config)
        self.service.config.update(
            {
                "adblock_enabled": self.enabled.isChecked(),
                "adblock_exceptions": hosts,
                "adblock_rules": [line for line in rules if line],
                "adblock_annoyances": self.annoyances.isChecked(),
                "adblock_lists": lists,
            }
        )
        self.service.refresh_settings()
        if extra_sources(self.service.config) != before:
            # A list turned on downloads now; one turned off goes at once
            # (with your rules, if they changed too).
            self.service.lists_changed()
        elif changed:
            self.service.refresh_rules()
        self.accept()
