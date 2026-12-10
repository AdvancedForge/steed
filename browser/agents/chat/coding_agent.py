"""A coding agent for the sidebar: Codex or Claude Code, whichever is on this
computer; a short choice when both are, and another agent one link away."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QLabel, QPushButton, QVBoxLayout

from browser.surfaces.html_dialog import HtmlSettingsDialog


class CodingAgentDialog(HtmlSettingsDialog):
    chosen = pyqtSignal(str)  # The agent's key: "codex" or "claude".
    other = pyqtSignal()  # Use another agent…

    def __init__(self, installed, parent=None):
        super().__init__(parent)
        self.setWindowTitle("A coding agent")
        layout = QVBoxLayout(self)
        if installed:
            question = QLabel("Which one should chat with you in the sidebar?")
        else:
            question = QLabel(
                "Neither Codex nor Claude Code is on this computer yet. Install "
                "one, then choose A coding agent again."
            )
        question.setWordWrap(True)
        layout.addWidget(question)
        self.cards = {}
        for key, name in installed:
            button = QPushButton(name)
            button.setProperty("role", "card")
            button.setProperty("detail", "On this computer")
            button.clicked.connect(lambda _=False, key=key: self._choose(key))
            layout.addWidget(button)
            self.cards[key] = button
        self.another = QPushButton("Use another agent…")
        self.another.clicked.connect(self._other)
        layout.addWidget(self.another)
        layout.addStretch()

    def _choose(self, key):
        self.chosen.emit(key)
        self.accept()

    def _other(self):
        self.accept()
        self.other.emit()
