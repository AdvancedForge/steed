"""New Tab's errands, one question at a time.

Watch a price asks which page has the price, then opens the watch dialog for
it (what to tell you about, how often). Fill a form asks which page has the
form and what your notes say, then hands both to your assistant.
"""

from PyQt6 import sip
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ui.html_dialog import HtmlSettingsDialog

ANOTHER = "__address__"
QUESTIONS = {
    "price": ("Watch a price", "Which page has the price?", "Next"),
    "form": (
        "Fill a form from my notes",
        "Which page has the form?",
        "Ask my assistant",
    ),
}


class ErrandDialog(HtmlSettingsDialog):
    def __init__(self, window, kind, fill_form=""):
        super().__init__(window)
        self.window_, self.kind, self.fill_form = window, kind, fill_form
        title, question, go = QUESTIONS[kind]
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(question))
        # Your web tabs, the one you used last first.
        self.tabs = sorted(
            (t for t in window.tabs if t.url().scheme() in ("http", "https")),
            key=lambda t: -getattr(t, "last_active", 0),
        )
        self.page = QComboBox()
        for tab in self.tabs:
            name = (tab.title() or tab.url().host())[:70]
            self.page.addItem(f"{name} ({tab.url().host()})", id(tab))
        self.page.addItem("Another page: I'll paste its address", ANOTHER)
        layout.addWidget(self.page)
        self.address = QLineEdit()
        self.address.setPlaceholderText("The page's address, e.g. shop.example/kettle")
        self.address.setMaxLength(2000)
        layout.addWidget(self.address)
        self.notes = None
        self.opened = None  # The tab a pasted address opened in.
        if kind == "form":
            layout.addWidget(
                QLabel("Your notes: your name, email, what you want, and so on")
            )
            self.notes = QPlainTextEdit()
            layout.addWidget(self.notes)
            hint = QLabel(
                "Your assistant fills in the form from these and doesn't send "
                "it: you check it first."
            )
            hint.setWordWrap(True)
            hint.setProperty("role", "note")
            layout.addWidget(hint)
        else:
            hint = QLabel(
                "Next, say what price to tell you about and how often to look."
            )
            hint.setWordWrap(True)
            hint.setProperty("role", "note")
            layout.addWidget(hint)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.go = QPushButton(go)
        self.go.setProperty("primary", True)
        self.go.clicked.connect(self.next)
        buttons.addWidget(cancel)
        buttons.addWidget(self.go)
        layout.addLayout(buttons)
        self.page.currentIndexChanged.connect(lambda _: self._address_shown())
        self._address_shown()

    def _address_shown(self):
        self.address.setVisible(self.page.currentData() == ANOTHER)
        host = self.presentation_host()
        if host is not None:
            host.publish()

    def chosen_tab(self):
        return next((t for t in self.tabs if id(t) == self.page.currentData()), None)

    def next(self):
        window = self.window_
        tab = self.chosen_tab()
        # What you answered, kept before the dialog closes.
        kind = self.kind
        notes = self.notes.toPlainText().strip()[:3000] if self.notes else ""
        question = self.fill_form + (f"\n\nMy notes:\n{notes}" if notes else "")

        def carry_on(tab):
            """The next step, on the page you chose."""
            if kind == "price":
                window.watch_page(tab)  # What to tell you about, how often.
            else:
                window.ask_agent(tab, question=question, send=True)

        if tab is not None and tab in window.tabs:
            window._switch_tab(window.tabs.index(tab))
            self.accept()
            carry_on(tab)
            return
        url = QUrl.fromUserInput(self.address.text().strip())
        if url.scheme() not in ("http", "https") or not url.host():
            self.say("Enter the address of a web page.")
            return
        # A page that didn't open is tried again in its tab, not a new one.
        tab = self.opened if self.opened in window.tabs else None
        if tab is not None:
            tab.setUrl(url)
        else:
            tab = self.opened = window._new_tab(url=url.toString(), return_tab=True)
        if tab is None:
            self.accept()
            return
        # The dialog waits for the page: the next step once it is there, or
        # why it isn't, here, with the address to fix.
        self.go.setEnabled(False)
        self.say("Opening the page…")

        def loaded(ok, tab=tab):
            tab.loadFinished.disconnect(loaded)
            if sip.isdeleted(self) or not self.isVisible() or window._closing:
                return  # You closed the dialog meanwhile.
            self.go.setEnabled(True)
            if tab not in window.tabs:
                self.say("The page was closed. Enter its address again.")
            elif ok:
                self.accept()
                carry_on(tab)
            else:
                # An address that doesn't exist (a 404) loads its site's own
                # "not found" page: its title says why.
                said = " ".join(tab.title().split())[:80]
                shown = said and said not in (url.toString(), url.host())
                self.say(
                    "That page didn't open"
                    + (f" (it says “{said}”)" if shown else "")
                    + ". Check the address, or choose one of your tabs."
                )

        tab.loadFinished.connect(loaded)

    def say(self, text):
        self.error.setText(text)
        host = self.presentation_host()
        if host is not None:
            host.publish()
