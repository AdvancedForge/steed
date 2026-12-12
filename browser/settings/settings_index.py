"""Where each setting is on the Settings page (browser/web/settings.html):
its section, heading, element and name, read from the page itself. Used by
the quick palette (browser/menus/command_palette.py) to open Settings at a
setting, and by steed:config (browser/settings/config_settings.py) to say
where else a setting is changed. Pure parsing: no window needed.
"""

import re
from functools import cache
from html.parser import HTMLParser

from browser import paths

SETTINGS_PAGE = paths.WEB / "settings.html"


class _SettingsIndex(HTMLParser):
    """Each named setting on the Settings page: a switch's bold name, or the
    label of a list or field, with its section and the words it is found by
    (its own data-keywords and its card's)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = []
        self.section = self.heading = None
        self.in_heading = False
        self.card = ""
        self.label = None
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        classes = (values.get("class") or "").split()
        if tag == "section" and values.get("data-panel"):
            self.section, self.heading = values["data-panel"], None
        elif tag == "h2" and self.section and self.heading is None:
            self.heading, self.in_heading = "", True
        if "settings-card" in classes:
            self.card = values.get("data-keywords") or ""
        if tag == "label" and values.get("for") and self.section:
            self.label = {
                "for": values["for"],
                "keywords": values.get("data-keywords") or "",
                "text": "",
                "strong": None,
                "in_strong": False,
            }
        elif self.label is not None:
            if tag == "strong":
                self.label["strong"], self.label["in_strong"] = "", True
            elif tag == "small" or "more" in classes:
                self.skipping += 1  # A switch's help, not its name.

    def handle_endtag(self, tag):
        if tag == "h2":
            self.in_heading = False
        if self.label is None:
            return
        if tag == "strong":
            self.label["in_strong"] = False
        elif tag in ("small", "span") and self.skipping:
            self.skipping -= 1
        elif tag == "label":
            label, self.label, self.skipping = self.label, None, 0
            name = label["strong"] if label["strong"] is not None else label["text"]
            name = " ".join(name.split())
            # Settings, not the fields of a form (a new profile's name).
            if name and re.fullmatch(r"[a-z_]+", label["for"]):
                words = f"{label['keywords']} {self.card}".strip()
                self.found.append(
                    (self.section, self.heading or "", label["for"], name, words)
                )

    def handle_data(self, data):
        if self.in_heading:
            self.heading += data
        if self.label is not None and not self.skipping:
            key = "strong" if self.label["in_strong"] else "text"
            self.label[key] += data


@cache
def settings_index():
    """Settings' own settings, for the palette: [(section, heading, element
    id, name, keywords)], read from the Settings page once. A power user
    looked for "theme" and "dark" and never found Dark appearance (r11)."""
    try:
        source = SETTINGS_PAGE.read_text(encoding="utf-8")
    except OSError:
        return ()
    parser = _SettingsIndex()
    parser.feed(source)
    return tuple(parser.found)
