"""Steed's own words for its own things, each with a one-line example, said
where people first meet them (design reviews: "Errands", "Packs", "Your
pages", "Panel apps", "Watches" and "Agent dashboards" came with no example):
the thing's page (and, while it is empty, a small picture of it in use), its
card in Settings and its menu's tooltip."""

# key -> (name, what it is with an example (pages, tooltips), the same in a
# few words (Settings' cards), what its empty page's picture shows)
TERMS = {
    "errands": (
        "Errands",
        "One-click starts for your agent on New Tab, like Watch a price or "
        "Summarise my tabs.",
        "One-click starts, like Watch a price",
        "",
    ),
    "packs": (
        "Packs",
        "Your pages, skills and automations in one file, like a trip-planning "
        "set to share with a friend.",
        "Pages, skills and automations in one file, like a trip-planning set",
        "A pack: a page, a skill and an automation in one file.",
    ),
    "pages": (
        "Your pages",
        "Pages of your own at steed:name, like steed:reading, a list of what to "
        "read next.",
        "Pages of your own at steed:name, like a reading list",
        "steed:reading, a page of your own.",
    ),
    "apps": (
        "Panel apps",
        "Small HTML apps of your own beside the page, like a notepad or a timer.",
        "Small HTML apps of your own beside the page, like a notepad",
        "A notepad in the App Panel, beside the page.",
    ),
    "watches": (
        "Watches",
        "Steed checks a page and tells you when it changes, like a kettle "
        "dropping under £40.",
        "Pages your agent keeps an eye on, like a price dropping",
        "A watch on a kettle's price, checked every few hours.",
    ),
    "panels": (
        "Agent dashboards",
        "Panels your agent keeps up to date beside the page, like today's "
        "weather and calendar.",
        "Panels your agent keeps up to date, like weather and calendar",
        "A dashboard of today's weather and calendar, beside the page.",
    ),
}


def line(key):
    """What it is, with an example: one sentence."""
    return TERMS[key][1]


def tip(key):
    """The same for a tooltip (no full stop, as tooltips are written)."""
    return TERMS[key][1].rstrip(".")


def card(key):
    """The same in a few words, for its card in Settings."""
    return TERMS[key][2]


def picture(key):
    """A small picture of it in use, for its page while it is empty: a label
    Steed's pages draw as that picture (dialog.js), with what it shows."""
    from PyQt6.QtWidgets import QLabel

    label = QLabel(TERMS[key][3])
    label.setProperty("picture", key)
    label.setWordWrap(True)
    return label
