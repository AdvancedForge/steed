"""Lumen: Steed's look. The page floats as a card in a field of soft light
coloured by what you are looking at; the bars rest on that light without
backgrounds or borders, and every change of colour flows.

How much of it runs is the "visual_effects" setting:
- "full": the light follows each site's colour, tabs cross-fade, things open
  and close with motion;
- "balanced": the same look with only colour fades (no snapshots kept);
- "minimal": flat colours and no motion, nothing extra in memory.
"""

from PyQt6.QtCore import QEasingCurve, QObject, QPointF, QVariantAnimation
from PyQt6.QtGui import QColor, QImage, QRadialGradient

LEVELS = ("full", "balanced", "minimal")
# The window's own parts let the light through (the dark theme's window
# stylesheet would paint them all one grey).
WINDOW_STYLE = (
    "QMainWindow, #SteedCentral, #SteedColumn, #SteedContent, #SteedPages,"
    ' QDockWidget[lumenCard="true"], QDockWidget[lumenCard="true"] > QWidget'
    " { background: transparent; }"
    ' QDockWidget[lumenCard="true"]::title { background: transparent;'
    " padding: 6px 12px; text-align: left; }"
)
CARD_RADIUS = 12
CARD_MARGIN = 6
# One motion language: fast out, long settle ("stride").
STRIDE = QEasingCurve.Type.OutQuint
HOVER_MS, OPEN_MS, LIGHT_MS = 140, 240, 420
# The design tokens' motion (root.css, docs/design-system.md#motion): menus
# and popovers arrive in 190 ms, panels and dialogs in 260, less motion is a
# 120 ms fade; all on --ease-enter, cubic-bezier(.2, .8, .2, 1).
POPOVER_MS, PANEL_MS, FADE_MS = 190, 260, 120


def enter_curve():
    """--ease-enter, cubic-bezier(.2, .8, .2, 1), as a Qt easing curve."""
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(0.2, 0.8), QPointF(0.2, 1.0), QPointF(1.0, 1.0))
    return curve


def level(config):
    """Settings → View → Animations and effects; Minimal whatever it says
    while the desktop asks for less motion."""
    if desktop_reduces_motion():
        return "minimal"
    value = config.get("visual_effects", "full")
    return value if value in LEVELS else "full"


# The desktop's own "less motion" settings, read through its settings portal:
# (namespace, key, the value that means no animations).
MOTION_SETTINGS = (
    ("org.gnome.desktop.interface", "enable-animations", False),
    ("org.cinnamon.desktop.interface", "enable-animations", False),
    ("org.kde.kdeglobals.KDE", "AnimationDurationFactor", 0),
)
_desktop_motion = None


def desktop_reduces_motion():
    """Whether the desktop asks for less motion (GNOME's or Cinnamon's
    animations off, KDE's animation speed instant), read once. The engine
    doesn't pass it on (prefers-reduced-motion stays off for Steed's pages
    in Qt WebEngine on Linux), so Steed reads it itself."""
    global _desktop_motion
    if _desktop_motion is None:
        _desktop_motion = _read_desktop_motion()
    return _desktop_motion


def _read_desktop_motion():
    try:
        from PyQt6.QtDBus import QDBus, QDBusConnection, QDBusMessage
    except ImportError:
        return False
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False
    for namespace, key, off in MOTION_SETTINGS:
        ask = QDBusMessage.createMethodCall(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.Settings",
            "Read",
        )
        ask.setArguments([namespace, key])
        reply = bus.call(ask, QDBus.CallMode.Block, 400)
        if reply.type() != QDBusMessage.MessageType.ReplyMessage:
            continue
        value = reply.arguments()[0] if reply.arguments() else None
        # The portal wraps the value in a variant (Read: twice).
        while hasattr(value, "variant"):
            value = value.variant()
        if value is not None:
            return value == off
    return False


def desktop_contrast():
    """ "more" when the desktop asks for high contrast (GNOME's or KDE's
    setting, through Qt), else "standard". The engine never tells Steed's
    pages (prefers-contrast and forced-colors stay off in Qt WebEngine on
    Linux), so Steed passes it on itself."""
    try:
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QGuiApplication

        hints = QGuiApplication.styleHints().accessibility()
        high = hints.contrastPreference() == Qt.ContrastPreference.HighContrast
    except (AttributeError, RuntimeError):
        return "standard"
    return "more" if high else "standard"


def contrast(config):
    """Settings → View → Contrast for Steed's pages: "more" or "standard"
    ("auto", the default, follows the desktop)."""
    value = config.get("contrast", "auto")
    return value if value in ("more", "standard") else desktop_contrast()


# Settings → View → Text size: the words on Steed's pages, panels and menus
# as a share of Steed's own size (13 px body text), or ("auto", the default)
# as large as the desktop's text. Chrome's Settings → Appearance → Font size
# is the model; your own CSS can set --text-scale to any other.
TEXT_SIZES = ("auto", "90", "100", "115", "130", "150", "175", "200")
# The desktop text size Steed's own size matches: 10 points at 96 dpi (KDE's,
# Cinnamon's and Xfce's usual size; GNOME's 11 points is 110%).
STANDARD_TEXT_PX = 10 * 96 / 72


def desktop_text_scale():
    """The desktop's text size against the usual 10 points, in 5% steps from
    75% to 200%, as Qt reads the desktop's font (GNOME's and Cinnamon's font
    and text scaling, KDE's font). 1 where there is no desktop (offscreen)."""
    try:
        from PyQt6.QtGui import QGuiApplication
    except ImportError:
        return 1.0
    app = QGuiApplication.instance()
    if app is None or QGuiApplication.platformName() in ("offscreen", "minimal"):
        return 1.0
    font = getattr(app, "desktop_font", None) or app.font()
    pixels = font.pixelSize()
    if pixels <= 0:
        screen = app.primaryScreen()
        dpi = screen.logicalDotsPerInchY() if screen is not None else 96
        pixels = font.pointSizeF() * dpi / 72
    if pixels <= 0:
        return 1.0
    steps = round(pixels / STANDARD_TEXT_PX / 0.05)
    return min(2.0, max(0.75, round(steps * 0.05, 2)))


def follow_desktop_font(app):
    """The desktop's font as it is now (its family and size in GNOME's,
    Cinnamon's or KDE's settings), as a key to compare. Changed while Steed
    runs (Qt reads it again when the desktop says its look changed), it
    becomes app.desktop_font, which Steed's own parts follow (apply_font,
    apply_text_size, desktop_text_scale); the fonts you chose stay."""
    from PyQt6.QtGui import QFont, QFontDatabase

    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    key = (font.family(), font.pointSizeF(), font.pixelSize())
    known = getattr(app, "desktop_font", None)
    if known is not None and key != (
        known.family(),
        known.pointSizeF(),
        known.pixelSize(),
    ):
        app.desktop_font = QFont(font)
    return key


def text_scale(config):
    """Settings → View → Text size as a factor (1: Steed's own size)."""
    value = str(config.get("text_size", "auto"))
    if value in TEXT_SIZES and value != "auto":
        return int(value) / 100
    return desktop_text_scale()


def apply_text_size(app, config):
    """Settings → View → Text size, chosen (not the desktop's): Steed's own
    Qt parts of the window (the address bar, the bookmarks bar, tips, notes,
    its dialogs) at that size too, as its pages are: 150% is 15 points, 150%
    of the usual 10. Following the desktop, they keep the desktop's font."""
    from PyQt6.QtGui import QFont

    if getattr(app, "desktop_font", None) is None:
        app.desktop_font = QFont(app.font())
    value = str(config.get("text_size", "auto"))
    if value in TEXT_SIZES and value != "auto":
        points = STANDARD_TEXT_PX * 72 / 96 * int(value) / 100
    else:
        points = app.desktop_font.pointSizeF()
    if points > 0 and abs(app.font().pointSizeF() - points) > 0.01:
        font = QFont(app.font())
        font.setPointSizeF(points)
        app.setFont(font)


def icon_scale(config):
    """How much larger the toolbar's and tabs' icons are drawn: as large as
    a chosen Text size; following the desktop, their own size (1)."""
    value = str(config.get("text_size", "auto"))
    if value in TEXT_SIZES and value != "auto":
        return int(value) / 100
    return 1.0


def text_size_css(config):
    """The rule that sizes the words on a Steed page (root.css's tokens are
    13 px and so on times --text-scale) and the tab strip's icons
    (--icon-scale); before your own CSS, so yours can set others."""
    return (
        f":root {{ --text-scale: {text_scale(config):g};"
        f" --icon-scale: {icon_scale(config):g}; }}\n"
    )


def site_color(icon):
    """The colour a site's icon is known by (the strongest common hue), or
    None for grey or missing icons."""
    if icon is None or icon.isNull():
        return None
    image = icon.pixmap(32, 32).toImage().convertToFormat(QImage.Format.Format_ARGB32)
    buckets = {}
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            color = image.pixelColor(x, y)
            if color.alpha() < 160:
                continue
            hue, saturation, value, _ = color.getHsvF()
            if saturation < 0.28 or value < 0.22 or hue < 0:
                continue
            key = int(hue * 18) % 18
            weight = saturation * value
            total = buckets.setdefault(key, [0.0, 0.0, 0.0, 0.0])
            total[0] += color.redF() * weight
            total[1] += color.greenF() * weight
            total[2] += color.blueF() * weight
            total[3] += weight
    if not buckets:
        return None
    red, green, blue, weight = max(buckets.values(), key=lambda b: b[3])
    if weight < 1.5:
        return None
    return QColor.fromRgbF(red / weight, green / weight, blue / weight).name()


def theme_color(value):
    """A page's declared theme colour as #rrggbb, or None when missing,
    invalid, or too grey to light anything (white and black bars)."""
    import re

    if not isinstance(value, str) or len(value) > 64:
        return None
    css = re.fullmatch(
        r"\s*rgba?\(\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})(?:[\s,/]+([\d.]+%?))?\s*\)\s*",
        value,
    )
    if css:  # CSS rgb()/rgba(), which QColor does not read.
        red, green, blue = (min(255, int(part)) for part in css.groups()[:3])
        alpha = css.group(4)
        opacity = 1.0
        if alpha:
            opacity = float(alpha[:-1]) / 100 if alpha.endswith("%") else float(alpha)
        color = QColor(red, green, blue, round(max(0.0, min(1.0, opacity)) * 255))
    else:
        color = QColor(value.strip())
    if not color.isValid() or color.alpha() < 128:
        return None
    _, saturation, lightness, _ = color.getHslF()
    if saturation < 0.18 or not 0.12 < lightness < 0.9:
        return None
    return color.name()


class Light:
    """The field behind the chrome: a base colour and three soft glows placed
    as fractions of the window, so every part of the window (Qt bars, the
    HTML tab strip, the page's corners) paints the same field."""

    def __init__(self, base, glows):
        self.base = QColor(base)
        self.glows = [(x, y, r, QColor(c)) for x, y, r, c in glows]

    @classmethod
    def of(cls, colors, site=None, style=None):
        """The field for a window: a deepened base, lit from the top left by
        the browser's accent and from the top right (and faintly from below
        the page) by the site's colour."""
        dark = bool(colors.get("dark"))
        toolbar = QColor(colors["toolbar"])
        accent = QColor(colors["accent"])
        if site:
            site = QColor(site)
        else:  # No site colour: the accent turned a little, iridescent.
            hue, saturation, value, _ = accent.getHsvF()
            site = QColor.fromHsvF(((max(hue, 0) + 0.11) % 1.0), saturation, value)
        if dark:
            base = _mix(toolbar, QColor("#05070a"), 0.5)
            strength = (0.3, 0.36, 0.16)
        else:
            base = _mix(toolbar, QColor("#ffffff"), 0.25)
            strength = (0.34, 0.4, 0.18)

        def tinted(color, alpha):
            color = QColor(color)
            if dark:  # Glows are light, not paint: lift dark colours.
                hue, saturation, value, _ = color.getHsvF()
                color = QColor.fromHsvF(
                    max(hue, 0), min(1, saturation * 1.05), max(value, 0.62)
                )
            color.setAlphaF(alpha)
            return color

        # Style → Lumen: stronger or softer light, and fixed colours.
        style = style or {}
        scale = style.get("light", 100) / 100
        strength = tuple(min(1.0, s * scale) for s in strength)
        fixed = style.get("light_colors", {})
        if "base" in fixed:
            base = QColor(fixed["base"])
        return cls(
            base,
            [
                (0.1, -0.3, 0.42, tinted(fixed.get("left", accent), strength[0])),
                (0.8, -0.34, 0.5, tinted(fixed.get("right", site), strength[1])),
                (0.5, 1.2, 0.8, tinted(fixed.get("below", site), strength[2])),
            ],
        )

    @classmethod
    def flat(cls, colors, style=None):
        """Minimal effects: the base colour alone."""
        base = (style or {}).get("light_colors", {}).get("base", colors["toolbar"])
        return cls(base, [(0.5, 0.5, 0.5, QColor(0, 0, 0, 0))] * 3)

    def key(self):
        """What the field looks like, to the 8-bit colour."""
        name = QColor.NameFormat.HexArgb
        return (
            self.base.name(name),
            tuple(
                (round(x, 3), round(y, 3), round(r, 3), c.name(name))
                for x, y, r, c in self.glows
            ),
        )

    def same(self, other):
        return other is not None and self.key() == other.key()

    def blend(self, other, amount):
        def mixed(a, b):
            return QColor.fromRgbF(
                *(
                    a.getRgbF()[i] + (b.getRgbF()[i] - a.getRgbF()[i]) * amount
                    for i in range(4)
                )
            )

        return Light(
            mixed(self.base, other.base),
            [
                (
                    x1 + (x2 - x1) * amount,
                    y1 + (y2 - y1) * amount,
                    r1 + (r2 - r1) * amount,
                    mixed(c1, c2),
                )
                for (x1, y1, r1, c1), (x2, y2, r2, c2) in zip(
                    self.glows, other.glows, strict=True
                )
            ],
        )

    def paint(self, painter, rect, size, origin=None):
        """Fill rect (in the painter's coordinates) with the field of a window
        of `size`, the painter's (0, 0) being `origin` in the window."""
        origin = origin or QPointF(0, 0)
        painter.fillRect(rect, self.base)
        width, height = size.width(), size.height()
        reach = max(width, height)
        for x, y, r, color in self.glows:
            centre = QPointF(x * width - origin.x(), y * height - origin.y())
            gradient = QRadialGradient(centre, max(1.0, r * reach))
            clear = QColor(color)
            clear.setAlpha(0)
            gradient.setColorAt(0, color)
            gradient.setColorAt(0.55, _faded(color, 0.45))
            gradient.setColorAt(1, clear)
            painter.fillRect(rect, gradient)

    def css(self):
        """The same field for an HTML part (tabs.js places it)."""
        return {
            "base": self.base.name(),
            "glows": [
                [x, y, r, color.name(QColor.NameFormat.HexArgb)]
                for x, y, r, color in self.glows
            ],
        }


def _mix(first, second, amount):
    a, b = first.getRgbF(), second.getRgbF()
    return QColor.fromRgbF(*(a[i] + (b[i] - a[i]) * amount for i in range(3)))


def _faded(color, share):
    color = QColor(color)
    color.setAlphaF(color.alphaF() * share)
    return color


class LightAnimator(QObject):
    """Flows a window's light from one field to the next."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.setEasingCurve(STRIDE)
        self.animation.valueChanged.connect(self._step)
        self.start = self.target = None
        self.goal = None  # Where the light is going (or is).

    def go(self, light, animate=True):
        self.goal = light
        current = getattr(self.window, "light", None)
        self.animation.stop()
        if current is None or not animate:
            self._show(light)
            return
        self.start, self.target = current, light
        self.animation.setDuration(LIGHT_MS)
        self.animation.start()

    def _step(self, amount):
        if self.start is not None:
            self._show(self.start.blend(self.target, float(amount)))

    def _show(self, light):
        self.window.light = light
        self.window.light_changed()


def apply_font(app, choice):
    """Style → Lumen font: Steed's typeface, or the desktop's own."""
    if not hasattr(app, "desktop_font"):
        app.desktop_font = None
    if choice == "system":
        if app.desktop_font is not None and app.font() != app.desktop_font:
            app.setFont(app.desktop_font)
    else:
        apply_ui_font(app)


def apply_ui_font(app):
    """Steed's typeface for every native part, at the desktop's size, a
    touch heavier than regular so small text stays crisp."""
    from PyQt6.QtGui import QFont, QFontDatabase

    from browser.webengine import UI_FONT

    if UI_FONT not in QFontDatabase.families():
        return
    if getattr(app, "desktop_font", None) is None:
        app.desktop_font = QFont(app.font())
    if app.font().family() == UI_FONT:
        return
    font = QFont(app.font())
    font.setFamily(UI_FONT)
    font.setWeight(QFont.Weight.Medium)
    app.setFont(font)


def open_window(window, rise=6, duration=PANEL_MS):
    """A popup arrives: fades in while settling up into place, on the design
    tokens' timing (a menu: POPOVER_MS and no rise, its page growing from
    where it was opened; less motion: FADE_MS, no rise). Desktops that
    cannot fade windows just show it."""
    from PyQt6.QtCore import QPoint

    final = window.pos()
    window.setWindowOpacity(0.0)
    animation = QVariantAnimation(window)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setDuration(duration)
    animation.setEasingCurve(enter_curve())

    # Only its height moves: a popup that widens leftward while it arrives
    # (a menu under the puzzle button, its right edge on the button's) keeps
    # its new left edge instead of being put back where it started.
    def step(value):
        value = float(value)
        window.setWindowOpacity(value)
        window.move(QPoint(window.x(), final.y() + round((1.0 - value) * rise)))

    animation.valueChanged.connect(step)
    animation.finished.connect(
        lambda: (window.setWindowOpacity(1.0), window.move(window.x(), final.y()))
    )
    animation.start()
    window._opening = animation
