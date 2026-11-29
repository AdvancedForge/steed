"""One pattern for every permission an agent asks for: the question as the
dialog's title, what it is about, one plain sentence on what it may do, the
exact terms behind Show details, then Allow and Deny, in that order. Enter
denies, so a popup you didn't expect is never allowed by a stray key."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

ALLOW = "Allow"
DENY = "Deny"
SHOW = "Show details"
HIDE = "Hide details"


def sentence(text):
    """What the agent may do, in one plain sentence (never rich text: parts
    of it come from the agent)."""
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def details(dialog, layout, *, shown=False):
    """A Show details button and the box it opens, added to layout. Returns
    (button, the box's layout)."""
    button = QPushButton(HIDE if shown else SHOW)
    box = QWidget()
    inner = QVBoxLayout(box)
    inner.setContentsMargins(0, 0, 0, 0)
    box.setHidden(not shown)

    def toggle():
        box.setHidden(not box.isHidden())
        button.setText(SHOW if box.isHidden() else HIDE)
        host = getattr(dialog, "presentation_host", lambda: None)()
        if host is not None:
            host.publish()

    button.clicked.connect(toggle)
    layout.addWidget(button)
    layout.addWidget(box)
    button.details_box = box
    return button, inner


def decision(layout, allow=ALLOW, deny=DENY):
    """Allow (the main button) then Deny (the default, for Enter)."""
    row = QHBoxLayout()
    allow_button = QPushButton(allow)
    allow_button.setProperty("primary", True)
    allow_button.setAutoDefault(False)
    deny_button = QPushButton(deny)
    deny_button.setDefault(True)
    row.addWidget(allow_button)
    row.addWidget(deny_button)
    layout.addLayout(row)
    return allow_button, deny_button
