"""New Tab's errands, one question at a time.

Watch a price asks which page has the price, then opens the watch dialog for
it (what to tell you about, how often) over the tab you are on. Fill a form
asks which page has the
form (only tabs with one are offered) and your details for it, then hands
both to your assistant.
"""

from PyQt6 import sip
from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from browser.surfaces.html_dialog import HtmlSettingsDialog

ANOTHER = "__address__"
# How many fields a page has to write your details in: visible boxes for
# text, an email, a phone number, a date. Not a search box (most sites have
# one, under many names), not choices alone (a shop's quantity list and
# "buy once or subscribe", a menu's hidden checkbox), not a password, and
# not a PDF (no form at all).
FIELDS = """(() => {
  if (document.contentType === 'application/pdf') return 0;
  const typed = ['', 'text', 'email', 'tel', 'url', 'date', 'time', 'datetime-local',
    'month', 'week'];
  const searching = /search|query|keyword|\\bfind\\b/i;
  return [...document.querySelectorAll('input, textarea')].filter(field => {
    if (field.disabled || field.readOnly) return false;
    if (field.tagName === 'INPUT' && !typed.includes((field.type || '').toLowerCase()))
      return false;
    const style = getComputedStyle(field), box = field.getBoundingClientRect();
    if (style.visibility !== 'visible' || Number(style.opacity) === 0
        || box.width < 8 || box.height < 8) return false;
    if (field.closest('[role=search], form[action*=search i]')) return false;
    const words = [field.name, field.id, field.placeholder,
      field.getAttribute('aria-label'), field.getAttribute('title')].join(' ');
    return !/^(q|s|k|query)$/i.test(field.name || '') && !searching.test(words);
  }).length;
})()"""
# A page with fewer is no form to fill from your notes (a newsletter box).
FORM_FIELDS = 2
# Tabs that don't answer by then (asleep) aren't offered.
FORM_CHECK_MS = 1500
QUESTIONS = {
    "price": ("Watch a price", "Which page has the price?", "Next"),
    "form": (
        "Fill a form for me",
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
        self.page.addItem("Another page: paste its address below", ANOTHER)
        layout.addWidget(self.page)
        self.checking = None
        # Always there to paste into (round 12, ai: "Watch a price only works
        # on open tabs": the box showed only once "Another page" was chosen).
        self.address_label = QLabel("Or paste a web address")
        layout.addWidget(self.address_label)
        self.address = QLineEdit()
        self.address.setPlaceholderText("e.g. shop.example/kettle")
        self.address.setMaxLength(2000)
        layout.addWidget(self.address)
        # An address typed or pasted is the page; a tab chosen instead clears it.
        self.address.textEdited.connect(self._address_typed)
        self.notes = None
        self.opened = None  # The tab a pasted address opened in.
        if kind == "form":
            layout.addWidget(
                QLabel(
                    "Your details for it: your name, email, what you want, and so "
                    "on (anything left out, your assistant asks for)"
                )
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
        if kind == "form":
            self._find_forms()

    def _find_forms(self):
        """Only tabs with a form to fill are offered (a PDF has none): each
        is asked how many fields it has, and those that don't answer soon
        are left out. With none, the address of the page is asked for."""
        from browser import webengine

        self.checking = {id(tab): None for tab in self.tabs}
        self.go.setEnabled(False)
        self.say("Looking for forms in your tabs…")

        def answered(tab, count):
            if sip.isdeleted(self) or self.checking is None:
                return
            self.checking[id(tab)] = count if isinstance(count, (int, float)) else 0
            if all(value is not None for value in self.checking.values()):
                self._forms_found()

        for tab in self.tabs:
            webengine.run_script(
                tab.page(),
                FIELDS,
                lambda count, tab=tab: answered(tab, count),
                world=webengine.STEED_WORLD,
            )
        QTimer.singleShot(
            FORM_CHECK_MS, lambda: None if sip.isdeleted(self) else self._forms_found()
        )
        if not self.tabs:
            self._forms_found()

    def _forms_found(self):
        if self.checking is None:
            return
        found = {
            key for key, count in self.checking.items() if (count or 0) >= FORM_FIELDS
        }
        self.checking = None
        for index in reversed(range(self.page.count())):
            if self.page.itemData(index) not in (ANOTHER, *found):
                self.page.removeItem(index)
        self.tabs = [tab for tab in self.tabs if id(tab) in found]
        self.go.setEnabled(True)
        self.say(
            ""
            if self.tabs
            else "None of your tabs has a form to fill. Paste the address of "
            "the page with the form."
        )
        self.page.setCurrentIndex(0)
        self._address_shown()

    def _address_shown(self):
        if self.page.currentData() != ANOTHER and self.address.text():
            self.address.clear()
        host = self.presentation_host()
        if host is not None:
            host.publish()

    def _address_typed(self, text):
        if text.strip() and self.page.currentData() != ANOTHER:
            self.page.setCurrentIndex(self.page.findData(ANOTHER))

    def chosen_tab(self):
        return next((t for t in self.tabs if id(t) == self.page.currentData()), None)

    def next(self):
        window = self.window_
        tab = self.chosen_tab()
        # What you answered, kept before the dialog closes.
        kind = self.kind
        notes = self.notes.toPlainText().strip()[:3000] if self.notes else ""
        question = self.fill_form + (f"\n\nMy details:\n{notes}" if notes else "")

        def carry_on(tab):
            """The next step, on the page you chose."""
            if kind == "price":
                window.watch_page(tab)  # What to tell you about, how often.
            else:
                window.ask_agent(tab, question=question, send=True)

        if tab is not None and tab in window.tabs:
            if kind != "price":
                # A form is filled in where you can see it: its tab comes to
                # the front. A price is watched from where you are: the
                # watch form names its page, and no tab changes by itself.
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
