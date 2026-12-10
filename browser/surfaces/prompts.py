"""HTML browser prompts with Qt-compatible return values and native OS pickers."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QInputDialog as NativeInputDialog
from PyQt6.QtWidgets import QMessageBox as NativeMessageBox

from browser.surfaces.html_dialog import HtmlPresentation


class MessageBox(HtmlPresentation, NativeMessageBox):
    @classmethod
    def _message(cls, parent, title, text, buttons, default):
        box = cls(parent)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setStandardButtons(buttons)
        if default == cls.StandardButton.NoButton:
            default = next(
                (
                    button
                    for button in (
                        cls.StandardButton.No,
                        cls.StandardButton.Cancel,
                        cls.StandardButton.Ok,
                    )
                    if button & buttons
                ),
                cls.StandardButton.NoButton,
            )
        if default != cls.StandardButton.NoButton:
            box.setDefaultButton(default)
        try:
            return box.exec()
        finally:
            box.deleteLater()

    @classmethod
    def question(
        cls,
        parent,
        title,
        text,
        buttons=NativeMessageBox.StandardButton.Yes
        | NativeMessageBox.StandardButton.No,
        defaultButton=NativeMessageBox.StandardButton.NoButton,
    ):
        return cls._message(parent, title, text, buttons, defaultButton)

    @classmethod
    def information(
        cls,
        parent,
        title,
        text,
        buttons=NativeMessageBox.StandardButton.Ok,
        defaultButton=NativeMessageBox.StandardButton.NoButton,
    ):
        return cls._message(parent, title, text, buttons, defaultButton)

    warning = information
    critical = information

    @classmethod
    def confirm(cls, parent, title, text, action):
        """Ask before what can't be undone: action ("Clear history") is the
        button that does it, red (its words say so), and Cancel is the one
        Enter presses. True when action was chosen."""
        box = cls(parent)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        chosen = box.addButton(action, cls.ButtonRole.DestructiveRole)
        box.setDefaultButton(box.addButton(cls.StandardButton.Cancel))
        try:
            box.exec()
            return box.clickedButton() is chosen
        finally:
            box.deleteLater()


class InputDialog(HtmlPresentation, NativeInputDialog):
    @classmethod
    def getText(
        cls,
        parent,
        title,
        label,
        echo=0,
        text="",
        flags=Qt.WindowType.Widget,
        inputMethodHints=Qt.InputMethodHint.ImhNone,
        *,
        anchor=None,
        size=None,
    ):
        """anchor: the screen point the box opens at (beside what it is
        about) and size its (width, height); else Steed places it."""
        from PyQt6.QtWidgets import QLineEdit

        box = cls(parent)
        box.setWindowTitle(title)
        box.setLabelText(label)
        box.setTextEchoMode(QLineEdit.EchoMode(echo))
        box.setTextValue(text)
        box.popup_anchor, box.popup_size = anchor, size
        return cls._result(box)

    @classmethod
    def getItem(
        cls,
        parent,
        title,
        label,
        items,
        current=0,
        editable=True,
        flags=Qt.WindowType.Widget,
        inputMethodHints=Qt.InputMethodHint.ImhNone,
    ):
        box = cls(parent)
        box.setWindowTitle(title)
        box.setLabelText(label)
        box.setComboBoxItems(items)
        box.setComboBoxEditable(editable)
        if items and 0 <= current < len(items):
            box.setTextValue(items[current])
        return cls._result(box)

    @staticmethod
    def _result(box):
        # QInputDialog builds its layout only when shown or sized; the HTML
        # host shows its controls instead of the native frame, so ask for its
        # size (which builds the label, field or list and buttons) first.
        # Without this the prompt showed only its title.
        box.setVisible(False)
        box.ensurePolished()
        box.sizeHint()
        try:
            result = box.exec()
            return box.textValue(), result == box.DialogCode.Accepted
        finally:
            box.deleteLater()
