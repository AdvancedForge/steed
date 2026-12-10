"""Personality: two axes, Calm ↔ Bold and Dense ↔ Airy, that set several of
Steed's looks at once (docs/design-system.md#personality).

Calm ↔ Bold sets how loud the look is: the accent's saturation, the contrast
of lines and edges, the glass's strength (how much of the window shows
through, how blurred), the motion (gentle and slow, or snappy) and the light
and shadow around the page card. Dense ↔ Airy sets the room: the density
(Compact, Comfortable, Airy), the corners, and the space around the page.

The middle of both (50, 50) is Steed's own look: nothing changes there. What
a personality sets is saved in each setting's own place (the page card's
light and shadow in Style, the density in Settings → View), so every value
stays changeable one by one afterwards; the tokens it sets (root.css) can be
overridden by your own CSS, which comes after them.
"""

from browser.look.chrome_style import mix
from browser.look.contrast import TEXT, from_hsl, hsl, readable, text_on

# Presets, as (boldness, airiness): each puts both sliders somewhere.
PRESETS = {
    "calm": (22, 62),
    "bold": (90, 45),
    "minimal": (8, 12),
    "rich": (78, 88),
}
MIDDLE = (50, 50)


def clamp(value):
    return max(0, min(100, int(value)))


def density(airiness):
    airiness = clamp(airiness)
    return "compact" if airiness < 34 else "airy" if airiness >= 67 else "comfortable"


def card(boldness, airiness):
    """The page card's look (Style's Lumen fields): light and shadow from
    boldness, the space around it from airiness; Steed's own at 50, 50."""
    boldness, airiness = clamp(boldness), clamp(airiness)
    # Light and shadow in Style's slider steps (5), so the fields hold them.
    return {
        "light": 5 * round((20 + boldness * 1.6) / 5),
        "card_shadow": 5 * round((30 + boldness * 1.4) / 5),
        "card_margin": round(airiness * 0.12),
        "card_radius": round(4 + airiness * 0.16),
    }


def saturation(boldness):
    """How much more (or less) colourful the accent is: 1 at the middle."""
    return 0.35 + clamp(boldness) * 0.013


def accent(color, boldness, under):
    """color, its saturation scaled by boldness, kept readable as text on
    under (the page and its cards): (fill, text)."""
    hue, sat, light = hsl(color)
    shown = from_hsl(hue, min(1.0, sat * saturation(boldness)), light)
    return shown, readable(shown, under, TEXT)


def tokens(boldness, airiness):
    """The design tokens a personality sets (CSS declarations), none at
    the middle: contrast, glass, motion and corners."""
    boldness, airiness = clamp(boldness), clamp(airiness)
    found = {}
    if boldness != MIDDLE[0]:
        if boldness < 50:  # Calm: quieter lines.
            line = f"color-mix(in srgb, var(--border) {100 - (50 - boldness) * 0.8:.0f}%, transparent)"
        else:  # Bold: lines toward the ink.
            line = f"color-mix(in srgb, var(--border) {100 - (boldness - 50) * 0.6:.0f}%, var(--ink))"
        found.update(
            {
                "--line-strong": line,
                "--glass-fill": "color-mix(in srgb, var(--overlay)"
                f" {100 - boldness * 0.12:.0f}%, transparent)",
                "--glass-blur": f"{16 + boldness * 0.16:.0f}px",
                "--motion-popover": f"{240 - boldness:.0f}ms",
                "--motion-panel": f"{310 - boldness:.0f}ms",
                "--popover-scale": f"{0.98 - boldness * 0.0004:.3f}",
            }
        )
    if airiness != MIDDLE[1]:
        found.update(
            {
                "--radius-control": f"{7 + airiness * 0.06:.0f}px",
                "--radius-card": f"{10 + airiness * 0.08:.0f}px",
                "--radius-sheet": f"{16 + airiness * 0.08:.0f}px",
            }
        )
    return found


def declarations(boldness, airiness, colors=None, dark=False):
    """The custom properties a personality sets ({} at the middle); colors:
    the page's palette (bg, surface, accent) for the accent's saturation."""
    found = tokens(boldness, airiness)
    if colors and clamp(boldness) != MIDDLE[0] and colors.get("accent"):
        from browser.look.chrome_style import overlay_of

        under = [colors["bg"], colors["surface"], overlay_of(colors["surface"], dark)]
        fill, text = accent(colors["accent"], boldness, under)
        found.update(
            {
                "--accent": fill,
                "--accent-hover": mix(fill, "#ffffff" if dark else "#000000", 0.15),
                "--on-accent": text_on(fill),
                "--accent-text": text,
            }
        )
    return found


def css(boldness, airiness, colors=None, dark=False):
    """The personality's tokens as a :root rule ("" at the middle)."""
    found = declarations(boldness, airiness, colors, dark)
    if not found:
        return ""
    return ":root { " + "; ".join(f"{k}: {v}" for k, v in found.items()) + "; }\n"


def named(chosen):
    """Which preset a saved personality is: "own" for Steed's own (none, or
    the middle), a preset's name, or "" for a mix of your own."""
    axes = (chosen.get("boldness"), chosen.get("airiness")) if chosen else MIDDLE
    if axes == MIDDLE:
        return "own"
    return next((name for name, place in PRESETS.items() if place == axes), "")


def apply(registry, config, profile, boldness, airiness, all_profiles=False):
    """Set a personality from outside Style (Welcome's look): the page card's
    light, shadow, space and corners, the tokens, and the density, as Style's
    Personality does (browser/look/style_page.py, which also keeps its one undo)."""
    from browser.look.layout_preferences import LayoutConflict, preferences_from_config

    boldness, airiness = clamp(boldness), clamp(airiness)
    styles = registry.page_style
    base = styles.get(profile)
    values = dict(base)
    values["lumen"] = {**base["lumen"], **card(boldness, airiness)}
    values["personality"] = (
        {}
        if (boldness, airiness) == MIDDLE
        else {"boldness": boldness, "airiness": airiness}
    )
    styles.save(profile, values, all_profiles=all_profiles, expected=base)
    saved = preferences_from_config(config)
    wanted = density(airiness)
    if wanted != saved.density:
        edited = saved.copy()
        edited.set_density(wanted)
        try:
            registry.commit_layout(edited, base=saved)
        except LayoutConflict:
            pass  # Another window's layout since: it stays.
