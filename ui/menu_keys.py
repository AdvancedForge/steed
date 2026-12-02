"""A window's shortcuts while one of its Qt menus is open: the menu closes and
the shortcut runs, as in Chrome (with the profile menu open, Ctrl+Shift+1 did
nothing until Escape: power review, round 13). Steed's own HTML menus do the
same (ui/html_menu.py)."""

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QKeyCombination, QObject, Qt, QTimer
from PyQt6.QtGui import QAction, QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QMenu

# The digit row's keys on Linux (evdev codes + 8), whatever the layout: with
# Shift held a keyboard sends the symbol (Ctrl+Shift+1 arrives as Ctrl+Shift+!),
# which Qt's own shortcuts match through the key's code, as this does.
DIGIT_ROW = {
    10: Qt.Key.Key_1,
    11: Qt.Key.Key_2,
    12: Qt.Key.Key_3,
    13: Qt.Key.Key_4,
    14: Qt.Key.Key_5,
    15: Qt.Key.Key_6,
    16: Qt.Key.Key_7,
    17: Qt.Key.Key_8,
    18: Qt.Key.Key_9,
    19: Qt.Key.Key_0,
}
MODIFIER_KEYS = (
    Qt.Key.Key_Control,
    Qt.Key.Key_Shift,
    Qt.Key.Key_Alt,
    Qt.Key.Key_Meta,
    Qt.Key.Key_AltGr,
    Qt.Key.Key_unknown,
)


def pressed(event):
    """The key combinations a press can mean: as sent, and on the digit row
    the digit itself."""
    key = event.key()
    modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    combos = [QKeySequence(QKeyCombination(modifiers, Qt.Key(key)))]
    digit = DIGIT_ROW.get(event.nativeScanCode())
    if digit is not None and digit != key:
        combos.append(QKeySequence(QKeyCombination(modifiers, digit)))
    return combos


def window_shortcut(owner, event):
    """What runs owner's shortcut for this key press (one with Ctrl, Alt or
    Meta, or an F key), or None: a menu's own keys (arrows, Enter, Escape,
    letters) stay the menu's."""
    key = event.key()
    held = event.modifiers() & (
        Qt.KeyboardModifier.ControlModifier
        | Qt.KeyboardModifier.AltModifier
        | Qt.KeyboardModifier.MetaModifier
    )
    if key in MODIFIER_KEYS or not (held or Qt.Key.Key_F1 <= key <= Qt.Key.Key_F35):
        return None
    combos = pressed(event)
    exact = QKeySequence.SequenceMatch.ExactMatch
    for action in owner.findChildren(QAction):
        # Only actions the window still has, as Qt's own shortcuts: one taken
        # off it (a profile's Quick Switch item, replaced as profiles change)
        # waits a moment to be deleted and keeps its old keys.
        if (
            action.isEnabled()
            and action.associatedObjects()
            and any(
                keys.matches(combo) == exact
                for keys in action.shortcuts()
                for combo in combos
            )
        ):
            return lambda action=action: sip.isdeleted(action) or action.trigger()
    for shortcut in owner.findChildren(QShortcut):
        if shortcut.isEnabled() and any(
            shortcut.key().matches(combo) == exact for combo in combos
        ):
            return shortcut.activated.emit
    return None


def close_menus():
    """Every open menu (a sub-menu and the menus it opened from)."""
    popup = QApplication.activePopupWidget()
    while isinstance(popup, QMenu) and popup.isVisible():
        popup.close()
        popup = QApplication.activePopupWidget()


class MenuKeys(QObject):
    """Watches a window's Qt menus for its shortcuts."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner

    def install(self, menu):
        if menu.property("steed_menu_keys"):
            return
        menu.setProperty("steed_menu_keys", True)
        menu.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and isinstance(watched, QMenu):
            run = window_shortcut(self.owner, event)
            if run is not None:
                close_menus()
                QTimer.singleShot(0, run)
                return True
        return False
