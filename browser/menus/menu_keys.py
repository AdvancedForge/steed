"""A window's shortcuts while one of its Qt menus is open: the menu closes and
the shortcut runs, as in Chrome (with the profile menu open, Ctrl+Shift+1 did
nothing until Escape: power review, round 13). Steed's own HTML menus do the
same (browser/surfaces/html_menu.py). A shortcut with Shift whose key arrives as its shifted
character (Ctrl+Shift+\\ as Ctrl+Shift+|) runs too, in menus and in the window.
"""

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
# Each shifted character of a US keyboard and the key that types it: a key
# sent by a program (or a keyboard Qt can't read the code of) arrives with
# Shift as its character alone (Ctrl+Shift+\ as Ctrl+Shift+|), and the
# shortcut names the key (round-15 walk).
SHIFTED = {
    Qt.Key.Key_Exclam: Qt.Key.Key_1,
    Qt.Key.Key_At: Qt.Key.Key_2,
    Qt.Key.Key_NumberSign: Qt.Key.Key_3,
    Qt.Key.Key_Dollar: Qt.Key.Key_4,
    Qt.Key.Key_Percent: Qt.Key.Key_5,
    Qt.Key.Key_AsciiCircum: Qt.Key.Key_6,
    Qt.Key.Key_Ampersand: Qt.Key.Key_7,
    Qt.Key.Key_Asterisk: Qt.Key.Key_8,
    Qt.Key.Key_ParenLeft: Qt.Key.Key_9,
    Qt.Key.Key_ParenRight: Qt.Key.Key_0,
    Qt.Key.Key_Underscore: Qt.Key.Key_Minus,
    Qt.Key.Key_Plus: Qt.Key.Key_Equal,
    Qt.Key.Key_BraceLeft: Qt.Key.Key_BracketLeft,
    Qt.Key.Key_BraceRight: Qt.Key.Key_BracketRight,
    Qt.Key.Key_Bar: Qt.Key.Key_Backslash,
    Qt.Key.Key_Colon: Qt.Key.Key_Semicolon,
    Qt.Key.Key_QuoteDbl: Qt.Key.Key_Apostrophe,
    Qt.Key.Key_Less: Qt.Key.Key_Comma,
    Qt.Key.Key_Greater: Qt.Key.Key_Period,
    Qt.Key.Key_Question: Qt.Key.Key_Slash,
    Qt.Key.Key_AsciiTilde: Qt.Key.Key_QuoteLeft,
}
MODIFIER_KEYS = (
    Qt.Key.Key_Control,
    Qt.Key.Key_Shift,
    Qt.Key.Key_Alt,
    Qt.Key.Key_Meta,
    Qt.Key.Key_AltGr,
    Qt.Key.Key_unknown,
)
COMMAND_MODIFIERS = (
    Qt.KeyboardModifier.ControlModifier
    | Qt.KeyboardModifier.AltModifier
    | Qt.KeyboardModifier.MetaModifier
)


def pressed(event):
    """The key combinations a press can mean: as sent, and with Shift held
    the key that types it (on the digit row by the key's code, else by the
    shifted character)."""
    key = event.key()
    modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    combos = [QKeySequence(QKeyCombination(modifiers, Qt.Key(key)))]
    unshifted = [DIGIT_ROW.get(event.nativeScanCode())]
    if modifiers & Qt.KeyboardModifier.ShiftModifier:
        unshifted.append(SHIFTED.get(Qt.Key(key)))
    for other in unshifted:
        if other is None or other == key:
            continue
        combo = QKeySequence(QKeyCombination(modifiers, other))
        if combo not in combos:
            combos.append(combo)
    return combos


def _match(owner, combos):
    """What runs owner's shortcut for one of combos, or None."""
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


def window_shortcut(owner, event):
    """What runs owner's shortcut for this key press (one with Ctrl, Alt or
    Meta, or an F key), or None: a menu's own keys (arrows, Enter, Escape,
    letters) stay the menu's."""
    key = event.key()
    held = event.modifiers() & COMMAND_MODIFIERS
    if key in MODIFIER_KEYS or not (held or Qt.Key.Key_F1 <= key <= Qt.Key.Key_F35):
        return None
    return _match(owner, pressed(event))


def shifted_shortcut(owner, event):
    """What runs owner's shortcut with Shift for a key that arrived as its
    shifted character (Ctrl+Shift+| for Ctrl+Shift+\\), or None. A key that
    matches a shortcut as it came is Qt's own; Shift alone is typing."""
    modifiers = event.modifiers()
    if (
        not modifiers & Qt.KeyboardModifier.ShiftModifier
        or not modifiers & COMMAND_MODIFIERS
        or event.key() in MODIFIER_KEYS
    ):
        return None
    combos = pressed(event)
    if len(combos) < 2 or _match(owner, combos[:1]) is not None:
        return None
    return _match(owner, combos[1:])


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
