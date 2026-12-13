"""Customizable HTML tab strip with the same index-based API the window uses."""

import base64
import re
from urllib.parse import urlsplit
from uuid import uuid4

from PyQt6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QPoint,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from browser import webengine
from browser.look.tab_appearance import (
    RAIL_SNAP,
    RAIL_WIDTH,
    TAB_WIDTH_RANGE,
    default_tabs,
)
from browser.surfaces.html_surface import HtmlSurface

GROUP_COLORS = ("#4f7cff", "#9b5de5", "#1b998b", "#f08a24", "#e0457b", "#5c6f84")
# Strip thickness for one row of horizontal tabs, by tab size and density.
ROW_HEIGHTS = {"compact": 30, "standard": 36, "wide": 42}
# A title's line at Text size 100% (12.5 px at 1.2): what a row grows by
# for each further 100% of Text size.
TITLE_LINE = 15
# The + button's box at 100%: what a row grows by for each further 100% of
# a chosen Text size, whose icons grow too.
ICON_BOX = 28
MAX_TITLE = 300
# Tabs moved between the top and the side: the longest the stand-in covers
# the page while it draws them in their new place.
COVER_MS = 3000


def shows_anything(widget, below=0):
    """Whether a widget (or an image of one) shows more than one colour
    below a height: a page view that has not drawn yet (or not since it was
    moved) shows its background alone, or the row it showed before it moved."""
    image = widget.grab().toImage() if isinstance(widget, QWidget) else widget
    height = image.height() - below
    if image.isNull() or image.width() < 2 or height < 2:
        return False
    width = image.width()
    first = image.pixel(0, below)
    return any(
        image.pixel(x * (width - 1) // 15, below + y * (height - 1) // 31) != first
        for x in range(16)
        for y in range(32)
    )


def ordered_colors(names, palette=GROUP_COLORS):
    """Distinct colours in order of first appearance, cycling only when needed."""
    colors = {}
    for name in names:
        if name and name not in colors:
            colors[name] = palette[len(colors) % len(palette)]
    return colors


def group_palette(records, chosen, accent=None, against=(), ratio=None):
    """Each group's colour: its own choice, or the next automatic colour; the
    first automatic one is the browser's accent (accent, #rrggbb) when known,
    so a first group matches the theme rather than a flat blue. A colour of
    your own (not one of the nine) is moved just far enough, keeping its
    hue, to stand out from against (what the strip shows behind it): 3:1 for
    the group's dot and edge, or ratio (4.5:1 where it colours the text)."""
    from browser.look.contrast import LARGE, readable
    from browser.tabs.tab_manager import GROUP_COLORS as NAMED

    palette = GROUP_COLORS
    if isinstance(accent, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        palette = (accent, *GROUP_COLORS[1:])
    automatic = ordered_colors(
        (r["group"] for r in records if r["group"] and r["group"] not in chosen),
        palette,
    )
    named = set(NAMED.values())
    against = [color for color in against if HEX.match(color or "")]
    shown = {
        name: color
        if color in named or not against or not HEX.match(color or "")
        else readable(color, against, ratio or LARGE)
        for name, color in chosen.items()
    }
    return {**automatic, **shown}


def site_of(url):
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")


def steed_page(url):
    """ "newtab" for steed:newtab (or steed://newtab/), else ""."""
    parts = urlsplit(url)
    if parts.scheme != "steed":
        return ""
    name = (parts.hostname or parts.path.strip("/").split("/")[0]).lower()
    return name if name.isidentifier() and len(name) <= 32 else ""


def icon_data(icon, size=32):
    """A small PNG data URL, or "" for an empty icon."""
    if icon is None or icon.isNull():
        return ""
    pixmap = icon.pixmap(QSize(size, size))
    if pixmap.isNull():
        return ""
    raw = QByteArray()
    buffer = QBuffer(raw)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buffer, "PNG")
    buffer.close()
    if raw.size() > 64 * 1024:
        return ""
    return "data:image/png;base64," + base64.b64encode(bytes(raw)).decode()


def icon_from_data(data):
    """The QIcon of a PNG data URL (icon_data's), or a null icon."""
    from PyQt6.QtGui import QIcon, QPixmap

    pixmap = QPixmap()
    if isinstance(data, str) and data.startswith("data:image/png;base64,"):
        try:
            pixmap.loadFromData(base64.b64decode(data.split(",", 1)[1]), "PNG")
        except ValueError:
            pass
    return QIcon(pixmap) if not pixmap.isNull() else QIcon()


def icon_tone(icon, size=32):
    """ "dark" or "light" when nearly all of an icon is that one tone (a black
    logo, a white glyph), so it would vanish on a strip of the same tone;
    "" for every other icon."""
    if icon is None or icon.isNull():
        return ""
    image = icon.pixmap(QSize(size, size)).toImage()
    if image.isNull():
        return ""
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    total = dark = light = 0.0
    for y in range(image.height()):
        for x in range(image.width()):
            pixel = image.pixel(x, y)
            alpha = (pixel >> 24 & 255) / 255
            if alpha < 0.125:  # Edges and empty space.
                continue
            red, green, blue = pixel >> 16 & 255, pixel >> 8 & 255, pixel & 255
            luminance = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255
            total += alpha
            dark += alpha if luminance < 0.2 else 0
            light += alpha if luminance > 0.85 else 0
    if total < 4:
        return ""
    return "dark" if dark / total >= 0.85 else "light" if light / total >= 0.85 else ""


HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def strip_behind(chrome):
    """What the strip shows behind its tabs (#rrggbb each): its colour, the
    toolbar's, the light's base and each glow over it; [] when not known."""
    from browser.look.chrome_style import mix

    palette = chrome.get("palette") or {}
    behind = [
        color
        for color in (palette.get("strip"), chrome.get("toolbar"))
        if HEX.match(color or "")
    ]
    light = chrome.get("light") or {}
    base = light.get("base") if isinstance(light, dict) else None
    if HEX.match(base or ""):
        behind.append(base)
        for glow in light.get("glows") or ():
            color = glow[3] if isinstance(glow, (list, tuple)) and len(glow) > 3 else ""
            if isinstance(color, str) and re.match(r"^#[0-9a-fA-F]{8}$", color):
                behind.append(mix(base, "#" + color[3:], int(color[1:3], 16) / 255))
    return behind


def inactive_ink(chrome):
    """The text of tabs at rest: a quiet tone of the toolbar's ink, at least
    4.5:1 on everything the strip shows behind it (strip_behind). Muted text
    at 74% read faintly on photo colours (design review); "" when nothing is
    known."""
    from browser.look.chrome_style import mix
    from browser.look.contrast import TEXT, readable

    palette = chrome.get("palette") or {}
    ink = palette.get("ink")
    if not HEX.match(ink or ""):
        ink = "#e8edf6" if chrome.get("dark") else "#202b40"
    behind = strip_behind(chrome)
    if not behind:
        return ""
    if palette.get("contrast") == "more":
        # Contrast: More, as the toolbar's quiet text: near full ink, 7:1.
        return readable(mix(ink, behind[0], 0.08), behind, 7)
    return readable(mix(ink, behind[0], 0.22), behind, TEXT)


class ResizeGrip(QWidget):
    """Drag the inner edge of side tabs to change their width; narrower than
    RAIL_SNAP, they snap to a rail of site icons (RAIL_WIDTH), and back out
    to the narrowest tabs with titles."""

    def __init__(self, strip):
        super().__init__(strip)
        self.strip = strip
        self.start = None
        self.setFixedWidth(5)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("Drag to resize tabs")
        self.setAccessibleName("Resize side tabs")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = (event.globalPosition().x(), self.strip.width())

    def mouseMoveEvent(self, event):
        if self.start is not None:
            x, width = self.start
            delta = event.globalPosition().x() - x
            if self.strip.appearance["position"] == "right":
                delta = -delta
            low, high = TAB_WIDTH_RANGE
            wanted = width + delta
            self.strip.setFixedWidth(
                RAIL_WIDTH if wanted < RAIL_SNAP else int(max(low, min(high, wanted)))
            )

    def mouseReleaseEvent(self, event):
        if self.start is not None:
            self.start = None
            self.strip.width_chosen.emit(self.strip.width())


class StandIn(QWidget):
    """The tabs drawn plainly while the strip's page loads (a new window
    takes a second or two), so the strip is never an empty band."""

    def __init__(self, strip, parent=None):
        """parent: where it draws, over all of it (the placeholder the page
        loads under, unless given)."""
        parent = parent or strip.surface.fallback
        super().__init__(parent)
        self.strip = strip
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())

    def eventFilter(self, watched, event):
        from PyQt6.QtCore import QEvent

        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
        return False

    def places(self):
        """[(record, rect)] where each tab is drawn, in this widget."""
        from PyQt6.QtCore import QRect

        strip = self.strip
        records = [r for r in strip.records if r["visible"]]
        row = strip._row_height()
        if strip.vertical:
            return [
                (record, QRect(6, 8 + i * (row + 2), self.width() - 12, row))
                for i, record in enumerate(records)
                if 8 + i * (row + 2) < self.height()
            ]
        widest = {"compact": 170, "wide": 280}.get(strip.appearance["size"], 220)
        room = max(0, self.width() - 60)
        width = max(48, min(widest, room // max(1, len(records))))
        top = max(0, self.height() - row)
        return [
            (record, QRect(8 + i * (width + 2), top, width, row))
            for i, record in enumerate(records)
            if 8 + i * (width + 2) < room
        ]

    def paintEvent(self, event):
        strip = self.strip
        if not strip.surface.retry.isHidden():
            return  # It failed to load: its Reload button shows instead.
        palette = strip.chrome.get("palette", {})
        dark = strip.chrome.get("dark", False)
        ink = QColor(palette.get("ink") or ("#e8eaf0" if dark else "#1f2430"))
        muted = QColor(palette.get("muted") or ("#9aa0ad" if dark else "#5d6c83"))
        toolbar = QColor(
            strip.chrome.get("toolbar") or ("#2a2d34" if dark else "#eef1f6")
        )
        back = QColor(palette.get("strip") or toolbar.darker(115))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), back)
        current = (
            strip.records[strip.current]
            if 0 <= strip.current < len(strip.records)
            else None
        )
        metrics = painter.fontMetrics()
        for record, place in self.places():
            if record is current:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(toolbar)
                painter.drawRoundedRect(place.adjusted(0, 2, 0, 6), 10, 10)
            painter.setPen(ink if record is current else muted)
            text = place.adjusted(12, 0, -10, 0)
            painter.drawText(
                text,
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                metrics.elidedText(
                    record["title"] or "New tab",
                    Qt.TextElideMode.ElideRight,
                    text.width(),
                ),
            )
        painter.end()


class TabStrip(QWidget):
    """Owns presentation only; the window still owns tabs and their order."""

    tab_close_requested = pyqtSignal(int)
    tab_changed = pyqtSignal(int)
    new_tab_requested = pyqtSignal()
    tab_moved = pyqtSignal(int, int)
    # A tab you dragged within the strip, at its new index (moves made by
    # Steed itself only send tab_moved).
    tab_dropped = pyqtSignal(int)
    group_rename_requested = pyqtSignal(int)
    group_set_requested = pyqtSignal(int, str)
    group_clear_requested = pyqtSignal(int)
    group_toggle_requested = pyqtSignal(str)
    context_requested = pyqtSignal(int, QPoint)
    # A tab hovered for a moment (index, where to show a preview), or none.
    tab_hovered = pyqtSignal(int, QPoint)
    hover_ended = pyqtSignal()
    group_context_requested = pyqtSignal(str, QPoint)
    mute_toggled = pyqtSignal(int)
    width_chosen = pyqtSignal(int)
    drag_started = pyqtSignal(str, int)
    tab_received = pyqtSignal(str, int)
    detach_requested = pyqtSignal(int)
    # The list-all-tabs button (shown when more tabs are open than fit).
    list_requested = pyqtSignal()
    # A tab clicked with the mouse: the keyboard goes on to its page.
    page_focus_requested = pyqtSignal(int)
    # Zoomed out on the strip (Ctrl+wheel down, a pinch, Ctrl+−): the tab map.
    overview_requested = pyqtSignal()
    # Something about the tabs changed (the tab map follows while open).
    changed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.density = "comfortable"
        # Settings → View → Text size (tabs.css's sizes are times it).
        self.text_scale = 1.0
        self.icon_scale = 1.0
        self.appearance = default_tabs()
        # Held tab widths: watching for the pointer to leave the strip.
        self._watching = False
        self.records = []
        self.current = -1
        self.groups = {}
        self.available_groups = []
        # Group name -> chosen colour; other groups take automatic colours.
        self.group_colors = {}
        self.collapsed = set()
        self.content_height = 0
        self.chrome = {"toolbar": "", "dark": False, "glass": False}
        # An incognito window's strip: its New Tabs wear the mask.
        self.private = False
        # The shortcuts of New Tab and Search Tabs now, for the buttons' tips.
        self.keys = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.grip = ResizeGrip(self)
        layout.addWidget(self._build_view())
        layout.addWidget(self.grip)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._publish)
        self._cover_timer = QTimer(self)
        self._cover_timer.setSingleShot(True)
        self._cover_timer.setInterval(COVER_MS)
        self._cover_timer.timeout.connect(self._uncover)
        self._drawn_timer = QTimer(self)
        self._drawn_timer.setInterval(30)
        self._drawn_timer.timeout.connect(self._uncover_when_drawn)
        # Drawn over the page while it lays tabs out in a new place (_cover).
        self.cover = None
        self._resize()

    # ---------- Window-facing API (matches the former QTabBar wrapper) ----------

    def count(self) -> int:
        return len(self.records)

    def insert_tab(self, index: int, title: str = "New tab") -> int:
        index = max(0, min(index, len(self.records)))
        self.records.insert(
            index,
            {
                "id": uuid4().hex,
                "title": str(title)[:MAX_TITLE],
                "group": None,
                "visible": True,
                "icon": "",
                # "dark" or "light" for an icon of one tone (see icon_tone).
                "icon_tone": "",
                "loading": False,
                "audible": False,
                "muted": False,
                "site": "",
                # A Steed page's name (newtab, settings…): it gets Steed's icon.
                "page": "",
                "pinned": False,
                # "active", "frozen" or "unloaded" (memory modes).
                "lifecycle": "active",
                "keep_loaded": False,
                # "left" or "right": one of the two tabs of a split view.
                "split": "",
                # The container it is in (browser/profiles/containers.py): its name and
                # colour (#rrggbb), "" for none.
                "container": "",
                "container_color": "",
            },
        )
        if self.current >= index:
            self.current += 1
        if self.current < 0:
            self.current = index
        self._sync_groups()
        self.refresh()
        return index

    def remove_tab(self, index: int) -> None:
        if not 0 <= index < len(self.records):
            return
        self.records.pop(index)
        if self.current > index or self.current >= len(self.records):
            self.current -= 1
        self._sync_groups()
        self.refresh()

    def clear_all_tabs(self) -> None:
        self.records.clear()
        self.current = -1
        self.groups.clear()
        self.refresh()

    def tab_text(self, index: int) -> str:
        if 0 <= index < len(self.records):
            return self.records[index]["title"]
        return ""

    def set_tab_title(self, index: int, title: str) -> None:
        self._update(index, title=str(title)[:MAX_TITLE])

    def set_tab_icon(self, index: int, icon) -> None:
        self._update(index, icon=icon_data(icon), icon_tone=icon_tone(icon))

    def set_tab_state(self, index: int, **values) -> None:
        allowed = {"loading", "audible", "muted", "pinned", "keep_loaded"}
        update = {k: bool(v) for k, v in values.items() if k in allowed}
        if values.get("lifecycle") in ("active", "frozen", "unloaded"):
            update["lifecycle"] = values["lifecycle"]
        if values.get("split") in ("", "left", "right"):
            update["split"] = values["split"]
        if "url" in values:
            update["site"] = site_of(values["url"])
            update["page"] = steed_page(values["url"])
        self._update(index, **update)

    def set_tab_container(self, index: int, name: str, color: str) -> None:
        """The container a tab is in, its colour drawn on the tab and its
        name said; "" for none."""
        valid = isinstance(color, str) and bool(re.fullmatch(r"#[0-9a-f]{6}", color))
        self._update(
            index,
            container=str(name or "")[:MAX_TITLE] if valid else "",
            container_color=color if valid else "",
        )

    def set_current_tab(self, index: int) -> None:
        if 0 <= index < len(self.records) and index != self.current:
            self.current = index
            self.refresh()

    def get_current_index(self) -> int:
        return self.current

    def set_tab_group(self, index: int, group_name: str | None) -> None:
        self._update(index, group=group_name or None)
        self._sync_groups()

    def set_tab_visible(self, index: int, visible: bool) -> None:
        self._update(index, visible=bool(visible))

    def is_tab_visible(self, index: int) -> bool:
        return 0 <= index < len(self.records) and self.records[index]["visible"]

    def set_group_colors(self, colors) -> None:
        colors = dict(colors)
        if colors != self.group_colors:
            self.group_colors = colors
            self.refresh()

    def set_collapsed_groups(self, names) -> None:
        names = set(names)
        if names != self.collapsed:
            self.collapsed = names
            self.refresh()

    def move_tab(self, from_index: int, to_index: int) -> None:
        count = len(self.records)
        if not (0 <= from_index < count and 0 <= to_index < count):
            return
        if from_index == to_index:
            return
        record = self.records.pop(from_index)
        self.records.insert(to_index, record)
        if self.current == from_index:
            self.current = to_index
        elif from_index < self.current <= to_index:
            self.current -= 1
        elif to_index <= self.current < from_index:
            self.current += 1
        self._sync_groups()
        self.refresh()
        self.tab_moved.emit(from_index, to_index)

    def apply_density(self, density: str) -> None:
        self.density = density
        self._resize()
        self.refresh()

    def apply_text_scale(self, scale: float, icons: float = 1.0) -> None:
        """Settings → View → Text size: larger titles (and, with a size
        chosen, larger icons: icons) get taller rows, never shorter than
        Style's Tab size gives."""
        if (scale, icons) != (self.text_scale, self.icon_scale):
            self.text_scale, self.icon_scale = scale, icons
            self._resize()
            self.refresh()

    def show_keys(self, keys: dict) -> None:
        """The + and Search tabs buttons name the shortcuts they have now
        (Search tabs also the whole palette's)."""
        self.keys = {
            name: keys.get(name, "") for name in ("new_tab", "search_tabs", "palette")
        }
        self.refresh()

    def apply_appearance(self, appearance: dict) -> None:
        turned = self.vertical != (appearance.get("position") in ("left", "right"))
        self.appearance = dict(appearance)
        self.content_height = 0
        if turned:
            self._cover()
        self._resize()
        self.refresh()

    def _cover(self):
        """Tabs moved between the top and the side: a stand-in draws them in
        their new place over the page until it has drawn them there (the new
        sidebar showed empty for a moment), at most COVER_MS. The page goes
        on drawing under it (it is not opaque to Qt), so it shows at once.
        The native strip (no page) draws its tabs there at once itself."""
        surface = self.surface
        if (
            surface is None
            or surface.disposed
            or not surface.ready
            or surface.transparent
        ):
            return
        if self.cover is None:
            # Over the page view and its placeholder both (the page's own
            # stack raises the view when it draws).
            self.cover = StandIn(self, self)
        self.cover.setGeometry(self.rect())
        self.cover.show()
        self.cover.raise_()
        self._cover_timer.start()

    def _uncover(self):
        self._cover_timer.stop()
        self._drawn_timer.stop()
        if self.cover is not None:
            self.cover.hide()

    def _uncover_when_drawn(self):
        """The page has laid the tabs out in their new place: the stand-in
        goes once the view shows them (its frame comes a moment later)."""
        if self.cover is None or not self.cover.isVisible():
            return
        if self.surface is None or self.surface.disposed:
            self._uncover()
            return
        # At the side, more than the one row the strip showed along the top.
        below = self._row_height() + 16 if self.vertical else 0
        if shows_anything(self.surface.view, below):
            self._uncover()
        elif not self._drawn_timer.isActive():
            self._drawn_timer.start()

    def set_chrome(
        self,
        toolbar: str,
        dark: bool,
        glass: bool = False,
        glow: str = "",
        palette: dict | None = None,
        chosen: list | None = None,
    ) -> None:
        """Match the native toolbar so the active tab joins it. glass: liquid
        glass tabs, lit by glow (a #rrggbb accent). palette: the toolbar's
        text, border, hover and accent colours, so the strip's details (letter
        icons, hovers, separators) are the same family of colours. chosen:
        the colours the user fixed (their strip colour also holds in glass)."""
        chrome = {"toolbar": toolbar, "dark": bool(dark), "glass": bool(glass)}
        if glass:
            chrome["glow"] = glow
        if palette:
            chrome["palette"] = {
                key: palette[key]
                for key in (
                    "ink",
                    "muted",
                    "border",
                    "hover",
                    "accent",
                    "strip",
                    "contrast",
                )
                if isinstance(palette.get(key), str)
            }
            frost = palette.get("frost_strip")
            if isinstance(frost, str) and frost.startswith("data:image/jpeg;base64,"):
                chrome["frost"] = frost
            chrome["chosen"] = list(chosen or [])
        if self.chrome.get("light"):
            chrome["light"] = self.chrome["light"]
        if chrome != self.chrome:
            self.chrome = chrome
            self.refresh()

    def set_private(self, private) -> None:
        """An incognito window's strip: its New Tabs wear the mask (private:
        "incognito", or "private" for the private profile's glyph; falsy
        for neither)."""
        private = (
            (private if isinstance(private, str) else "incognito") if private else False
        )
        if private != self.private:
            self.private = private
            self.refresh()

    def set_light(self, light: dict | None) -> None:
        """Lumen: the window's light field ({"base", "glows", "origin",
        "size", "motion"}), which the strip paints behind its tabs."""
        if light != self.chrome.get("light"):
            self.chrome = {**self.chrome, "light": light}
            if light is None:
                self.chrome.pop("light")
            self.refresh()

    @property
    def vertical(self) -> bool:
        return self.appearance["position"] in ("left", "right")

    def refresh(self) -> None:
        """Coalesce bursts of tab changes into one render."""
        if getattr(self.surface, "disposed", False):
            return  # The window is closing: nothing more to show.
        self.changed.emit()
        if not self._timer.isActive():
            self._timer.start()

    def dispose(self) -> None:
        self._timer.stop()
        self._cover_timer.stop()
        self._drawn_timer.stop()
        self._watch_pointer(False)
        self.surface.dispose()

    # ---------- Internals ----------

    def _build_view(self):
        self.surface = HtmlSurface("tabs", self, label="tab strip", command_limit=2000)
        # A loading notice cannot fit in a single tab row: the tabs, plainly.
        self.surface.notices = False
        self.surface.notice.hide()
        self.stand_in = StandIn(self)
        self.surface.command.connect(self._command)
        return self.surface

    def _update(self, index, **values):
        if 0 <= index < len(self.records):
            record = self.records[index]
            changed = {k: v for k, v in values.items() if record.get(k) != v}
            if changed:
                record.update(changed)
                self.refresh()

    def records_groups(self):
        """The names of the groups shown in the strip."""
        return {record["group"] for record in self.records if record["group"]}

    def _sync_groups(self):
        self.groups = {i: r["group"] for i, r in enumerate(self.records)}

    def _row_height(self):
        height = ROW_HEIGHTS[self.appearance["size"]]
        height += round(
            max(
                TITLE_LINE * max(0.0, self.text_scale - 1),
                ICON_BOX * max(0.0, self.icon_scale - 1),
            )
        )
        return height + {"compact": -4, "airy": 6}.get(self.density, 0)

    def _resize(self):
        layout = self.layout()
        if layout is not None:
            # The grip sits on the edge facing the page.
            layout.removeWidget(self.grip)
            layout.insertWidget(
                0 if self.appearance["position"] == "right" else 1, self.grip
            )
            self.grip.setVisible(self.vertical)
        if self.vertical:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.setFixedWidth(self.appearance["vertical_width"])
        else:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
            base = self._row_height() + 10
            rows = self.content_height if self.appearance["overflow"] == "wrap" else 0
            # Wrapped rows grow the strip up to four rows, then scroll.
            self.setFixedHeight(max(base, min(rows, base * 4)))

    def _publish(self):
        if getattr(self.surface, "disposed", False):
            return
        self.stand_in.update()
        groups = group_palette(
            self.records,
            self.group_colors,
            self.chrome.get("palette", {}).get("accent"),
            strip_behind(self.chrome),
        )
        sites = ordered_colors(r["site"] for r in self.records)
        tabs = []
        for index, record in enumerate(self.records):
            tabs.append(
                {
                    **record,
                    "index": index,
                    "active": index == self.current,
                    "group_color": groups.get(record["group"], ""),
                }
            )
        self.surface.publish(
            {
                "tabs": tabs,
                "appearance": self.appearance,
                "density": self.density,
                "row_height": self._row_height(),
                "collapsed": sorted(self.collapsed),
                "site_colors": sites,
                "chrome": self._chrome_shown(),
                "content_height": self.content_height,
                "keys": self.keys,
                "private": self.private,
            }
        )

    def _chrome_shown(self):
        """The chrome as the page gets it, with the resting tabs' text colour
        (inactive_ink) among the palette's."""
        ink = inactive_ink(self.chrome)
        if not ink:
            return self.chrome
        return {
            **self.chrome,
            "palette": {**self.chrome.get("palette", {}), "tab_ink": ink},
        }

    def _index(self, tab_id):
        return next(
            (i for i, record in enumerate(self.records) if record["id"] == tab_id), -1
        )

    def _pointer_here(self):
        """Whether the pointer is really on the strip, with no menu or box
        holding it: the strip's page can go on taking it to be on a tab
        after a tab's menu held the pointer (it never saw it leave), and
        asked for a card with the pointer over the page (third walk, round
        18)."""
        from PyQt6.QtGui import QCursor
        from PyQt6.QtWidgets import QApplication

        view = self.surface.view
        return (
            view.isVisible()
            and view.rect().contains(view.mapFromGlobal(QCursor.pos()))
            and QApplication.activePopupWidget() is None
            and QApplication.activeModalWidget() is None
        )

    def _point(self, command):
        x, y = command.get("x"), command.get("y")
        if not all(isinstance(v, (int, float)) for v in (x, y)):
            return self.mapToGlobal(QPoint(0, self.height()))
        return self.surface.view.mapToGlobal(QPoint(int(x), int(y)))

    @staticmethod
    def _token(command):
        token = command.get("token")
        return (
            isinstance(token, str)
            and len(token) == 32
            and all(c in "0123456789abcdef" for c in token)
        )

    def _watch_pointer(self, on):
        """While the strip keeps closed tabs' neighbours at their widths:
        the pointer anywhere outside the strip lets them go. The page's own
        mouseleave missed it once a tab's hover card had shown, and the tabs
        stayed narrow (everyday review, round 10, walked again)."""
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        if on and not self._watching:
            app.installEventFilter(self)
        elif not on and self._watching:
            app.removeEventFilter(self)
        self._watching = on

    def eventFilter(self, watched, event):
        from PyQt6.QtCore import QEvent, QRect

        if (
            self._watching
            and event.type() == QEvent.Type.MouseMove
            and hasattr(event, "globalPosition")
            and not QRect(self.mapToGlobal(QPoint(0, 0)), self.size()).contains(
                event.globalPosition().toPoint()
            )
        ):
            self._watch_pointer(False)
            webengine.run_in(
                self.surface.page,
                "window.steedUI && steedUI.letGo && steedUI.letGo()",
            )
        return super().eventFilter(watched, event)

    def _command(self, command):
        action = command.get("action")
        tab_id = command.get("id")
        index = self._index(tab_id) if isinstance(tab_id, str) else -1
        if action == "select" and index >= 0:
            if index != self.current:
                self.current = index
                self.refresh()
                self.tab_changed.emit(index)
            if command.get("pointer") is True:
                self.page_focus_requested.emit(index)
        elif action == "close" and index >= 0:
            self.tab_close_requested.emit(index)
        elif action == "new":
            self.new_tab_requested.emit()
        elif action == "list":
            self.list_requested.emit()
        elif action == "overview":
            self.overview_requested.emit()
        elif action == "move" and index >= 0:
            target = command.get("to")
            if type(target) is int and 0 <= target < len(self.records):
                # Pinned and ordinary tabs each stay within their own block.
                pinned = sum(1 for record in self.records if record["pinned"])
                if self.records[index]["pinned"]:
                    target = min(target, pinned - 1)
                else:
                    target = max(target, pinned)
                self.move_tab(index, target)
                if 0 <= target < len(self.records):
                    self.tab_dropped.emit(target)
        elif (
            action == "group_drop"
            and index >= 0
            and isinstance(command.get("group"), str)
            and command["group"] in self.records_groups()
        ):
            # Dropped on a group's name: into that group.
            self.group_set_requested.emit(index, command["group"])
        elif action == "context" and index >= 0:
            self.context_requested.emit(index, self._point(command))
        elif action == "hover" and index >= 0 and self._pointer_here():
            self.tab_hovered.emit(index, self._point(command))
        elif action == "unhover":
            self.hover_ended.emit()
        elif action == "hold":
            self._watch_pointer(True)
        elif action == "laid_out" and command.get("vertical") == self.vertical:
            # Laid out at the side (or along the top) now: the stand-in goes
            # once that shows.
            self._uncover_when_drawn()
        elif action == "drag_start" and index >= 0 and self._token(command):
            self.drag_started.emit(command["token"], index)
        elif action == "receive" and self._token(command):
            target = command.get("to")
            if type(target) is int and 0 <= target <= len(self.records):
                self.tab_received.emit(command["token"], target)
        elif action == "detach" and index >= 0:
            self.detach_requested.emit(index)
        elif action == "mute" and index >= 0:
            self.mute_toggled.emit(index)
        elif action == "toggle_group" and isinstance(command.get("group"), str):
            self.group_toggle_requested.emit(command["group"])
        elif action == "group_context" and isinstance(command.get("group"), str):
            self.group_context_requested.emit(command["group"], self._point(command))
        elif action == "size" and type(command.get("height")) is int:
            height = max(0, min(command["height"], 400))
            if not self.vertical and height != self.content_height:
                self.content_height = height
                self._resize()
                self.refresh()
