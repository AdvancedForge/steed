"""Explicit filtering settings and update diagnostics."""

from PyQt6.QtWidgets import (
    QCheckBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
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

# What it can't block, in one line; the rest (LIMITS) behind More.
SHORT_LIMITS = (
    "It can't block ads a site plays from its own servers, such as YouTube's video ads."
)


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
        # One line each, the rest a click away (too much text: all three
        # reviewers, round 8).
        about = QLabel(
            "Fanboy's Annoyance List: sites' own pop-ups, newsletter boxes and "
            "social buttons."
        )
        about.setWordWrap(True)
        about.setProperty("role", "note")
        layout.addWidget(about)
        layout.addWidget(QLabel("Sites to leave alone (separate with commas)"))
        self.exceptions = QLineEdit(
            ", ".join(service.config.get("adblock_exceptions", []))
        )
        layout.addWidget(self.exceptions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addWidget(QLabel(SHORT_LIMITS))
        self.limits_button = QPushButton("More about what it blocks")
        self.limits_button.setCheckable(True)
        layout.addWidget(self.limits_button)
        self.limits = QLabel(LIMITS)
        self.limits.setWordWrap(True)
        self.limits.setProperty("role", "note")
        self.limits.hide()
        self.limits_button.toggled.connect(self.limits.setVisible)
        layout.addWidget(self.limits)
        # Lists and rules of your own: for those who want them, open when
        # there are some.
        self.own_button = QPushButton("Your own lists and rules")
        self.own_button.setCheckable(True)
        layout.addWidget(self.own_button)
        self.own = QWidget()
        own = QVBoxLayout(self.own)
        own.setContentsMargins(0, 0, 0, 0)
        own.addWidget(
            QLabel(
                f"Other lists to download, by address (https, up to {MAX_OWN_LISTS},"
                " separate with commas)"
            )
        )
        self.lists = QLineEdit(", ".join(own_lists(service.config)))
        self.lists.setPlaceholderText("https://example.org/filters.txt")
        own.addWidget(self.lists)
        self.list_error = QLabel()
        self.list_error.setWordWrap(True)
        self.list_error.setProperty("role", "warning")
        self.list_error.hide()
        own.addWidget(self.list_error)
        own.addWidget(QLabel(f"Your own rules, one per line (up to {MAX_OWN_RULES:,})"))
        self.rules = QPlainTextEdit("\n".join(own_rules(service.config)))
        self.rules.setPlaceholderText(
            "||ads.example.com^   blocks a site's requests\n"
            "example.com##.newsletter-popup   hides something on a site\n"
            "@@||example.com^   lets a site through\n"
            "! a line starting with ! is a note"
        )
        own.addWidget(self.rules, 1)
        layout.addWidget(self.own, 1)
        self.own_button.toggled.connect(self.own.setVisible)
        mine = bool(own_lists(service.config) or own_rules(service.config))
        self.own_button.setChecked(mine)
        self.own.setVisible(mine)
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
            self.own_button.setChecked(True)  # Where the mistake is.
            return
        lists = list(dict.fromkeys(list_address(text) for text in entered))
        if len(lists) > MAX_OWN_LISTS:
            self.list_error.setText(f"Add at most {MAX_OWN_LISTS} lists of your own.")
            self.list_error.show()
            self.own_button.setChecked(True)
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
