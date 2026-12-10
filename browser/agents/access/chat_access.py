"""One chat's access, in one compact view (round 15).

A chat holds several grants at once (browser/agents/access/chat_grants). Here each is one
plain line ("Codex may read wikipedia.org in a private window"), with its time
left, the pages it keeps open and the memory they use, and Revoke beside it:
revoking one ends it and its pages, and leaves the others. Reached from the
chat's ⋯ menu (What it may do…) and the banner over a tab an agent uses.
"""

from PyQt6 import sip
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from browser.agents.access.chat_grants import TABS, grant_words, time_left
from browser.surfaces.html_dialog import HtmlSettingsDialog


def grant_pages(service, task_id, grant):
    """The chat's open pages working under a grant (a LiveGrant)."""
    lookup = getattr(service.backend, "session_grant", None)
    pages = []
    for session_id, owner in list(service._sessions.items()):
        if owner != task_id or lookup is None:
            continue
        try:
            if lookup(session_id) is grant:
                pages.append(session_id)
        except (KeyError, RuntimeError):
            continue
    return pages


def pages_memory(service, sessions):
    """The memory the pages' own processes use, in MB (measured: their
    proportional share), or None when it can't be read. Your own tabs aren't
    counted: they were open before."""
    from browser.engine.memory_modes import _pss_kb

    pids = set()
    for session_id in sessions:
        try:
            if service.backend.live_view(session_id) is not None:
                continue
            page = service.backend._session(session_id).page
            pid = page.renderProcessPid()
        except (KeyError, RuntimeError, AttributeError):
            continue
        if pid:
            pids.add(pid)
    if not pids:
        return None
    total = sum(_pss_kb(pid) for pid in pids)
    return round(total / 1024) if total else None


def access_entries(service, task_id, name="The agent"):
    """Each of a chat's grants the person can see now, waiting ones first:
    {"grant_id", "words", "details", "kind", "pending", "pages"}."""
    held = dict(service._grants.all(task_id))
    rows = []
    for record in service.store.grants(task_id):
        words = grant_words(record.scope, record.kind, name)
        if record.status == "requested":
            asked = words.replace(" may ", " asks to ", 1)
            rows.insert(
                0,
                {
                    "grant_id": record.grant_id,
                    "words": asked,
                    "details": "Waiting for your answer",
                    "kind": record.kind,
                    "pending": True,
                    "pages": 0,
                },
            )
            continue
        grant = held.get(record.grant_id)
        if record.status != "approved" or grant is None:
            continue
        pages = grant_pages(service, task_id, grant)
        details = [time_left(record.expires_at)]
        if record.kind == TABS:
            tabs = len(service.live_tabs.controlled(task_id))
            details.append(f"{tabs} tab" + ("" if tabs == 1 else "s"))
        else:
            count = len(pages)
            details.append(
                "no pages open"
                if not count
                else f"{count} page open"
                if count == 1
                else f"{count} pages open"
            )
            memory = pages_memory(service, pages)
            if memory:
                details.append(f"about {memory} MB")
        rows.append(
            {
                "grant_id": record.grant_id,
                "words": words,
                "details": " · ".join(d for d in details if d),
                "kind": record.kind,
                "pending": False,
                "pages": len(pages),
            }
        )
    return rows


class ChatAccessDialog(HtmlSettingsDialog):
    """What one chat's agent may do now, each grant with Revoke."""

    def __init__(self, service, task_id, name="The agent", parent=None):
        super().__init__(parent)
        self.service, self.task_id, self.name = service, task_id, name
        self.request_key = "access:" + task_id
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(
            "What the agent may do" if name == "The agent" else f"What {name} may do"
        )
        self.resize(520, 420)
        layout = QVBoxLayout(self)
        self.list = QWidget()
        self.rows = QVBoxLayout(self.list)
        self.rows.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.list)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setProperty("role", "note")
        layout.addWidget(self.status)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close)
        layout.addLayout(bottom)
        self.revoke_buttons = {}
        self._shown = None
        service.changed.connect(self.refresh)
        self.finished.connect(lambda _: self._disconnect())
        self.refresh()

    def _disconnect(self):
        try:
            self.service.changed.disconnect(self.refresh)
        except (TypeError, RuntimeError):
            pass

    def refresh(self):
        if sip.isdeleted(self) or self.service._closed or self.service.failure:
            return
        try:
            entries = access_entries(self.service, self.task_id, self.name)
        except (KeyError, ValueError, RuntimeError):
            entries = []
        shown = [(e["grant_id"], e["words"], e["details"]) for e in entries]
        if shown == self._shown:
            return
        self._shown = shown
        while self.rows.count():
            item = self.rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.revoke_buttons = {}
        if not entries:
            empty = QLabel(
                "It has no access now. When it asks, the request shows here."
            )
            empty.setWordWrap(True)
            self.rows.addWidget(empty)
            return
        for entry in entries:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 4, 0, 4)
            words = QVBoxLayout()
            sentence = QLabel(entry["words"])
            sentence.setTextFormat(Qt.TextFormat.PlainText)
            sentence.setWordWrap(True)
            words.addWidget(sentence)
            details = QLabel(entry["details"])
            details.setTextFormat(Qt.TextFormat.PlainText)
            details.setProperty("role", "note")
            words.addWidget(details)
            line.addLayout(words, 1)
            if not entry["pending"]:
                revoke = QPushButton("Revoke")
                revoke.setToolTip(
                    "Ends this access and its pages; the rest stays as it is"
                )
                revoke.clicked.connect(
                    lambda _=False, grant_id=entry["grant_id"]: self.revoke(grant_id)
                )
                line.addWidget(revoke)
                self.revoke_buttons[entry["grant_id"]] = revoke
            self.rows.addWidget(row)

    def revoke(self, grant_id):
        try:
            # The chat goes on, whatever is revoked here.
            self.service.revoke_grant(self.task_id, grant_id, keep_task=True)
        except (ValueError, KeyError, RuntimeError) as error:
            self.status.setText(f"It couldn't be revoked: {error}")
            return
        self.status.setText("Revoked. Its other access stays as it was.")
        self.refresh()
