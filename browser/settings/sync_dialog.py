"""Tools → Import and Sync → Sync…: a folder shared between computers, and the passphrase."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from browser.i18n import fill, tr
from browser.passwords.password_vault import VaultError
from browser.settings import sync
from browser.surfaces.html_dialog import HtmlSettingsDialog


class SyncDialog(HtmlSettingsDialog):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self.setWindowTitle("Sync")
        self.resize(640, 480)
        layout = QVBoxLayout(self)
        notice = QLabel(
            "Pick a folder your other computers can reach (Syncthing, Nextcloud, Dropbox, a USB stick). What you tick below stays in step through it. Nothing goes to a Steed server."
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)
        row = QHBoxLayout()
        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        self.folder.setPlaceholderText("No sync folder")
        row.addWidget(self.folder, 1)
        choose = QPushButton("Choose…")
        choose.setAutoDefault(False)
        choose.clicked.connect(self.choose)
        row.addWidget(choose)
        self.stop = QPushButton("Stop syncing")
        self.stop.setAutoDefault(False)
        self.stop.clicked.connect(lambda: self.set_folder(""))
        row.addWidget(self.stop)
        layout.addLayout(row)
        layout.addWidget(QLabel("What syncs"))
        self.kinds = {}
        chosen = sync.chosen_kinds(service.config)
        for kind, name in sync.KINDS.items():
            box = QCheckBox(tr(name))
            box.setChecked(kind in chosen)
            box.toggled.connect(self.kinds_changed)
            self.kinds[kind] = box
            layout.addWidget(box)
            if kind == "history":
                # What ticked History waits for, right under its switch: in
                # view as you tick it (the status line is below the fold).
                self.history_wait = QLabel()
                self.history_wait.setWordWrap(True)
                self.history_wait.setProperty("role", "note")
                self.history_wait.hide()
                layout.addWidget(self.history_wait)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("History from")))
        self.history_days = QComboBox()
        self.history_days.setAccessibleName(tr("How far back history syncs"))
        days = sync.history_days(service.config)
        choices = [
            (7, tr("the last week")),
            (30, tr("the last 30 days")),
            (90, tr("the last 90 days")),
            (365, tr("the last year")),
        ]
        if days not in dict(choices):  # Yours, from steed:config.
            choices.append((days, fill(tr("the last {n} days"), n=days)))
        for value, label in sorted(choices):
            self.history_days.addItem(label, value)
        self.history_days.setCurrentIndex(self.history_days.findData(days))
        self.history_days.currentIndexChanged.connect(self.days_changed)
        row.addWidget(self.history_days)
        row.addStretch(1)
        layout.addLayout(row)
        history = QLabel(
            fill(
                tr(
                    "History is sealed with your sync passphrase, as passwords are: "
                    "up to {most} pages a profile, the latest visit anywhere "
                    "counting. What pages said stays on each computer."
                ),
                most=f"{sync.MAX_HISTORY:,}",
            )
        )
        history.setWordWrap(True)
        history.setProperty("role", "note")
        layout.addWidget(history)
        passwords = QLabel(
            "Passwords sync too with a sync passphrase, the same on every computer. "
            "They are sealed with it in the folder, and a profile's passwords sync "
            "while its vault is unlocked."
        )
        passwords.setWordWrap(True)
        layout.addWidget(passwords)
        row = QHBoxLayout()
        self.passphrase = QLineEdit()
        self.passphrase.setEchoMode(QLineEdit.EchoMode.Password)
        self.passphrase.setPlaceholderText("Sync passphrase (8 characters or more)")
        self.passphrase.returnPressed.connect(self.sync_passwords)
        row.addWidget(self.passphrase, 1)
        self.start_passwords = QPushButton("Sync passwords")
        self.start_passwords.setAutoDefault(False)
        self.start_passwords.clicked.connect(self.sync_passwords)
        row.addWidget(self.start_passwords)
        self.seal_history = QPushButton(tr("Seal history only"))
        self.seal_history.setToolTip(
            tr("Use this passphrase for history, and leave passwords as they are")
        )
        self.seal_history.setAutoDefault(False)
        self.seal_history.clicked.connect(self.history_passphrase)
        row.addWidget(self.seal_history)
        self.stop_passwords = QPushButton("Stop syncing passwords")
        self.stop_passwords.setAutoDefault(False)
        self.stop_passwords.clicked.connect(self.no_passwords)
        row.addWidget(self.stop_passwords)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        # What sync settled or removed, so nothing goes silently.
        self.events = QListWidget()
        self.events.setAccessibleName("What sync changed that you may want to know")
        self.events.currentRowChanged.connect(lambda _: self._event_chosen())
        layout.addWidget(self.events, 1)
        row = QHBoxLayout()
        self.put_back_button = QPushButton("Put back")
        self.put_back_button.setToolTip("Bring this bookmark back on every computer")
        self.put_back_button.setAutoDefault(False)
        self.put_back_button.clicked.connect(self.put_back)
        self.clear_button = QPushButton("Clear list")
        self.clear_button.setAutoDefault(False)
        self.clear_button.clicked.connect(self.clear_events)
        row.addWidget(self.put_back_button)
        row.addWidget(self.clear_button)
        row.addStretch(1)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.now = QPushButton("Sync now")
        self.now.setAutoDefault(False)
        self.now.clicked.connect(self.sync_now)
        row.addWidget(self.now)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)
        service.synced.connect(self.refresh)
        self.refresh()

    def refresh(self, *_):
        folder = self.service.folder
        self.folder.setText(str(folder) if folder else "")
        self.stop.setEnabled(folder is not None)
        self.now.setEnabled(folder is not None)
        on = bool(self.service.config.get("sync_passwords", False))
        self.passphrase.setVisible(not on)
        self.passphrase.setEnabled(folder is not None)
        self.start_passwords.setVisible(not on)
        self.start_passwords.setEnabled(folder is not None)
        self.seal_history.setVisible(not on and self.service.history_waits())
        self.seal_history.setEnabled(folder is not None)
        self.history_days.setEnabled(self.kinds["history"].isChecked())
        self.stop_passwords.setVisible(on)
        self.status.setText(self.service.status)
        self._history_note()
        self.show_events()

    def show_events(self):
        from datetime import datetime

        self.state = self.service.state()
        self.events.clear()
        for event in self.state["events"]:
            when = datetime.fromtimestamp(event["time"]).strftime("%b %d %H:%M")
            item = QListWidgetItem(f"{when} · {event['text']}")
            item.setToolTip(event["bookmark"]["url"] if event["bookmark"] else "")
            self.events.addItem(item)
        if not self.state["events"]:
            self.events.addItem("No conflicts, and nothing removed by sync.")
            self.events.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        self.clear_button.setEnabled(bool(self.state["events"]))
        self._event_chosen()

    def _event_chosen(self):
        row = self.events.currentRow()
        events = getattr(self, "state", {"events": []})["events"]
        self.put_back_button.setEnabled(
            0 <= row < len(events) and events[row]["bookmark"] is not None
        )

    def put_back(self):
        try:
            found = self.service.put_back(self.events.currentRow())
        except ValueError as error:
            self.status.setText(str(error))
            return None
        self.show_events()
        self.status.setText(f"Put back “{found['title']}”.")
        return found

    def clear_events(self):
        self.service.clear_events()
        self.show_events()

    def kinds_changed(self, *_):
        self.service.set_kinds([k for k, box in self.kinds.items() if box.isChecked()])
        self._history_note()
        self.seal_history.setVisible(
            not self.service.config.get("sync_passwords", False)
            and self.service.history_waits()
        )
        self.history_days.setEnabled(self.kinds["history"].isChecked())

    def _history_note(self):
        """Under the History switch while it waits for the passphrase: what
        to do, pointing to the folder (above) and the passphrase (below)."""
        waits = self.service.history_waits()
        if waits and self.service.folder is None:
            self.history_wait.setText(
                tr(
                    "History syncs once you choose a sync folder above and give the "
                    "sync passphrase below: it is sealed with it, as passwords are."
                )
            )
        elif waits:
            self.history_wait.setText(
                tr(
                    "History syncs once you give the sync passphrase below: it is "
                    "sealed with it, as passwords are."
                )
            )
        self.history_wait.setVisible(waits)

    def days_changed(self, *_):
        self.service.config.set("sync_history_days", self.history_days.currentData())
        self.service.soon()

    def history_passphrase(self):
        """The passphrase seals history; passwords stay as they are."""
        try:
            self.service.set_passphrase(self.passphrase.text(), passwords=False)
        except VaultError as error:
            self.status.setText(str(error))
            return
        self.passphrase.clear()
        self.service.run()
        self.refresh()

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "Sync folder")
        if folder:
            self.set_folder(folder)

    def set_folder(self, folder):
        self.service.set_folder(folder)
        if folder:
            self.service.run()
        self.refresh()

    def sync_passwords(self):
        try:
            self.service.set_passphrase(self.passphrase.text())
        except VaultError as error:
            self.status.setText(str(error))
            return
        self.passphrase.clear()
        self.service.run()
        self.refresh()

    def no_passwords(self):
        self.service.stop_passwords()
        self.refresh()

    def sync_now(self):
        self.service.run()
        self.refresh()
