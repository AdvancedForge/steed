"""Which assistant helps with Steed's small jobs, chosen by you.

Write it for me, Help Me Write, history topics, organizing tabs, and the
ask, decide and watch steps of automations and watches each send one
question to an assistant. With more than one available (a model you added,
Codex, Claude Code), Steed asks once which to use instead of picking quietly,
offering your agent in the sidebar first, and remembers it ("watch_agent");
Agents → Helper Assistant changes it.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
)

from services import agent_once
from ui.html_dialog import HtmlSettingsDialog

QUESTION = (
    "Some small jobs in Steed need an assistant for a moment: suggesting tab "
    "groups, writing a reply for you, checking a page you watch. Which "
    "assistant should do them? You can change it later in Agents → Helper "
    "Assistant."
)


def difference(name):
    """The one line that tells the two apart."""
    return (
        f"{name} is your agent in the sidebar, where it chats and can use your "
        "tabs; as the helper it only answers these questions, with no browser "
        "access."
    )


def choose(config, key):
    """Remember ``key`` as the helper."""
    if key not in dict(agent_once.helper_choices(config)):
        raise ValueError("That assistant is not available.")
    config.set("watch_agent", key)


def ensure(window, then):
    """Call ``then(command)`` with the helper: the one you chose, the only one
    there is, or the one you pick now. ``then(None)`` when there is none."""
    config = window.config
    choices = agent_once.helper_choices(config)
    if agent_once.helper_chosen(config) or not choices:
        then(agent_once.agent_command(config))
        return None
    if len(choices) == 1:
        choose(config, choices[0][0])
        then(agent_once.agent_command(config))
        return None
    dialog = HelperDialog(window, choices, preferred=agent_once.sidebar_helper(config))
    dialog.then = then  # Called with the one you pick (not on Cancel).
    window._present_dialog(dialog, modal=False)
    return dialog


class HelperDialog(HtmlSettingsDialog):
    """Which assistant answers the quick questions; preferred (your agent in
    the sidebar) first, chosen with one click."""

    def __init__(self, window, choices, parent=None, *, preferred=None):
        super().__init__(parent or window)
        self.owner = window
        self.preferred = preferred if preferred in dict(choices) else None
        # Your sidebar agent first.
        self.choices = sorted(choices, key=lambda choice: choice[0] != self.preferred)
        self.then = None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Choose a helper assistant")
        layout = QVBoxLayout(self)
        intro = QLabel(QUESTION)
        intro.setWordWrap(True)
        intro.setProperty("role", "note")
        layout.addWidget(intro)
        if self.preferred is not None:
            note = QLabel(difference(dict(choices)[self.preferred]))
            note.setWordWrap(True)
            layout.addWidget(note)
        self.list = QListWidget()
        for key, label in self.choices:
            self.list.addItem(
                f"{label} (your sidebar agent)" if key == self.preferred else label
            )
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda _: self.use())
        layout.addWidget(self.list)
        row = QDialogButtonBox()
        use = self.use_button = QPushButton()
        use.setProperty("primary", True)
        use.clicked.connect(self.use)
        self.list.currentRowChanged.connect(lambda _: self._name_button())
        self._name_button()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addButton(use, QDialogButtonBox.ButtonRole.AcceptRole)
        row.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        layout.addWidget(row)

    def _name_button(self):
        row = self.list.currentRow()
        self.use_button.setText(
            f"Use {self.choices[row][1]}"
            if 0 <= row < len(self.choices)
            else "Use this one"
        )

    def use(self):
        row = self.list.currentRow()
        if not 0 <= row < len(self.choices):
            return
        config = self.owner.config
        choose(config, self.choices[row][0])
        then = self.then
        self.accept()
        if then is not None:
            then(agent_once.agent_command(config))
