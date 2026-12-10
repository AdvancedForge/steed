"""One clear approval for an agent-requested live-tab takeover, in the
pattern every agent permission uses (browser.agents.approvals.permission_prompt)."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QLabel

from browser.agents.access.tab_control import TabControl, agent_label, tab_list, ticked
from browser.agents.approvals import permission_prompt
from browser.agents.pages.live_control import resolve
from browser.agents.tasks.task_policy import MAX_SHARED_TABS


class LiveControlDialog(TabControl):
    def __init__(self, service, record, parent=None):
        super().__init__(parent)
        self.service, self.record = service, record
        self.task_id = record.task_id
        self.request_key = record.request_key
        self.agent = agent_label(service.profiles, record.task_id)
        self.offered = [v() for v in record.views if v() is not None]
        self.setWindowTitle(
            f"Let {self.agent} use "
            + (
                "this tab?"
                if len(self.offered) == 1
                else f"these {len(self.offered)} tabs?"
            )
        )
        self.resize(510, 420)
        config = getattr(service.profiles, "config", None)
        if len(self.offered) == 1:
            asked = QLabel(self.offered[0].title()[:160] or "Untitled website")
            asked.setTextFormat(Qt.TextFormat.PlainText)
            asked.setWordWrap(True)
            asked.setProperty("role", "quote")
            intro = (asked,)
            self.tab_list = None
        else:
            # Several tabs: each with a tick; untick any you keep to yourself.
            note = (
                "Untick any you'd rather keep to yourself."
                if not record.left_out
                else f"Untick any you'd rather keep to yourself. "
                f"{record.left_out} more you used less recently aren't offered: "
                f"Steed hands over up to {MAX_SHARED_TABS} at once."
            )
            self.tabs_note = QLabel(note)
            self.tabs_note.setWordWrap(True)
            self.tab_list = tab_list(self.offered)
            self.tab_list.itemChanged.connect(lambda _: self.update_text())
            intro = (self.tabs_note, self.tab_list)
        self.build(config, intro)
        self.allow_button, self.deny_button = self.give_button, self.cancel_button
        self.choices = permission_prompt.site_choices(
            self.layout(),
            service=service,
            task_id=record.task_id,
            hosts=[v.url().host() for v in self.offered],
            allow=lambda: self.decide(True),
            deny=lambda: self.decide(False),
        )
        self.update_text()
        self.finished.connect(
            lambda result: (
                resolve(service, record, approve=False)
                if result == QDialog.DialogCode.Rejected and record.state == "requested"
                else None
            )
        )

    def views(self):
        if self.tab_list is None:
            return list(self.offered)
        return ticked(self.tab_list, self.offered)

    def profile(self):
        return self.record.profile

    def give(self):
        self.decide(True)

    def decide(self, approve):
        try:
            result = resolve(
                self.service,
                self.record,
                approve=approve,
                send_forms=self.send_forms,
                chosen=self.views() if approve and self.tab_list is not None else None,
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
