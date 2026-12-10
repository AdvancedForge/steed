"""Native Qt tab strip for the lower-memory interface mode.

It keeps TabStrip's records and window-facing API and shows them in a QTabBar,
which needs no renderer process. Tab placement, groups (as colours), pinning,
collapsed groups, reordering, closing and right-click menus are supported;
dragging tabs between windows is not (use the tab menu to move a tab).
"""

from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QTabBar, QToolButton, QWidget

from browser.look.contrast import TEXT
from browser.tabs.tab_strip import TabStrip, group_palette, icon_tone, strip_behind


def backed(icon, color):
    """The icon on a rounded backing of color, so a one-tone icon shows."""
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(QRectF(0, 0, 32, 32), 9, 9)
    icon.paint(painter, QRect(4, 4, 24, 24))
    painter.end()
    return QIcon(pixmap)


SHAPES = {
    "top": QTabBar.Shape.RoundedNorth,
    "bottom": QTabBar.Shape.RoundedSouth,
    "left": QTabBar.Shape.RoundedWest,
    "right": QTabBar.Shape.RoundedEast,
}


class NativeTabStrip(TabStrip):
    def _build_view(self):
        self.surface = None
        self.icons = {}
        self._ids = []
        holder = QWidget(self)
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.bar = QTabBar(holder)
        self.bar.setAccessibleName("Tabs")
        self.bar.setDocumentMode(True)
        self.bar.setExpanding(False)
        self.bar.setMovable(True)
        self.bar.setTabsClosable(True)
        self.bar.setUsesScrollButtons(True)
        self.bar.setElideMode(Qt.TextElideMode.ElideRight)
        self.bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.bar.currentChanged.connect(self._selected)
        # Clicked (not chosen from the keyboard): the keyboard goes to its page.
        self.bar.tabBarClicked.connect(
            lambda index: index >= 0 and self.page_focus_requested.emit(index)
        )
        self.bar.tabCloseRequested.connect(self.tab_close_requested.emit)
        self.bar.tabMoved.connect(self._moved)
        self.bar.customContextMenuRequested.connect(self._context)
        # Hovering a tab for a moment shows its preview.
        self.bar.setMouseTracking(True)
        self.bar.installEventFilter(self)
        self._hover_index = -1
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(500)
        self._hover_timer.timeout.connect(self._hover_shown)
        self.bar.tabBarDoubleClicked.connect(
            lambda index: self.new_tab_requested.emit() if index < 0 else None
        )
        self.new_button = QToolButton(holder)
        self.new_button.setText("+")
        self.new_button.setToolTip("New tab")
        self.new_button.setAccessibleName("New tab")
        self.new_button.setAutoRaise(True)
        self.new_button.clicked.connect(self.new_tab_requested.emit)
        # Tabs that do not fit scroll (the bar's arrows); this lists them all.
        self.list_button = QToolButton(holder)
        self.list_button.setText("▾")
        self.list_button.setToolTip("List and search all tabs")
        self.list_button.setAccessibleName("List and search all tabs")
        self.list_button.setAutoRaise(True)
        self.list_button.clicked.connect(self.list_requested.emit)
        row.addWidget(self.bar, 1)
        row.addWidget(self.list_button)
        row.addWidget(self.new_button)
        self.holder = holder
        return holder

    def show_keys(self, keys: dict) -> None:
        from browser.menus.shortcuts import with_keys

        super().show_keys(keys)
        self.new_button.setToolTip(with_keys("New tab", self.keys["new_tab"]))
        self.list_button.setToolTip(
            with_keys("List and search all tabs", self.keys["search_tabs"])
        )

    def eventFilter(self, watched, event):
        if watched is self.bar:
            kind = event.type()
            if kind == QEvent.Type.MouseMove:
                index = self.bar.tabAt(event.position().toPoint())
                if index != self._hover_index:
                    self._hover_index = index
                    self.hover_ended.emit()
                    if index >= 0:
                        self._hover_timer.start()
                    else:
                        self._hover_timer.stop()
            elif kind in (QEvent.Type.Leave, QEvent.Type.MouseButtonPress):
                self._hover_index = -1
                self._hover_timer.stop()
                self.hover_ended.emit()
        return super().eventFilter(watched, event)

    def _hover_shown(self):
        index = self._hover_index
        if 0 <= index < self.bar.count():
            rect = self.bar.tabRect(index)
            self.tab_hovered.emit(index, self.bar.mapToGlobal(rect.bottomLeft()))

    def set_tab_icon(self, index, icon):
        # Keep the QIcon; the HTML strip's PNG encoding is not needed here.
        if 0 <= index < len(self.records):
            record = self.records[index]
            self.icons[record["id"]] = QIcon(icon) if icon is not None else QIcon()
            self._update(
                index,
                icon=str(id(self.icons[record["id"]])),
                icon_tone=icon_tone(icon),
            )

    def dispose(self):
        self._timer.stop()

    def _point(self, command):
        return self.bar.mapToGlobal(QPoint(0, self.bar.height()))

    def _publish(self):
        bar = self.bar
        bar.blockSignals(True)
        try:
            bar.setShape(SHAPES[self.appearance["position"]])
            row = self.holder.layout()
            row.setDirection(
                QHBoxLayout.Direction.TopToBottom
                if self.vertical
                else QHBoxLayout.Direction.LeftToRight
            )
            ids = [record["id"] for record in self.records]
            if ids != self._ids:
                while bar.count():
                    bar.removeTab(0)
                for record in self.records:
                    bar.addTab(record["title"])
                self._ids = ids
            # A group's colour is its tabs' text colour here: your own reads
            # at 4.5:1 on the strip.
            groups = group_palette(
                self.records,
                self.group_colors,
                against=strip_behind(self.chrome),
                ratio=TEXT,
            )
            # The strip's text colour: a one-tone icon of the strip's own
            # tone (a black logo on dark tabs) sits on a backing of it.
            ink = QColor(self.chrome.get("palette", {}).get("ink", ""))
            if not ink.isValid():
                ink = QColor("#ffffff" if self.chrome["dark"] else "#000000")
            tone = "dark" if ink.lightnessF() > 0.5 else "light"
            live = {record["id"] for record in self.records}
            self.icons = {k: v for k, v in self.icons.items() if k in live}
            for index, record in enumerate(self.records):
                title = record["title"] or "New tab"
                if record["loading"]:
                    title = "⟳ " + title
                if record["muted"]:
                    title += " 🔇"
                elif record["audible"]:
                    title += " 🔊"
                text = "" if record["pinned"] else title
                if bar.tabText(index) != text:
                    bar.setTabText(index, text)
                bar.setTabToolTip(
                    index,
                    title
                    + (f" · {record['group']}" if record["group"] else "")
                    + (
                        f" · in the {record['container']} container"
                        if record["container"]
                        else ""
                    ),
                )
                icon = self.icons.get(record["id"], QIcon())
                if record["icon_tone"] == tone and not icon.isNull():
                    icon = backed(icon, ink)
                bar.setTabIcon(index, icon)
                # Its group's colour, else its container's.
                color = groups.get(record["group"], "") or record["container_color"]
                dormant = record["lifecycle"] != "active"
                if dormant and not color:
                    color = "#8a94a6"  # Dimmed while frozen or unloaded.
                bar.setTabTextColor(index, QColor(color) if color else QColor())
                if dormant:
                    bar.setTabToolTip(
                        index,
                        bar.tabToolTip(index)
                        + (
                            " · unloaded, reloads when selected"
                            if record["lifecycle"] == "unloaded"
                            else " · frozen, resumes when selected"
                        ),
                    )
                visible = record["visible"] and record["group"] not in self.collapsed
                bar.setTabVisible(index, visible or index == self.current)
                button = bar.tabButton(index, QTabBar.ButtonPosition.RightSide)
                if button is not None:
                    button.setVisible(not record["pinned"])
            if 0 <= self.current < bar.count():
                bar.setCurrentIndex(self.current)
        finally:
            bar.blockSignals(False)

    def _selected(self, index):
        if 0 <= index < len(self.records) and index != self.current:
            self.current = index
            self.tab_changed.emit(index)

    def _moved(self, source, target):
        # QTabBar already moved the tab; mirror it in the records.
        record = self.records.pop(source)
        self.records.insert(target, record)
        self._ids = [r["id"] for r in self.records]
        if self.current == source:
            self.current = target
        elif source < self.current <= target:
            self.current -= 1
        elif target <= self.current < source:
            self.current += 1
        self._sync_groups()
        self.tab_moved.emit(source, target)

    def _context(self, position):
        index = self.bar.tabAt(position)
        if index >= 0:
            self.context_requested.emit(index, self.bar.mapToGlobal(position))
