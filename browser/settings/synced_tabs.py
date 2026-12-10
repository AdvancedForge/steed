"""Bookmarks and history → Tabs from other devices: the tabs your other
computers have open, from the sync folder (browser/settings/sync.py), to open here."""

from datetime import datetime

from browser.i18n import fill, tr, trn
from browser.incognito import is_private

MOST_PER_DEVICE = 25


def _when(stamp):
    if not stamp:
        return ""
    moment = datetime.fromtimestamp(stamp)
    today = moment.date() == datetime.now().date()
    return moment.strftime("%H:%M" if today else "%b %d %H:%M")


def fill_menu(window, menu):
    """The list, a heading per computer (its tabs as of its last sync)."""
    menu.clear()
    service = window.profile_manager.registry.sync
    profile = window.profile_manager.current_profile_name
    found = None if is_private(profile) else service.other_tabs(profile)
    if found is None:
        hint = (
            tr("Set up Sync to see your other computers' tabs")
            if service.folder is None
            else tr("Tick Open tabs in Sync to see them here")
        )
        menu.addAction(hint).setEnabled(False)
        menu.addAction(tr("Sync…"), window._open_sync)
        return []
    if not found:
        menu.addAction(tr("No tabs from your other computers yet")).setEnabled(False)
        return []
    actions = []
    for entry in found:
        if actions:
            menu.addSeparator()
        when = _when(entry["written"])
        heading = menu.addAction(
            fill(tr("{device} · as of {when}"), device=entry["name"], when=when)
            if when
            else entry["name"]
        )
        heading.setEnabled(False)
        heading.setProperty("steed_user_text", True)  # Your computer's name.
        tabs = [tab for window_tabs in entry["windows"] for tab in window_tabs]
        for tab in tabs[:MOST_PER_DEVICE]:
            action = menu.addAction(
                (tab["title"] or tab["url"])[:80],
                lambda url=tab["url"]: window._new_tab(url=url),
            )
            action.setToolTip(tab["url"])
            action.setProperty("steed_user_text", True)  # The page's own title.
            actions.append(action)
        if len(tabs) > MOST_PER_DEVICE:
            rest = menu.addAction(
                fill(
                    trn(
                        "Open all {n} in a new window",
                        "Open all {n} in a new window",
                        len(tabs),
                    ),
                    n=len(tabs),
                )
            )
            rest.triggered.connect(lambda _=False, tabs=tabs: _open_all(window, tabs))
    return actions


def _open_all(window, tabs):
    from browser.tabs.tab_manager import TabState

    states = [TabState(url=t["url"], title=t["title"] or t["url"]) for t in tabs]
    return window._open_window(window.profile_manager.current_profile_name, states)
