"""One clear approval for an agent-requested live-tab takeover."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QLabel

from services.live_control import resolve
from ui.tab_control import TabControl, agent_label, capital


class LiveControlDialog(TabControl):
    def __init__(self, service, record, parent=None):
        super().__init__(parent)
        self.service, self.record = service, record
        self.task_id = record.task_id
        self.request_key = record.request_key
        self.agent = agent_label(service.profiles, record.task_id)
        self.setWindowTitle(f"Let {self.agent} use your tabs?")
        self.resize(510, 420)
        titles = [
            v().title()[:160] or "Untitled website"
            for v in record.views
            if v() is not None
        ]
        asked = QLabel(
            f"{capital(self.agent)} asks to use "
            + ("this tab" if len(titles) == 1 else f"these {len(titles)} tabs")
            + ": "
            + ", ".join(titles)
        )
        asked.setTextFormat(Qt.TextFormat.PlainText)
        asked.setWordWrap(True)
        asked.setProperty("role", "quote")
        config = getattr(service.profiles, "config", None)
        self.build(config, (asked,))
        self.cancel_button.setText("Decline")
        self.cancel_button.setDefault(True)
        self.give_button.setAutoDefault(False)
        self.allow_button = self.give_button
        self.update_text()
        self.finished.connect(
            lambda result: (
                resolve(service, record, approve=False)
                if result == QDialog.DialogCode.Rejected and record.state == "requested"
                else None
            )
        )

    def views(self):
        return [v() for v in self.record.views if v() is not None]

    def profile(self):
        return self.record.profile

    def give(self):
        self.decide(True)

    def decide(self, approve):
        try:
            result = resolve(
                self.service, self.record, approve=approve, send_forms=self.send_forms
            )
        except (ValueError, RuntimeError, OSError) as error:
            self.failed(error)
            return
        if result["state"] == "stale":
            self.error.setText(
                "The selected window or tabs changed. Ask the agent to request "
                "control again."
            )
            self.allow_button.setEnabled(False)
            self._republish()
            return
        if approve:
            self.remember_choice()
        self.accept()
