"""HTML dropdowns backed by the browser's existing QAction registry."""

from secrets import token_hex

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt, QTimer
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QDialog, QVBoxLayout, QWidget

from browser.i18n import tr
from browser.menus.menu_layout import icon, label
from browser.menus.shortcuts import shown
from browser.surfaces.html_dialog import place_popup
from browser.surfaces.html_surface import HtmlSurface
from browser.surfaces.popups import behind, paint_rounded

# A compact popup: rows and separators in pixels (menu.css: --row-menu),
# inside 6 pixels of padding.
WIDTH, ROW, SEPARATOR = 290, 32, 11
# A row's second line (steed_detail: a download's progress, a status line's
# detail) makes it this much taller (menu.css: nav button.rich).
DETAIL = 20
# Row heights by density (root.css --row-menu): Compact, Comfortable, Airy.
ROWS = {"compact": 28, "comfortable": ROW, "airy": 38}
# A panel grows to fit its longest label and shortcut, up to this.
MAX_WIDTH = 440
# The ☰ menu itself is as tall as its rows (up to the screen): it holds
# what people open it for, Quit last, and scrolling hid that.
ROOT_MAX_HEIGHT = 760
# The ☰ menu's zoom row: its buttons, and the step each takes.
ZOOM_STEPS = {"zoom-out": -1, "zoom-reset": 0, "zoom-in": 1}
# The next menu's page (Memory: Menus, Keep one ready) is made this long
# after a window opens, and AGAIN_MS after a menu closes: out of the way of
# what you are doing, ready for the next right-click.
READY_MS = 1500
AGAIN_MS = 500


def attach(button, menu, window):
    """A toolbar button that opens menu under it as Steed's menu (in place
    of QPushButton.setMenu's Qt menu); a press on it again closes it."""

    def show():
        window._show_html_menu(
            menu, button.mapToGlobal(button.rect().bottomLeft()), trigger=button
        )

    button.clicked.connect(show)
    return show


class ReadyMenu(QWidget):
    """The page the window's next menu opens on, made ahead (Memory: Menus,
    Keep one ready). Each menu started a page process and loaded its page
    as it opened: about 50 ms on a quiet computer, seconds on a busy one
    (the user, round 2026-12-13). It waits in a window never put on the
    screen, so it lays out and draws (see-through: nothing) at a menu's
    size; kept hidden instead, a menu showed it at Qt's 100×30 first, in
    fragments."""

    def __init__(self, owner):
        super().__init__(owner, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.resize(WIDTH, 360)
        self.surface = None

    def prepare(self):
        """Make the next menu's page, unless one is waiting."""
        if self.surface is not None:
            return
        surface = self.surface = HtmlSurface("menu", self, label="browser menu")
        surface.held = True
        surface.transparent = True
        # Its process ended while it waited (pages of Steed's share them):
        # the dead page goes; the next is made after the next menu closes.
        surface.failed.connect(
            lambda _reason: self._failed(surface), Qt.ConnectionType.QueuedConnection
        )
        self.layout().addWidget(surface)
        self.show()

    def _failed(self, surface):
        if self.surface is surface:  # Not one a menu has taken since.
            self.dispose()

    def take(self, menu):
        """The waiting page, moved into menu, if it is ready; else None (the
        menu makes its own)."""
        surface = self.surface
        if surface is None or sip.isdeleted(surface):
            self.surface = None
            return None
        if surface.disposed or not surface.ready or surface.failure:
            if surface.failure:
                self.dispose()  # Crashed or failed: the next one is made anew.
            return None
        self.surface = None
        self.layout().removeWidget(surface)
        surface.setParent(menu)
        surface.show()
        return surface

    def dispose(self):
        """Free the waiting page (Memory saver, the window closing)."""
        surface, self.surface = self.surface, None
        if surface is not None and not sip.isdeleted(surface):
            surface.dispose()
            surface.deleteLater()


class HtmlMenu(QDialog):
    def __init__(
        self,
        menu,
        owner,
        anchor,
        *,
        context=False,
        beside=None,
        trigger=None,
        parent_menu=None,
    ):
        super().__init__(owner, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.owner = owner
        # The button that opened it (the toolbar's ☰): a press on it closes
        # the menu rather than opening it again.
        self.trigger = trigger
        self.section = next(
            (name for name, item in owner._layout_menus.items() if item is menu),
            "general",
        )
        self.context = token_hex(16)
        self.entries = {}
        self.images = {}  # Actions' own icons as PNGs, by the icon's cache key.
        self.sequence = 0
        self.stack = [menu]
        self.closed = False
        # A sub-menu panel and the panel it came from.
        self.child, self.parent_menu = None, parent_menu
        # Opened from the keyboard (→ or Enter on its row): its first row
        # takes the keyboard, as in other menus.
        self.focus_first = False
        # Right-click menus have no settings section and open at the cursor.
        self.context_menu = context
        ready = getattr(owner, "_ready_menu", None)
        self.surface = (ready.take(self) if ready is not None else None) or (
            HtmlSurface("menu", self, label="browser menu")
        )
        self.surface.command.connect(self.command)
        self.surface.restarted.connect(self._page_restarted)
        self.surface.reloading.connect(self.reload)
        body = QVBoxLayout(self)
        chrome = getattr(getattr(owner, "address_bar", None), "colors", {})
        # Lumen menus are the same rounded, frosted panels as liquid glass.
        self.glass = bool(chrome.get("glass") or chrome.get("lumen"))
        self.motion = bool(chrome.get("glide"))
        self.backdrop = self.frosted = None
        # Every menu is the same rounded panel (menu.css), glass or not: a
        # square one with a 1px Qt border was a second menu style. Rounded
        # without asking the desktop for see-through windows: paintEvent
        # draws what is behind (a snapshot of the browser), frosted inside
        # the rounded shape, and the page draws the panel over it.
        self.setStyleSheet("QDialog QWidget { background: transparent; }")
        self.surface.transparent = True
        body.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.surface)
        self.timer = QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.publish)
        menu.aboutToShow.emit()
        self.anchor = anchor
        # The panel this sub-menu opened beside (it stays clear of it).
        self.beside = beside
        place_popup(self, owner, anchor, (WIDTH, self._height(menu)))
        if trigger is not None and anchor is not None and self.y() < anchor.y():
            # A dropdown stays below its button, never over it: shorter, its
            # rows scrolling, when the screen has no room for all of them.
            self.move(self.x(), anchor.y())
            self._fit()
        if context and beside is None and anchor is not None and self.isRightToLeft():
            # Right to left, a right-click menu opens leftwards from the
            # pointer, as Qt's own menus do (when the screen has room).
            screen = self.screen().availableGeometry() if self.screen() else None
            x = anchor.x() - self.width()
            if screen is None or x >= screen.left():
                self.move(x, self.y())
        if beside is not None and self.geometry().intersects(beside):
            # No room on the right (or right to left): open on the left,
            # never over it.
            screen = self.screen().availableGeometry() if self.screen() else None
            x = beside.left() - self.width() - 4
            if screen is None or x >= screen.left():
                self.move(x, self.y())
        self.timer.start()
        self.publish()
        # The window's shortcuts still work while the menu is open (it kept
        # the keyboard: Ctrl+Shift+P went nowhere, power review, round 10).
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event):
        if (
            event.type() == QEvent.Type.KeyPress
            and isinstance(watched, QWidget)
            and not self.closed
            and (self.child is None or self.child.closed)
            and watched.window() is self
            and self._shortcut(event)
        ):
            return True
        return super().eventFilter(watched, event)

    def _shortcut(self, event):
        """A key with Ctrl, Alt or Meta (or an F key) that is one of the
        window's shortcuts: every panel closes and it runs, as in Chrome
        (Ctrl+Shift+1 too, which a keyboard sends as Ctrl+Shift+!)."""
        from browser.menus.menu_keys import window_shortcut

        run = window_shortcut(self.owner, event)
        if run is None:
            return False
        self.close_all()
        QTimer.singleShot(0, run)
        return True

    def _snapshot(self):
        """What the browser window shows behind this panel, and a frosted copy."""
        self.backdrop, self.frosted = behind(
            self, self.owner, self._colors().get("menu", "#202020")
        )

    def showEvent(self, event):
        self._snapshot()
        super().showEvent(event)
        # The menu has the keyboard (Escape, the arrow keys, Enter) as soon
        # as it shows, not only once clicked.
        self.surface.focus_content()
        from browser.look.lumen import FADE_MS, POPOVER_MS, open_window

        # Its page grows from where it was opened (menu.css); the window
        # fades in with it. Less motion: a short fade, nothing moves.
        open_window(self, rise=0, duration=POPOVER_MS if self.motion else FADE_MS)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.isVisible():
            self._snapshot()
            self.update()

    def paintEvent(self, event):
        if self.backdrop is None:
            return super().paintEvent(event)
        paint_rounded(self, self.backdrop, self.frosted)

    def _root(self):
        """This is the ☰ menu itself (no title or footer: it is all rows)."""
        return len(self.stack) == 1 and self.stack[0] is getattr(
            self.owner, "browser_menu", None
        )

    def _height(self, menu):
        """Just tall enough for the menu's rows, up to the screen's height
        (placed to fit on it): Tools, scrolling at 460 px, hid half of Quit
        Steed at its foot (power review, round 10)."""
        preferences = getattr(self.owner, "layout_preferences", None)
        row = ROWS.get(getattr(preferences, "density", ""), ROW)
        rows = sum(
            SEPARATOR
            if a.isSeparator()
            else row + (DETAIL if a.property("steed_detail") else 0)
            for a in self._shown(menu)
        )
        if self._root():
            chrome = 16  # All rows: no title or footer.
        elif self.context_menu and len(self.stack) == 1:
            # A right-click menu: no title, unless it says what it is.
            chrome = 48 if self.stack[0].property("steed_titled") else 16
        elif self.stack[0].property("steed_plain") and len(self.stack) == 1:
            chrome = 56  # A title and no "Open in Settings" footer.
        else:
            chrome = 92
        return min(ROOT_MAX_HEIGHT, rows + chrome)

    def _shown(self, menu):
        """The menu's items as this panel shows them. A section of the ☰
        menu leaves out what the ☰ menu shows itself (Print, Settings,
        Downloads and Quit Steed in Tools): each once, and Tools fits."""
        above = set()
        parent = self.parent_menu
        if parent is not None and parent._root() and menu is self.stack[0]:
            above = {
                id(action)
                for action in parent.stack[0].actions()
                if not action.isSeparator() and action.menu() is None
            }
        shown = []
        for action in menu.actions():
            if not action.isVisible() or id(action) in above:
                continue
            if action.isSeparator() and (not shown or shown[-1].isSeparator()):
                continue
            shown.append(action)
        while shown and shown[-1].isSeparator():
            shown.pop()
        return shown

    def _zoom_percent(self):
        """The zoom of the page in front, for the ☰ menu's zoom row."""
        owner = self.owner
        if not getattr(owner, "tabs", None):
            return 100
        tab = owner.tabs[owner.current_tab_index]
        return round(owner._visible_page(tab).zoomFactor() * 100)

    def _fit(self):
        """Resize to the menu now shown, keeping the top left corner."""
        height = self._height(self.stack[-1])
        if self.screen() is not None:
            bottom = self.screen().availableGeometry().bottom() - 8
            height = min(height, bottom - self.y())
        self.resize(self.width(), max(120, height))

    def _widen(self, width):
        """As wide as the page asks for its labels (up to MAX_WIDTH), on the
        screen and clear of the panel it opened beside."""
        width = min(max(width, WIDTH), MAX_WIDTH)
        if width <= self.width():
            return
        geometry = self.geometry()
        area = QRect(geometry)
        area.setWidth(width)
        screen = self.screen().availableGeometry() if self.screen() else None
        beside = self.beside
        trigger = self.trigger
        on_left = beside is not None and geometry.right() < beside.left()
        if on_left or (
            self.parent_menu is None
            and trigger is not None
            and not sip.isdeleted(trigger)
            and abs(
                geometry.right() - trigger.mapToGlobal(trigger.rect().bottomRight()).x()
            )
            <= 1
        ):
            # Opened on the left of its menu, or its right edge on its
            # button's (the puzzle button, a ☰ at the toolbar's right end):
            # it grows leftward, staying where it is.
            area.moveRight(geometry.right())
        elif screen is not None and area.right() > screen.right():
            if beside is not None and beside.left() - width - 4 >= screen.left():
                area.moveRight(beside.left() - 4)
            elif beside is None:
                area.moveRight(screen.right())
            # Else no room for all of it on either side (a narrow screen):
            # beside its menu, never over it, as before.
        if screen is not None and area.left() < screen.left():
            if on_left:
                area.setLeft(screen.left())  # Never over the menu on its right.
            else:
                area.moveLeft(screen.left())
        self.setGeometry(area)

    def _colors(self):
        """The toolbar's colours, so the menu matches the browser around it."""
        colors = getattr(getattr(self.owner, "address_bar", None), "colors", None)
        if not isinstance(colors, dict):
            return {}
        return {
            key: colors[key]
            for key in ("menu", "field", "ink", "muted", "border", "hover", "accent")
            if isinstance(colors.get(key), str)
        }

    def reload(self):
        self.context = token_hex(16)
        self.sequence = 0
        self.publish()

    def publish(self):
        if self.closed:
            return
        menu = self.stack[-1]
        if sip.isdeleted(menu):
            self.close()
            return
        old = {
            id(action): token
            for token, action in self.entries.items()
            if not sip.isdeleted(action)
        }
        actions, rows = {}, []
        # A menu of things with their own icons (extensions) shows them.
        images = bool(menu.property("steed_images"))
        for action in self._shown(menu):
            token = old.get(id(action), token_hex(12))
            actions[token] = action
            zoom = bool(action.property("steed_zoom"))
            progress = action.property("steed_progress")
            rows.append(
                {
                    "id": token,
                    "text": label(action),
                    "icon": action.property("steed_icon") or icon(action),
                    # Richer rows (menu.js): a second line, a progress bar
                    # (0-1, -1 unknown), the row's own small buttons
                    # (steed_buttons: [(icon, tip, run, keep_open)]), and
                    # status lines shown as a header block, not as rows.
                    "detail": str(action.property("steed_detail") or "")[:200],
                    "progress": float(progress)
                    if type(progress) in (int, float)
                    else None,
                    "buttons": [
                        [str(button[0]), str(button[1])]
                        for button in action.property("steed_buttons") or ()
                    ],
                    "header": bool(action.property("steed_header")),
                    "tone": str(action.property("steed_tone") or ""),
                    "count": str(action.property("steed_count") or ""),
                    "separator": action.isSeparator(),
                    "enabled": action.isEnabled(),
                    "checked": action.isChecked(),
                    "checkable": action.isCheckable(),
                    # The zoom row's own buttons, with the page's zoom.
                    "zoom": self._zoom_percent() if zoom else 0,
                    "submenu": action.menu() is not None and not zoom,
                    "editor": bool(action.property("steed_editor")),
                    "shortcut": shown(action.shortcut()),
                    "tip": action.statusTip()[:200],
                    "image": self._image(action) if images else "",
                }
            )
        self.entries = actions
        self.surface.publish(
            {
                "context": self.context,
                "title": menu.title() or tr("Browser menu"),
                "back": len(self.stack) > 1,
                "context_menu": self.context_menu,
                # A menu that says what it is (the key's Passwords menu).
                "titled": bool(self.stack[0].property("steed_titled")),
                # A menu of its own (the site menu): no "Open in Settings";
                # the ☰ menu has no title either (Settings is a row in it).
                "plain": bool(self.stack[0].property("steed_plain")) or self._root(),
                "bare": self._root(),
                "rows": rows,
                "colors": self._colors(),
                "glass": self.glass,
                "motion": self.motion,
                "dark": self.owner.profile_manager.registry.page_style.dark(
                    self.owner.profile_manager.current_profile_name
                ),
                "focus_first": self.focus_first,
                # Where it was opened from, in its own pixels: it grows from
                # there (a dropdown from its button, a right-click menu from
                # the pointer, a sub-menu from its row).
                "origin": self._origin(),
            }
        )

    def _origin(self):
        anchor = self.anchor
        if anchor is None:
            return [0, 0]
        point = anchor - self.pos()
        return [
            max(0, min(self.width(), point.x())),
            max(0, min(self.height(), point.y())),
        ]

    def _image(self, action):
        """An action's own icon as a small PNG (data: address), or ""."""
        icon = action.icon()
        if icon.isNull():
            return ""
        key = icon.cacheKey()
        if key not in self.images:
            import base64

            from PyQt6.QtCore import QBuffer, QIODevice

            data = QBuffer()
            data.open(QIODevice.OpenModeFlag.WriteOnly)
            # Drawn at twice the row's 16 pixels: crisp on any screen.
            icon.pixmap(32, 32).save(data, "PNG")
            self.images[key] = "data:image/png;base64," + base64.b64encode(
                bytes(data.data())
            ).decode("ascii")
        return self.images[key]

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
        if command.get("action") == "close":
            self.reject()
            return
        if command.get("action") == "settings":
            self.close_all()
            self.owner._open_settings(self.section)
            return
        if command.get("action") == "fit":
            if type(command.get("width")) is int:
                self._widen(command["width"])
            return
        if command.get("action") == "back" and len(self.stack) > 1:
            self.stack.pop()
            self._fit()
            self.reload()
            return
        if command.get("action") == "left":
            # ← in a sub-menu goes back to the menu it came from.
            if self.parent_menu is not None:
                self.reject()
            elif len(self.stack) > 1:
                self.stack.pop()
                self._fit()
                self.reload()
            return
        action = self.entries.get(command.get("id"))
        if (
            action is None
            or sip.isdeleted(action)
            or sip.isdeleted(self.stack[-1])
            or action not in self.stack[-1].actions()
            or not action.isEnabled()
            or not action.isVisible()
            or action.isSeparator()
        ):
            return
        if command.get("action") == "row-button":
            # A row's own button (a download's Show in folder): what it
            # does, the menu closing unless it stays open for more.
            buttons = action.property("steed_buttons") or ()
            index = command.get("index")
            if type(index) is int and 0 <= index < len(buttons):
                run = buttons[index][2]
                keep = len(buttons[index]) > 3 and bool(buttons[index][3])
                if keep:
                    run()
                    self.publish()
                else:
                    self.close_all()
                    run()
            return
        if action.property("steed_zoom"):
            # Its buttons zoom, the menu staying open, as in Chrome; full
            # screen closes it. The row itself does nothing.
            step = ZOOM_STEPS.get(command.get("action"))
            if step is not None:
                self.owner._zoom(step)
                self.publish()
            elif command.get("action") == "full-screen":
                self.close()
                self.owner.full_screen_action.trigger()
            return
        # Hovering only opens sub-menus; everything else needs a click.
        if command.get("action") in ("hover", "open") and action.menu() is None:
            return
        if command.get("action") not in ("hover", "activate", "open"):
            return
        x, y = command.get("x"), command.get("y")
        if (
            type(x) not in (int, float)
            or type(y) not in (int, float)
            or not (0 <= x <= self.width() and 0 <= y <= self.height())
        ):
            return
        point = self.surface.view.mapToGlobal(QPoint(int(x), int(y)))
        if action.menu() is not None:
            # → or Enter opened it: its first row has the keyboard.
            self._open_child(
                action.menu(), point.y(), keyboard=command.get("action") == "open"
            )
            return
        # Every panel closes, the ☰ menu under a sub-menu's sub-menu too
        # (Tools → Extensions → Chrome Web Store loaded the store behind the
        # still-open ☰ menu: power review, round 9).
        self.close_all()
        # From New Tab's ☰ its own dropdown closes too.
        if self.trigger is None and not self.context_menu:
            closer = getattr(self.owner, "_close_newtab_menu", None)
            if closer is not None:
                closer()
        # Steed's pages open in tabs of their own from every menu, as in
        # Chrome and Firefox; a dialog opened from New Tab's ☰ (or a
        # right-click menu) opens beside where you clicked.
        self.owner._menu_anchor = None if self.trigger is not None else point
        try:
            action.trigger()
        finally:
            self.owner._menu_anchor = None

    def close_all(self):
        """Close this panel and every panel it came from."""
        menu = self
        while menu is not None:
            if not menu.closed:
                menu.close()
            menu = menu.parent_menu

    def _open_child(self, menu, top, *, keyboard=False):
        """A sub-menu opens as its own panel beside this one, never over it."""
        if self.child is not None and not self.child.closed:
            if self.child.stack[0] is menu:
                if keyboard and not self.child.focus_first:
                    self.child.focus_first = True
                    self.child.reload()
                return
            self.child.close()
        # Beside it on the right; right to left, on the left (placed over
        # it, it moves to its left as one with no room on the right does).
        anchor = QPoint(
            self.geometry().left()
            if self.isRightToLeft()
            else self.geometry().right() + 4,
            top,
        )
        child = HtmlMenu(
            menu,
            self.owner,
            anchor,
            context=self.context_menu,
            beside=self.geometry(),
            parent_menu=self,
        )
        child.trigger = self.trigger
        if keyboard:
            child.focus_first = True
            child.reload()
        child.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.child = child
        child.show()

    def mousePressEvent(self, event):
        """A click on the menu this sub-menu came from goes to that menu
        (an item there, such as Ask Agent About Selection beside Ask Agent
        To): the sub-menu closes and the menu gets the press, so one click
        does it. A popup closes on a click outside it, and Qt hands that
        click on to nothing while another popup is still open."""
        parent = self.parent_menu
        point = event.globalPosition().toPoint()
        trigger = self.trigger
        if (
            trigger is not None
            and not sip.isdeleted(trigger)
            and not self.rect().contains(event.position().toPoint())
            and QRect(trigger.mapToGlobal(QPoint(0, 0)), trigger.size()).contains(point)
        ):
            # A press on ☰ closes its menu (and the panel it came from) and
            # goes no further, as with a Qt menu, so it does not reopen.
            event.accept()
            self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
            menu = self.parent_menu
            while menu is not None and not menu.closed:
                menu.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
                menu.close()
                menu = menu.parent_menu
            self.close()
            return
        if self.rect().contains(event.position().toPoint()):
            super().mousePressEvent(event)
            return
        # The panel the press is on, if any (this one's menu, or that one's).
        while parent is not None and (
            parent.closed or not parent.geometry().contains(point)
        ):
            parent = parent.parent_menu
        if parent is None:
            # Outside every panel: one click closes them all, as with other
            # menus (it took two, one a panel: power review, round 10).
            menu = self.parent_menu
            while menu is not None:
                if not menu.closed:
                    menu.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
                    menu.close()
                menu = menu.parent_menu
            button = self._toolbar_button_at(point)
            if button is not None:
                # Another toolbar button (the key while the puzzle's menu is
                # open): this closes and that one opens, in one click, as in
                # Firefox. The first click only closed the open one (design
                # review): Qt hands the press on to nothing here.
                event.accept()
                self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
                self.close()
                QTimer.singleShot(0, button.click)
                return
            super().mousePressEvent(event)
            return
        event.accept()
        menu = self
        while menu is not None and menu is not parent:
            if not menu.closed:
                menu.close()
            menu = menu.parent_menu
        view = parent.surface.view
        target = view.focusProxy() or view
        local = QPointF(target.mapFromGlobal(point))
        QApplication.sendEvent(
            target,
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                local,
                QPointF(point),
                event.button(),
                event.buttons(),
                event.modifiers(),
            ),
        )

    def _toolbar_button_at(self, point):
        """The owner's toolbar button (or address field icon: the star, the
        reader's book) under a screen point, if any."""
        from PyQt6.QtWidgets import QAbstractButton

        bar = getattr(self.owner, "address_bar", None)
        if bar is None or sip.isdeleted(bar) or not bar.isVisible():
            return None
        widget = bar.childAt(bar.mapFromGlobal(point))
        while widget is not None and widget is not bar:
            if isinstance(widget, QAbstractButton):
                return widget if widget.isEnabled() and widget.isVisible() else None
            widget = widget.parentWidget()
        return None

    def regain_keyboard(self):
        """The keyboard back from a sub-menu that closed. Qt gives the view
        its focus back but the page doesn't know (it had no focus ring and
        ↓ seemed to go nowhere), so the view takes it afresh."""
        if sip.isdeleted(self) or self.closed:
            return
        view = self.surface.view
        target = view.focusProxy() or view
        target.clearFocus()
        self.surface.focus_content()

    def done(self, result):
        if self.child is not None and not self.child.closed:
            self.child.close()
        if not self.closed:
            self.closed = True
            self.timer.stop()
            QApplication.instance().removeEventFilter(self)
            self.surface.dispose()
            # The next menu's page, made once this one has gone.
            prepare = getattr(self.owner, "_prepare_menu", None)
            if prepare is not None:
                QTimer.singleShot(AGAIN_MS, prepare)
            parent = self.parent_menu
            if parent is not None and not parent.closed:
                # Back in the menu it came from (← or Escape): that menu has
                # the keyboard again, on the row that opened this one.
                QTimer.singleShot(0, parent.regain_keyboard)
        super().done(result)

    def closeEvent(self, event):
        self.done(QDialog.DialogCode.Rejected)
        event.accept()

    def reject(self):
        self.done(QDialog.DialogCode.Rejected)
