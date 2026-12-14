"""Your agent proposes changes to Steed's settings: every change as
now → after, applied only when you press Apply."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from browser.agents.guide import guide_notes
from browser.agents.tasks.task_policy import TaskPermissionError
from browser.incognito import is_private
from browser.surfaces.html_dialog import HtmlSettingsDialog


def _start(text, most=60):
    """A note's first words, for its row: its first line, cut at most."""
    first = text.split("\n", 1)[0]
    if len(first) > most:
        return first[:most].rstrip() + "…"
    return first + (" …" if "\n" in text else "")


class SettingsReviewDialog(HtmlSettingsDialog):
    def __init__(self, service, proposal, parent=None):
        super().__init__(parent)
        self.service, self.proposal = service, proposal
        self.task_id = proposal.task_id
        self.request_key = proposal.request_key
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Your agent suggests changing Steed's settings")
        self.resize(640, 460)
        layout = QVBoxLayout(self)
        document = proposal.document
        if document.get("summary"):
            summary = QLabel(document["summary"])
            summary.setTextFormat(Qt.TextFormat.PlainText)
            summary.setWordWrap(True)
            summary.setProperty("role", "quote")
            layout.addWidget(summary)
        rows = service.settings_proposals.changes(document)
        self.table = QTableWidget(len(rows), 4)
        self.table.setHorizontalHeaderLabels(["", "What", "Now", "After"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if values[0] == "Notes for agents" and column > 1:
                    # Its start (the new note is whole below the table), and
                    # all of it on hover.
                    item.setText(_start(str(value)))
                    item.setToolTip(str(value))
                self.table.setItem(row, column, item)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.table, 1)
        # Notes for agents: each new note whole, as later agents will read
        # it (a cell shows only its start).
        notes = document["preferences"].get(guide_notes.KEY) or {}
        self.notes = {}
        self.notes_said = QLabel(
            "Agents will read these notes with Steed's guide whenever they work "
            "on that topic, so read every word. They are guidance only: your "
            "permissions and approvals still decide what agents may do."
        )
        self.notes_said.setWordWrap(True)
        self.notes_said.setProperty("role", "warning")
        self.notes_said.setVisible(bool(notes))
        if notes:
            layout.addWidget(self.notes_said)
            self.resize(680, 620)
        for topic, text in notes.items():
            if not text:
                continue
            layout.addWidget(
                QLabel(f"New note for agents: {guide_notes.LABELS[topic]}")
            )
            box = QPlainTextEdit(text)
            box.setReadOnly(True)
            layout.addWidget(box, 1)
            self.notes[topic] = box
        self.profile = QComboBox()
        if document.get("sites") or document.get("style"):
            names = []
            registry = service.profiles
            for owner in getattr(registry, "owners", ()) or ():
                name = getattr(owner, "current_profile_name", None)
                if name and not is_private(name) and name not in names:
                    names.append(name)
            for name in names or ["global"]:
                self.profile.addItem(name, name)
            # The profile the review's Now column shows first.
            shown = service.settings_proposals.profile()
            if shown in names:
                self.profile.setCurrentIndex(names.index(shown))
            # Style's values are a profile's too (Style's own scope).
            layout.addWidget(
                QLabel(
                    "Style and site settings for profile"
                    if document.get("sites") and document.get("style")
                    else "Style for profile"
                    if document.get("style")
                    else "Site settings for profile"
                )
            )
            layout.addWidget(self.profile)
        else:
            self.profile.hide()
        note = QLabel(
            "Nothing changes until you press Apply. Change any of it back later "
            "in Settings, Style (layout), Memory & performance, Shortcuts, Search "
            "keywords, Ad blocking or a site's menu."
        )
        note.setWordWrap(True)
        note.setProperty("role", "note")
        layout.addWidget(note)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        apply = QPushButton("Apply")
        apply.setProperty("primary", True)
        apply.clicked.connect(self.apply)
        deny = QPushButton("Deny")
        deny.clicked.connect(self.decline)
        later = QPushButton("Later")
        later.clicked.connect(self.reject)
        for button in (apply, deny, later):
            row.addWidget(button)
        layout.addLayout(row)

    def _decide(self, approve):
        try:
            self.service.settings_proposals.resolve(
                self.task_id,
                self.proposal.request_id,
                approve=approve,
                profile=self.profile.currentData() if approve else None,
            )
        except (ValueError, KeyError, TaskPermissionError) as error:
            self.status.setText(str(error))
            return
        self.accept()

    def apply(self):
        self._decide(True)

    def decline(self):
        self._decide(False)
