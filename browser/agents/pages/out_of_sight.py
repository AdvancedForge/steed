"""The agent's own window, out of sight: where its page draws for it.

An agent that works by sight (page.capture, then page.click, type or key)
needs its page drawn, and the engine draws only a page that is shown: a page
behind another tab or in no window at all gives no picture. Its
session.watch used to show the page to you to get it drawn, in front: its tab
came forward, a tab you handed it came back in front of the one you were
using, or a "Task page" window came up over what you were doing and took the
keyboard, each time it looked (round 22: "its task tab would inexplicably
show up and block things I was doing").

Now its own page draws here while you aren't watching it: a window Steed never
puts on screen (WA_DontShowOnScreen), the size of a usual page area. Showing
it is your choice (the chat's Show the page, Approvals' Watch); while its tab
is behind another, the page draws here again when the agent next looks, and
comes back to its tab when you go to it. A tab of yours that you handed over
stays where you keep it: Steed never brings it forward for the agent.
"""

from PyQt6 import sip
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QWidget

# A usual page area: what the agent's screenshots show (page.capture keeps to
# 1280 by 960).
SIZE = (1280, 800)


def on_screen(view):
    """Whether view is drawn where you can see it (not out of sight here)."""
    if view is None or sip.isdeleted(view) or not view.isVisible():
        return False
    return not view.window().testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)


class OutOfSight(QWidget):
    """One agent page's own window, never on screen."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        # Not a window you close: Steed quits with your last one regardless.
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle("The agent's page, out of sight")
        self.view = None
        self.resize(*SIZE)

    def hold(self, view):
        """Draw view here (it leaves wherever it was)."""
        self.view = view
        if view.parentWidget() is not self:
            view.setParent(self)
        view.setGeometry(self.rect())
        view.show()
        self.show()

    def holds(self, view):
        return (
            view is not None
            and not sip.isdeleted(view)
            and self.view is view
            and view.parentWidget() is self
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.holds(self.view):
            self.view.setGeometry(self.rect())

    def childEvent(self, event):
        super().childEvent(event)
        if event.type() == QEvent.Type.ChildRemoved and event.child() is self.view:
            # Shown to you now (its tab, a watch window): nothing left to draw.
            self.view = None
            self.hide()
