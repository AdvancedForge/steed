"""Steed's look, as an agent may change it.

Style's own values (the page card's light, corners, space and shadow, the
typeface, liquid glass, the browser bars, the loading bar, the accent,
where the browser's colours come from, the personality) belong to each
profile (browser.look.page_style). settings.propose takes them as "style",
reviewed like any other change. Style's "Describe a look" (browser/look/style_talk.py)
takes only the look: these, View's appearance settings (APPEARANCE) and the
tabs' look, density and browser text from the layout (LAYOUT), never
anything else, so it applies them as the person asked, without a review.

Your own CSS and theme colours are not here: they are code and a palette,
with a review of their own (steed_start_page_propose, page=style,
mode=theme).
"""

import json
import re
from copy import deepcopy
from dataclasses import dataclass

from browser.incognito import is_private

HEX = re.compile(r"#[0-9a-fA-F]{6}")
MOST_CHANGES = 24


@dataclass(frozen=True)
class Field:
    kind: str  # int, bool, choice, colour, accent (a colour or "" for automatic)
    spec: tuple = ()  # int: (low, high); choice: the values
    label: str = ""
    # The control on the Style page that shows it (highlighted as it moves).
    control: str = ""
    unit: str = ""
    about: str = ""


# Style's values, by path in its document ("lumen.card_radius").
STYLE = {
    ("personality", "boldness"): Field(
        "int",
        (0, 100),
        "Personality: calm to bold",
        "personality-boldness",
        about="0 calm, 100 bold: accent, lines, glass, motion, light and shadow "
        "together (50 is Steed's own)",
    ),
    ("personality", "airiness"): Field(
        "int",
        (0, 100),
        "Personality: dense to airy",
        "personality-airiness",
        about="0 dense, 100 airy: density, corners and space together (50 is "
        "Steed's own)",
    ),
    ("lumen", "light"): Field(
        "int",
        (0, 200),
        "Light strength",
        "lumen-light",
        "%",
        "the coloured light around the page, 0 flat",
    ),
    ("lumen", "follow_site"): Field(
        "bool", (), "The light takes each site's colour", "lumen-follow_site"
    ),
    ("lumen", "card_radius"): Field(
        "int", (0, 28), "Page corners", "lumen-card_radius", " px"
    ),
    ("lumen", "card_margin"): Field(
        "int",
        (0, 24),
        "Space around the page",
        "lumen-card_margin",
        " px",
        "0 edge to edge",
    ),
    ("lumen", "card_shadow"): Field(
        "int", (0, 200), "Page shadow", "lumen-card_shadow", "%"
    ),
    ("lumen", "font"): Field(
        "choice",
        ("mona", "system"),
        "Typeface",
        "lumen-font",
        about="mona: Steed's Mona Sans; system: the desktop's font",
    ),
    ("lumen", "titles"): Field(
        "choice",
        ("expanded", "semi", "normal"),
        "Titles",
        "lumen-titles",
        about="how wide titles are set",
    ),
    ("glass",): Field(
        "bool", (), "Liquid glass", "glass", about="see-through bars and panels"
    ),
    ("compact",): Field(
        "bool",
        (),
        "Compact mode",
        "compact",
        about="tabs and toolbar float over the page, shown at the top edge",
    ),
    ("menu_bar",): Field("bool", (), "Top menu bar", "menu_bar"),
    ("status_bar",): Field("bool", (), "Bottom status bar", "status_bar"),
    ("loading",): Field("bool", (), "Loading bar", "loading"),
    ("loading_percent",): Field(
        "bool", (), "Percentage on the loading bar", "loading_percent"
    ),
    ("loading_color",): Field("colour", (), "Loading bar colour", "loading_color"),
    ("loading_height",): Field(
        "int", (1, 10), "Loading bar height", "loading_height", " px"
    ),
    ("pages_match_browser",): Field(
        "bool", (), "Steed's pages match the browser's colours", "pages_match_browser"
    ),
    ("accent",): Field(
        "accent",
        (),
        "Accent colour",
        "accent_choice",
        about='a six-digit hex colour, or "" for automatic (from the browser colours)',
    ),
    ("colours",): Field(
        "choice",
        ("photo", "neutral"),
        "Browser colours",
        "colours",
        about="photo: from the New Tab background; neutral: greys",
    ),
}


# View's appearance settings (steed:config names) and the layout's parts that
# are only a look; the rest of Settings, and the toolbar, menus, sidebar and
# panels, are not. Each: its control on the Style page ("" for none there).
APPEARANCE = {
    "dark_mode": "dark_mode",
    "dark_pages": "",
    "visual_effects": "",
}
LAYOUT = {
    ("density",): "layout-density",
    ("text_size",): "layout-text_size",
    ("tabs", "style"): "tab-style",
    ("tabs", "size"): "tab-size",
    ("tabs", "accent"): "tab-accent",
    ("tabs", "favicons"): "tab-favicons",
}


def layout_choices():
    """What each of LAYOUT's values can be."""
    from browser.look.layout_components import TEXT_SIZES
    from browser.look.layout_preferences import DENSITIES
    from browser.look.tab_appearance import TAB_ACCENTS, TAB_SIZES, TAB_STYLES

    return {
        ("density",): DENSITIES,
        ("text_size",): TEXT_SIZES,
        ("tabs", "style"): TAB_STYLES,
        ("tabs", "size"): TAB_SIZES,
        ("tabs", "accent"): TAB_ACCENTS,
        ("tabs", "favicons"): (True, False),
    }


def leaves(value, path=()):
    """(path, value) for every value a nested object sets."""
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from leaves(item, path + (str(key),))
    else:
        yield path, value


def flat(value):
    """{"lumen": {"light": 80}} as {("lumen", "light"): 80}; {} for none."""
    return {tuple(path): item for path, item in leaves(value or {}) if path}


def nested(flat):
    """{("lumen", "light"): 80} as {"lumen": {"light": 80}}."""
    found = {}
    for path, value in flat.items():
        place = found
        for key in path[:-1]:
            place = place.setdefault(key, {})
        place[path[-1]] = value
    return found


def _named(path):
    return ".".join(path)


def clean_value(path, value):
    """A proposed value for one of Style's fields, checked; ValueError."""
    field = STYLE[path]
    name = "style." + _named(path)
    if field.kind == "int":
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        low, high = field.spec
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{name} is a whole number from {low} to {high}.")
    elif field.kind == "bool":
        if type(value) is not bool:
            raise ValueError(f"{name} is true or false.")
    elif field.kind == "choice":
        if value not in field.spec:
            raise ValueError(f"{name} is one of: " + ", ".join(field.spec) + ".")
    elif field.kind in ("colour", "accent"):
        if field.kind == "accent" and value == "":
            return ""
        if not isinstance(value, str) or not HEX.fullmatch(value):
            raise ValueError(f"{name} is a six-digit hex colour, such as #355ed6.")
        value = value.lower()
    return value


def check(raw):
    """Style's changes as proposed ({"lumen": {"card_radius": 18}, …}),
    checked and flat ({path: value}); ValueError saying what is wrong."""
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        raise ValueError('style names only what changes, like {"glass": true}.')
    found = {}
    for path, value in leaves(raw):
        if path not in STYLE:
            raise ValueError(
                f"style.{_named(path)} is not one of Style's values: "
                + ", ".join(_named(p) for p in STYLE)
                + ". Your own CSS and colours have their own proposal."
            )
        found[path] = clean_value(path, value)
    if len(found) > MOST_CHANGES:
        raise ValueError(f"Change at most {MOST_CHANGES} of Style's values at once.")
    return found


def colours(registry, profile):
    """Where the profile's browser colours come from: photo or neutral."""
    if is_private(profile):
        return "neutral"
    pages = getattr(registry, "start_pages", None)
    try:
        matched = pages.state(profile)["settings"]["match_theme"]
    except (AttributeError, KeyError, ValueError, OSError, TypeError):
        matched = True
    return "photo" if matched else "neutral"


def now(registry, profile):
    """Every one of Style's values for this profile, as {path: value}."""
    from browser.look import personality
    from browser.look.page_style import LUMEN_DEFAULTS

    value = registry.page_style.get(profile)
    chosen = value.get("personality") or {}
    boldness, airiness = personality.MIDDLE
    lumen = {**LUMEN_DEFAULTS, **(value.get("lumen") or {})}
    found = {}
    for path in STYLE:
        if path[0] == "personality":
            found[path] = chosen.get(
                path[1], boldness if path[1] == "boldness" else airiness
            )
        elif path[0] == "lumen":
            found[path] = lumen[path[1]]
        elif path == ("accent",):
            found[path] = (value.get("chrome") or {}).get("accent", "")
        elif path == ("colours",):
            found[path] = colours(registry, profile)
        else:
            found[path] = value[path[0]]
    return found


def shown(path, value):
    """A value of Style's as people read it."""
    field = STYLE[path]
    if field.kind == "bool":
        return "on" if value else "off"
    if field.kind == "accent" and not value:
        return "Automatic"
    if path == ("colours",):
        return {"photo": "From the background", "neutral": "Neutral greys"}[value]
    return f"{value}{field.unit}"


def rows(registry, profile, changes):
    """(label, now, after) for each of Style's values that changes."""
    before = now(registry, profile)
    return [
        (STYLE[path].label, shown(path, before[path]), shown(path, value))
        for path, value in changes.items()
    ]


def apply(registry, profile, changes, *, all_profiles=False, expected=None):
    """Put Style's changed values in for this profile (or every profile):
    a personality first (it sets the page card and the density, as Style's
    own sliders do), then each value named. What could not be, in words."""
    from browser.look import personality
    from browser.look.layout_preferences import LayoutConflict, preferences_from_config

    if not changes:
        return []
    skipped = []
    styles = registry.page_style
    values = deepcopy(styles.get(profile))
    density = None
    if any(path[0] == "personality" for path in changes):
        middle = dict(zip(("boldness", "airiness"), personality.MIDDLE, strict=True))
        chosen = {**middle, **(values.get("personality") or {})}
        for path, value in changes.items():
            if path[0] == "personality":
                chosen[path[1]] = value
        boldness, airiness = chosen["boldness"], chosen["airiness"]
        values["lumen"] = {
            **(values.get("lumen") or {}),
            **personality.card(boldness, airiness),
        }
        values["personality"] = (
            {} if (boldness, airiness) == personality.MIDDLE else chosen
        )
        density = personality.density(airiness)
    for path, value in changes.items():
        if path[0] == "personality" or path == ("colours",):
            continue
        if path[0] == "lumen":
            values["lumen"] = {**(values.get("lumen") or {}), path[1]: value}
        elif path == ("accent",):
            chrome = dict(values.get("chrome") or {})
            if value:
                chrome["accent"] = value
            else:
                chrome.pop("accent", None)
            values["chrome"] = chrome
        else:
            values[path[0]] = value
    if values != styles.get(profile):
        styles.save(profile, values, all_profiles=all_profiles, expected=expected)
    if ("colours",) in changes:
        if is_private(profile):
            skipped.append("browser colours: incognito windows keep their own")
        else:
            registry.start_pages.set_from_page(
                profile,
                [("match_theme", "1" if changes[("colours",)] == "photo" else "0")],
            )
    commit = getattr(registry, "commit_layout", None)
    if density is not None and commit is not None:
        base = preferences_from_config(registry.config)
        if base.density != density:
            edited = base.copy()
            edited.set_density(density)
            try:
                commit(edited, base=base)
            except LayoutConflict:
                skipped.append("density: another window changed the layout")
    return skipped


def appearance_only(document):
    """A checked settings proposal (browser.agents.proposals.settings_proposals.check) that
    changes only the look, else ValueError saying what isn't."""
    if document.get("shortcuts"):
        raise ValueError("Shortcuts are not part of the look.")
    if document.get("sites"):
        raise ValueError("Site settings are not part of the look.")
    if any((document.get("blocking") or {}).values()):
        raise ValueError("Ad blocking is not part of the look.")
    search = document.get("search_keywords") or {}
    if search.get("add") or search.get("remove"):
        raise ValueError("Search keywords are not part of the look.")
    for key in document.get("preferences") or {}:
        if key not in APPEARANCE:
            raise ValueError(f"{key} is not part of the look.")
    choices = layout_choices()
    for path, value in flat(document.get("layout")).items():
        if path not in LAYOUT:
            raise ValueError(f"layout.{_named(path)} is not part of the look.")
        if value not in choices[path] or (type(value) is bool) != (
            path == ("tabs", "favicons")
        ):
            raise ValueError(
                f"layout.{_named(path)} is one of: "
                + ", ".join(json.dumps(choice) for choice in choices[path])
                + "."
            )
    return document
