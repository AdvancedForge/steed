"""Steed's design tokens (docs/design-system.md): one source in root.css for
every Steed page, menu, dialog and popover; text roles that read in light
and dark, on Steed's own colours and on colours taken from a photo; and an
accent that stays readable whatever the person picks."""

import re
import unittest
from pathlib import Path

import repo
from qt_test_support import application

from browser import paths
from browser.look.contrast import TEXT, contrast

ROOT = repo.ROOT
WEB = paths.WEB

# The tokens docs/design-system.md describes, by group.
TOKENS = {
    "type": (
        "--font-ui",
        "--font-title",
        "--font-display",
        "--font-serif",
        "--font-mono",
        "--text-xs",
        "--text-sm",
        "--text-md",
        "--text-lg",
        "--text-xl",
        "--text-2xl",
        "--text-3xl",
        "--weight-text",
        "--weight-label",
        "--weight-display",
    ),
    "colour": (
        "--canvas",
        "--raised",
        "--overlay",
        "--line-subtle",
        "--line-strong",
        "--text-primary",
        "--text-secondary",
        "--text-tertiary",
        "--accent-fill",
        "--accent-text",
        "--accent-soft",
        "--accent-glow",
        "--danger",
        "--danger-soft",
        "--warning",
        "--warning-soft",
        "--success",
        "--success-soft",
        "--agent",
        "--agent-soft",
    ),
    "shape": (
        "--radius-chip",
        "--radius-control",
        "--radius-card",
        "--radius-sheet",
        "--radius-full",
    ),
    "depth": (
        "--elevation-1",
        "--elevation-2",
        "--elevation-3",
        "--scrim",
        "--scrim-blur",
    ),
    "glass": (
        "--glass-blur",
        "--glass-saturate",
        "--glass-fill",
        "--glass-edge",
        "--popover-fill",
    ),
    "motion": (
        "--motion-micro",
        "--motion-popover",
        "--motion-exit",
        "--motion-panel",
        "--motion-theme",
        "--ease-enter",
        "--ease-exit",
        "--popover-scale",
    ),
    "density": ("--row", "--row-menu", "--space", "--space-card"),
    "focus": ("--focus-ring", "--focus-offset"),
}
TEXT_ROLES = ("--text-primary", "--text-secondary", "--text-tertiary", "--accent-text")
SURFACES = ("--canvas", "--raised", "--overlay")


def declarations(css, selector_pattern):
    """{name: value} from the rule blocks whose selector matches, in order."""
    found = {}
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if re.fullmatch(selector_pattern, selector.strip()):
            found.update(
                (name, value.strip())
                for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+)", body)
            )
    return found


def theme(dark, overrides=None):
    """Every custom property as a page in light or dark gets it from root.css,
    with overrides (a photo's palette, your colours) on top."""
    css = (WEB / "root.css").read_text(encoding="utf-8")
    values = declarations(css, r":root")
    if dark:
        values.update(declarations(css, r':root:where\(\[data-theme="dark"\]\)'))
    values.update({"--" + key: value for key, value in (overrides or {}).items()})
    return values


def rgba(text):
    text = text.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", text):
        text = "#" + "".join(c * 2 for c in text[1:])
    if re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        return tuple(int(text[i : i + 2], 16) for i in (1, 3, 5)) + (1.0,)
    if text == "transparent":
        return (0, 0, 0, 0.0)
    raise ValueError(text)


def split_top(text):
    """Split at top-level commas."""
    parts, depth, start = [], 0, 0
    for index, char in enumerate(text):
        depth += char == "("
        depth -= char == ")"
        if char == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
    parts.append(text[start:].strip())
    return parts


def resolve(values, text, seen=()):
    """A colour value (var(), color-mix(in srgb, …), hex) as (r, g, b, a)."""
    text = text.strip()
    found = re.fullmatch(r"var\((--[\w-]+)(?:,(.*))?\)", text, flags=re.S)
    if found:
        name, fallback = found.groups()
        if name in values and name not in seen:
            return resolve(values, values[name], (*seen, name))
        return resolve(values, fallback, seen)
    found = re.fullmatch(r"color-mix\(in srgb,(.*)\)", text, flags=re.S)
    if found:
        first, second = split_top(found.group(1))
        parts = []
        for part in (first, second):
            share = re.search(r"\s(\d+(?:\.\d+)?)%$", part)
            parts.append(
                (
                    resolve(values, part[: share.start()] if share else part, seen),
                    float(share.group(1)) / 100 if share else None,
                )
            )
        (a, p), (b, q) = parts
        p = p if p is not None else 1 - (q if q is not None else 0.5)
        alpha = a[3] * p + b[3] * (1 - p)
        if alpha == 0:
            return (0, 0, 0, 0.0)
        # Premultiplied, as CSS mixes colours with transparency.
        channels = [(a[i] * a[3] * p + b[i] * b[3] * (1 - p)) / alpha for i in range(3)]
        if alpha == 1:  # Drawn in whole 8-bit steps.
            channels = [round(c) for c in channels]
        return (*channels, alpha)
    return rgba(text)


def hex_color(color, under=(255, 255, 255, 1.0)):
    """An (r, g, b, a) colour over another, as #rrggbb."""
    alpha = color[3]
    return "#" + "".join(
        f"{round(color[i] * alpha + under[i] * (1 - alpha)):02x}" for i in range(3)
    )


def font_sizes(css):
    """Every font size a stylesheet sets in pixels (font-size and font), at
    Text size 100% (calc(13px * var(--text-scale)) is 13)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    sizes = [
        float(n) for n in re.findall(r"font-size:\s*(?:calc\()?(\d+(?:\.\d+)?)px", css)
    ]
    for value in re.findall(r"(?<![-\w])font:\s*([^;}]+)", css):
        sizes += [
            float(n) for n in re.findall(r"(\d+(?:\.\d+)?)px", value.split("/")[0])
        ]
    return sizes


class TokenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_every_token_is_defined_in_root_css_and_documented(self):
        defined = theme(False)
        doc = (ROOT / "docs" / "design-system.md").read_text(encoding="utf-8")
        for group, names in TOKENS.items():
            for name in names:
                self.assertIn(name, defined, f"{group}: {name}")
                self.assertIn(f"`{name}`", doc, f"{group}: {name}")
        # The person's own palette names stay the source of the roles.
        for name in ("--bg", "--surface", "--ink", "--muted", "--border", "--accent"):
            self.assertIn(name, defined)
        # The scale starts at 12 px, times Text size (1 by default).
        self.assertEqual(defined["--text-xs"], "calc(12px * var(--text-scale))")
        self.assertEqual(defined["--text-scale"], "1")

    def check_text_roles(self, values, where):
        for surface in SURFACES:
            under = resolve(values, f"var({surface})")
            self.assertEqual(under[3], 1.0, f"{where}: {surface} is opaque")
            for role in TEXT_ROLES:
                ink = hex_color(resolve(values, f"var({role})"), under)
                ratio = contrast(ink, hex_color(under))
                self.assertGreaterEqual(
                    ratio,
                    TEXT,
                    f"{where}: {role} {ink} on {surface} {hex_color(under)}",
                )

    def test_text_roles_read_in_light_and_dark(self):
        for dark in (False, True):
            self.check_text_roles(theme(dark), "dark" if dark else "light")

    def test_text_roles_read_on_colours_from_a_photo(self):
        from browser.look.chrome_style import page_colors
        from look.contrast_support import tints

        for dark in (False, True):
            for tint in tints():
                values = theme(dark, page_colors(tint, dark))
                self.check_text_roles(values, f"{tint} {'dark' if dark else 'light'}")

    def test_incognito_is_a_theme_of_its_own_that_reads(self):
        # Design reviews: incognito a full theme (a plum canvas, its cards,
        # lines and accent), not a tint on the background.
        from browser.look.page_style import DEFAULTS, INCOGNITO_COLORS, incognito_style

        self.assertEqual(incognito_style(DEFAULTS)["colors"], INCOGNITO_COLORS)
        values = theme(True, INCOGNITO_COLORS)
        self.check_text_roles(values, "incognito")
        canvas = resolve(values, "var(--canvas)")
        self.assertGreater(canvas[2], canvas[1])  # Plum: more blue and red
        self.assertGreater(canvas[0], canvas[1])  # than green.

    def test_the_private_profile_is_a_theme_of_its_own_that_reads(self):
        # Incognito and private profile windows looked alike (the walk after
        # round 20): the private profile is deep teal, not plum, and reads.
        from browser.look.page_style import (
            DEFAULTS,
            INCOGNITO_COLORS,
            PRIVATE_COLORS,
            incognito_style,
        )
        from browser.profiles.profile_manager import PRIVATE_NAME

        self.assertEqual(
            incognito_style(DEFAULTS, PRIVATE_NAME)["colors"], PRIVATE_COLORS
        )
        self.assertNotEqual(PRIVATE_COLORS["accent"], INCOGNITO_COLORS["accent"])
        values = theme(True, PRIVATE_COLORS)
        self.check_text_roles(values, "private profile")
        canvas = resolve(values, "var(--canvas)")
        self.assertGreater(canvas[1], canvas[0])  # Teal: more green and blue
        self.assertGreater(canvas[2], canvas[0])  # than red.

    def test_a_list_reads_over_any_words_under_it(self):
        # Round 14's walk: a glass list opened over the card above it in
        # Settings, and that card's words read through it ("Never: each
        # profile…"): Bold's glass was 89% solid and the blur isn't drawn
        # with software drawing. Over black or white, whatever the
        # personality, the list's words read and those under it don't.
        from browser.look import personality

        black, white = (0, 0, 0, 1.0), (255, 255, 255, 1.0)
        for dark in (False, True):
            for boldness in (0, 50, 90, 100):
                values = theme(dark)
                values.update(personality.tokens(boldness, 50))
                fill = resolve(values, "var(--popover-fill)")
                over_black = hex_color(fill, black)
                over_white = hex_color(fill, white)
                where = f"{'dark' if dark else 'light'}, boldness {boldness}"
                # The words under it: black on white, or white on black.
                self.assertLessEqual(
                    contrast(over_black, over_white), 1.1, f"{where}: {fill}"
                )
                for role in TEXT_ROLES:
                    ink = resolve(values, f"var({role})")
                    for under in (over_black, over_white):
                        self.assertGreaterEqual(
                            contrast(hex_color(ink, rgba(under)), under),
                            TEXT,
                            f"{where}: {role} on {under}",
                        )

    def test_steeds_overlay_is_the_one_root_css_draws(self):
        from browser.look.chrome_style import overlay_of

        for dark in (False, True):
            values = theme(dark)
            surface = hex_color(resolve(values, "var(--surface)"))
            overlay = hex_color(resolve(values, "var(--overlay)"))
            self.assertEqual(overlay_of(surface, dark), overlay)

    def test_hierarchy_quiets_from_primary_to_tertiary(self):
        for dark in (False, True):
            values = theme(dark)
            canvas = hex_color(resolve(values, "var(--canvas)"))
            ratios = [
                contrast(hex_color(resolve(values, f"var({role})")), canvas)
                for role in ("--text-primary", "--text-secondary", "--text-tertiary")
            ]
            self.assertEqual(ratios, sorted(ratios, reverse=True), dark)
            self.assertGreater(ratios[0] - ratios[2], 3, dark)

    def test_the_agent_colour_is_its_own_and_reads(self):
        for dark in (False, True):
            values = theme(dark)
            agent = hex_color(resolve(values, "var(--agent)"))
            accent = hex_color(resolve(values, "var(--accent)"))
            self.assertNotEqual(agent, accent)
            for surface in SURFACES:
                under = hex_color(resolve(values, f"var({surface})"))
                self.assertGreaterEqual(contrast(agent, under), TEXT, (dark, surface))

    def test_a_chosen_accent_is_clamped_to_read_as_text(self):
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch

        from PyQt6.QtCore import QObject

        from browser.config import Config
        from browser.look.page_style import DEFAULTS, PageStyle

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = patch("pathlib.Path.home", return_value=Path(directory.name))
        home.start()
        self.addCleanup(home.stop)
        registry = QObject()
        registry.config = Config()
        registry.start_pages = SimpleNamespace(profile_key=lambda name, **_: name)
        styles = PageStyle(registry)
        # A pale yellow on a light page, a deep navy on a dark one.
        for dark, accent in ((False, "#fff27a"), (True, "#1b2a6b")):
            registry.config.set("dark_mode", dark)
            styles.save("global", {**DEFAULTS, "accent": accent}, all_profiles=True)
            css = styles.css("global")
            found = re.findall(r"--accent-text:\s*(#[0-9a-f]{6})", css)
            self.assertTrue(found, css)
            values = theme(dark, {"accent": accent, "accent-text": found[-1]})
            self.check_text_roles(values, accent)
            # Buttons keep the colour as chosen, with readable text on it.
            self.assertIn("--accent: " + accent, css)
        # Steed's own accent needs no clamp.
        styles.save("global", dict(DEFAULTS), all_profiles=True)
        registry.config.set("dark_mode", False)
        self.assertNotIn("--accent-text", styles.css("global"))


# The stylesheets every Steed surface shares: values come from the tokens.
SHARED = ("theme.css", "lumen.css", "dialog.css", "menu.css", "controls.css")


def stray_values(css):
    """Raw colours, radii, font sizes and weights outside token definitions."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"--[\w-]+\s*:[^;}]*", "", css)  # Token definitions.
    found = re.findall(
        r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|(?<![-\w])(?:white|black)(?![-\w])", css
    )
    for value in re.findall(r"border(?:-\w+-\w+)?-radius:\s*([^;}]+)", css):
        if not all(
            part in ("0", "inherit") or part.startswith("var(--radius-")
            for part in re.sub(
                r"calc\(var\(--radius-[\w-]+\)[^)]*\)", "var(--radius-)", value
            ).split()
        ):
            found.append("radius " + value)
    found += re.findall(r"font-size:\s*(?!0[;}\s])\d[^;}]*", css)
    found += re.findall(r"(?<![-\w])font:\s*\d[^;}]*", css)
    found += re.findall(r"font-weight:\s*\d+", css)
    return found


class SharedStyleTests(unittest.TestCase):
    def test_shared_css_takes_its_values_from_the_tokens(self):
        for name in SHARED:
            self.assertEqual(stray_values((WEB / name).read_text()), [], name)

    def test_your_palette_still_reaches_every_role(self):
        # Style's own colours (and your CSS) set the palette names; the
        # roles follow them.
        values = theme(False, {"ink": "#101010", "bg": "#fafafa", "accent": "#0a7d33"})
        self.assertEqual(hex_color(resolve(values, "var(--text-primary)")), "#101010")
        self.assertEqual(hex_color(resolve(values, "var(--canvas)")), "#fafafa")
        self.assertEqual(hex_color(resolve(values, "var(--accent-fill)")), "#0a7d33")


class TypeTests(unittest.TestCase):
    def test_numbers_line_up(self):
        # Tabular numerals for times, sizes, counts and keys (design reviews).
        theme_css = (WEB / "theme.css").read_text()
        rule = re.search(
            r":where\(([^)]*)\)\s*\{\s*font-variant-numeric:\s*tabular-nums", theme_css
        )
        self.assertIsNotNone(rule)
        for part in ("table", "time", "kbd", ".row-count", ".shortcut"):
            self.assertIn(part, rule.group(1))

    def test_the_qt_parts_take_the_same_corners(self):
        from browser.look.chrome_style import RADII, menu_stylesheet, popup_stylesheet

        tokens = theme(False)
        for name, value in RADII.items():
            self.assertEqual(tokens[f"--radius-{name}"], f"{value}px", name)
        colors = {
            "toolbar": "#202020",
            "field": "#303030",
            "ink": "#ffffff",
            "border": "#404040",
            "hover": "#383838",
            "muted": "#aaaaaa",
            "dark": True,
        }
        self.assertIn("border-radius: 14px", popup_stylesheet(colors))
        self.assertIn("border-radius: 10px", menu_stylesheet(colors))
        self.assertNotRegex(
            menu_stylesheet(colors) + popup_stylesheet(colors),
            r"radius: (?!10px|14px)\d+px",
        )

    def test_the_agent_panel_takes_the_shared_tokens(self):
        # Phase A gave the sidebar values of its own (an agent hue, radii,
        # motion) to map onto the tokens: none of them stays.
        css = re.sub(r"/\*.*?\*/", "", (WEB / "agents.css").read_text(), flags=re.S)
        for name in (
            "--agent-hue",
            "--agent-glow",
            "--chip-radius",
            "--control-radius",
            "--menu-radius",
            "--motion-quick",
            "--motion-standard",
        ):
            self.assertNotIn(name, css)
        for token in ("--agent", "--radius-chip", "--radius-card", "--motion-micro"):
            self.assertIn(f"var({token})", css)
        self.assertNotRegex(css, r"font-size:\s*1[0-1](\.\d+)?px")

    def test_every_word_on_steeds_pages_follows_text_size(self):
        # Steed's pages set their words in fixed pixels, whatever Settings →
        # View → Text size (or the desktop's text size) said: each size is
        # a token of the scale or a size times --text-scale, the tab strip's
        # too; a display heading may grow with the window (clamp()).
        sheets = [path for path in WEB.glob("*.css") if path.name != "root.css"] + [
            paths.ASSETS / "start_page.css"
        ]
        fixed = re.compile(
            r"(?<![-\w])font(?:-size)?:\s*(?:(?:\d{3}|bold|normal|italic)\s+)?\d+(?:\.\d+)?px"
        )
        found = {
            path.name: fixed.findall(path.read_text(encoding="utf-8"))
            for path in sheets
        }
        self.assertEqual({name: hits for name, hits in found.items() if hits}, {})
        pages = (ROOT / "browser/newtab/start_pages.py").read_text(encoding="utf-8")
        # Your own pages' starting style and New Tab's example are yours.
        pages = pages.replace(
            '"font:16px/1.5 system-ui,sans-serif}a{color:var(--accent)}"', ""
        ).replace("body { font: 18px system-ui;", "")
        self.assertEqual(fixed.findall(pages), [])

    def test_no_text_smaller_than_the_scale(self):
        # The "Saved." line under Settings was about 10 px (design review).
        sheets = [
            "controls.css",
            "root.css",
            "theme.css",
            "lumen.css",
            "menu.css",
            "dialog.css",
            "settings.css",
            "style.css",
            "palette.css",
            "config.css",
            "memory.css",
            "access.css",
            "apps.css",
            "features.css",
            "passwords.css",
            "userscripts.css",
            "agents.css",
            "reader.css",
        ]
        small = {
            name: [size for size in font_sizes((WEB / name).read_text()) if size < 12]
            for name in sheets
        }
        self.assertEqual({k: v for k, v in small.items() if v}, {})


if __name__ == "__main__":
    unittest.main()
