"""Profile-aware presentation only; one atomic write when synchronizing profiles."""

import re
from copy import deepcopy

from PyQt6.QtCore import QObject, pyqtSignal

from browser import paths
from browser.i18n import N_
from browser.incognito import PRIVATE_NAME, is_private

DEFAULTS = {
    "theme": "system",
    "accent": "#355ed6",
    "css": "",
    # Hidden unless switched on (View, or Ctrl+Shift+M for the menu bar); the
    # toolbar's menu button and an overlay for messages stand in for them.
    "menu_bar": False,
    "status_bar": False,
    # Liquid glass: translucent, glossy chrome and new tab controls.
    "glass": False,
    "loading": True,
    "loading_percent": False,
    "loading_height": 3,
    "loading_color": "#355ed6",
    "colors": {},
    # Browser colours fixed by the user; the rest follow the theme or photo.
    "chrome": {},
    # Steed's own pages take the browser's colours: the New Tab photo's, or
    # the browser colours fixed in Style.
    "pages_match_browser": True,
    # Compact mode: tabs and toolbar float over the page, shown at the top edge.
    "compact": False,
    # Lumen, Steed's look (browser/look/lumen.py): see LUMEN_FIELDS.
    "lumen": {},
    # Calm ↔ Bold and Dense ↔ Airy (browser/look/personality.py): {"boldness": 0-100,
    # "airiness": 0-100}; {} is Steed's own look (the middle of both).
    "personality": {},
}
# Added after styles were first saved; older saves lack them.
LATER_SETTINGS = {
    "colors",
    "glass",
    "chrome",
    "pages_match_browser",
    "compact",
    "lumen",
    "personality",
}
# Settings that were replaced: dropped from older saves, never an error.
# (pages_follow_photo became pages_match_browser, on for everyone;
# newtab_menu, a second ☰ menu on New Tab, went when New Tab's corner became
# one Customize button and the toolbar's ☰ the one menu: design review,
# 2026-12-02.)
RETIRED_SETTINGS = {"pages_follow_photo", "newtab_menu"}
# The dark browser's own colours (browser_window.apply_dark_mode), for pages
# that match it when there is no photo.
DARK_TOOLBAR = "#1e1e1e"
DARK_ACCENT = "#8caaff"
# Every part of Lumen that is drawn natively (the light around the page, the
# page card, the typeface); what is not set takes these. Everything drawn in
# HTML (tabs, menus, Steed's pages) is styled through "css" as well.
LUMEN_DEFAULTS = {
    "light": 100,
    "follow_site": True,
    "light_colors": {},
    "card_radius": 12,
    "card_margin": 6,
    "card_shadow": 100,
    "font": "mona",
    "titles": "expanded",
}
LUMEN_FIELDS = {
    "light": "Strength of the light around the page, 0 (flat) to 200 percent",
    "follow_site": "The light takes the current site's colour",
    "light_colors": "Fixed light colours (hex): base, left, right, below",
    "card_radius": "Rounding of the page's corners, 0 to 28 pixels",
    "card_margin": "Space around the page, 0 to 24 pixels (0: edge to edge)",
    "card_shadow": "Strength of the page's shadow, 0 to 200 percent",
    "font": "mona (Steed's Mona Sans) or system (the desktop's font)",
    "titles": "Title width: expanded, semi (semi-expanded) or normal",
}
LUMEN_RANGES = {
    "light": (0, 200),
    "card_radius": (0, 28),
    "card_margin": (0, 24),
    "card_shadow": (0, 200),
}
LUMEN_CHOICES = {"font": ("mona", "system"), "titles": ("expanded", "semi", "normal")}
LIGHT_COLORS = ("base", "left", "right", "below")
# Incognito windows look like no other window: dark and purple, with no photo
# and the same light whatever the site. A style saved while incognito replaces
# this for the session.
INCOGNITO_TOOLBAR = "#2a2040"
INCOGNITO_ACCENT = "#b69cff"
# Incognito's own palette (design reviews: a full theme, not a tint): a deep
# plum canvas and cards, violet lines and accent, for Steed's pages in an
# incognito window; every text role reads at 4.5:1 on it (test_design_tokens).
INCOGNITO_COLORS = {
    "bg": "#17111f",
    "surface": "#221a2f",
    "ink": "#eee8f8",
    "muted": "#b7aacb",
    "border": "#3d3152",
    "soft": "#2e2443",
    "accent": INCOGNITO_ACCENT,
    "accent-hover": "#cdbbff",
}


# The private profile's: as clearly private (dark, no photo, one light
# whatever the site), but deep teal, not plum, so its windows aren't taken for
# incognito's (the walk after round 20: same mask, same purple). Every text
# role reads at 4.5:1 on it too (test_design_tokens).
PRIVATE_TOOLBAR = "#123038"
PRIVATE_ACCENT = "#5ed3c3"
PRIVATE_COLORS = {
    "bg": "#0e191d",
    "surface": "#162428",
    "ink": "#e4f2f2",
    "muted": "#a3bcbf",
    "border": "#2b4147",
    "soft": "#1d3136",
    "accent": PRIVATE_ACCENT,
    "accent-hover": "#8ce4d8",
}


def incognito_style(value, kind="search"):
    """The profiles' style as an incognito window wears it (kind: the
    private profile's, PRIVATE_NAME, in its own teal)."""
    value = deepcopy(value) if isinstance(value, dict) else deepcopy(DEFAULTS)
    lumen = value.get("lumen")
    private = kind == PRIVATE_NAME
    accent = PRIVATE_ACCENT if private else INCOGNITO_ACCENT
    value.update(
        theme="dark",
        glass=False,
        accent=accent,
        loading_color=accent,
        colors=dict(PRIVATE_COLORS if private else INCOGNITO_COLORS),
        chrome={
            "toolbar": PRIVATE_TOOLBAR if private else INCOGNITO_TOOLBAR,
            "accent": accent,
        },
        lumen={**(lumen if isinstance(lumen, dict) else {}), "follow_site": False},
    )
    return value


def lumen_settings(value):
    """A style's Lumen settings, every field present and checked."""
    if not isinstance(value, dict) or set(value) - set(LUMEN_DEFAULTS):
        raise ValueError("Use the published Lumen settings: " + ", ".join(LUMEN_FIELDS))
    merged = {**LUMEN_DEFAULTS, **value}
    for key, (low, high) in LUMEN_RANGES.items():
        if type(merged[key]) is not int or not low <= merged[key] <= high:
            raise ValueError(
                f"Lumen {key} must be a whole number from {low} to {high}."
            )
    for key, choices in LUMEN_CHOICES.items():
        if merged[key] not in choices:
            raise ValueError(f"Lumen {key} must be one of: " + ", ".join(choices))
    if type(merged["follow_site"]) is not bool:
        raise ValueError("Lumen follow_site must be true or false.")
    colors = merged["light_colors"]
    if (
        not isinstance(colors, dict)
        or set(colors) - set(LIGHT_COLORS)
        or any(
            not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color)
            for color in colors.values()
        )
    ):
        raise ValueError(
            "Lumen light_colors takes six-digit hex colours for: "
            + ", ".join(LIGHT_COLORS)
        )
    merged["light_colors"] = {key: color.lower() for key, color in colors.items()}
    return merged


# Every colour of the browser around pages (see browser.look.chrome_style.chrome_colors).
# The settings Settings → View and Style both show, in the same words (one
# home each; the other is an exact mirror: docs/configuration.md, "Where each
# setting lives"). Browser colours: from New Tab's background (its photo or
# colour) or neutral greys, whatever it is.
BROWSER_COLOURS_LABEL = N_("Browser colours")
BROWSER_COLOURS = (
    ("photo", N_("From the background")),
    ("neutral", N_("Neutral greys")),
)
# Accent colour: Automatic (the colours' own), one of these, or your own.
ACCENT_LABEL = "Accent colour"
ACCENTS = (
    ("#355ed6", N_("Blue")),
    ("#7c3aed", N_("Purple")),
    ("#0d9488", N_("Teal")),
    ("#16a34a", N_("Green")),
    ("#ea580c", N_("Orange")),
    ("#db2777", N_("Pink")),
    ("#dc2626", N_("Red")),
)

CHROME_FIELDS = {
    "toolbar": "Toolbar and current tab",
    "strip": "Tab strip background",
    "ink": "Browser text and icons",
    "muted": "Other tabs' text",
    "field": "Address field",
    "hover": "Hover",
    "pressed": "Pressed",
    "border": "Lines and borders",
    "accent": "Accent: focus, selection, badges",
    "menu": "Menus",
    "card": "Tab hover card",
}
ROOT_CSS = paths.WEB / "root.css"
COLOR_FIELDS = {
    "bg": "Page background",
    "surface": "Cards and menus",
    "ink": "Main text",
    "muted": "Secondary text",
    "border": "Borders",
    "soft": "Hover and selection",
    "accent": "Accent",
    "accent-hover": "Accent hover",
    "green": "Success text",
    "green-soft": "Success background",
    "warning": "Warning text",
    "warning-bg": "Warning background",
    "error": "Error text",
    "error-bg": "Error background",
}


def root_colors(css):
    """The page colours your own CSS sets for every theme (:root or html,
    such as :root { --bg: #16181d; }), by palette name, as six-digit hex.
    The browser's tabs, toolbar and window follow them as they follow the
    palette's fields: they recoloured Steed's pages only (power, round 9)."""
    from PyQt6.QtGui import QColor

    found = {}
    css = re.sub(r"/\*.*?\*/", "", css or "", flags=re.S)
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if {part.strip() for part in selector.split(",")} - {":root", "html"}:
            continue
        for name, value in re.findall(r"--([\w-]+)\s*:\s*([^;]+)", body):
            value = value.replace("!important", "").strip()
            color = QColor(value) if name in COLOR_FIELDS else None
            if color is not None and color.isValid():
                found[name] = color.name()
    return found


def with_own_css(css):
    """Your own CSS as pages get it: when it sets --accent alone, the hover
    and the text on accent buttons follow it (Save changes went back to the
    old blue under the pointer: power, round 10), unless it sets them too."""
    if not css:
        return ""
    from browser.look.contrast import text_on

    accent = root_colors(css).get("accent")
    follow = []
    if accent and "accent-hover" not in root_colors(css):
        follow.append(f"--accent-hover: {accent};")
    if accent and "--on-accent" not in css:
        follow.append(f"--on-accent: {text_on(accent)};")
    return (":root { " + " ".join(follow) + " }\n" if follow else "") + css


_PALETTE_SOURCE = {}


def palette(dark=False):
    # Read once per change of root.css: pages ask for it at every update.
    stamp = ROOT_CSS.stat().st_mtime_ns
    if _PALETTE_SOURCE.get("stamp") != stamp:
        _PALETTE_SOURCE.update(stamp=stamp, text=ROOT_CSS.read_text(encoding="utf-8"))
    source = _PALETTE_SOURCE["text"]
    blocks = re.findall(
        r':root(?::where\(\[data-theme="dark"\]\))?\s*\{([^}]*)\}', source
    )
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", blocks[int(dark)]))


def style_guide():
    return {
        "colors": {"--" + key: label for key, label in COLOR_FIELDS.items()},
        "selectors": {
            ".settings-shell": "Settings",
            ".workspace": "Agents",
            ".style-shell": "Style editor",
            ".search": "New Tab search",
            ".card": "New Tab cards",
            ".customize": "New Tab's Customize button and panel",
            ".dialog-header": "Settings popover header",
            ".form-group": "Settings form groups",
            ".workspace-page": "Management pages",
            "#workspace-nav": "Management page navigation",
            "#workspace-picker": "Compact management page navigation",
            ".compact-page": "HTML sidebar controls",
            ".table-wrap": "Scrollable results tables",
            ".table-paging": "Previous/next result controls",
            'body[data-page="cookies"]': "Example: style only the Cookies page",
            "html.lumen body": "Tab strip: the light behind the tabs (its own HTML)",
            ".tab": "A tab; .tab.active the current one, .tab.entering a new one",
            ".tab.split": "The two tabs of a split view (.split-left, .split-right)",
            "#lit": "The lit capsule that glides behind the current tab",
            ".favicon.glyph": "A tab's drawn icon (.steed: Steed's pages, .site: no icon)",
            "html.glass body, nav button": "Browser menus (rows are nav button)",
            ".wordmark": "The New Tab's name",
            ".hero h1": "Welcome's headline",
        },
        "tokens": {
            "--shadow": "Card shadow; e.g. none",
            "--card": "New Tab cards; follows --surface",
            "--hover": "New Tab hover; follows --soft",
            "--steed-font": "Text typeface (Style → lumen.font sets it)",
            "--steed-title-font": "Titles (lumen.titles)",
            "--steed-display-font": "The largest titles and the New Tab's name",
            "--stride": "Steed's easing for movement",
            "--spring": "Steed's easing for switches and presses",
            "--lift": "The lit top edge of cards",
            "--text-secondary": "Descriptions and help (design tokens: docs/design-system.md)",
            "--text-tertiary": "Meta, shortcuts and placeholders",
            "--accent-text": "The accent as text; Steed keeps it readable",
            "--radius-card": "Menus, popovers and cards (14px); --radius-control 10px, --radius-sheet 20px",
            "--elevation-2": "The shadow of menus and popovers (--elevation-1, -3 too)",
            "--row-menu": "Menu row height (32px; follows Density)",
        },
        "lumen": dict(LUMEN_FIELDS),
        "personality": (
            'Calm to bold and dense to airy, 0 to 100 each: {"personality":'
            ' {"boldness": 80, "airiness": 30}} sets the accent\'s saturation, lines,'
            " glass, motion, corners and the page card at once; {} is Steed's own."
        ),
        "lumen_defaults": dict(LUMEN_DEFAULTS),
        "lumen_note": (
            "lumen covers what Steed draws natively: the light around the page,"
            " the page card and the typeface. Patch only the keys you change,"
            ' e.g. {"lumen": {"light": 150, "card_radius": 18}}. Motion'
            " (Full, Balanced, Minimal) is the person's own setting in Settings."
        ),
        "palette_keys": "In style.colors, omit the leading --. Use other tokens through the css field.",
        "limits": "16,000 CSS characters; no HTML tags, external fonts, network requests or native permissions.",
        "precedence": "Base light/dark palette, accent, your colours (style.colors), then custom CSS. Your colours apply to both base themes; empty colors restores the base palette.",
        "light_and_dark": (
            "People switch between light and dark (Settings → View), so a theme"
            " must work in both. colors apply to both themes: one look for both,"
            " so set every colour that goes together (bg, surface, soft, border,"
            " ink, muted, accent). Colours for one theme go in css under"
            ' :root[data-theme="light"] and :root[data-theme="dark"]: give both'
            " (the browser bars follow colors and plain :root colours only)."
            " Steed checks a proposal in both themes; its notes say what to add."
        ),
        # Steed's own colours in each theme: what yours sit beside.
        "palettes": {
            theme: {k: v for k, v in palette(dark).items() if k in COLOR_FIELDS}
            for theme, dark in (("light", False), ("dark", True))
        },
        # A look for both themes, each colour set for its theme.
        "example": {
            "css": ':root[data-theme="light"] { --bg: #eef5f8; --surface: #ffffff;'
            " --soft: #dcebf2; --border: #c3d6e0; --ink: #12303d; --muted: #4a6573;"
            ' --accent: #0f6e8c; }\n:root[data-theme="dark"] { --bg: #0f1d24;'
            " --surface: #16272f; --soft: #1f3540; --border: #2f4a57; --ink: #e3f1f6;"
            " --muted: #9db8c4; --accent: #6cc4e0; }\n.search { border-radius: 24px; }",
        },
    }


FONTS = {
    "mona": '"Mona Sans", system-ui, sans-serif',
    "system": "system-ui, sans-serif",
}
TITLE_FONTS = {
    "expanded": ('"Mona Sans SemiExpanded"', '"Mona Sans Expanded"'),
    "semi": ('"Mona Sans SemiExpanded"', '"Mona Sans SemiExpanded"'),
    "normal": ('"Mona Sans"', '"Mona Sans"'),
}


def lumen_css(value):
    """The typeface as tokens every Steed page and HTML part uses
    (--steed-font, --steed-title-font, --steed-display-font, --steed-radius)."""
    lumen = lumen_settings(value.get("lumen", {}))
    if lumen["font"] == "system":
        body = title = display = FONTS["system"]
    else:
        body = FONTS["mona"]
        title, display = (f"{name}, {body}" for name in TITLE_FONTS[lumen["titles"]])
    return (
        f":root {{ --steed-font: {body}; --steed-title-font: {title};"
        f" --steed-display-font: {display}; --steed-radius: {lumen['card_radius']}px; }}\n"
    )


def clean_style(value):
    if not isinstance(value, dict) or set(value) != set(DEFAULTS):
        raise ValueError("Choose all appearance settings before saving.")
    for key, fallback in DEFAULTS.items():
        if type(value[key]) is not type(fallback):
            raise ValueError("Invalid appearance setting: " + key)
    if value["theme"] not in ("system", "light", "dark"):
        raise ValueError("Choose System, Light or Dark.")
    for key in ("accent", "loading_color"):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value[key]):
            raise ValueError("Use a six-digit hex colour, such as #355ed6.")
    if set(value["colors"]) - set(COLOR_FIELDS) or any(
        not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color)
        for color in value["colors"].values()
    ):
        raise ValueError("Use published palette names and six-digit hex colours.")
    if not isinstance(value["chrome"], dict) or (
        set(value["chrome"]) - set(CHROME_FIELDS)
        or any(
            not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color)
            for color in value["chrome"].values()
        )
    ):
        raise ValueError("Use browser colour names and six-digit hex colours.")
    if not 1 <= value["loading_height"] <= 10:
        raise ValueError("Loading bar height must be between 1 and 10 pixels.")
    if len(value["css"]) > 16000 or any(c in value["css"] for c in "<\x00"):
        raise ValueError("Use CSS only, up to 16,000 characters, without HTML tags.")
    try:
        value["css"].encode("utf-8")
    except UnicodeError as error:
        raise ValueError("Use valid Unicode text in the stylesheet.") from error
    personality = value["personality"]
    if personality and (
        set(personality) != {"boldness", "airiness"}
        or any(
            type(part) is not int or not 0 <= part <= 100
            for part in personality.values()
        )
    ):
        raise ValueError("A personality is a boldness and an airiness, 0 to 100.")
    # Only what differs from Lumen's defaults is kept.
    lumen = lumen_settings(value["lumen"])
    return {
        **value,
        "lumen": {k: v for k, v in lumen.items() if v != LUMEN_DEFAULTS[k]},
        "colors": dict(value["colors"]),
        "chrome": {key: color.lower() for key, color in value["chrome"].items()},
        "personality": dict(personality),
    }


class PageStyle(QObject):
    changed = pyqtSignal()

    def __init__(self, registry):
        super().__init__(registry)
        self.registry = registry
        self.config = registry.config
        # A style saved in incognito, and in the private profile: each its
        # own, until Steed quits.
        self.private = None
        self.private_profile = None

    def _saved_private(self, profile):
        return self.private_profile if profile == PRIVATE_NAME else self.private

    def _document(self):
        raw = self.config.get("page_style", {})
        if (
            not isinstance(raw, dict)
            or type(raw.get("version")) is not int
            or raw["version"] != 1
        ):
            return {"version": 1, "default": deepcopy(DEFAULTS), "profiles": {}}
        return deepcopy(raw)

    def _key(self, profile):
        return self.registry.start_pages.profile_key(profile, create=True)

    def get(self, profile):
        document = self._document()
        value = document.get("default", DEFAULTS)
        overrides = document.get("profiles", {})
        if is_private(profile):  # Incognito's look, or the private profile's.
            saved = self._saved_private(profile)
            value = saved if saved is not None else incognito_style(value, profile)
        elif isinstance(overrides, dict):
            value = overrides.get(self._key(profile), value)
        if isinstance(value, dict):
            value = {k: v for k, v in value.items() if k not in RETIRED_SETTINGS}
        try:
            if (
                isinstance(value, dict)
                and set(value) <= set(DEFAULTS)
                and (set(DEFAULTS) - set(value) <= LATER_SETTINGS)
            ):  # Saved before these settings existed: their defaults.
                value = {**deepcopy(DEFAULTS), **value}
            return clean_style(value)
        except ValueError:
            return deepcopy(DEFAULTS)

    def save(self, profile, value, *, all_profiles=False, expected=None):
        value = clean_style(value)
        if type(all_profiles) is not bool:
            raise ValueError("Choose an explicit profile scope.")
        if expected is not None and self.get(profile) != expected:
            raise ValueError(
                "Appearance changed in another window. Reload before saving."
            )
        if is_private(profile):
            if all_profiles:
                raise ValueError("Switch to a regular profile to change all profiles.")
            if profile == PRIVATE_NAME:
                self.private_profile = value
            else:
                self.private = value
        else:
            document = self._document()
            if all_profiles:
                document = {"version": 1, "default": value, "profiles": {}}
            else:
                profiles = document.get("profiles", {})
                profiles = dict(profiles) if isinstance(profiles, dict) else {}
                profiles[self._key(profile)] = value
                document["profiles"] = profiles
            self.config.set("page_style", document)
            if all_profiles:
                self.private = self.private_profile = None
        self.changed.emit()

    def copy(self, source, target):
        """target takes source's own style, when it has one: a new profile
        starts as the window it was made from looks. False when source uses
        the style every profile shares (target already does too)."""
        if is_private(source) or is_private(target):
            return False
        overrides = self._document().get("profiles")
        if not isinstance(overrides, dict) or self._key(source) not in overrides:
            return False
        self.save(target, self.get(source))
        return True

    def base_palette(self, profile, dark):
        """The page colours before your own, as Steed's pages show them: the
        light or dark palette with your accent and, while pages match the
        browser, its colours (the New Tab photo's). Style's swatches start
        from these: they showed navy defaults over a brown theme."""
        value = self.get(profile)
        colors = palette(dark)
        if value["accent"] != DEFAULTS["accent"]:
            colors["accent"] = colors["accent-hover"] = value["accent"]
        matched = self._photo_css(profile, value, dark)
        colors.update(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", matched))
        return {key: colors[key] for key in COLOR_FIELDS if key in colors}

    def own_colors(self, profile):
        """The page colours you chose: the palette's fields, then what your
        own CSS sets at :root (last on the pages, so it wins here too).
        Incognito keeps its purple unless a style was saved there."""
        if is_private(profile) and self._saved_private(profile) is None:
            return {}
        value = self.get(profile)
        return {**value["colors"], **root_colors(value["css"])}

    def dark(self, profile):
        """Whether the profile's windows are dark: Settings → View → Dark
        appearance (shown on the Style page too), unless the profile kept a
        light or dark of its own from before they were one setting (or is
        incognito, always dark)."""
        theme = self.get(profile)["theme"]
        return self.config.dark_mode if theme == "system" else theme == "dark"

    def themes_cleared(self):
        """The saved styles with any light or dark of a profile's own given
        back to the one setting, or None when none has one."""
        raw = self.config.get("page_style")
        if not isinstance(raw, dict):
            return None
        document = self._document()
        profiles = document.get("profiles")
        styles = [
            document.get("default"),
            *(profiles.values() if isinstance(profiles, dict) else ()),
        ]
        changed = False
        for value in styles:
            if isinstance(value, dict) and value.get("theme") in ("light", "dark"):
                value["theme"] = "system"
                changed = True
        return document if changed else None

    def set_dark(self, dark):
        """Light or dark for every window and profile: the one setting that
        Settings → View → Dark appearance and Style's Theme both show."""
        values = {"dark_mode": bool(dark)}
        cleared = self.themes_cleared()
        if cleared is not None:
            values["page_style"] = cleared
        self.config.update(values)
        self.changed.emit()

    def css(self, profile, *, dark=None, own=True):
        """The profile's page tokens; dark: the theme to colour them for
        (Settings' unsaved preview), else the saved one. own: with your own
        CSS last, so it has the last word (New Tab adds it after its photo's
        colours itself)."""
        from browser.look.contrast import text_on

        value = self.get(profile)
        accent = (
            ":root { --accent: "
            + value["accent"]
            + "; --accent-hover: "
            + value["accent"]
            + "; --on-accent: "
            + text_on(value["accent"])
            + "; }\n"
        )
        chosen = dict(value["colors"])
        if "accent" in chosen and "on-accent" not in chosen:
            chosen["on-accent"] = text_on(chosen["accent"])
        colors = "; ".join("--" + key + ": " + color for key, color in chosen.items())
        from browser.look.lumen import text_size_css

        return (
            # Settings → View → Text size (or the desktop's), for every
            # Steed page that takes these tokens.
            text_size_css(self.config)
            + (accent if value["accent"] != DEFAULTS["accent"] else "")
            + lumen_css(value)
            + self._photo_css(profile, value, dark)
            + (":root {" + colors + "}\n" if colors else "")
            + self._accent_text(profile, value, dark)
            + self._personality_css(profile, value, dark)
            + (with_own_css(value["css"]) if own else "")
        )

    def _personality_css(self, profile, value, dark=None):
        """The tokens a personality sets (browser/look/personality.py): the accent's
        saturation (kept readable), lines, glass, motion and corners; ""
        for Steed's own look. Your own CSS comes after, and wins."""
        chosen = value.get("personality") or {}
        if not chosen:
            return ""
        from browser.look import personality

        if dark is None:
            dark = self.dark(profile)
        colors = {**self.base_palette(profile, dark), **self.own_colors(profile)}
        return personality.css(
            chosen["boldness"], chosen["airiness"], colors=colors, dark=dark
        )

    def _accent_text(self, profile, value, dark=None):
        """The accent as text (links, a chosen row's tick): the person's
        accent, moved just far enough to read at 4.5:1 on the page and its
        cards (a pale yellow on a light page, a navy on a dark one). Buttons
        keep the accent as chosen, with readable text on it. "" when Steed
        chose the accent (its own, or a photo's: already readable)."""
        own = self.own_colors(profile)
        if not (
            own.get("accent")
            or value["chrome"].get("accent")
            or value["accent"] != DEFAULTS["accent"]
        ):
            return ""
        from browser.look.chrome_style import overlay_of
        from browser.look.contrast import TEXT, readable

        if dark is None:
            dark = self.dark(profile)
        colors = {**self.base_palette(profile, dark), **own}
        under = [colors["bg"], colors["surface"], overlay_of(colors["surface"], dark)]
        found = readable(colors["accent"], under, TEXT)
        return f":root {{ --accent-text: {found}; }}\n"

    def _photo_css(self, profile, value, dark=None):
        """The browser's colours for Steed's pages (the New Tab photo's, or
        the toolbar and accent fixed in Style), unless turned off; page
        colours chosen by hand still win (they come after)."""
        pages = getattr(self.registry, "start_pages", None)
        if not value["pages_match_browser"] or not hasattr(pages, "theme_tint"):
            return ""
        from PyQt6 import sip

        if sip.isdeleted(pages):  # Shutting down: pages render no more.
            return ""
        from browser.look.chrome_style import page_colors
        from browser.look.contrast import text_on

        if dark is None:
            dark = self.dark(profile)
        photo = pages.theme_tint(profile)
        tint = photo or value["chrome"].get("toolbar")
        chosen = value["chrome"].get("accent")
        if not tint:
            if not dark:  # The light pages already match the light browser.
                return (
                    f":root {{ --accent: {chosen}; --on-accent: {text_on(chosen)}; }}\n"
                    if chosen
                    else ""
                )
            tint = DARK_TOOLBAR  # The dark browser's own neutral.
        if not chosen and not photo and dark:
            chosen = DARK_ACCENT  # Steed's own, not a grey from the neutral.
        palette = page_colors(tint, dark, chosen)
        return (
            ":root {"
            + "; ".join(f"--{key}: {color}" for key, color in palette.items())
            + "}\n"
        )
