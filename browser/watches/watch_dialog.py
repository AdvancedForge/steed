"""Watch with Agent: what to keep an eye on, what matters, how often, and
optionally what your agent should then do about it."""

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from browser.agents.providers.agent_once import agent_name
from browser.watches.background_watches import how_it_looks
from browser.watches.watches import AMOUNT, INTERVAL_LABELS, at_word


def price_example(text):
    """The example of what to tell you about, in the page's own currency: an
    amount just under the first price it shows (round 9: "$50" on a page
    priced in pounds), or None without a price."""
    found = AMOUNT.search((text or "")[:3000])
    if found is None:
        return None
    price = float(found["number"].replace(",", ""))
    unit = 10 ** max(0, len(str(int(price))) - 2)
    under = int(price // unit * unit)
    if under >= price:
        under -= unit
    amount = f"{under:,}" if under > 0 else found["number"]
    return f"e.g. when it's under {found['currency']}{amount} (empty: any change)"


def examples(text, part=False):
    """The examples in the form, fitting what is watched: a price where it
    shows one; for words (a part you selected, a page without a price), a
    change in them (round 9: "under $50" for a sentence about horses).
    (what to tell you about, then)."""
    price = price_example(text)
    if price:
        return price, "e.g. summarise what changed, or compare it with similar offers"
    return (
        (
            "e.g. when a number or date in it changes"
            if part
            else "e.g. when something new is added, or a date changes"
        )
        + " (empty: any change)",
        "e.g. summarise what changed",
    )


class WatchDialog(QDialog):
    watched = pyqtSignal(dict)

    def __init__(
        self,
        service,
        url,
        profile,
        title,
        selector,
        text,
        *,
        selected=None,
        parent=None,
        editing=None,
    ):
        super().__init__(parent)
        self.service = service
        self.url, self.profile, self.title_ = url, profile, title
        self.selector, self.text = selector, text
        self.editing = editing  # A watch to change, from the Watches page.
        self.setWindowTitle("Edit watch" if editing else "Watch with agent")
        layout = QVBoxLayout(self)
        watched = QLabel(
            f"“{at_word(selected, 160)}”\n{title}"
            if selected
            else f"{title or url}\n{QUrl(url).host()}"
        )
        watched.setTextFormat(Qt.TextFormat.PlainText)
        watched.setWordWrap(True)
        watched.setProperty("role", "quote")
        layout.addWidget(watched)
        layout.addWidget(QLabel("What should Steed tell you about?"))
        self.instruction = QLineEdit()
        told, then = examples(text, part=bool(selected or selector))
        self.instruction.setPlaceholderText(told)
        self.instruction.setMaxLength(400)
        layout.addWidget(self.instruction)
        layout.addWidget(QLabel("How often to look"))
        self.every = QComboBox()
        for key, label in INTERVAL_LABELS.items():
            self.every.addItem(label, key)
        self.every.setCurrentIndex(list(INTERVAL_LABELS).index("hourly"))
        layout.addWidget(self.every)
        layout.addWidget(QLabel("Then (optional)"))
        self.then = QLineEdit()
        self.then.setPlaceholderText(then)
        self.then.setMaxLength(400)
        layout.addWidget(self.then)
        self.then_now = QCheckBox("Start without asking me first")
        self.then_now.setToolTip(
            "Off: the notification asks before your agent starts. Either way it "
            "asks your permission before acting on a site."
        )
        self.then_now.setEnabled(False)
        # Greyed until there is something to start, but always in its place:
        # appearing as you typed moved the Watch button under the pointer.
        self.then_now.setProperty("keep_place", True)
        self.then.textChanged.connect(
            lambda text: self.then_now.setEnabled(bool(text.strip()))
        )
        layout.addWidget(self.then_now)
        # Where and when it looks, plainly: with your sign-ins, on its own
        # (not in your tab), and whether also while Steed is closed.
        config = getattr(service.registry, "config", None)
        where = QLabel(how_it_looks(config) + " This tab can go elsewhere or close.")
        where.setWordWrap(True)
        where.setProperty("role", "warning")
        layout.addWidget(where)
        agent = service.agent()
        note = QLabel(
            f"When the page changes, {agent_name(agent)} decides whether it is what "
            "you asked about. It sees only the before and after text."
            if agent
            else "No agent to judge changes was found (add a model under Use any "
            "model in the agent sidebar, or install a coding agent), so Steed "
            "will tell you about any change."
        )
        note.setWordWrap(True)
        note.setProperty("role", "note")
        layout.addWidget(note)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        if editing:
            self.instruction.setText(editing.get("instruction", ""))
            index = self.every.findData(editing.get("every"))
            self.every.setCurrentIndex(max(index, 0))
            self.then.setText(editing.get("then", ""))
            self.then_now.setChecked(editing.get("then_mode") == "now")
        buttons = QHBoxLayout()
        watch = QPushButton("Save" if editing else "Watch")
        watch.setProperty("primary", True)
        watch.clicked.connect(self.save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(watch)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def save(self):
        if self.editing:
            try:
                watch = self.service.edit(
                    self.editing["id"],
                    self.instruction.text(),
                    self.every.currentData(),
                    then=self.then.text(),
                    then_mode="now" if self.then_now.isChecked() else "ask",
                )
            except ValueError as error:
                self.status.setText(str(error))
                return
            self.watched.emit(watch)
            self.accept()
            return
        try:
            watch = self.service.add(
                self.url,
                self.profile,
                self.title_,
                self.instruction.text(),
                self.selector,
                self.text,
                self.every.currentData(),
                then=self.then.text(),
                then_mode="now" if self.then_now.isChecked() else "ask",
            )
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.watched.emit(watch)
        self.accept()
