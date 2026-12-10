"""Compare Tabs with Agent: the tabs you tick, attached to a message for your
agent that you finish with your question ("which is best for me?"); their
text goes when you send it. Summarise (New Tab's errand) sends the tabs you
leave ticked to a new chat at once, as attachments. Only the tabs you tick
are shared, and only their visible text, cut to fit one message."""

from PyQt6 import sip
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from browser.reading.page_text import attached_pages, read_tab_text

MAX_TABS = 6


SUMMARISE = (
    "Summarise each of these pages in a line or two, then say what they have in common."
)
# What the message box holds for a comparison, ready for your question; the
# tabs go with it as chips.
COMPARE = "Compare these tabs: "


class CompareDialog(QDialog):
    def __init__(self, window, parent=None, *, summarise=False):
        super().__init__(parent or window)
        self.window_ = window
        # Summarise (New Tab's errand): every web tab ticked, up to the limit,
        # so you see which pages go before anything is sent.
        self.summarise = summarise
        self.setWindowTitle(
            "Summarise tabs with agent" if summarise else "Compare tabs with agent"
        )
        layout = QVBoxLayout(self)
        intro = QLabel(
            f"Untick any you'd rather keep to yourself (up to {MAX_TABS}). Their "
            "text goes to your agent, which summarises each one."
            if summarise
            else f"Tick up to {MAX_TABS} tabs. They go with a message to your agent "
            "that you finish with your question."
        )
        intro.setWordWrap(True)
        intro.setProperty("role", "note")
        layout.addWidget(intro)
        self.list = QListWidget()
        current = window._current_browser_tab()
        for tab in window.tabs:
            if tab.url().scheme() not in ("http", "https"):
                continue
            host = tab.url().host().removeprefix("www.")
            title = tab.title() or host
            item = QListWidgetItem(f"{title} ({host})" if host not in title else title)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            chosen = (
                self.list.count() < MAX_TABS
                if summarise
                else tab is current or tab is window.split_tab
            )
            item.setCheckState(
                Qt.CheckState.Checked if chosen else Qt.CheckState.Unchecked
            )
            item.setData(Qt.ItemDataRole.UserRole, tab.tab_id)
            self.list.addItem(item)
        layout.addWidget(self.list)
        self.status = QLabel("" if self.list.count() else "Open some web pages first.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.go = QPushButton("Summarise" if summarise else "Compare")
        self.go.setProperty("primary", True)
        self.go.clicked.connect(self.compare)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.go)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def chosen(self):
        ids = {
            self.list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        }
        return [tab for tab in self.window_.tabs if tab.tab_id in ids]

    def compare(self):
        tabs = self.chosen()
        if len(tabs) < (1 if self.summarise else 2):
            self.status.setText(
                "Tick at least one tab."
                if self.summarise
                else "Tick at least two tabs."
            )
            return
        if len(tabs) > MAX_TABS:
            self.status.setText(f"Tick at most {MAX_TABS} tabs.")
            return
        if not self.summarise:
            self._draft(tabs)
            return
        self.go.setEnabled(False)
        self.status.setText("Reading the pages…")
        # Kept now: a tab may close while it is read.
        about = [(tab.title(), tab.url().toString()) for tab in tabs]
        texts = {}

        def finish():
            # None for a tab that did not answer in time: the message says so.
            filled = [(*about[i], texts[i]) for i in range(len(tabs))]
            # A summary is a request of its own: a new chat, your words, and
            # the pages as attachments (shown as chips), sent at once.
            self._start_chat(
                lambda window: window.agent_message(
                    attached_pages(SUMMARISE, filled), send=True, new_chat=True
                ),
                "A new chat could not start.",
            )

        def got(index, text):
            if sip.isdeleted(self):
                return
            texts[index] = text
            if len(texts) == len(tabs):
                finish()

        # A sleeping tab is woken (an unloaded one loads again) and read once
        # it has; one that does not answer in time goes without its text.
        for index, tab in enumerate(tabs):
            read_tab_text(
                tab,
                getattr(self.window_, "config", None),
                lambda text, index=index: got(index, text),
            )

    def _draft(self, tabs):
        """Compare: the message box ready for your question ("Compare these
        tabs: "), with the tabs attached as chips. Their text is read as you
        send it and goes to the agent only, with how to read on where a page
        is cut short: none of it shows in the box (everyday review, round 11:
        the box filled with page text and "call browser.read_tab…")."""
        window = self.window_
        current = window._current_browser_tab()
        # A chat about another page is left to itself, as for Ask Agent.
        about = (
            current.url().adjusted(QUrl.UrlFormattingOption.RemoveFragment).toString()
            if current in tabs
            else None
        )
        task = self._start_chat(
            lambda window: window.agent_message(COMPARE, about=about),
            "A chat could not start.",
        )
        sidebar = getattr(window, "agent_sidebar", None)
        if task is not None and sidebar is not None:
            sidebar.attach_tabs(task, tabs)

    def _start_chat(self, start, failed):
        """start(window): the chat for these tabs, or None. Meanwhile this
        dialog is out of sight, so a question starting it asks (no room for
        another chat: "Close a chat?") comes alone, never over it (round 12,
        ai: a dialog over a dialog, its Cancel under the question's own). It
        closes once the chat is there, or comes back saying why there is
        none, to try again. The chat's task, or None."""
        window = self.window_
        host = getattr(self, "_html_host", None)
        shown = (
            host
            if host is not None
            and not sip.isdeleted(host)
            and not host.closed
            and host.isVisible()
            else None
        )
        if shown is not None:
            shown.hide()
        task = start(window)
        if sip.isdeleted(self):
            return task
        if task is not None:
            self.accept()
            return task
        if shown is not None and not sip.isdeleted(shown) and not shown.closed:
            shown.show()
        sidebar = getattr(window, "agent_sidebar", None)
        self.status.setText(getattr(sidebar, "_error", "") or failed)
        self.go.setEnabled(True)
        return None
