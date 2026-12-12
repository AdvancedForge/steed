"""The tints a theme is checked in, for contrast tests."""

import colorsys


def tints():
    """Photo colours across hues, lightness and colourfulness, and greys."""
    found = []
    for hue in range(0, 360, 40):
        for lightness in (0.12, 0.35, 0.55, 0.75, 0.92):
            for saturation in (0.15, 0.6, 1.0):
                red, green, blue = colorsys.hls_to_rgb(hue / 360, lightness, saturation)
                found.append(
                    "#" + "".join(f"{round(c * 255):02x}" for c in (red, green, blue))
                )
    return found + ["#101010", "#808080", "#f0f0f0", "#ffffcc", "#00004c"]
