"""Steed's pages in a tab's Back and Forward.

One of Steed's pages (Settings, Watches…) is drawn over an empty page in its
tab, and that empty page has a place in the tab's Back and Forward like any
page. Leaving the Steed page for the tab's own page (a website, Back,
Forward) keeps the Steed page at that place, so Back or Forward to it shows
the Steed page again, never the empty page (everyday review, round 12: Back
from Wikipedia, opened from Watches with a bookmark, went to about:blank).
An empty place with no Steed page to show (an agent panel's, one from a
reopened tab) is passed over.
"""

from dataclasses import dataclass

EMPTY = "about:blank"


@dataclass(frozen=True)
class Shown:
    """The Steed page a tab showed at one place: its name, and the pages
    shown in place before and after it (Settings → Watches)."""

    name: str
    back: tuple[str, ...] = ()
    forward: tuple[str, ...] = ()


def empty(url) -> bool:
    """The empty page drawn under one of Steed's pages."""
    return url.toString() == EMPTY


def _over(tab) -> bool:
    return bool(tab.workspace_name or getattr(tab, "agent_panel", False))


def arriving(tab) -> bool:
    """A Steed page is in front of tab and the empty page under it is still
    on its way (it has not taken its place in Back and Forward yet)."""
    return _over(tab) and place(tab) is None


def place(tab):
    """Where the Steed page in front sits in its tab's Back and Forward: the
    index of the empty page under it, or None while that page is still on
    its way."""
    history = tab.history()
    index = history.currentItemIndex()
    if index < 0 or not empty(history.itemAt(index).url()):
        return None
    return index


def remember(tab, shown: Shown) -> None:
    """The tab leaves the Steed page shown: its place keeps it."""
    index = place(tab)
    if index is not None:
        tab.steed_places[index] = shown


def forget_ahead(tab) -> None:
    """A new page in the tab: the places after this one go, as their pages
    do."""
    index = tab.history().currentItemIndex()
    for key in [key for key in tab.steed_places if key > index]:
        del tab.steed_places[key]


def at(tab, index):
    """The Steed page kept at that place in the tab's history, or None."""
    history = tab.history()
    if not 0 <= index < history.count() or not empty(history.itemAt(index).url()):
        return None
    return tab.steed_places.get(index)


def step(tab, direction, shows=None, start=None):
    """Where Back (-1) or Forward (1) leads in the tab's own history: the
    index of the next website, or of a Steed page that shows there (shows:
    whether it can, now); empty places between are passed over. None when
    there is nowhere to go. start: the place a Back or Forward not gone yet
    leads to (it waits for the tab's empty page: browser/engine/page_sleep), counted
    from instead of where the tab is."""
    history = tab.history()
    index, count = history.currentItemIndex(), history.count()
    if start is not None:
        index = start
    elif arriving(tab):
        # Its empty page is still on its way: Back is the page it took the
        # place of, and nothing is ahead.
        if direction > 0:
            return None
        index += 1
    index += direction
    while 0 <= index < count:
        if not empty(history.itemAt(index).url()):
            return index
        found = tab.steed_places.get(index)
        if found is not None and (shows is None or shows(found)):
            return index
        index += direction
    return None
