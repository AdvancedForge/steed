"""Maintained HTML presentation of existing settings controllers.

Only enumerated controls and operations cross the bridge. Native controllers
still own validation, confirmations, persistence and service lifetimes.
"""

import base64
from secrets import token_hex

from PyQt6 import sip
from PyQt6.QtCore import (
    QBuffer,
    QEvent,
    QIODevice,
    QItemSelectionModel,
    QPoint,
    QRect,
    Qt,
    QTimer,
)
from PyQt6.QtGui import QGuiApplication, QImage, QTextDocument
from PyQt6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from browser import webengine
from browser.surfaces.html_surface import HtmlSurface
from browser.surfaces.interface_mode import native
from browser.surfaces.popups import behind, paint_rounded

ROLES = ("quote", "note", "card", "warning", "result", "panes", "saved")
# Fields a person fills or chooses in: each named on the page by its label.
FIELDS = (
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
    QComboBox,
    QSpinBox,
    QDoubleSpinBox,
    QSlider,
)
# A table row that heads the rows under it (History's Today, Yesterday…): its
# first cell spans the row, and it is never selected.
HEADING_ROLE = Qt.ItemDataRole.UserRole + 41


class HtmlPresentation:
    """Keep native controllers hidden while a maintained HTML host is visible."""

    def presentation_owner(self):
        owner = self.parentWidget()
        while owner is not None and not hasattr(owner, "_present_dialog"):
            owner = owner.parentWidget()
        return owner

    def presentation_host(self):
        host = getattr(self, "_html_host", None)
        return (
            host
            if host is not None and not sip.isdeleted(host) and not host.closed
            else None
        )

    def exec(self):
        owner = self.presentation_owner()
        # Asked while a page script's answer is being given, it is shown
        # natively: the engine runs nothing else until that answer returns,
        # so the dialog's own page would never load (webengine.answering).
        if owner is not None and not native() and not webengine.answering():
            return owner._present_dialog(self, force_html=True)
        return super().exec()

    def show(self):
        owner = self.presentation_owner()
        if owner is not None and not native():
            return owner._present_dialog(self, modal=False, force_html=True)
        return super().show()

    def hide(self):
        host = self.presentation_host()
        return host.hide() if host is not None else super().hide()

    def isVisible(self):
        if sip.isdeleted(self):
            return False
        host = self.presentation_host()
        return host.isVisible() if host is not None else super().isVisible()

    def raise_(self):
        host = self.presentation_host()
        return host.raise_() if host is not None else super().raise_()

    def activateWindow(self):
        host = self.presentation_host()
        return host.activateWindow() if host is not None else super().activateWindow()

    def resize(self, *size):
        host = self.presentation_host()
        return host.resize(*size) if host is not None else super().resize(*size)


class HtmlSettingsDialog(HtmlPresentation, QDialog):
    """A settings/review controller with maintained HTML presentation."""


def dropped_files(mime):
    """The local files a drag carries (none for links or text)."""
    if mime is None or not mime.hasUrls():
        return []
    return [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]


def page_frame(owner):
    """The part of a window that shows pages, beside its docked panels (a
    browser window's page area; another main window's central widget)."""
    for name in ("page_area", "centralWidget"):
        found = getattr(owner, name, None)
        area = found() if callable(found) else None
        if area is not None and not sip.isdeleted(area) and area.isVisible():
            return area
    return owner


# The narrowest a popup is made to fit beside a docked panel (narrower, it
# runs over the panel rather than become unreadable).
POPUP_MIN_WIDTH = 360


def place_popup(widget, owner, anchor=None, size=(780, 640)):
    """Keep the popup on its owner's screen, beside or below its trigger.
    Without one (a shortcut, a button in a page) it opens centred over its
    owner's page area, below the toolbar, rather than in the corner."""
    # Over a main window's page area, beside a panel docked next to it (the
    # agent sidebar), not over it: a popup wider than the page area is made
    # to fit it (Find a page you saw, Edit watch, a bookmark ran over the
    # sidebar and cut its text). Its height stays its own, within the screen.
    frame = page_frame(owner)
    centre = frame.mapToGlobal(frame.rect().center())
    point = anchor or centre
    screen = QGuiApplication.screenAt(point) or owner.screen()
    available = screen.availableGeometry().adjusted(8, 8, -8, -8)
    width, height = min(size[0], available.width()), min(size[1], available.height())
    area = None
    if anchor is None and frame is not owner:
        area = QRect(frame.mapToGlobal(QPoint(0, 0)), frame.size()).adjusted(
            12, 8, -12, -8
        )
        width = min(width, max(POPUP_MIN_WIDTH, area.width()))
    widget.resize(width, height)
    if anchor is None:
        top = owner.mapToGlobal(QPoint(0, 64)).y()
        x = centre.x() - widget.width() // 2
        if area is not None:
            top = max(top, area.top())
            x = max(area.left(), min(x, area.right() - widget.width() + 1))
        point = QPoint(x, max(top, centre.y() - widget.height() // 2))
    widget.move(
        max(available.left(), min(point.x(), available.right() - widget.width() + 1)),
        max(available.top(), min(point.y(), available.bottom() - widget.height() + 1)),
    )


class Scrim(QWidget):
    """The window behind a modal dialog: dimmed (root.css --scrim, black at
    40%) and softly blurred (--scrim-blur), with the dialog's shadow
    (--elevation-3: 0 24px 64px at 28%) cast on it. A modal dialog with no
    scrim (New Skill) read as floating loose over a page you could still use
    (design review)."""

    ALPHA = 102  # 40% of 255.
    SHADOW = (24, 64, 0.28)  # Offset down, blur and strength (--elevation-3).

    def __init__(self, window, dialog):
        super().__init__(window)
        self.dialog = dialog
        self.setObjectName("SteedScrim")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.backdrop = None
        # The window is dimmed once: a dialog opened from another (an editor
        # from its list) casts only its shadow on the scrim already there.
        self.dims = not any(
            other is not self and other.isVisible() and other.dims
            for other in window.findChildren(Scrim)
        )
        if self.dims and window.isVisible():
            from browser.look.chrome_style import blurred

            # What the window shows, blurred a little, taken before the
            # scrim covers it.
            self.backdrop = blurred(window.grab(), 4)
        self.setGeometry(window.rect())
        window.installEventFilter(self)
        self.show()
        self.raise_()

    def eventFilter(self, watched, event):
        from PyQt6.QtCore import QEvent

        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
        return False

    def paintEvent(self, event):
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QColor, QPainter, QPainterPath

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.dims:
            if self.backdrop is not None and self.backdrop.size() == self.size():
                painter.drawPixmap(0, 0, self.backdrop)
            painter.fillRect(self.rect(), QColor(0, 0, 0, self.ALPHA))
        dialog = self.dialog
        if dialog is not None and not sip.isdeleted(dialog) and dialog.isVisible():
            box = QRectF(
                QRect(self.mapFromGlobal(dialog.geometry().topLeft()), dialog.size())
            )
            down, blur, strength = self.SHADOW
            steps = 16
            painter.setPen(Qt.PenStyle.NoPen)
            for step in range(steps, 0, -1):
                spread = blur * step / steps / 2
                shape = QPainterPath()
                shape.addRoundedRect(
                    box.adjusted(-spread, -spread + down, spread, spread + down),
                    20 + spread,
                    20 + spread,
                )
                painter.setBrush(QColor(0, 0, 0, round(255 * strength / steps)))
                painter.drawPath(shape)
        painter.end()

    def remove(self):
        if not sip.isdeleted(self):
            parent = self.parentWidget()
            if parent is not None:
                parent.removeEventFilter(self)
                if self.dims:
                    # A dialog still open over the window keeps it dimmed.
                    rest = [
                        other
                        for other in parent.findChildren(Scrim)
                        if other is not self and other.isVisible()
                    ]
                    if rest:
                        rest[0].dims, rest[0].backdrop = True, self.backdrop
                        rest[0].update()
            self.hide()
            self.deleteLater()


class HtmlDialog(QDialog):
    """A visual host, not a second settings implementation."""

    def __init__(
        self,
        source,
        owner,
        *,
        anchor=None,
        workspace=None,
        embedded=False,
        compact=False,
        header=True,
        on_close=None,
    ):
        flags = (
            Qt.WindowType.Widget
            if workspace or embedded
            # A bubble beside what you are doing (a website's question): a
            # window that is never activated, so the keyboard and the window
            # stay yours (Wayland gives it no keyboard either).
            else Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
            if not getattr(source, "takes_keyboard", True)
            else Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        )
        super().__init__(owner, flags)
        self.workspace = workspace
        # A source can ask to be a small popup (the bookmark bubble).
        self.compact = compact or bool(getattr(source, "popup_compact", False))
        self.header = header
        self.on_close = on_close
        self.source, self.owner = source, owner
        # Shown by itself (an agent's question while you do something else):
        # it doesn't take the keyboard until you click it (_present_dialog).
        self.quiet = False
        # Where the keyboard was, to give it back when this closes.
        self._return_focus = QApplication.focusWidget()
        # And where its window kept it: something given the keyboard in that
        # window meanwhile keeps it (_give_back_keyboard).
        window = (
            QWidget.window(owner)
            if isinstance(owner, QWidget) and not sip.isdeleted(owner)
            else None
        )
        self._owner_focus = window.focusWidget() if window is not None else None
        source.hide()
        self._source_close = source.close
        source.close = self.close
        self.context = token_hex(16)
        self.sequence = 0
        self.closed = False
        self.error = ""
        self.objects = {}
        self.tokens = {}
        self.table_offsets = {}
        self.image_cache = {}
        self.icon_cache = {}  # Row icons by their cache key (a few kinds).
        self.image_ids = set()
        self.active_tokens = set()
        self.existing_surface = getattr(source, "surface", None)
        view = getattr(source, "view", None)
        self.embedded_view = view if webengine.is_view(view) else None
        self.surface = HtmlSurface(
            "dialog",
            self,
            label="dialog",
            command_limit=650000,
            title=source.windowTitle(),
        )
        # A dialog of its own can always be closed, whatever its page does:
        # Close beside "Loading…" when the page is slow, and beside what
        # failed when it fails (Escape closes it too).
        self.surface.closable = not (workspace or embedded)
        # A popover anchored to a toolbar control (the bookmark star): 280 px
        # of rounded glass, drawn as the menus are (what is behind, frosted
        # inside its corners: no see-through window needed).
        self.popover = bool(getattr(source, "popup_popover", False)) and not (
            workspace or embedded
        )
        self.backdrop = self.frosted = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*((0,) * 4 if self.popover else (1, 1, 1, 1)))
        if self.popover:
            self.setStyleSheet("QDialog QWidget { background: transparent; }")
            self.surface.transparent = True
        layout.addWidget(self.surface)
        if self.existing_surface:
            self.surface.setFixedHeight(68)
            layout.addWidget(self.existing_surface)
        if self.embedded_view:
            source.layout().removeWidget(self.embedded_view)
            layout.addWidget(self.embedded_view, 3)
            self.surface.setMaximumHeight(360)
            self.embedded_view.show()
        self.setWindowTitle(source.windowTitle())
        self.surface.command.connect(self.command)
        self.surface.restarted.connect(self._page_restarted)
        self.surface.reloading.connect(self.reload)
        self.surface.drawn.connect(self._take_keyboard)
        # A page that takes files dropped on it (the File library's
        # files_dropped): Steed reads their paths; the page never sees them.
        self.dropping = False
        if callable(getattr(source, "files_dropped", None)):
            self.surface.drawn.connect(self._watch_drops)
        self.surface.failed.connect(self._page_failed)
        self.surface.close_requested.connect(self._close_from_fallback)
        source.finished.connect(self.source_done)
        self.sensitive_signal = None
        if getattr(source, "html_sensitive_updates", False):
            self.sensitive_signal = source.service.changed
            self.sensitive_signal.connect(self.refresh_sensitive)
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        if not (workspace or embedded):
            self.setWindowModality(source.windowModality())
            # A source can open as a small bubble at a place of its own (a
            # website's question, under the address bar).
            place_popup(
                self,
                owner,
                getattr(source, "popup_anchor", None) or anchor,
                size=getattr(source, "popup_size", None) or (780, 640),
            )
        self.publish()

    def poll(self):
        if self.isVisible():
            self.publish()

    def paintEvent(self, event):
        if not self.popover or self.backdrop is None:
            return super().paintEvent(event)
        paint_rounded(self, self.backdrop, self.frosted)

    def _snapshot(self):
        """What the window shows behind the popover, and a frosted copy."""
        colors = getattr(getattr(self.owner, "address_bar", None), "colors", {})
        owner = self.owner.window() if isinstance(self.owner, QWidget) else None
        if owner is not None and not sip.isdeleted(owner):
            self.backdrop, self.frosted = behind(
                self, owner, colors.get("menu", "#202020")
            )

    def showEvent(self, event):
        if self.popover and self.isWindow():
            self._snapshot()
        self._dim(True)
        self._hold_keyboard(True)
        super().showEvent(event)
        if hasattr(self, "surface") and not self.closed:
            self.publish()
            if (
                self.isWindow()
                and getattr(self.source, "takes_keyboard", True)
                and not self.quiet
            ):
                if self.surface.stack.currentWidget() is not self.surface.view:
                    # Until its page shows, the keyboard waits here, where
                    # Escape closes the dialog (a page that never comes
                    # would take it and give nothing back).
                    self.surface.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
                if self.isModal():
                    # A modal dialog is the window you answer: what you
                    # type goes to it, not to the window it blocks.
                    self.activateWindow()
        # A dialog of its own (not a page in a tab) arrives like menus do.
        colors = getattr(getattr(self.owner, "address_bar", None), "colors", {})
        if (
            self.isWindow()
            and colors.get("glide")
            and not getattr(self, "_arrived", False)
        ):
            from browser.look.lumen import open_window

            self._arrived = True
            if self.popover:
                from browser.look.lumen import POPOVER_MS

                # It grows from the star, as menus do from their button.
                open_window(self, rise=0, duration=POPOVER_MS)
            else:
                open_window(self)

    def hideEvent(self, event):
        self._hold_keyboard(False)
        self._dim(False)
        super().hideEvent(event)

    def beside_page(self):
        """Whether it stays beside what you are doing, the window behind it
        still yours: a page in a tab, a popover under its control (the
        bookmark star), a bubble that never takes the keyboard (a website's
        question), or a question an agent asks while you browse (its
        source's beside_page)."""
        return (
            not self.isWindow()
            or self.popover
            or not getattr(self.source, "takes_keyboard", True)
            or bool(getattr(self.source, "beside_page", False))
        )

    def hold_window(self):
        """Shown without waiting for its answer, a dialog of its own (not
        beside the page) still holds the window, as every Steed dialog does:
        dimmed and blurred behind it, with its shadow (Scrim), and not used
        meanwhile (window-modal). Sessions, Export settings and Watch with
        agent sat over a live page with no backdrop or shadow, blending into
        it, while Tab group and New container dimmed it (round 18's walk)."""
        if not self.isVisible() and not self.beside_page():
            self.setWindowModality(Qt.WindowModality.WindowModal)

    def _hold_keyboard(self, on):
        """While it holds its window (modal), the keyboard stays with it: a
        click on the dimmed window behind made that window active, so what
        you typed went nowhere and Enter pressed nothing until you clicked
        the dialog's field again (Tab group, round 18's walk). That window
        made active, it comes back here, its field as it was."""
        held = getattr(self, "_held", None)
        if held is not None and not sip.isdeleted(held):
            held.removeEventFilter(self)
        self._held = None
        window = QWidget.window(self.owner) if isinstance(self.owner, QWidget) else None
        if (
            on
            and self.isWindow()
            and self.isModal()
            and getattr(self.source, "takes_keyboard", True)
            and window is not None
            and not sip.isdeleted(window)
            and window is not self
        ):
            self._held = window
            window.installEventFilter(self)

    def _keyboard_back(self):
        if not self.closed and self.isVisible() and self._held is not None:
            self.raise_()
            self.activateWindow()

    def _dim(self, on):
        """A modal dialog of its own dims the window behind it (Scrim)."""
        scrim = getattr(self, "scrim", None)
        if scrim is not None:
            scrim.remove()
            self.scrim = None
        window = self.owner.window() if isinstance(self.owner, QWidget) else None
        if (
            on
            and self.isWindow()
            and self.isModal()
            # A popover under its control (the bookmark star) dims nothing:
            # it is part of the toolbar, as a menu is.
            and not self.popover
            and window is not None
            and not sip.isdeleted(window)
            and window is not self
        ):
            self.scrim = Scrim(window, self)
            # Its shadow, once the dialog shows where it is.
            QTimer.singleShot(0, self._shade)

    def _shade(self):
        scrim = getattr(self, "scrim", None)
        if scrim is not None and not sip.isdeleted(scrim):
            scrim.update()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._shade()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._shade()
        if self.popover and self.isVisible():
            self._snapshot()
            self.update()

    def _take_keyboard(self):
        """A dialog of its own takes the keyboard once it has drawn, as a
        native one does: what you type goes into it (its first field), not
        nowhere."""
        if (
            self.closed
            or not self.isWindow()
            or not getattr(self.source, "takes_keyboard", True)
        ):
            return
        focus = QApplication.focusWidget()
        if self.quiet and (focus is None or not self.isAncestorOf(focus)):
            return  # Yours until you click it: the keyboard stays where it is.
        if (
            focus is None
            or not self.isAncestorOf(focus)
            or focus is self.surface
            or self.surface.fallback.isAncestorOf(focus)
        ):
            self.surface.view.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def _watch_drops(self):
        view = self.surface.view
        for widget in (view, view.focusProxy()):
            if widget is not None:
                widget.removeEventFilter(self)
                widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.WindowActivate and watched is getattr(
            self, "_held", None
        ):
            # After the activation is done, or it is undone at once.
            QTimer.singleShot(0, self._keyboard_back)
            return super().eventFilter(watched, event)
        if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            paths = dropped_files(event.mimeData())
            if paths and not self.closed and not sip.isdeleted(self.source):
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
                self._drop_hint(kind != QEvent.Type.Drop)
                if kind == QEvent.Type.Drop:
                    self.source.files_dropped(paths)
                return True
        elif kind == QEvent.Type.DragLeave:
            self._drop_hint(False)
        return super().eventFilter(watched, event)

    def _drop_hint(self, on):
        """Files are over the page: its drop zone lights up (dialog.css)."""
        if self.dropping != on:
            self.dropping = on
            self.publish(force=True)

    def _page_failed(self, _reason):
        """Its page failed: a dialog of its own offers Close (Enter or
        Escape), beside Try again, rather than leaving a modal dialog
        nothing can close (round 11: "Loading…", then "could not load",
        and the whole window stuck)."""
        if self.closed or not self.surface.closable:
            return
        button = self.surface.close_button
        button.setDefault(True)
        if self.isWindow() and getattr(self.source, "takes_keyboard", True):
            button.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def _close_from_fallback(self):
        if self.closed:
            return
        if self.on_close is not None:
            self.on_close()
        else:
            self.reject()

    def _press_default(self, field=None):
        """Enter in a field also presses the dialog's default button (else
        its first OK-like button, else its one main button when the field
        has no Enter of its own), as in a native dialog. Enter did nothing
        in small dialogs whose main button was neither (power review, round
        12)."""
        if self.closed or sip.isdeleted(self.source):
            return
        shown = [b for b in self.source.findChildren(QPushButton) if not b.isHidden()]
        chosen = next((b for b in shown if b.isDefault()), None)
        if chosen is None:
            accept = QDialogButtonBox.ButtonRole.AcceptRole
            for box in self.source.findChildren(QDialogButtonBox):
                chosen = next(
                    (
                        b
                        for b in box.buttons()
                        if b in shown and box.buttonRole(b) == accept
                    ),
                    None,
                )
                if chosen is not None:
                    break
        if (
            chosen is None
            and field is not None
            and not field.receivers(field.returnPressed)
        ):
            main = [b for b in shown if b.property("primary")]
            chosen = main[0] if len(main) == 1 else None
        if chosen is not None and chosen.isEnabled():
            chosen.click()

    def reload(self):
        self.context = token_hex(16)
        self.sequence = 0
        self.publish()

    def refresh_sensitive(self):
        if not self.closed:
            self.surface.conceal()
            self.publish(force=True)

    def _menu_point(self, command):
        """Where on the screen a row was right-clicked in the page (the
        page sends the place), else where the mouse is."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtGui import QCursor

        x, y = command.get("x"), command.get("y")
        if type(x) is int and type(y) is int and 0 <= x <= 20000 and 0 <= y <= 20000:
            return self.surface.view.mapToGlobal(QPoint(x, y))
        return QCursor.pos()

    def token(self, obj):
        identity = id(obj)
        token = self.tokens.get(identity)
        if token is None or self.objects.get(token) is not obj:
            token = token_hex(12)
            self.tokens[identity] = token
            self.objects[token] = obj
        self.active_tokens.add(token)
        return token

    def children(self, layout):
        if layout is None:
            return []
        result = []
        for index in range(layout.count()):
            item = layout.itemAt(index)
            if item.widget() is not None:
                node = self.node(item.widget())
                if node:
                    result.append(node)
            elif item.layout() is not None:
                result.append(
                    {
                        "id": self.token(item.layout()),
                        "enabled": True,
                        "kind": "group",
                        "children": self.children(item.layout()),
                    }
                )
        return result

    def node(self, widget):
        if widget.isHidden():
            return None
        node = {"id": self.token(widget), "enabled": widget.isEnabled()}
        if isinstance(widget, FIELDS):
            # What the field is called, for a screen reader on the page.
            name = widget.accessibleName() or getattr(self, "buddies", {}).get(
                id(widget), ""
            )
            if name:
                node["name"] = name[:200]
        # A styling hint (dialog.css): "quote" for what is being acted on.
        role = widget.property("role")
        if role in ROLES:
            node["role"] = role
        if isinstance(widget, QTabWidget):
            current = widget.currentWidget()
            if current is None:
                shown = []
            elif current.layout() is not None:
                shown = self.children(current.layout())
            else:
                # A tab that is one control (Approvals' Activity, a text box):
                # that control, not nothing (round 10 showed an empty tab).
                shown = [found for found in (self.node(current),) if found]
            node.update(
                kind="tabs",
                selected=widget.currentIndex(),
                labels=[widget.tabText(i) for i in range(widget.count())],
                tab_enabled=[widget.isTabEnabled(i) for i in range(widget.count())],
                tab_visible=[widget.isTabVisible(i) for i in range(widget.count())],
                children=shown,
            )
        elif webengine.is_view(widget):
            return None  # Live website content is a separate, unbridged engine view.
        elif isinstance(widget, QAbstractButton):
            node.update(
                kind="button",
                text=widget.text()
                .replace("&&", "\0")
                .replace("&", "")
                .replace("\0", "&"),
                checkable=widget.isCheckable(),
                checked=widget.isChecked(),
                # A check box or a round choice: a switch, whatever its words
                # end with (a checkable button ending in "…" opens something).
                box=isinstance(widget, (QCheckBox, QRadioButton)),
                primary=bool(widget.property("primary")),
                # The button Enter presses (a native dialog's default).
                default=isinstance(widget, QPushButton) and widget.isDefault(),
            )
            # Shown greyed while it can't be used, rather than hidden, so it
            # appearing never moves what is below it.
            if widget.property("keep_place"):
                node["keep"] = True
            # A card: a large choice with a line saying what it is.
            detail = widget.property("detail")
            if isinstance(detail, str) and detail:
                node["detail"] = detail
            # How it reads, when its words would say otherwise: "neutral" for
            # a button whose own step asks before anything goes (Clear
            # history…), "danger" or "quiet".
            tone = widget.property("tone")
            if tone in ("neutral", "danger", "quiet"):
                node["tone"] = tone
        elif isinstance(widget, QLabel) and widget.property("picture"):
            # A small picture of something in use (an empty page's: browser/surfaces/terms),
            # drawn by the page from its own fixed pictures, by name.
            node.update(
                kind="picture",
                name=str(widget.property("picture"))[:40],
                text=widget.text()[:300],
            )
        elif isinstance(widget, QLabel):
            from browser.agents.panels.panel_image import PanelImage

            pixmap = widget.pixmap()
            image = (
                widget._image
                if isinstance(widget, PanelImage)
                else pixmap.toImage()
                if pixmap is not None
                else QImage()
            )
            if not image.isNull():
                key = id(widget)
                self.image_ids.add(key)
                cached = self.image_cache.get(key)
                if cached is None or cached[0] != image.cacheKey():
                    reduced = image.scaled(
                        1000,
                        700,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    while True:
                        data = QBuffer()
                        data.open(QIODevice.OpenModeFlag.WriteOnly)
                        reduced.save(data, "PNG")
                        encoded = bytes(data.data())
                        if len(encoded) <= 1024 * 1024:
                            break
                        reduced = reduced.scaledToWidth(
                            max(1, reduced.width() * 3 // 4)
                        )
                    cached = (
                        image.cacheKey(),
                        "data:image/png;base64,"
                        + base64.b64encode(encoded).decode("ascii"),
                    )
                    self.image_cache[key] = cached
                node.update(
                    kind="image",
                    value=cached[1],
                    text=widget.accessibleName() or "Image preview",
                )
                # An icon shown at its own size, not stretched across the
                # dialog like a preview (an extension's: power, round 11).
                size = widget.property("image_size")
                if type(size) is int and 0 < size <= 256:
                    node["size"] = size
                return node
            text = widget.text()
            if widget.textFormat() == Qt.TextFormat.RichText or (
                widget.textFormat() == Qt.TextFormat.AutoText
                and "<" in text
                and ">" in text
            ):
                document = QTextDocument()
                document.setHtml(text)
                text = document.toPlainText()
            node.update(
                kind="label", text=text, status=bool(widget.property("htmlStatus"))
            )
        elif isinstance(widget, QLineEdit):
            secret = widget.echoMode() != QLineEdit.EchoMode.Normal
            node.update(
                kind="input",
                value="" if secret else widget.text(),
                secret=secret,
                has_value=bool(widget.text()),
                readonly=widget.isReadOnly(),
                placeholder=widget.placeholderText(),
                maximum=widget.maxLength(),
            )
        elif isinstance(widget, (QPlainTextEdit, QTextEdit)):
            node.update(
                kind="text", value=widget.toPlainText(), readonly=widget.isReadOnly()
            )
        elif isinstance(widget, QComboBox):
            model = widget.model()
            node.update(
                kind="combo",
                selected=widget.currentIndex(),
                options=[widget.itemText(i) for i in range(widget.count())],
                # Choices that can't be made here: greyed out, with why.
                unavailable=[
                    i
                    for i in range(widget.count())
                    if not model.flags(model.index(i, 0)) & Qt.ItemFlag.ItemIsEnabled
                ],
                option_tips=[
                    str(widget.itemData(i, Qt.ItemDataRole.ToolTipRole) or "")
                    for i in range(widget.count())
                ],
                editable=widget.isEditable(),
                placeholder=widget.lineEdit().placeholderText()
                if widget.isEditable() and widget.lineEdit() is not None
                else "",
                value=widget.currentText(),
            )
        elif isinstance(widget, (QSpinBox, QDoubleSpinBox, QSlider)):
            node.update(
                kind="number",
                value=widget.value(),
                minimum=widget.minimum(),
                maximum=widget.maximum(),
                step=widget.singleStep(),
            )
        elif isinstance(widget, (QListWidget, QTableWidget, QTreeWidget)):
            rows = []
            # How deep each row of a tree is (folders inside folders).
            depths = []
            if isinstance(widget, QListWidget):
                items = [widget.item(i) for i in range(widget.count())]
                headers = []
            elif isinstance(widget, QTableWidget):
                items = [widget.item(i, 0) for i in range(widget.rowCount())]
                headers = [
                    widget.horizontalHeaderItem(i).text()
                    if widget.horizontalHeaderItem(i)
                    else ""
                    for i in range(widget.columnCount())
                ]
            else:
                items = []

                def visit(parent, depth):
                    for i in range(parent.childCount()):
                        item = parent.child(i)
                        items.append(item)
                        depths.append(depth)
                        if item.isExpanded():
                            visit(item, depth + 1)

                visit(widget.invisibleRootItem(), 0)
                headers = [
                    widget.headerItem().text(i) for i in range(widget.columnCount())
                ]
            # A hidden column (one with nothing to say) is left out.
            if isinstance(widget, QTableWidget):
                columns = [
                    i
                    for i in range(widget.columnCount())
                    if not widget.isColumnHidden(i)
                ]
                headers = [headers[i] for i in columns]
            # Lists that ask for it ("row_icons") show each row's icon (a
            # file's kind); icons are sent once and named by each row.
            with_icons = bool(widget.property("row_icons")) and not isinstance(
                widget, QTreeWidget
            )
            # The column whose cell shows the icon (a page's, beside its name).
            icon_column = widget.property("icon_column")
            if not isinstance(widget, QTableWidget) or type(icon_column) is not int:
                icon_column = 0
            icons = {}
            key = id(widget)
            offset = min(
                self.table_offsets.get(key, 0), max(0, (len(items) - 1) // 500 * 500)
            )
            self.table_offsets[key] = offset
            for position, item in enumerate(items[offset : offset + 500], offset):
                if item is None or (hasattr(item, "isHidden") and item.isHidden()):
                    continue
                if isinstance(widget, QTableWidget):
                    cells = [
                        widget.item(item.row(), i).text()
                        if widget.item(item.row(), i)
                        else ""
                        for i in columns
                    ]
                else:
                    cells = (
                        [item.text(i) for i in range(widget.columnCount())]
                        if isinstance(widget, QTreeWidget)
                        else [item.text()]
                    )
                source = (
                    widget.item(item.row(), icon_column)
                    if isinstance(widget, QTableWidget)
                    else item
                )
                icon = (
                    self.icon_name(source.icon(), icons)
                    if with_icons and source is not None
                    else None
                )
                # A cell's whole text where it shows only part (on hover).
                tips = (
                    [
                        widget.item(item.row(), i).toolTip()[:4000]
                        if widget.item(item.row(), i)
                        else ""
                        for i in columns
                    ]
                    if isinstance(widget, QTableWidget)
                    else []
                )
                rows.append(
                    {
                        "id": self.token(item),
                        "cells": cells,
                        "tips": tips if any(tips) else [],
                        "icon": icon,
                        "heading": not isinstance(widget, QTreeWidget)
                        and bool(item.data(HEADING_ROLE)),
                        "selected": item.isSelected(),
                        "checkable": isinstance(widget, QListWidget)
                        and bool(item.flags() & Qt.ItemFlag.ItemIsUserCheckable)
                        and item.data(Qt.ItemDataRole.CheckStateRole) is not None,
                        "checked": item.checkState(0) == Qt.CheckState.Checked
                        if isinstance(widget, QTreeWidget)
                        else item.checkState() == Qt.CheckState.Checked
                        if isinstance(widget, QListWidget)
                        else False,
                        "expandable": isinstance(widget, QTreeWidget)
                        and bool(item.childCount()),
                        "expanded": item.isExpanded()
                        if isinstance(widget, QTreeWidget)
                        else False,
                        "depth": depths[position] if position < len(depths) else 0,
                    }
                )
            node.update(
                kind="table",
                headers=headers,
                rows=rows,
                icons=icons,
                icon_column=columns.index(icon_column)
                if isinstance(widget, QTableWidget) and icon_column in columns
                else 0,
                count=len(items),
                offset=offset,
                reorder=isinstance(widget, QListWidget)
                and widget.dragDropMode()
                == QAbstractItemView.DragDropMode.InternalMove,
                # What an empty list says (its "empty" property), and its empty
                # state's title, glyph ("downloads", "history", "bookmarks",
                # "files", "skills", "permissions") and main action (a button
                # running the list's empty_action).
                empty=str(widget.property("empty") or "")[:200],
                empty_title=str(widget.property("empty_title") or "")[:80],
                empty_icon=str(widget.property("empty_icon") or "")[:20],
                empty_action=str(widget.property("empty_action") or "")[:40]
                if callable(getattr(widget, "empty_action", None))
                else "",
                # What each row offers as it is pointed at (History's Open,
                # Copy address, Remove): the list's row_action(item, index).
                row_actions=[
                    str(label)[:30] for label in widget.property("row_actions") or ()
                ][:4]
                if callable(getattr(widget, "row_action", None))
                else [],
                # A list drawn its own way ("timeline": History's days, with
                # a time spine and no column headings).
                variant=str(widget.property("variant") or "")[:20],
                # It takes files dropped on the page (its dialog's
                # files_dropped): a dashed zone, lit while files are over it.
                drop_files=bool(widget.property("drop_files")),
                # Rows that open somewhere (bookmarks): a middle-click or
                # Ctrl+click opens one in a new tab ("open" with how).
                opens=hasattr(widget, "open_as"),
                # Rows that can be dragged (the "drags" property: bookmarks)
                # onto the rows of a list that takes them (one with a
                # "received" signal: the manager's folders).
                drags=bool(widget.property("drags")),
                drops=hasattr(widget, "received"),
                # What a screen reader calls the list (else the page's
                # title), and whether Ctrl+click chooses several rows (it
                # then hears how many are chosen).
                name=widget.accessibleName()[:200],
                multiple=widget.selectionMode()
                in (
                    QAbstractItemView.SelectionMode.ExtendedSelection,
                    QAbstractItemView.SelectionMode.MultiSelection,
                ),
            )
        elif isinstance(widget, QDialogButtonBox):
            node.update(
                kind="group",
                footer=True,
                children=[self.node(button) for button in widget.buttons()],
            )
        elif isinstance(widget, QScrollArea):
            content = widget.widget()
            node.update(
                kind="group",
                children=self.children(content.layout()) if content is not None else [],
            )
        elif isinstance(widget, QSplitter):
            node.update(
                kind="group",
                children=[self.node(widget.widget(i)) for i in range(widget.count())],
            )
        else:
            node.update(kind="group", children=self.children(widget.layout()))
            if isinstance(widget, QGroupBox):
                node["title"] = QGroupBox.title(widget)
        return node

    def icon_name(self, icon, icons):
        """A row's icon as a small PNG, added to icons under its name."""
        if icon.isNull():
            return None
        name = str(icon.cacheKey())
        if name not in self.icon_cache:
            data = QBuffer()
            data.open(QIODevice.OpenModeFlag.WriteOnly)
            icon.pixmap(32, 32).save(data, "PNG")
            self.icon_cache[name] = "data:image/png;base64," + base64.b64encode(
                bytes(data.data())
            ).decode("ascii")
        icons[name] = self.icon_cache[name]
        return name

    def publish(self, *, force=False):
        if self.closed or sip.isdeleted(self.source):
            return
        self.active_tokens = set()
        self.image_ids = set()
        # The label naming each field (a form row's, or one whose buddy it
        # is): what a screen reader calls the field on the page.
        self.buddies = {
            id(label.buddy()): label.text()
            .replace("&&", "\0")
            .replace("&", "")
            .replace("\0", "&")
            .rstrip(":")
            for label in self.source.findChildren(QLabel)
            if label.buddy() is not None and label.text().strip()
        }
        tree = [] if self.existing_surface else self.children(self.source.layout())
        self.image_cache = {
            key: value
            for key, value in self.image_cache.items()
            if key in self.image_ids
        }
        self.objects = {
            key: value
            for key, value in self.objects.items()
            if key in self.active_tokens
        }
        self.tokens = {id(obj): key for key, obj in self.objects.items()}
        # The field the controller gave focus (History's search…), where the
        # keyboard goes when the page is opened.
        start = self.source.focusWidget()
        start = (
            self.tokens.get(id(start))
            if isinstance(start, (QLineEdit, QPlainTextEdit, QTextEdit))
            else None
        )
        from browser.surfaces.management_pages import SHARED_PAGES

        scope, scope_note = self._profile_scope()
        # What it is called if its page fails ("“Edit Bookmark” couldn't…").
        self.surface.title = self.source.windowTitle()
        self.surface.publish(
            {
                "context": self.context,
                "ack": self.sequence,
                "title": self.source.windowTitle(),
                "children": tree,
                "focus": start,
                "error": self.error,
                "workspace": self.workspace,
                "compact": self.compact,
                "popover": self.popover,
                "header": self.header,
                "profile": self.owner.profile_manager.current_profile_name,
                # Whose page it is, as people read it ("Profile: :private"
                # showed in the private profile: the walk after round 21).
                "private": self.owner.profile_manager.is_private(),
                "profile_scope": scope,
                "profile_note": scope_note,
                "shared": self.workspace in SHARED_PAGES,
                "new_tab": self._offers_new_tab(),
                # The profile is worth naming only when there is a choice.
                "several_profiles": len(self.owner.profile_manager.list_profiles()) > 1,
                "dark": self.owner.profile_manager.registry.page_style.dark(
                    self.owner.profile_manager.current_profile_name
                ),
                "dropping": self.dropping,
            },
            force=force,
        )

    def _offers_new_tab(self):
        """Open in new tab: a page you may keep beside your browsing, shown in
        place of another of Steed's pages (opened from Settings, in its tab)."""
        from browser.surfaces.management_pages import OPEN_IN_TAB

        if self.workspace not in OPEN_IN_TAB:
            return False
        tab = next(
            (
                t
                for t in getattr(self.owner, "tabs", ())
                if t.workspace_controller is self
            ),
            None,
        )
        return bool(tab is not None and getattr(tab, "workspace_back", None))

    def _profile_scope(self):
        """(What the page's corner says, its tooltip): the profile's name as
        people read it, or Incognito / Private profile and what it keeps."""
        from browser.i18n import fill, tr
        from browser.incognito import PRIVATE_NAME, SEARCH_NAME
        from browser.newtab.start_pages import profile_title

        name = self.owner.profile_manager.current_profile_name
        if name == SEARCH_NAME:
            return tr("Incognito"), tr(
                "An incognito window keeps nothing once it closes."
            )
        if name == PRIVATE_NAME:
            return tr("Private profile"), tr(
                "The private profile keeps nothing once Steed quits."
            )
        title = profile_title(name)
        return fill(tr("Profile: {name}"), name=title[:1].upper() + title[1:]), tr(
            "This page shows what belongs to this profile. Switch with the profile"
            " button in the toolbar."
        )

    def _fit(self, height):
        """Fit a popup dialog to its content: shorter, or taller as far as
        the screen has room below it."""
        if (
            type(height) is not int
            or not 120 <= height <= 4000
            or self.workspace
            or not self.isWindow()
        ):
            return
        tallest = getattr(self, "_opened_height", None) or self.height()
        self._opened_height = tallest
        # Taller than it opened, where the screen has room below it: Tab
        # group and New container open a few pixels shorter than what they
        # hold, and showed a scroll bar for those pixels (round 18's walk).
        screen = self.screen()
        if screen is not None:
            room = screen.availableGeometry().bottom() - self.geometry().top() - 8
            tallest = max(tallest, room)
        # A question (a message box) is as short as what it says: kept 220
        # pixels tall like the others, Forget private profile's had an empty
        # band under its buttons (the walk after round 21).
        from PyQt6.QtWidgets import QMessageBox

        short = self.popover or isinstance(self.source, QMessageBox)
        target = max(120 if short else 220, min(height, tallest))
        # Exactly: a few pixels short and the page scrolls inside the dialog.
        if target != self.height():
            self.resize(self.width(), target)

    def _page_restarted(self):
        """Its page started afresh (HtmlSurface.restarted): its commands
        count from 1 again."""
        self.sequence = 0

    def command(self, command):
        if self.closed or command.get("context") != self.context:
            return
        sequence = command.get("sequence")
        if type(sequence) is not int or sequence <= self.sequence:
            return
        self.sequence = sequence
        self.error = ""
        try:
            action = command.get("action")
            if (
                getattr(self.source, "html_sensitive_updates", False)
                and action == "choose"
            ):
                self.surface.conceal()
            if action == "workspace" and self.workspace:
                from browser.newtab.start_pages import WORKSPACES

                if command.get("value") not in WORKSPACES:
                    raise ValueError("Unknown browser page.")
                self.owner._open_from(
                    self, lambda: self.owner._new_tab(url="steed:" + command["value"])
                )
                return
            if action == "new_tab" and self.workspace:
                # After this command's turn: this page leaves its tab.
                QTimer.singleShot(0, lambda: self.owner._open_in_new_tab(self))
                return
            if action == "fit":
                self._fit(command.get("value"))
                return
            if action == "close":
                if self.on_close is not None:
                    self.on_close()
                else:
                    self.source.reject()
                return
            obj = self.objects.get(command.get("id"))
            if obj is None or sip.isdeleted(obj):
                raise ValueError(
                    "This control changed. Try again with the refreshed view."
                )
            if (
                not isinstance(obj, QWidget)
                or not obj.isEnabled()
                or not obj.isVisibleTo(self.source)
            ):
                raise ValueError("This control is unavailable.")
            value = command.get("value")
            if action == "empty_action" and isinstance(
                obj, (QListWidget, QTableWidget, QTreeWidget)
            ):
                # The main action of an empty list (Open Downloads folder).
                if not obj.property("empty_action") or not callable(
                    getattr(obj, "empty_action", None)
                ):
                    raise ValueError("This action is unavailable.")
                obj.empty_action()
            elif action == "page" and isinstance(
                obj, (QListWidget, QTableWidget, QTreeWidget)
            ):
                if type(value) is not int or value not in (-1, 1):
                    raise ValueError("Choose the previous or next results page.")
                self.table_offsets[id(obj)] = max(
                    0, self.table_offsets.get(id(obj), 0) + value * 500
                )
                obj.clearSelection()
                if isinstance(obj, QListWidget):
                    obj.setCurrentRow(-1)
                elif isinstance(obj, QTableWidget):
                    obj.setCurrentCell(-1, -1)
                else:
                    obj.setCurrentItem(None)
            elif action == "click" and isinstance(obj, QAbstractButton):
                obj.click()
            elif action == "enter" and isinstance(obj, QLineEdit):
                obj.returnPressed.emit()
                self._press_default(obj)
            elif (
                action == "enter"
                and isinstance(obj, QComboBox)
                and obj.isEditable()
                and obj.lineEdit() is not None
            ):
                # Enter in a typed choice (a bookmark's folder) presses the
                # default button too, as it does in a native dialog.
                obj.lineEdit().returnPressed.emit()
                self._press_default()
            elif action == "edit" and isinstance(value, str) and len(value) <= 300000:
                if isinstance(obj, QLineEdit) and not obj.isReadOnly():
                    obj.setText(value[: obj.maxLength()])
                    obj.textEdited.emit(obj.text())
                elif (
                    isinstance(obj, (QPlainTextEdit, QTextEdit))
                    and not obj.isReadOnly()
                ):
                    obj.setPlainText(value)
                elif isinstance(obj, QComboBox) and obj.isEditable():
                    obj.setEditText(value)
                else:
                    raise ValueError("This field is read-only.")
            elif action == "choose" and type(value) is int:
                if (
                    isinstance(obj, QTabWidget)
                    and 0 <= value < obj.count()
                    and obj.isTabEnabled(value)
                    and obj.isTabVisible(value)
                ):
                    obj.setCurrentIndex(value)
                elif isinstance(obj, QComboBox) and 0 <= value < obj.count():
                    if (
                        not obj.model().flags(obj.model().index(value, 0))
                        & Qt.ItemFlag.ItemIsEnabled
                    ):
                        raise ValueError("This choice is unavailable.")
                    obj.setCurrentIndex(value)
                    obj.activated.emit(value)
                else:
                    raise ValueError("This choice is unavailable.")
            elif (
                action == "number"
                and type(value) in (int, float)
                and isinstance(obj, (QSpinBox, QDoubleSpinBox, QSlider))
                and obj.minimum() <= value <= obj.maximum()
            ):
                obj.setValue(value if isinstance(obj, QDoubleSpinBox) else int(value))
            elif action in (
                "select",
                "check",
                "expand",
                "activate",
                "move",
                "menu",
                "open",
                "drop",
                "row_action",
            ) and isinstance(obj, (QListWidget, QTableWidget, QTreeWidget)):
                item = self.objects.get(command.get("item"))
                if item is None or sip.isdeleted(item):
                    raise ValueError("This row changed. Select it again.")
                if isinstance(obj, QTableWidget):
                    valid = item.tableWidget() is obj
                elif isinstance(obj, QListWidget):
                    valid = item.listWidget() is obj
                else:
                    valid = item.treeWidget() is obj
                if not valid:
                    raise ValueError("This row no longer belongs to the control.")
                if not isinstance(obj, QTreeWidget) and item.data(HEADING_ROLE):
                    raise ValueError("Choose one of the rows under this heading.")
                if (
                    action == "check"
                    and isinstance(obj, QListWidget)
                    and item.flags() & Qt.ItemFlag.ItemIsUserCheckable
                    and item.data(Qt.ItemDataRole.CheckStateRole) is not None
                    and type(value) is bool
                ):
                    item.setCheckState(
                        Qt.CheckState.Checked if value else Qt.CheckState.Unchecked
                    )
                elif action == "expand" and isinstance(obj, QTreeWidget):
                    item.setExpanded(not item.isExpanded())
                elif (
                    action == "move"
                    and isinstance(obj, QListWidget)
                    and type(value) is int
                    and value in (-1, 1)
                ):
                    row = obj.row(item)
                    target = row + value
                    if 0 <= target < obj.count():
                        from PyQt6.QtCore import QModelIndex

                        obj.model().moveRow(
                            QModelIndex(), row, QModelIndex(), target + (value > 0)
                        )
                elif action == "row_action":
                    labels = obj.property("row_actions") or ()
                    if (
                        type(value) is not int
                        or not 0 <= value < min(len(labels), 4)
                        or not callable(getattr(obj, "row_action", None))
                    ):
                        raise ValueError("This action is unavailable.")
                    obj.row_action(item, value)
                elif action == "menu":
                    # The row right-clicked becomes the selection (unless it
                    # already is), then the list's own menu opens at the mouse.
                    if not item.isSelected():
                        flag = (
                            QItemSelectionModel.SelectionFlag.Rows
                            | QItemSelectionModel.SelectionFlag.ClearAndSelect
                        )
                        obj.setCurrentItem(item, flag) if not isinstance(
                            obj, QTreeWidget
                        ) else obj.setCurrentItem(item, 0, flag)
                    if (
                        obj.contextMenuPolicy()
                        == Qt.ContextMenuPolicy.CustomContextMenu
                    ):
                        obj.customContextMenuRequested.emit(
                            obj.viewport().mapFromGlobal(self._menu_point(command))
                        )
                elif (
                    action == "open"
                    and hasattr(obj, "open_as")
                    and value in ("background", "tab", "window")
                    and not isinstance(obj, QTreeWidget)
                ):
                    obj.setCurrentItem(
                        item,
                        QItemSelectionModel.SelectionFlag.Rows
                        | QItemSelectionModel.SelectionFlag.ClearAndSelect,
                    )
                    obj.open_as.emit(item, value)
                elif action == "drop" and hasattr(obj, "received"):
                    # A row of a list that drags (a bookmark) dropped on this
                    # row (a folder).
                    source = self.objects.get(command.get("source"))
                    if source is None or sip.isdeleted(source):
                        raise ValueError("This row changed. Drag it again.")
                    owner = (
                        source.listWidget()
                        if isinstance(source, QListWidgetItem)
                        else source.treeWidget()
                        if isinstance(source, QTreeWidgetItem)
                        else None
                    )
                    if (
                        owner is None
                        or not owner.property("drags")
                        or not owner.isVisibleTo(self.source)
                    ):
                        raise ValueError("This row can't be moved there.")
                    obj.received.emit(item, source)
                elif action in ("select", "activate"):
                    flag = QItemSelectionModel.SelectionFlag.Rows | (
                        QItemSelectionModel.SelectionFlag.Toggle
                        if command.get("additive") is True
                        else QItemSelectionModel.SelectionFlag.ClearAndSelect
                    )
                    obj.setCurrentItem(item, flag) if not isinstance(
                        obj, QTreeWidget
                    ) else obj.setCurrentItem(item, 0, flag)
                    if action == "activate":
                        if isinstance(obj, QTreeWidget):
                            obj.itemDoubleClicked.emit(item, 0)
                        else:
                            obj.itemDoubleClicked.emit(item)
                else:
                    raise ValueError("This row operation is unavailable.")
            else:
                raise ValueError("Unsupported settings operation.")
        except (ValueError, TypeError, RuntimeError) as error:
            self.error = str(error)
        if not self.closed:
            self.publish()

    def source_done(self, result):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        if not sip.isdeleted(self.source):
            self.source.close = self._source_close
            if self.embedded_view is not None and not sip.isdeleted(self.embedded_view):
                self.embedded_view.hide()
                self.embedded_view.setParent(self.source)
            for timer in self.source.findChildren(QTimer):
                timer.stop()
        if self.sensitive_signal is not None:
            try:
                self.sensitive_signal.disconnect(self.refresh_sensitive)
            except (TypeError, RuntimeError):
                pass
        self.objects.clear()
        self.tokens.clear()
        self.image_cache.clear()
        self.icon_cache.clear()
        self.surface.dispose()
        if self.existing_surface:
            self.existing_surface.dispose()
        super().done(result)
        self._give_back_keyboard()

    def _give_back_keyboard(self):
        """As a window manager does when a dialog closes: its window is the
        active one again and the keyboard goes back where it was, so the
        window's shortcuts work at once (Ctrl+Shift+O right after naming a
        tab group did nothing until a click)."""
        if not self.isWindow() or not getattr(self.source, "takes_keyboard", True):
            return
        # QWidget.window: some owners keep a .window attribute of their own.
        owner = (
            QWidget.window(self.owner)
            if isinstance(self.owner, QWidget) and not sip.isdeleted(self.owner)
            else None
        )
        if owner is None or sip.isdeleted(owner) or not owner.isVisible():
            return
        active = QApplication.activeWindow()
        if active not in (None, self, owner) and QWidget.isVisible(active):
            return  # You went on to another window meanwhile.
        owner.activateWindow()
        moved = owner.focusWidget()
        if (
            moved is not None
            and moved is not self._owner_focus
            and moved.isVisible()
            and not self.isAncestorOf(moved)
        ):
            # The keyboard was handed on in the window while this was open
            # (Compare tabs: to the chat's message box, its question started):
            # it stays there. Round 18 (ai): it went back to ☰, so what you
            # typed was lost and Enter opened the menu again.
            moved.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
            return
        back = self._return_focus
        if (
            back is not None
            and not sip.isdeleted(back)
            and back.isVisible()
            and back.window() is owner
        ):
            back.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def reject(self):
        if not self.closed and not sip.isdeleted(self.source):
            self.source.reject()
        elif not self.closed:
            self.source_done(QDialog.DialogCode.Rejected)

    def dispose(self):
        self.reject()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.on_close is not None:
            self.on_close()
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_F4
            and event.modifiers() == Qt.KeyboardModifier.AltModifier
            and self.isWindow()
        ):
            # The window's close, where no window manager takes Alt+F4.
            event.accept()
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if self.on_close is not None and not self.closed:
            # The callback owns dismissal of a reusable containing dock. Letting
            # Qt also close this child would keep it hidden when the dock reopens.
            event.ignore()
            self.on_close()
            return
        self.reject()
        event.accept()


def needs_selection(view, buttons, *, also=None):
    """Keep buttons that act on a chosen row enabled only while one is chosen
    (an HTML page then shows them only when they can do something). also:
    an extra condition, re-checked with the selection."""
    from PyQt6 import sip as _sip

    buttons = [b for b in buttons if b is not None]

    def update(*_):
        if _sip.isdeleted(view):
            return
        chosen = bool(view.selectedItems()) if hasattr(view, "selectedItems") else False
        current = getattr(view, "currentItem", lambda: None)()
        ok = (chosen or current is not None) and (also() if also else True)
        for button in buttons:
            if not _sip.isdeleted(button):
                button.setEnabled(ok)

    for signal in ("itemSelectionChanged", "currentItemChanged"):
        if hasattr(view, signal):
            getattr(view, signal).connect(update)
    model = view.model() if hasattr(view, "model") else None
    if model is not None:
        model.modelReset.connect(update)
        model.rowsRemoved.connect(update)
        model.rowsInserted.connect(update)
    update()
    return update


def needs_rows(view, buttons):
    """Buttons that act on the whole list (Clear all, Export): only when it
    has rows."""
    from PyQt6 import sip as _sip

    def update(*_):
        if _sip.isdeleted(view):
            return
        rows = view.rowCount() if hasattr(view, "rowCount") else view.count()
        for button in buttons:
            if button is not None and not _sip.isdeleted(button):
                button.setEnabled(rows > 0)

    model = view.model()
    for signal in (model.modelReset, model.rowsRemoved, model.rowsInserted):
        signal.connect(update)
    update()
    return update
