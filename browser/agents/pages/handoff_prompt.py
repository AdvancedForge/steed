"""Showing the person what an agent handed them (browser.ask_person).

The page is theirs at once (the agent waits), and Steed tells them where it
doesn't interrupt: a notification (a note inside Steed when notifications are
off, since the agent waits for them), and on the page a bar: what the agent
needs, in its own short words, with Done and "I can't". Nothing comes to the
front by itself (round 22: a task's tab kept coming forward over what the
person was doing): clicking the notification brings the page, and so does
going to its tab. A task page that is not one of the person's tabs opens then
in the watch window, already in their control (or as a tab from the chat's
Show the page); Return to Agent there counts as Done.
"""

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from browser.agents.pages.handoff import REASONS


class HandoffBar(QFrame):
    """ "Claude Code needs you to solve a check…" above the handed-over tab."""

    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.setObjectName("PasswordBar")  # Same look as Steed's other bars.
        self.setAccessibleName("Agent needs you")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self.label, 1)
        self.done = QPushButton("Done, hand back", self)
        self.done.setProperty("primary", True)
        self.cannot = QPushButton("I can't", self)
        for button in (self.done, self.cannot):
            button.setAutoDefault(False)
            row.addWidget(button)
        self.done.clicked.connect(lambda: self._finish(True))
        self.cannot.clicked.connect(lambda: self._finish(False))
        self.entries = []  # (entry, view, service) waiting in this window
        self.hide()

    def add(self, entry, view, service, text):
        self.entries.append((entry, view, service, text))
        self.tab_changed()

    def remove(self, request_id):
        self.entries = [e for e in self.entries if e[0]["request_id"] != request_id]
        self.tab_changed()

    def _current(self):
        if self.browser._closing or not self.browser.tabs:
            return None
        tab = self.browser.tabs[self.browser.current_tab_index]
        for item in self.entries:
            if not sip.isdeleted(item[1]) and item[1] is tab:
                return item
        return None

    def tab_changed(self):
        item = self._current()
        if item is None:
            self.hide()
            return
        self.label.setText(item[3])
        self.show()

    def _finish(self, done):
        item = self._current()
        if item is None:
            return
        entry, _, service, _ = item
        try:
            service.handoffs.finish(entry["task_id"], entry["request_id"], done=done)
        except Exception as error:  # The page is busy loading, or it ended.
            self.browser.status_bar.showMessage(str(error), 5000)
            return
        self.remove(entry["request_id"])


class HandoffPrompt(QObject):
    """One per task service: brings handed-over pages to the person."""

    def __init__(self, registry, service):
        super().__init__(service)
        self.registry = registry
        self.service = service
        # Notes inside Steed about a request, taken down when it ends.
        self._notes = {}
        service.handoffs.asked.connect(self._asked)
        service.handoffs.ended.connect(self._ended)

    def _agent(self, task_id):
        try:
            return self.registry.agent_providers.agent_label_for(task_id)
        except Exception:
            return "Your agent"

    def text(self, entry):
        need = (
            f"{self._agent(entry['task_id'])} needs you to {REASONS[entry['reason']]}"
        )
        said = f": “{entry['message']}”" if entry["message"] else "."
        where = (
            f" It's ringed on the page ({entry['target']})."
            if entry.get("target")
            else ""
        )
        return f"{need}{said}{where} Do it on this page, then hand it back."

    def _asked(self, entry):
        """The page is the person's now; say so without taking them from
        what they are doing (nothing selected, raised or opened)."""
        session = self.service.backend._session(entry["session_id"])
        view = session.borrowed_view
        window = getattr(view, "browser_window", None) if view is not None else None
        if window is not None and not window._closing and view in window.tabs:
            # Its bar shows on the tab, when they are on it.
            window.handoff_bar.add(entry, view, self.service, self.text(entry))
            looking = (
                window.isActiveWindow()
                and window.tabs[window.current_tab_index] is view
            )
        else:
            watcher = self.service._watchers.get(entry["session_id"])
            looking = False
            if watcher is not None and not sip.isdeleted(watcher):
                # Its tab or watch window, open already: in their hands there.
                self.hand(watcher, entry)
                looking = watcher.isVisible() and watcher.window().isActiveWindow()
        if not looking:
            self._notify(entry)

    def hand(self, watcher, entry):
        """A watch of the page (its tab, the watch window) holds the request:
        the person can use the page there, and Return / Give back is Done."""
        watcher.control_key = entry["key"]
        watcher.handoff_text = self.text(entry)
        watcher.refresh_state()

    def hand_waiting(self, watcher):
        """A watch opened while a request waits (the chat's Show the page)
        holds it too."""
        for entry in self.service.handoffs.waiting():
            if entry["session_id"] == watcher.session_id:
                self.hand(watcher, entry)
                return

    def bring(self, entry):
        """The person chose to go to it (its notification): the page in
        front, a tab of theirs or the watch window."""
        current = self.service.handoffs.requests.get(
            (entry["task_id"], entry["request_id"])
        )
        if current is None or current["state"] != "waiting_for_person":
            return
        session = self.service.backend._sessions.get(entry["session_id"])
        if session is None:
            return
        view = session.borrowed_view
        window = getattr(view, "browser_window", None) if view is not None else None
        if window is not None and not window._closing and view in window.tabs:
            window._switch_tab(window.tabs.index(view))
            if window.isMinimized():
                window.showNormal()
            window.raise_()
            window.activateWindow()
            return
        self._watch(current)

    def _watch(self, entry):
        """Show a task page in the watch window, already in the person's hands."""
        from browser.agents.approvals.task_watch import TaskWatchDialog

        service, session_id = self.service, entry["session_id"]
        dialog = service._watchers.get(session_id)
        if dialog is None:
            view = service.backend.attach_view(session_id)
            parent = next(
                (
                    o.parent()
                    for o in self.registry.owners
                    if getattr(o.parent(), "browser_window_id", None)
                    == self.registry.agent_context().get("window_id")
                ),
                None,
            )
            dialog = TaskWatchDialog(
                service, entry["task_id"], session_id, view, parent
            )
            service._watchers[session_id] = dialog
        # Its Return to Agent hands this request back.
        dialog.control_key = entry["key"]
        dialog.handoff_text = self.text(entry)
        dialog.refresh_state()
        reveal = getattr(dialog, "reveal", None)
        if reveal is not None:
            # The page is a tab you watch (browser/agents/chat/agent_pages): that tab, in front.
            reveal()
            return dialog.window()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog.parent()

    def _notify(self, entry):
        """A notification, as Settings → Notifications says; with agent
        notifications off (or none at all), still a note in the corner of
        the window used last, since the agent waits for them."""
        summary = f"{self._agent(entry['task_id'])} needs you"
        body = entry["message"] or REASONS[entry["reason"]].capitalize()
        if not body.endswith((".", "!", "?", "…")):
            body += "."
        body += " Click to go to its page."

        def go():
            self.bring(entry)

        shown = 0
        try:
            if self.registry.config.get("agent_notifications", True):
                from browser.desktop.notifications import notifications_for

                shown = notifications_for(self.registry).notify(
                    summary, body, on_click=go, kind="needs_me"
                )
            if not shown:
                from browser.desktop.notifications import show_toast
                from browser.window.browser_window import last_used_window

                window = last_used_window(self.registry)
                if window is not None:
                    shown = show_toast(window, summary, body, go, stays=True)
        except Exception:
            return  # No notification service: the bar still shows on the page.
        if isinstance(shown, QObject) and hasattr(shown, "dismiss"):
            # A note inside Steed: it goes when the request ends.
            self._notes[entry["request_id"], entry["task_id"]] = shown

    def _ended(self, entry):
        note = self._notes.pop((entry["request_id"], entry["task_id"]), None)
        if note is not None and not sip.isdeleted(note):
            note.dismiss()
        for owner in self.registry.owners:
            window = owner.parent()
            bar = getattr(window, "handoff_bar", None)
            if bar is not None and not sip.isdeleted(bar):
                bar.remove(entry["request_id"])
        dialog = self.service._watchers.get(entry["session_id"])
        if dialog is not None and not sip.isdeleted(dialog):
            dialog.handoff_text = ""
