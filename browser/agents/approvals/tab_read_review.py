"""Your agent asks to read the tab you have open, once: the page, one
sentence on what it gets, the details on request, then Allow or Deny (the
pattern every agent permission uses, browser.agents.approvals.permission_prompt)."""

from urllib.parse import urlsplit

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout

from browser.agents.approvals import permission_prompt
from browser.agents.pages.tab_reading import TEXT_LIMIT
from browser.agents.tasks.task_policy import TaskPermissionError
from browser.surfaces.html_dialog import HtmlSettingsDialog


class TabReadReviewDialog(HtmlSettingsDialog):
    def __init__(self, service, request, parent=None):
        super().__init__(parent)
        from browser.agents.access.tab_control import agent_label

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
            "Whether Steed asks first is up to you: Settings → Agents → How much "
            "agents ask first, and a rule for each site in Agent permissions."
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
        self.choices = permission_prompt.site_choices(
            layout,
            service=service,
            task_id=request.task_id,
            hosts=[urlsplit(request.url).hostname],
            allow=self.apply,
            deny=self.decline,
        )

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
