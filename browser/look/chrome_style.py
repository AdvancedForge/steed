"""Shared look for native browser chrome: stroke icons and toolbar styling.

The toolbar stays native Qt so typing, focus, input methods and undo behave
exactly like any text field; this module makes it look like the HTML tab strip.
"""

from PyQt6.QtCore import QByteArray, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

# 24×24 stroke icons drawn for Steed (round caps, 2 px).
ICONS = {
    "back": '<path d="M15 5l-7 7 7 7"/>',
    "forward": '<path d="M9 5l7 7-7 7"/>',
    "reload": '<path d="M20 12a8 8 0 1 1-2.6-5.9"/><path d="M20 4v5h-5"/>',
    "home": '<path d="M4 11l8-7 8 7"/><path d="M6 10v9h12v-9"/><path d="M10 19v-5h4v5"/>',
    "menu": '<path d="M5 7h14M5 12h14M5 17h14"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l8-8M16 7l3 3M14 9l2 2"/>',
    "zoom": '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "unlocked": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 7.5-2"/><path d="M12 14.5v2"/>',
    "internal": '<circle cx="12" cy="12" r="8"/><path d="M12 8v5M12 16v.5"/>',
    "search": '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    # A page that couldn't load (in place of the lock).
    "warning": '<path d="M12 4.5L21 19.5H3z"/><path d="M12 10v4.5M12 17.2v.3"/>',
    "history": '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
    "star": '<path d="M12 4l2.4 5 5.4.6-4 3.7 1.1 5.4L12 16l-4.9 2.7 1.1-5.4-4-3.7 5.4-.6z"/>',
    "book": '<path d="M4 5a2 2 0 0 1 2-2h13v15H6a2 2 0 0 0-2 2zM4 19a2 2 0 0 0 2 2h13"/>',
    "starred": '<path fill="currentColor" d="M12 4l2.4 5 5.4.6-4 3.7 1.1 5.4L12 16l-4.9 2.7 1.1-5.4-4-3.7 5.4-.6z"/>',
    "tab": '<rect x="3" y="6" width="18" height="13" rx="2"/><path d="M3 10h18M8 6v4"/>',
    "puzzle": '<path d="M5 8h3.5a2 2 0 1 1 4 0H16v3.5a2 2 0 1 1 0 4V19H5z"/>',
    "go": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "download": '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
    "close": '<path d="M7 7l10 10M17 7L7 17"/>',
    "up": '<path d="M6 15l6-6 6 6"/>',
    "down": '<path d="M6 9l6 6 6-6"/>',
    "incognito": '<path d="M3 11h18M6 11l2-6h8l2 6"/><circle cx="7.5" cy="16" r="2.5"/>'
    '<circle cx="16.5" cy="16" r="2.5"/><path d="M10 16h4"/>',
    # The private profile's: a person with a padlock, not incognito's mask.
    "private": '<path d="M13 8a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM4 19c.6-3 2.9-4.8 6-4.8 1.1 0 2.1.2 3 .7M14 15h7v5h-7zM15.5 15v-1.5a2 2 0 0 1 4 0V15"/>',
    # The toolbar's media button: what a click on it does (pause, or play).
    "play": '<path fill="currentColor" d="M8 5.5v13l10.5-6.5z"/>',
    "pause": '<path fill="currentColor" d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z"/>',
}
# The design tokens' corners (root.css --radius-*), for the Qt-drawn parts.
RADII = {"chip": 6, "control": 10, "card": 14, "sheet": 20}
# A tooltip shows after the pointer rests this long (milliseconds): Qt's 700
# read as none at all, and the key, puzzle and reader icons explained
# nothing until clicked (design reviews: 400).
TOOLTIP_DELAY_MS = 400
# Each profile's own colour for its letter in the toolbar.
AVATAR_COLORS = ("#4f7cff", "#1b998b", "#f08a24", "#e0457b", "#2f9e44", "#5c6f84")


def avatar(name, size=18):
    """A profile's letter in a circle of its own colour."""
    from zlib import crc32

    color = AVATAR_COLORS[crc32(name.encode()) % len(AVATAR_COLORS)]
    letter = (name.strip()[:1] or "?").upper()
    result = QIcon()
    for scale in (1, 2):
        pixmap = QPixmap(QSize(size * scale, size * scale))
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(0, 0, size, size))
        font = painter.font()
        font.setPixelSize(round(size * 0.58))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, letter)
        painter.end()
        result.addPixmap(pixmap)
    return result


def icon(name, color, size=20, disabled=None):
    """Render one stroke icon in a colour, sharp on high-DPI screens;
    disabled: the colour it takes when its button is unavailable (Qt's own
    greying reads as enabled on dark bars)."""
    result = QIcon()
    shades = [(color, QIcon.Mode.Normal)]
    if disabled:
        shades.append((disabled, QIcon.Mode.Disabled))
    for shade, mode in shades:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'color="{shade}" stroke="{shade}" stroke-width="2" stroke-linecap="round" '
            f'stroke-linejoin="round">{ICONS[name]}</svg>'
        )
        renderer = QSvgRenderer(QByteArray(svg.encode()))
        for scale in (1, 2):
            pixmap = QPixmap(QSize(size * scale, size * scale))
            pixmap.setDevicePixelRatio(scale)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            renderer.render(painter, QRectF(0, 0, size, size))
            painter.end()
            result.addPixmap(pixmap, mode)
    return result


def star_frame(accent, outline, progress, size=16):
    """The bookmark star partway through filling (progress 0-1): its
    outline fading into the accent fill as it swells to 1.15 and settles
    back (the star's 200 ms pop when a page is bookmarked)."""
    from math import pi, sin

    scale = 1 + 0.15 * sin(pi * min(1.0, max(0.0, progress)))
    result = QIcon()
    layers = (
        ("star", mix(outline, accent, progress), 1.0),
        ("starred", accent, progress),
    )
    for ratio in (1, 2):
        pixmap = QPixmap(QSize(size * ratio, size * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(size / 2, size / 2)
        painter.scale(scale, scale)
        painter.translate(-size / 2, -size / 2)
        for name, shade, opacity in layers:
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
                f'color="{shade}" stroke="{shade}" stroke-width="2" stroke-linecap="round" '
                f'stroke-linejoin="round">{ICONS[name]}</svg>'
            )
            painter.setOpacity(opacity)
            QSvgRenderer(QByteArray(svg.encode())).render(
                painter, QRectF(0, 0, size, size)
            )
        painter.end()
        result.addPixmap(pixmap)
    return result


def mix(first, second, amount):
    """Blend two colours; amount is the share of the second colour."""
    a, b = QColor(first), QColor(second)
    return QColor(
        round(a.red() + (b.red() - a.red()) * amount),
        round(a.green() + (b.green() - a.green()) * amount),
        round(a.blue() + (b.blue() - a.blue()) * amount),
    ).name()


def accent_from(tint, dark):
    """A highlight of the picture's hue: vivid enough to notice, at a
    lightness that suits a light or a dark page (checked for contrast by
    whoever places it)."""
    from browser.look.contrast import from_hsl, hsl

    hue, saturation, lightness = hsl(tint)
    if saturation > 0.08 and 0.04 < lightness < 0.97:
        saturation = max(saturation, 0.5)  # A colour, not a grey.
    lightness = (
        min(max(lightness, 0.62), 0.78) if dark else min(max(lightness, 0.3), 0.45)
    )
    return from_hsl(hue, saturation, lightness)


def tint_colors(tint, dark):
    """A toolbar and accent from a picture's colour: a pale (or deep) wash of
    its hue at a fixed lightness, so a bright or dark picture never makes a
    murky bar, and a highlight of it that stands out on the bar."""
    from browser.look.contrast import LARGE, from_hsl, hsl, readable

    hue, saturation, _ = hsl(tint)
    wash = min(saturation, 0.6)
    if dark:
        toolbar = from_hsl(hue, wash * 0.7, 0.19)
    else:
        toolbar = from_hsl(hue, wash * 0.8, 0.89)
    return toolbar, readable(accent_from(tint, dark), toolbar, LARGE)


# How much lighter a dark page's overlays (menus, popovers) are than its
# cards: root.css's --overlay, mixed the same way.
OVERLAY_LIGHT = 0.06


def overlay_of(surface, dark):
    """The overlay colour (root.css --overlay) over a page's cards."""
    return mix(surface, "#ffffff", OVERLAY_LIGHT) if dark else surface


def page_colors(tint, dark, accent=None):
    """Steed's page colours (CSS variables) from a picture's colour: light
    pages keep a pale wash of it; dark pages its hue at safe depths. Accent,
    help text and the text on accent buttons are checked to read (4.5:1).
    accent: one the person chose (kept as it is)."""
    from browser.look.contrast import (
        LARGE,
        TEXT,
        from_hsl,
        hsl,
        readable,
        text_on,
        under_text,
    )

    if dark:
        hue, saturation, _ = hsl(tint)
        wash = min(saturation, 0.6)
        ink = "#e8edf6"
        palette = {
            "bg": from_hsl(hue, wash * 0.85, 0.13),
            "surface": from_hsl(hue, wash * 0.75, 0.17),
            "soft": from_hsl(hue, wash * 0.8, 0.22),
            "border": from_hsl(hue, wash * 0.6, 0.31),
        }
    else:
        ink = "#202b40"
        shades = {"bg": 0.9, "surface": 0.97, "soft": 0.84, "border": 0.72}
        palette = {key: mix(tint, "#ffffff", amount) for key, amount in shades.items()}
    # Text reads on the page, its cards and what opens over them.
    under = [palette["bg"], palette["surface"], overlay_of(palette["surface"], dark)]
    if accent is None:
        accent = readable(accent_from(tint, dark), under, TEXT)
        accent = under_text(readable(accent, palette["soft"], LARGE), palette["bg"])
    palette["accent"] = accent
    palette["accent-hover"] = (
        mix(accent, "#ffffff", 0.18) if dark else mix(accent, "#000000", 0.15)
    )
    palette["on-accent"] = text_on(accent)
    palette["muted"] = readable(mix(ink, palette["bg"], 0.4), under, TEXT)
    return palette


def quick_tooltips(app):
    """Tooltips after TOOLTIP_DELAY_MS everywhere in Steed's own widgets: the
    application's style, unchanged but for that (once)."""
    from PyQt6.QtWidgets import QProxyStyle, QStyle, QStyleFactory

    if app is None or getattr(app.style(), "steed_quick_tips", False):
        return

    class QuickTips(QProxyStyle):
        steed_quick_tips = True

        def styleHint(self, hint, option=None, widget=None, returnData=None):
            if hint == QStyle.StyleHint.SH_ToolTip_WakeUpDelay:
                return TOOLTIP_DELAY_MS
            return super().styleHint(hint, option, widget, returnData)

    base = QStyleFactory.create(app.style().name())
    style = QuickTips(base) if base is not None else QuickTips()
    app.setStyle(style)
    app._steed_style = style  # Kept alive with the application.


def sized(pixels, colors):
    """A size the bars' stylesheets give in pixels, at Text size
    (colors["text_scale"]: 1 is Steed's own size)."""
    return round(pixels * colors.get("text_scale", 1.0))


def tooltip_stylesheet(colors):
    """Tooltips in the chrome's own colours (a menu's fill, its hairline),
    not the desktop's yellow or grey box."""
    return f"""
QToolTip {{
  background: {colors.get("menu", colors["toolbar"])}; color: {colors["ink"]};
  border: 1px solid {colors["border"]}; padding: 4px 8px; font-size: {sized(12, colors)}px;
}}
"""


def chrome_colors(toolbar, dark, accent=None, glass=False):
    """Derive every toolbar colour from the toolbar background; secondary
    text and the accent are kept readable on it."""
    from browser.look.contrast import LARGE, TEXT, readable, text_on, under_text

    ink = "#e8edf6" if dark else "#202b40"
    field = mix(toolbar, "#000000" if dark else "#ffffff", 0.35 if dark else 0.7)
    accent = under_text(
        readable(accent or ("#8caaff" if dark else "#355ed6"), [toolbar, field], LARGE),
        toolbar,
    )
    return {
        "toolbar": toolbar,
        "ink": ink,
        "muted": readable(mix(ink, toolbar, 0.45), toolbar, TEXT),
        "field": field,
        "hover": mix(toolbar, ink, 0.1),
        "pressed": mix(toolbar, ink, 0.18),
        "border": mix(toolbar, ink, 0.16),
        "accent": accent,
        "on_accent": text_on(accent),
        "strip": mix(toolbar, "#000000", 0.28 if dark else 0.1),
        "menu": toolbar,
        "dark": dark,
        "glass": glass,
    }


def browser_colors(toolbar, dark, accent=None, glass=False, chosen=None):
    """chrome_colors with the user's fixed colours (page style "chrome") on
    top; the colours they leave alone are still derived from the toolbar."""
    chosen = chosen or {}
    colors = chrome_colors(
        chosen.get("toolbar", toolbar), dark, chosen.get("accent", accent), glass
    )
    colors["card"] = colors["field"]
    colors.update(chosen)
    if "accent" in chosen:
        from browser.look.contrast import text_on

        colors["on_accent"] = text_on(colors["accent"])
    return colors


def more_contrast(colors):
    """Settings → View → Contrast: More (or the desktop's high contrast), for
    the window's own bars as root.css does it for Steed's pages: quiet text
    near full strength (7:1), lines and the address field's edge at 3:1
    against the bar and the field, stronger hovers. Disabled text keeps its
    quiet colour, so it still looks unavailable."""
    from browser.look.contrast import LARGE, readable

    toolbar, ink, field = colors["toolbar"], colors["ink"], colors["field"]
    under = [toolbar, field]
    return {
        **colors,
        "disabled": colors.get("disabled", colors["muted"]),
        "muted": readable(mix(ink, toolbar, 0.18), under, 7),
        "border": readable(mix(ink, toolbar, 0.45), under, LARGE),
        "hover": mix(toolbar, ink, 0.16),
        "pressed": mix(toolbar, ink, 0.26),
        "contrast": "more",
    }


def toolbar_stylesheet(colors, density="comfortable"):
    compact = density == "compact"
    more = colors.get("contrast") == "more"
    # More contrast: the field's edge always shows, and its focus ring is
    # 3 px, as on Steed's pages.
    edge = colors["border"] if more else "transparent"
    ring = 3 if more else 2
    # Its hint ("Enter URL or search…") in the quiet text's colour, 4.5:1 on
    # the field (7:1 with More contrast), not Qt's half-faded ink (3.3:1),
    # still lighter than what you type.
    from browser.look.contrast import TEXT, readable

    hint = (
        "\n  placeholder-text-color: "
        + readable(colors["muted"], [colors["field"], colors["toolbar"]], TEXT)
        + ";"
    )
    # Density (the design tokens' --row): Compact, Comfortable, Airy.
    # Larger with a chosen Text size (icon_scale), as their icons are.
    button = round(
        {"compact": 28, "airy": 36}.get(density, 32) * colors.get("icon_scale", 1.0)
    )
    radius = button // 2
    return (
        f"""
#SteedToolbar {{ background: {colors["toolbar"]}; border-bottom: 1px solid {colors["border"]}; }}
#SteedToolbar QWidget#ToolbarGroup {{ background: transparent; }}
#SteedToolbar QPushButton {{
  background: transparent; border: none; border-radius: {button // 2}px;
  min-width: {button}px; max-width: {button}px; min-height: {button}px; max-height: {button}px;
  padding: 0; color: {colors["ink"]};
}}
#SteedToolbar QPushButton:hover:enabled {{ background: {colors["hover"]}; }}
#SteedToolbar QPushButton:pressed {{ background: {colors["pressed"]}; }}
#SteedToolbar QPushButton:disabled {{ color: {colors.get("disabled", colors["muted"])}; }}
#SteedToolbar QPushButton::menu-indicator {{ image: none; width: 0; }}
#SteedToolbar QPushButton#TextButton {{
  max-width: {sized(200, colors)}px; padding: 0 10px; font-weight: 600; font-size: {sized(12, colors)}px;
}}
#SteedToolbar QPushButton#MediaButton {{
  max-width: {sized(200, colors)}px; padding: 0 12px 0 10px; margin: 0 6px; font-weight: 600; font-size: {sized(12, colors)}px;
  background: {colors["hover"]}; border: 1px solid {colors["border"]};
}}
#SteedToolbar QPushButton#MediaButton:hover:enabled {{
  background: {colors["pressed"]}; border: 1px solid {colors["accent"]};
}}
#SteedToolbar QPushButton#WarningBadge {{
  max-width: {sized(120, colors)}px; padding: 0 11px 0 8px; font-weight: 700; font-size: {sized(11, colors)}px; letter-spacing: 1px;
  color: {"#ffb27d" if colors["dark"] else "#a8380a"};
  background: {"rgba(255,110,40,46)" if colors["dark"] else "rgba(230,90,20,30)"};
  border: 1px solid {"rgba(255,130,60,120)" if colors["dark"] else "rgba(210,80,20,110)"};
}}
#SteedToolbar QPushButton#WarningBadge:hover {{
  background: {"rgba(255,110,40,80)" if colors["dark"] else "rgba(230,90,20,55)"};
}}
#SteedToolbar QPushButton#PausedBadge {{
  max-width: {sized(260, colors)}px; padding: 0 11px 0 9px; font-weight: 700; font-size: {sized(12, colors)}px;
  color: {"#ffb27d" if colors["dark"] else "#a8380a"};
  background: {"rgba(255,110,40,46)" if colors["dark"] else "rgba(230,90,20,30)"};
  border: 1px solid {"rgba(255,130,60,120)" if colors["dark"] else "rgba(210,80,20,110)"};
}}
#SteedToolbar QPushButton#PausedBadge:hover {{
  background: {"rgba(255,110,40,80)" if colors["dark"] else "rgba(230,90,20,55)"};
}}
#SteedToolbar QPushButton#IncognitoBadge {{
  max-width: {sized(140, colors)}px; padding: 0 12px 0 9px; font-weight: 700; font-size: {sized(12, colors)}px;
  color: #efe6ff; background: #5a3d99; border: 1px solid #9a78e0;
}}
#SteedToolbar QPushButton#IncognitoBadge:hover {{ background: #6a49b3; }}
#SteedToolbar QPushButton#PrivateBadge {{
  max-width: {sized(160, colors)}px; padding: 0 12px 0 9px; font-weight: 700; font-size: {sized(12, colors)}px;
  color: #e0fbf6; background: #1d6a62; border: 1px solid #5ed3c3;
}}
#SteedToolbar QPushButton#PrivateBadge:hover {{ background: #24807a; }}
#SteedToolbar QLineEdit {{
  background: {colors["field"]}; color: {colors["ink"]};
  border: 1px solid {edge}; border-radius: {radius}px;
  padding: {3 if compact else 5}px 12px; min-height: {button - 8}px;
  selection-background-color: {colors["accent"]};
  selection-color: {colors.get("on_accent") or ("#142440" if colors["dark"] else "#ffffff")};{hint}
}}
#SteedToolbar QLineEdit:hover {{ border-color: {colors["border"]}; }}
#SteedToolbar QLineEdit:focus {{ border: {ring}px solid {colors["accent"]};
  padding: {(3 if compact else 5) + 1 - ring}px {13 - ring}px; }}
#SteedToolbar QPushButton#ReaderPill {{
  min-width: 0; max-width: {sized(120, colors)}px; min-height: 0; max-height: {button}px;
  padding: 0 10px 0 8px; border: none;
  background: {colors["accent"]}; color: {colors.get("on_accent") or "#ffffff"};
  font-size: {sized(12, colors)}px; font-weight: 600;
}}
#SteedToolbar QPushButton#ReaderPill:hover {{ background: {mix(colors["accent"], colors["ink"], 0.15)}; }}
"""
        + tooltip_stylesheet(colors)
        + (
            glass_toolbar(colors, radius)
            if colors.get("glass")
            else lumen_toolbar(colors, button)
            if colors.get("lumen")
            else ""
        )
    )


def lumen_toolbar(colors, button):
    """Lumen: no bar at all, the buttons and a capsule field resting on the
    window's light (lumen.py paints it)."""
    dark = colors["dark"]
    if dark:
        field, edge, hover, pressed = (
            "rgba(0,0,0,64)",
            "rgba(255,255,255,20)",
            "rgba(255,255,255,22)",
            "rgba(255,255,255,36)",
        )
    else:
        field, edge, hover, pressed = (
            "rgba(255,255,255,165)",
            "rgba(255,255,255,235)",
            "rgba(255,255,255,120)",
            "rgba(255,255,255,190)",
        )
    ring = 2
    if colors.get("contrast") == "more":  # A solid field with its edge shown.
        field, edge, ring = colors["field"], colors["border"], 3
    return f"""
#SteedToolbar {{ background: transparent; border: none; }}
#SteedToolbar QWidget {{ background: transparent; }}
#SteedToolbar QPushButton:hover:enabled {{ background: {"transparent" if colors.get("glide") else hover}; }}
#SteedToolbar QPushButton:pressed {{ background: {"transparent" if colors.get("glide") else pressed}; }}
#SteedToolbar QLineEdit {{
  background: {field}; border: 1px solid {edge}; border-radius: {button // 2 + 2}px;
  padding-left: 14px; padding-right: 14px;
}}
#SteedToolbar QLineEdit:hover {{ border-color: {colors["border"]}; }}
#SteedToolbar QLineEdit:focus {{ border: {ring}px solid {colors["accent"]};
  padding-left: {15 - ring}px; padding-right: {15 - ring}px; }}
"""


def frost_rule(selector, path):
    """Paint a frosted slice (a file Steed wrote) behind a bar, stretched."""
    if not path or any(c in path for c in '"\\\n'):
        return ""
    return f'{selector} {{ border-image: url("{path}") 0 0 0 0 stretch stretch; }}'


def glass_toolbar(colors, radius):
    """Liquid glass: a glossy toolbar and a frosted, lit-from-above field."""
    dark, toolbar = colors["dark"], colors["toolbar"]
    top = mix(toolbar, "#ffffff", 0.1 if dark else 0.55)
    if dark:
        field = "stop:0 rgba(255,255,255,40), stop:1 rgba(255,255,255,12)"
        edge, low, hover = "rgba(255,255,255,70)", "rgba(255,255,255,20)", "30"
    else:
        field = "stop:0 rgba(255,255,255,215), stop:1 rgba(255,255,255,120)"
        edge, low, hover = "rgba(255,255,255,240)", colors["border"], "120"
    if colors.get("contrast") == "more":  # Solid glass, its edge shown.
        solid = colors["field"]
        field = f"stop:0 {solid}, stop:1 {solid}"
        edge = low = colors["border"]
    return f"""
#SteedToolbar {{
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {toolbar});
  border-bottom: 1px solid {low};
}}
{frost_rule("#SteedToolbar", colors.get("frost_toolbar"))}
#SteedToolbar QPushButton {{ border: 1px solid transparent; }}
#SteedToolbar QPushButton:hover:enabled {{
  background: rgba(255,255,255,{hover}); border: 1px solid {edge};
}}
#SteedToolbar QLineEdit {{
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, {field});
  border: 1px solid {edge}; border-bottom-color: {low}; border-radius: {radius + 2}px;
}}
#SteedToolbar QLineEdit:hover {{ border-color: {edge}; border-bottom-color: {low}; }}
"""


def popup_stylesheet(colors):
    return f"""
QListView {{
  background: {colors["field"]}; color: {colors["ink"]};
  border: 1px solid {colors["border"]}; border-radius: {RADII["card"]}px; outline: none;
}}
QListView::item {{ border-radius: {RADII["control"]}px; padding: 2px 6px; }}
QListView::item:selected, QListView::item:hover {{ background: {colors["hover"]}; color: {colors["ink"]}; }}
"""


def page_bar_stylesheet(colors):
    """The bars above a page (Allow, passwords, passkeys, extensions): the
    toolbar's colours and rounded buttons, the main choice in the accent."""
    accent_ink = "#ffffff" if not colors.get("dark") else "#0d1320"
    return f"""
QFrame#PasswordBar {{ background: {colors["toolbar"]};
    border-bottom: 1px solid {colors["border"]}; }}
QFrame#PasswordBar QLabel {{ color: {colors["ink"]}; background: transparent; }}
QFrame#PasswordBar QPushButton {{ background: transparent; color: {colors["ink"]};
    border: 1px solid {colors["border"]}; border-radius: {RADII["control"]}px; padding: 3px 14px; }}
QFrame#PasswordBar QPushButton:hover {{ background: {colors["hover"]}; }}
QFrame#PasswordBar QPushButton:pressed {{ background: {colors["pressed"]}; }}
QFrame#PasswordBar QPushButton[primary="true"] {{ background: {colors["accent"]};
    color: {accent_ink}; border-color: {colors["accent"]}; }}
QFrame#PasswordBar QPushButton:disabled {{ color: {colors.get("disabled", colors["muted"])}; }}
"""


def bar_stylesheet(colors):
    """Menu and status bars in the toolbar colour, without heavy borders."""
    return f"""
QMenuBar {{ background: {colors["toolbar"]}; color: {colors["ink"]}; border: none; padding: 2px 4px; }}
QMenuBar::item {{ background: transparent; padding: 4px 9px; border-radius: {RADII["chip"]}px; }}
QMenuBar::item:selected {{ background: {colors["hover"]}; }}
{frost_rule("QMenuBar", colors.get("frost_menu"))}
QStatusBar {{ background: {colors["toolbar"]}; color: {colors["muted"]}; border-top: 1px solid {colors["border"]}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel#WarningNotice {{
  color: {"#ffb27d" if colors["dark"] else "#a8380a"}; font-weight: 600;
  background: {"rgba(255,110,40,40)" if colors["dark"] else "rgba(230,90,20,26)"};
  border: 1px solid {"rgba(255,130,60,100)" if colors["dark"] else "rgba(210,80,20,90)"};
  border-radius: {RADII["control"]}px; padding: 1px 10px; margin: 2px 6px;
}}
QSizeGrip {{ background: transparent; }}
""" + (
        "QMenuBar, QStatusBar { background: transparent; border: none; }"
        if colors.get("lumen")
        else ""
    )


def menu_stylesheet(colors):
    """Native menus (the top menu bar's, and every menu with Simpler tabs and
    menus) in the toolbar's colours."""
    return f"""
QMenu {{
  background: {colors.get("menu", colors["toolbar"])}; color: {colors["ink"]};
  border: 1px solid {colors["border"]}; padding: 4px;
  menu-scrollable: 1;  /* One column that scrolls, never a wall of columns. */
}}
QMenu::item {{ padding: 7px 22px 7px 10px; border-radius: {RADII["control"]}px; background: transparent; }}
QMenu::item:selected {{ background: {colors["hover"]}; color: {colors["ink"]}; }}
QMenu::item:disabled {{ color: {colors.get("disabled", colors["muted"])}; }}
QMenu::separator {{ height: 1px; background: {colors["border"]}; margin: 5px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 6px; }}
""" + (glass_menu(colors) if colors.get("glass") else "")


def glass_menu(colors):
    """Native menus in glass mode: a lit, glossy panel. Square corners: a
    rounded one needs a see-through window, which not every desktop draws
    (the corners would show as a box)."""
    fill = colors.get("menu", colors["toolbar"])
    top = mix(fill, "#ffffff", 0.08 if colors["dark"] else 0.35)
    edge = mix(fill, "#ffffff", 0.22 if colors["dark"] else 0.7)
    return f"""
QMenu {{
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {fill});
  border: 1px solid {edge}; padding: 6px;
}}
QMenu::item {{ border-radius: {RADII["control"]}px; }}
"""


# The glass tint shared by the toolbar and the current tab (tabs.css --pane).
PANE_ALPHA = {True: 26, False: 77}


def glass_canvas(image, width, height, regions, dark, panes=()):
    """The browser's bars as frosted glass over a picture that fills the
    whole width x height window, cropped as the New Tab page crops it (cover,
    centred), evenly blurred and toned so text stays readable. regions:
    {name: QRect} in window coordinates (a top bar, a side strip, bars over
    the page in compact mode); returns {name: QImage}. Regions in panes (the
    toolbar) get the light glass tint the current tab has too."""
    from math import ceil

    from PyQt6.QtCore import QRect, Qt

    smooth = Qt.TransformationMode.SmoothTransformation
    ignore = Qt.AspectRatioMode.IgnoreAspectRatio
    scale = max(width / image.width(), height / image.height())
    left = (image.width() * scale - width) / 2
    top = (image.height() * scale - height) / 2
    source = QRect(
        int(left / scale),
        int(top / scale),
        max(1, ceil(width / scale)),
        max(1, ceil(height / scale)),
    )
    canvas = image.copy(source).scaled(width, height, ignore, smooth)
    # The same factor both ways, so nothing smears into streaks.
    for factor in (14, 4):
        canvas = canvas.scaled(
            max(1, width // factor), max(1, height // factor), ignore, smooth
        )
    canvas = canvas.scaled(width, height, ignore, smooth).convertToFormat(
        QImage.Format.Format_RGB32
    )
    shown = [rect.intersected(canvas.rect()) for rect in regions.values()]
    shown = [rect for rect in shown if not rect.isEmpty()]
    samples = []
    for rect in shown:
        probe = canvas.copy(rect).scaled(16, 4, ignore, smooth)
        samples += [
            probe.pixelColor(x, y).lightnessF() for x in range(16) for y in range(4)
        ]
    light = sum(samples) / len(samples) if samples else 0.5
    painter = QPainter(canvas)
    if dark:  # Light text: darken bright pictures.
        alpha = min(0.7, max(0.15, 1 - 0.3 / max(light, 0.01)))
        painter.fillRect(canvas.rect(), QColor(0, 0, 0, int(alpha * 255)))
    else:  # Dark text: lighten dark pictures.
        alpha = min(0.7, max(0.15, (0.78 - light) / max(1 - light, 0.01)))
        painter.fillRect(canvas.rect(), QColor(255, 255, 255, int(alpha * 255)))
    painter.end()
    pieces = {}
    for name, rect in regions.items():
        piece = canvas.copy(rect)
        if name in panes:
            painter = QPainter(piece)
            painter.fillRect(
                piece.rect(), QColor(255, 255, 255, PANE_ALPHA[bool(dark)])
            )
            painter.end()
        pieces[name] = piece
    return pieces


def blurred(pixmap, factor=12):
    """A frosted (heavily blurred) copy of a pixmap, the same size."""
    from PyQt6.QtCore import Qt

    smooth = Qt.TransformationMode.SmoothTransformation
    ignore = Qt.AspectRatioMode.IgnoreAspectRatio
    size = pixmap.size()
    small = pixmap
    for step in (factor, factor // 3 or 1):
        small = small.scaled(
            max(1, size.width() // step), max(1, size.height() // step), ignore, smooth
        )
    return small.scaled(size, ignore, smooth)


def scrollbar_stylesheet(colors):
    """Native scroll bars that match the web ones (root.css): thin, rounded,
    in the browser's text colour, evenly inset, no arrows."""
    ink = QColor(colors["ink"])
    rgb = f"{ink.red()},{ink.green()},{ink.blue()}"
    return f"""
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 4px 0; border: none; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0 4px; border: none; }}
QScrollBar::handle:vertical {{ background: rgba({rgb},62); border-radius: 2px; min-height: 36px; margin: 0 4px; }}
QScrollBar::handle:horizontal {{ background: rgba({rgb},62); border-radius: 2px; min-width: 36px; margin: 4px 0; }}
QScrollBar::handle:hover {{ background: rgba({rgb},107); }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""
