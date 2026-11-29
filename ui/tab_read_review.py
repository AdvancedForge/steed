"""Your agent asks to read the tab you have open, once: the page, one
sentence on what it gets, the details on request, then Allow or Deny (the
pattern every agent permission uses, ui.permission_prompt)."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout

from services.tab_reading import TEXT_LIMIT
from services.task_policy import TaskPermissionError
from ui import permission_prompt
from ui.html_dialog import HtmlSettingsDialog


class TabReadReviewDialog(HtmlSettingsDialog):
    def __init__(self, service, request, parent=None):
        super().__init__(parent)
        from ui.tab_control import agent_label

        self.service, self.request = service, request
        self.task_id = request.task_id
        self.request_key = request.request_key
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        agent = agent_label(getattr(service, "profiles", None), request.task_id)
        self.setWindowTitle(
            "Let your agent read this page?"
            if agent == "the agent"
            else f"Let {agent} read this page?"
        )
        layout = QVBoxLayout(self)
        page = QLabel(f"{request.title}\n{request.url}")
        page.setTextFormat(Qt.TextFormat.PlainText)
        page.setWordWrap(True)
        page.setProperty("role", "quote")
        layout.addWidget(page)
        layout.addWidget(
            permission_prompt.sentence(
                "It gets this page's text once, to answer you, and can't click, "
                "type, go anywhere or see your other tabs."
            )
        )
        _, more = permission_prompt.details(self, layout)
        exact = QLabel(
            f"It gets the page's title, address and up to {TEXT_LIMIT:,} "
            "characters of its text, which Steed doesn't keep. What you typed "
            "into forms is left out.\n"
            "Whether Steed asks first is up to you, in Access & permissions → "
            "Read and browse pages: Ask every time, Always for public websites, "
            "or Never."
        )
        exact.setWordWrap(True)
        exact.setProperty("role", "note")
        more.addWidget(exact)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.allow_button, self.deny_button = permission_prompt.decision(layout)
        self.allow_button.clicked.connect(self.apply)
        self.deny_button.clicked.connect(self.decline)

    def _decide(self, approve):
        try:
            self.service.tab_reading.resolve(
                self.task_id, self.request.request_id, approve=approve
            )
        except (ValueError, KeyError, TaskPermissionError) as error:
            self.status.setText(str(error))
            return
        self.accept()

    def apply(self):
        self._decide(True)

    def decline(self):
        self._decide(False)
