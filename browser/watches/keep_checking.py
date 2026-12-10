"""Keep checking while Steed is closed: the question after your first watch,
and its row on the Watches page (Settings → Watches)."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from browser.watches import background_watches as background

QUESTION = (
    "It adds a small timer to this computer (systemd's {unit}.timer): every 15 "
    "minutes it checks the watches that are due, tells you on your desktop, "
    "and quits. It does nothing while Steed is open, and what it found is here "
    "when you open Steed. " + background.COST + " You can change this on the "
    "Watches page; turning it off removes the timer."
)


def ask(window, config):
    """After your first watch: keep checking while Steed is closed? Asked
    once; only Keep checking adds the timer."""
    from browser.surfaces.prompts import MessageBox

    box = MessageBox(window)
    box.setWindowTitle("Keep checking while Steed is closed?")
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText("Steed can check your watches while it's closed, too.")
    box.setInformativeText(QUESTION.format(unit=background.unit(config.config_dir)))
    keep = box.addButton("Keep checking", MessageBox.ButtonRole.AcceptRole)
    keep.setProperty("primary", True)
    only = box.addButton("Only while Steed is open", MessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(only)
    config.set("watch_background_asked", True)
    try:
        box.exec()
        chosen = box.clickedButton() is keep
    finally:
        box.deleteLater()
    if not chosen:
        return False
    try:
        background.choose(config, "timer")
    except (OSError, ValueError) as error:
        MessageBox.warning(
            window,
            "Keep checking while Steed is closed",
            f"Steed couldn't add its timer: {error} The Watches page lets "
            "you try again, or run the check from your own scheduler.",
        )
        return False
    return True


def should_ask(config):
    """Ask after a watch is added: not asked before, still off, and a timer
    can be added here (elsewhere the Watches page offers your own scheduler)."""
    return (
        not config.get("watch_background_asked", False)
        and background.mode(config) == "off"
        and not background.available()
    )


class KeepChecking(QWidget):
    """Watches → Keep checking while Steed is closed: only while it's open, a
    timer on this computer, or your own scheduler (with the command)."""

    def __init__(self, config, parent=None, on_change=None):
        super().__init__(parent)
        self.config = config
        self.on_change = on_change
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel("Keep checking while Steed is closed")
        layout.addWidget(label)
        self.choice = QComboBox()
        self.choice.setAccessibleName("Keep checking while Steed is closed")
        for value, text in background.CHOICES:
            self.choice.addItem(text, value)
        label.setBuddy(self.choice)
        layout.addWidget(self.choice)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setProperty("role", "note")
        layout.addWidget(self.note)
        row = QHBoxLayout()
        self.command = QLineEdit(background.command_line(config.config_dir))
        self.command.setReadOnly(True)
        self.command.setAccessibleName("The command to run")
        row.addWidget(self.command, 1)
        self.copy = QPushButton("Copy command")
        self.copy.clicked.connect(self._copy)
        row.addWidget(self.copy)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.choice.currentIndexChanged.connect(self._chosen)
        self.refresh()

    def refresh(self):
        chosen = background.mode(self.config)
        self.choice.blockSignals(True)
        self.choice.setCurrentIndex(max(0, self.choice.findData(chosen)))
        self.choice.blockSignals(False)
        # No timer can be added here (no systemd session…): its choice is
        # greyed out, saying why, as the note under it does; unless it is
        # the one in use.
        why = background.available() if chosen != "timer" else ""
        timer = self.choice.model().item(self.choice.findData("timer"))
        timer.setEnabled(not why)
        timer.setToolTip(why)
        own = chosen == "own"
        self.command.setVisible(own)
        self.copy.setVisible(own)
        if chosen == "timer":
            said = (
                f"A timer on this computer ({background.unit(self.config.config_dir)}"
                ".timer, systemd) wakes every 15 minutes, checks the watches that "
                "are due and quits; it does nothing while Steed is open. "
                "Choosing Only while Steed is open removes it."
            )
        elif own:
            said = (
                "Run this command from a scheduler of your own (cron, your own "
                "systemd unit…) as often as you like: it does nothing while "
                "Steed is open or when no watch is due."
            )
        else:
            why = background.available()
            said = "Nothing is checked while Steed is closed." + (
                f" {why}" if why else ""
            )
        self.note.setText(f"{said} {background.COST}")

    def _chosen(self, _index):
        value = self.choice.currentData()
        try:
            background.choose(self.config, value)
        except (OSError, ValueError) as error:
            self.status.setText(f"Couldn't add the timer: {error}")
        else:
            self.status.setText(
                {
                    "timer": "Added the timer: watches are checked while Steed "
                    "is closed.",
                    "own": "Nothing added to this computer: run the command "
                    "above from your scheduler.",
                }.get(value, "Watches are checked only while Steed is open.")
            )
        self.refresh()
        if self.on_change is not None:
            self.on_change()

    def _copy(self):
        QApplication.clipboard().setText(self.command.text())
        self.status.setText("Copied the command.")
