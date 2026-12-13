"""A theme an agent proposes (start_page.propose, page=style), checked in both
of Steed's themes: people switch between light and dark, so a look made for
one theme alone, or colours that go together and don't (a dark page with
Steed's light-theme text, a dark toolbar with its dark text), goes wrong in
the other. notes() says so plainly, with what to add, for the agent's answer
and for the person's review. It never fills the gaps itself: what is
missing is named, never made up (the look is the agent's to finish).
"""

import re

from browser.i18n import N_, fill
from browser.look.chrome_style import browser_colors
from browser.look.contrast import TEXT, contrast, is_dark
from browser.look.page_style import COLOR_FIELDS, DEFAULTS, palette, root_colors

# The browser bars' colour in each theme with no photo: the desktop's light
# window colour (as Fusion has it; a desktop's own may differ a little) and
# Steed's dark one (browser/window/look_part.py).
LIGHT_TOOLBAR = "#efefef"
DARK_TOOLBAR = "#1e1e1e"
# Text, and what it is read on, by palette name (root.css).
PAGE_TEXT = (
    ("ink", "bg"),
    ("ink", "surface"),
    ("ink", "soft"),
    ("muted", "bg"),
    ("muted", "surface"),
    ("green", "green-soft"),
    ("warning", "warning-bg"),
    ("error", "error-bg"),
)
# The page's backgrounds: all light or all dark in any one theme.
BACKGROUNDS = ("bg", "surface", "soft")
# The bars' text, and what it is read on (chrome_style.chrome_colors).
BAR_TEXT = (
    ("ink", "toolbar"),
    ("ink", "field"),
    ("ink", "menu"),
    ("muted", "toolbar"),
    ("muted", "strip"),
)
THEMED = re.compile(r"\[data-theme=([\"']?)(light|dark)\1\]")
NOT_DARK = re.compile(r":not\(\s*\[data-theme=([\"']?)dark\1\]\s*\)")
SCHEME = re.compile(r"prefers-color-scheme\s*:\s*(light|dark)")
WHERE = re.compile(r":where\(([^()]*)\)")
# A colour written as it is, not one of Steed's tokens (var(--ink)).
FIXED = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color-mix)\("
    r"|(?<![\w-])(?:white|black)(?![\w-])",
    re.IGNORECASE,
)

LIGHT_THEME = N_("Light theme:")
DARK_THEME = N_("Dark theme:")
PAIR = N_("{name} {name_color} on {under} {under_color} ({ratio}:1)")
UNREADABLE = N_("text can't be read: {pairs}; text needs 4.5:1.")
BARS_UNREADABLE = N_("the browser bars' text can't be read: {pairs}; text needs 4.5:1.")
SET_TOO = N_("Set {names} too, in colors (both themes) or in css for this theme only.")
SET_BARS_TOO = N_("Set chrome {names} too.")
CHANGE_YOURS = N_("Change your colours so they read.")
MISMATCHED = N_("backgrounds that go together don't match: {dark} dark, {light} light.")
DARK_ONLY = N_(
    "Your CSS colours the dark theme only: the light theme keeps Steed's "
    'colours there. Give it the same rules too, under :root[data-theme="light"].'
)
LIGHT_ONLY = N_(
    "Your CSS colours the light theme only: the dark theme keeps Steed's "
    'colours there. Give it the same rules too, under :root[data-theme="dark"].'
)
PINNED = N_(
    'theme "{theme}" keeps this profile {theme} whatever the person chooses in '
    "Settings → View → Dark appearance; leave theme out unless they asked for it."
)


def rules(css):
    """(at-rules around it, selector, declarations) for each rule in css."""
    css = re.sub(r"/\*.*?\*/", "", css or "", flags=re.S)
    found, around, start = [], [], 0
    for index, character in enumerate(css):
        if character == "{":
            around.append(css[start:index].strip())
            start = index + 1
        elif character == "}":
            body = css[start:index]
            if around:
                selector = around.pop()
                if ":" in body and not selector.startswith("@"):
                    found.append((tuple(around), selector, body))
            start = index + 1
    return found


def _theme(around, selector):
    """light, dark or None (both) for a rule."""
    for rule in around:
        scheme = SCHEME.search(rule)
        if scheme:
            return scheme[1]
    if NOT_DARK.search(selector):
        return "light"
    themed = THEMED.search(selector)
    return themed[2] if themed else None


def _root_only(selector):
    """Whether a selector names only the page's root (:root or html), in a
    theme or not: where Steed's palette is set."""
    for part in selector.split(","):
        part = WHERE.sub(r"\1", NOT_DARK.sub("", THEMED.sub("", part))).strip()
        if part not in (":root", "html"):
            return False
    return True


def _declarations(body):
    return re.findall(r"([\w-]+)\s*:\s*([^;]+)", body)


def theme_colors(css, dark):
    """The palette colours css sets at the root for one theme alone."""
    from PyQt6.QtGui import QColor

    found = {}
    for around, selector, body in rules(css):
        if _theme(around, selector) != ("dark" if dark else "light"):
            continue
        if not _root_only(selector):
            continue
        for name, value in _declarations(body):
            name = name.removeprefix("--")
            color = QColor(value.replace("!important", "").strip())
            if name in COLOR_FIELDS and color.isValid():
                found[name] = color.name()
    return found


def _one_theme_only(css):
    """light or dark when css colours one theme and not the other."""
    coloured = {"light": False, "dark": False}
    for around, selector, body in rules(css):
        theme = _theme(around, selector)
        if theme and any(FIXED.search(value) for _, value in _declarations(body)):
            coloured[theme] = True
    if coloured["light"] != coloured["dark"]:
        return "light" if coloured["light"] else "dark"
    return None


def _page(style, dark):
    """The page palette a style gives in one theme, and the names it sets."""
    own = {
        **style["colors"],
        **root_colors(style["css"]),
        **theme_colors(style["css"], dark),
    }
    return {**palette(dark), **own}, set(own)


def _bars(style, dark):
    """The browser bars' colours in one theme, as the window works them out
    (look_part._apply_dark_mode), with the style's own on top."""
    own = {**style["colors"], **root_colors(style["css"])}
    if style["colors"] or "bg" in own:
        toolbar = {**palette(dark), **own}["bg"]
        return browser_colors(
            toolbar, is_dark(toolbar), own.get("accent"), False, style["chrome"]
        )
    toolbar = DARK_TOOLBAR if dark else LIGHT_TOOLBAR
    return browser_colors(toolbar, dark, own.get("accent"), False, style["chrome"])


def _unreadable(colors, pairs, yours, say):
    """The pairs that involve the style's colours and don't read, said."""
    found, missing = [], []
    for text, under in pairs:
        if not {text, under} & yours:
            continue  # Steed's own: not the agent's to answer for.
        ratio = contrast(colors[text], colors[under])
        if ratio >= TEXT:
            continue
        found.append(
            fill(
                say(PAIR),
                name=text,
                name_color=colors[text],
                under=under,
                under_color=colors[under],
                ratio=f"{ratio:.1f}",
            )
        )
        missing += [name for name in (text, under) if name not in yours]
    return found, list(dict.fromkeys(missing))


def notes(patch, say=None):
    """What a proposed theme patch leaves out of light or dark, or gets wrong
    in one of them, each in a sentence with what to add; [] when it works in
    both. say translates (tr for the person's review; English for agents)."""
    say = say or (lambda text: text)
    style = {**DEFAULTS, **(patch or {})}
    said = []
    one = _one_theme_only(style["css"])
    if one is not None:
        said.append(say(DARK_ONLY if one == "dark" else LIGHT_ONLY))
    for dark in (False, True):
        theme = say(DARK_THEME if dark else LIGHT_THEME)
        page, yours = _page(style, dark)
        pairs, missing = _unreadable(page, PAGE_TEXT, yours, say)
        if pairs:
            fix = (
                fill(say(SET_TOO), names=", ".join(missing))
                if missing
                else say(CHANGE_YOURS)
            )
            said.append(
                f"{theme} {fill(say(UNREADABLE), pairs='; '.join(pairs))} {fix}"
            )
        sides = {name: is_dark(page[name]) for name in BACKGROUNDS}
        if yours & set(BACKGROUNDS) and len(set(sides.values())) > 1:
            steeds = [name for name in BACKGROUNDS if name not in yours]
            said.append(
                f"{theme} "
                + fill(
                    say(MISMATCHED),
                    dark=", ".join(n for n in BACKGROUNDS if sides[n]),
                    light=", ".join(n for n in BACKGROUNDS if not sides[n]),
                )
                + (" " + fill(say(SET_TOO), names=", ".join(steeds)) if steeds else "")
            )
        chosen = set(style["chrome"])
        if chosen:
            bars = _bars(style, dark)
            pairs, missing = _unreadable(bars, BAR_TEXT, chosen, say)
            if pairs:
                fix = (
                    fill(say(SET_BARS_TOO), names=", ".join(missing))
                    if missing
                    else say(CHANGE_YOURS)
                )
                said.append(
                    f"{theme} "
                    f"{fill(say(BARS_UNREADABLE), pairs='; '.join(pairs))} {fix}"
                )
    if style["theme"] in ("light", "dark"):
        said.append(fill(say(PINNED), theme=style["theme"]))
    return said
