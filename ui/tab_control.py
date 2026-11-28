"""Give tab control…: which of your tabs an agent may use, in plain words."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ui.html_dialog import HtmlSettingsDialog

_ERRORS = (ValueError, RuntimeError, OSError, PermissionError, KeyError)


def website_tabs(window):
    """The current profile's website tabs, as Give tab control shares them."""
    name = window.profile_manager.current_profile_name
    service = window.profile_manager.registry.tasks
    return [
        tab
        for owner in service.profiles.owners
        if owner.current_profile_name == name
        for tab in getattr(owner.parent(), "tabs", ())
        if not getattr(tab, "agent_panel", False)
        and not tab.workspace_name
        and tab.url().scheme() in ("http", "https")
    ]


class TabControlDialog(HtmlSettingsDialog):
    """Choose the tabs to hand to the chat's agent."""

    def __init__(self, window, task_id, agent="the agent"):
        super().__init__(window)
        self.window_, self.task_id, self.agent = window, task_id, agent
        self.setWindowTitle(f"Let {agent} use your tabs?")
        layout = QVBoxLayout(self)
        intro = QLabel(
            f"{agent} will be able to read and work in the tabs you choose, "
            "with your sign-ins. You can keep browsing; Take Back above a tab "
            "stops it at any time."
        )
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(intro)
        layout.addWidget(QLabel("Which tabs"))
        self.which = QComboBox()
        tab = window.tabs[window.current_tab_index] if window.tabs else None
        if getattr(tab, "agent_panel", False):
            tab = getattr(tab, "agent_source", None)
        title = (tab.title() or tab.url().host()) if tab is not None else ""
        self.which.addItem(f"This tab: {title[:60]}" if title else "This tab", False)
        count = len(website_tabs(window))
        self.which.addItem(
            f"All {count} website tabs in this profile"
            if 1 < count <= 10
            else "All website tabs in this profile (up to 10)",
            True,
        )
        layout.addWidget(self.which)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.give_button = QPushButton("Continue")
        self.give_button.setProperty("primary", True)
        self.give_button.clicked.connect(self.give)
        buttons.addWidget(cancel)
        buttons.addWidget(self.give_button)
        layout.addLayout(buttons)

    def give(self):
        try:
            self.window_.delegate_tabs(
                self.task_id, whole_profile=bool(self.which.currentData())
            )
        except _ERRORS as error:
            self.error.setText(str(error) or "The tabs could not be shared.")
            host = self.presentation_host()
            if host is not None:
                host.publish()
            return
        self.accept()
