"""Tools → Customize → Keyboard Shortcuts…: every command and its shortcut, yours to change."""

from PyQt6.QtCore import QKeyCombination, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from browser.i18n import N_, fill, tr
from browser.menus import shortcuts
from browser.surfaces.html_dialog import HtmlSettingsDialog


def capture_stylesheet(colors):
    """The key box and its buttons in Steed's colours, like its other fields."""
    warning = "#ffb27d" if colors.get("dark") else "#a8380a"
    return f"""
QDialog {{ background: {colors["toolbar"]}; }}
QLabel {{ color: {colors["ink"]}; font-size: 13px; }}
QLabel#Hint {{ color: {colors["muted"]}; font-size: 12px; }}
QLabel#Clash {{ color: {warning}; font-size: 12px; }}
QKeySequenceEdit QLineEdit {{
  background: {colors["field"]}; color: {colors["ink"]};
  border: 1px solid {colors["border"]}; border-radius: 10px;
  padding: 8px 12px; font-size: 15px; font-weight: 600; min-height: 22px;
  selection-background-color: {colors["accent"]};
}}
QKeySequenceEdit QLineEdit:focus {{
  border: 2px solid {colors["accent"]}; padding: 7px 11px;
}}
QPushButton {{
  background: transparent; color: {colors["ink"]};
  border: 1px solid {colors["border"]}; border-radius: 15px;
  padding: 6px 16px; min-height: 18px; font-weight: 600;
}}
QPushButton:hover {{ background: {colors["hover"]}; }}
QPushButton:default {{
  background: {colors["accent"]}; color: {colors["on_accent"]}; border: none;
}}
"""


# Keys the dialog itself answers when pressed alone: Enter saves, Escape
# cancels, Tab moves to the buttons. They are never recorded on their own.
DIALOG_KEYS = (
    Qt.Key.Key_Return,
    Qt.Key.Key_Enter,
    Qt.Key.Key_Escape,
    Qt.Key.Key_Tab,
    Qt.Key.Key_Backtab,
)
MODIFIER_KEYS = (
    Qt.Key.Key_Control,
    Qt.Key.Key_Shift,
    Qt.Key.Key_Alt,
    Qt.Key.Key_AltGr,
    Qt.Key.Key_Meta,
    Qt.Key.Key_Super_L,
    Qt.Key.Key_Super_R,
    Qt.Key.Key_unknown,
)
HINT = N_("Hold Ctrl or Alt with a letter or key (F-keys work alone). Enter saves.")


def is_shortcut(key, modifiers) -> bool:
    """Whether a key pressed with these modifiers makes a shortcut: with Ctrl,
    Alt or Meta, or an F-key. A letter alone, or with Shift only, is typing."""
    held = modifiers & (
        Qt.KeyboardModifier.ControlModifier
        | Qt.KeyboardModifier.AltModifier
        | Qt.KeyboardModifier.MetaModifier
    )
    return bool(held) or Qt.Key.Key_F1 <= key <= Qt.Key.Key_F35


class ShortcutEdit(QKeySequenceEdit):
    """The key box: records one shortcut. Enter after the keys confirms them
    rather than becoming the shortcut (Alt+Shift+P, then Enter, saved
    "Return": power, round 11), and a key that is no shortcut on its own is
    not recorded; refused says which."""

    refused = pyqtSignal(str)

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if key in MODIFIER_KEYS:
            # Not passed on: Qt's box empties itself at a modifier pressed
            # alone, and the keys recorded went with it.
            event.accept()
        elif is_shortcut(key, modifiers):
            super().keyPressEvent(event)
        elif key in DIALOG_KEYS:
            event.ignore()  # The dialog's: Enter saves, Escape cancels.
        else:
            event.accept()
            self.refused.emit(
                QKeySequence(QKeyCombination(modifiers, Qt.Key(key))).toString(
                    QKeySequence.SequenceFormat.NativeText
                )
            )


class CaptureDialog(QDialog):
    """Press the keys for a command (a plain window: it needs the keys, which
    the browser window would otherwise take). A shortcut another command has
    is named under the box, and Save moves it here: one dialog, no second
    question."""

    def __init__(self, name, current, parent=None, owner=None):
        super().__init__(parent)
        self.name = name
        # Which command already has a shortcut ("" or None for none).
        self.owner = owner or (lambda sequence: None)
        self.setWindowTitle(tr("Change shortcut"))
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        title = QLabel(fill(tr("Press the new shortcut for “{name}”."), name=name))
        title.setWordWrap(True)
        layout.addWidget(title)
        self.edit = ShortcutEdit(QKeySequence(current))
        self.edit.setMaximumSequenceLength(1)
        self.edit.setAccessibleName(tr("New shortcut"))
        self.edit.setMinimumHeight(42)
        self.edit.keySequenceChanged.connect(self._changed)
        self.edit.refused.connect(self._refused)
        layout.addWidget(self.edit)
        self.hint = QLabel(tr(HINT))
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.clash = QLabel("")
        self.clash.setObjectName("Clash")
        self.clash.setWordWrap(True)
        self.clash.hide()
        layout.addWidget(self.clash)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.save = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        colors = getattr(getattr(parent, "address_bar", None), "colors", None)
        if colors:
            self.setStyleSheet(capture_stylesheet(colors))
        self.edit.setFocus()
        self._changed()

    def taken(self):
        """The command that has the keys pressed now, or None."""
        sequence = self.sequence()
        return self.owner(sequence) if sequence else None

    def _refused(self, keys):
        """A key pressed alone: not recorded, and the hint says why."""
        self.hint.setText(
            fill(
                tr(
                    "{keys} alone is not a shortcut: hold Ctrl or Alt with it "
                    "(F-keys work alone). Enter saves."
                ),
                keys=keys,
            )
        )
        self._fit()

    def _changed(self, *_):
        self.hint.setText(tr(HINT))
        taken = self.taken()
        if taken:
            keys = self.edit.keySequence().toString(
                QKeySequence.SequenceFormat.NativeText
            )
            self.clash.setText(
                fill(
                    tr(
                        "{keys} is already the shortcut for “{taken}”. Saving moves "
                        "it here, and “{taken}” will have none."
                    ),
                    keys=keys,
                    taken=taken,
                )
            )
        self.clash.setVisible(bool(taken))
        self.save.setText(tr("Move it here") if taken else tr("Save"))
        self._fit()

    def _fit(self):
        """As tall as what it holds: the clash's two lines squeezed the rest,
        and Move It Here sat on the dialog's edge (power, round 9)."""
        layout = self.layout()
        layout.activate()
        wanted = (
            layout.totalHeightForWidth(self.width())
            if layout.hasHeightForWidth()
            else layout.totalSizeHint().height()
        )
        if wanted > 0 and wanted != self.height():
            self.resize(self.width(), wanted)

    def sequence(self):
        return self.edit.keySequence().toString(
            QKeySequence.SequenceFormat.PortableText
        )


class ShortcutsDialog(HtmlSettingsDialog):
    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.setWindowTitle(tr("Keyboard shortcuts"))
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Find a command or shortcut"))
        self.search.textChanged.connect(self.refresh)
        layout.addWidget(self.search)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("Command"), tr("Shortcut")])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemDoubleClicked.connect(lambda _: self.change_selected())
        layout.addWidget(self.table)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        for text, callback in (
            (N_("Change…"), self.change_selected),
            (N_("No shortcut"), self.clear_selected),
            (N_("Steed's own"), self.reset_selected),
            (N_("Reset all"), self.reset_all),
        ):
            button = QPushButton(tr(text))
            button.clicked.connect(callback)
            row.addWidget(button)
        layout.addLayout(row)
        self.refresh()

    def refresh(self, *_):
        from browser.menus.command_palette import keywords

        words = self.search.text().lower().split()
        found = [
            (
                name,
                action.shortcut().toString(QKeySequence.SequenceFormat.NativeText),
                # The words the palette finds it by, too ("private" found
                # New incognito window there and nothing here: the walk after
                # round 21).
                keywords(action),
            )
            for name, action in shortcuts.commands(self.browser)
        ]
        rows = [
            (name, keys)
            for name, keys, also in found
            if all(w in f"{name} {keys} {also}".lower() for w in words)
        ]
        # What an empty list says: a search that found nothing isn't "yet".
        self.table.setProperty(
            "empty", tr("No matches") if words else tr("No commands")
        )
        selected = self.selected()
        self.table.setRowCount(len(rows))
        for index, (name, keys) in enumerate(rows):
            for column, value in enumerate((name, keys)):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, name)
                self.table.setItem(index, column, item)
            if name == selected:
                self.table.selectRow(index)

    def selected(self):
        item = (
            self.table.item(self.table.currentRow(), 0)
            if self.table.rowCount()
            else None
        )
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _set(self, name, sequence):
        taken = shortcuts.change(self.browser, name, sequence)
        self.status.setText(
            fill(
                tr("“{taken}” no longer has a shortcut; it went to “{name}”."),
                taken=taken,
                name=name,
            )
            if taken
            else ""
        )
        self.refresh()

    def change_selected(self):
        name = self.selected()
        if name is None:
            return
        current = (
            dict(shortcuts.commands(self.browser))[name]
            .shortcut()
            .toString(QKeySequence.SequenceFormat.PortableText)
        )
        # A shortcut another command has is shown in the same dialog; Save
        # moves it, Cancel keeps both as they were.
        capture = CaptureDialog(
            name,
            current,
            self.browser,
            owner=lambda sequence: shortcuts.owner(
                self.browser, sequence, besides=name
            ),
        )
        if capture.exec() == QDialog.DialogCode.Accepted:
            self._set(name, capture.sequence())

    def clear_selected(self):
        name = self.selected()
        if name is not None:
            self._set(name, "")

    def reset_selected(self):
        name = self.selected()
        if name is not None:
            shortcuts.reset(self.browser, name)
            self.status.setText("")
            self.refresh()

    def reset_all(self):
        shortcuts.reset(self.browser)
        self.status.setText(tr("Every command has Steed's own shortcut again."))
        self.refresh()
