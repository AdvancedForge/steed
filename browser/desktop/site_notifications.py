"""Websites' notifications (the Notification API, from a site you allowed to
show them) as Steed's own: where and as often as Settings → General →
Notifications says (on your desktop, only inside Steed, or none).

Each engine profile has a presenter of its own (profile_manager), so a note
comes from that profile's pages only and goes to the window showing its
site; a click brings that tab forward, and the page hears the click. Without
one, Qt WebEngine's default showed them as a tray icon's message: on a
desktop with no tray, nothing at all, whatever the setting said.

Incognito's never reach the desktop, which keeps notifications after they
are shown (in its list, on a lock screen): they appear only inside their own
incognito window, as they come, and go with it.
"""

from PyQt6 import sip
from PyQt6.QtWidgets import QApplication

# Notifications on show, kept until their page closes them or a newer one
# with the same tag replaces them; past this many the oldest are let go.
LIMIT = 40
PORTS = {"http": 80, "https": 443}


def install(registry, profile, *, private=False):
    """Show this engine profile's website notifications as Steed's own."""
    profile.setNotificationPresenter(
        lambda notification: present(registry, profile, notification, private=private)
    )


def refuse(profile):
    """No website notification from this engine profile ever shows: an
    agent's own pages (their pages are refused the permission anyway; this
    holds should a page have it all the same). Without a presenter of its
    own a profile falls back to Qt WebEngine's default, a tray icon's
    message outside Steed's settings; this one closes each note at once
    (the page hears it closed) and counts it (refused_notifications)."""

    def drop(notification):
        profile.refused_notifications = getattr(profile, "refused_notifications", 0) + 1
        notification.close()

    profile.setNotificationPresenter(drop)


def site_of(origin):
    """example.org for https://www.example.org (else the address itself)."""
    host = origin.host()
    return host.removeprefix("www.") if host else origin.toString()


def _origin(url):
    scheme = url.scheme()
    return scheme, url.host().lower(), url.port(PORTS.get(scheme, -1))


def _windows():
    from browser.window.browser_window import BrowserWindow

    return [
        window
        for window in QApplication.topLevelWidgets()
        if isinstance(window, BrowserWindow)
        and not sip.isdeleted(window)
        and not window._closing
    ]


def place(profile, origin):
    """(window, tab) for the tab of this engine profile showing origin, the
    one in front in the active window first; (window, None) for a window of
    the profile without one; (None, None) when the profile shows nothing."""
    wanted, active = _origin(origin), QApplication.activeWindow()
    best, rank = (None, None), None
    for window in _windows():
        for index, tab in enumerate(window.tabs):
            page = tab.page()
            if page is None or sip.isdeleted(page) or page.profile() is not profile:
                continue
            match = _origin(tab.url()) == wanted
            score = (match, window is active, index == window.current_tab_index)
            if rank is None or score > rank:
                best, rank = (window, tab if match else None), score
    return best


class Shown:
    """A notification on show and what shows it: a desktop notification's
    id, or a note inside Steed. Its page's signals reach it by number, so
    nothing holds the engine's notification but this."""

    count = 0

    def __init__(self, notification, what):
        Shown.count += 1
        self.number = Shown.count
        self.notification, self.what = notification, what


def _shown(registry):
    found = getattr(registry, "_site_notifications", None)
    if found is None:
        found = registry._site_notifications = []
    return found


def present(registry, profile, notification, *, private=False):
    """One website notification: a note inside its window or on the
    desktop, as the settings say (incognito: only inside its window)."""
    from browser.desktop.notifications import notifications_for

    origin = notification.origin()
    site = site_of(origin)
    window, _tab = place(profile, origin)
    if private and window is None:
        return  # Nowhere but its own incognito windows.
    shown = _shown(registry)
    replaces = 0
    if notification.tag():
        for entry in list(shown):
            old = entry.notification
            if not sip.isdeleted(old) and old.matches(notification):
                # The newer one of a chain ("3 new messages") takes its place.
                _forget(registry, entry.number)
                if isinstance(entry.what, int):
                    replaces = entry.what
                else:
                    _take_down(registry, entry.what)

    def clicked():
        bring_up(profile, origin, window)
        if not sip.isdeleted(notification):
            notification.click()

    result = notifications_for(registry).notify(
        notification.title() or site,
        "\n".join(part for part in (site, notification.message()) if part),
        on_click=clicked,
        replaces=replaces,
        window=window,
        private=private,
    )
    if not result:
        return  # None, or held to come with others later.
    notification.show()
    entry = Shown(notification, result)
    shown.append(entry)
    number = entry.number
    notification.closed.connect(lambda: _closed(registry, number))
    if not isinstance(result, int):
        # A note goes with its window (an incognito one's before its
        # profile), or once you closed it or it timed out.
        result.destroyed.connect(lambda: _forget(registry, number))
    del shown[:-LIMIT]


def bring_up(profile, origin, opened_in=None):
    """The tab that sent a notification, in front; else the window it
    showed in."""
    window, tab = place(profile, origin)
    if tab is None and opened_in is not None and opened_in in _windows():
        window = opened_in
    if window is None:
        return
    if tab is not None and tab in window.tabs:
        window._switch_tab(window.tabs.index(tab))
    window.come_forward()


def _forget(registry, number):
    """Let a notification go; what showed it, if it is still shown."""
    shown = _shown(registry)
    found = next((entry for entry in shown if entry.number == number), None)
    if found is not None:
        shown.remove(found)
    return found


def _closed(registry, number):
    """The page closed its notification (or it was replaced): it goes."""
    found = _forget(registry, number)
    if found is not None:
        _take_down(registry, found.what)


def _take_down(registry, what):
    if isinstance(what, int):
        from browser.desktop.notifications import notifications_for

        desktop = notifications_for(registry).desktop
        if desktop is not None:
            desktop.close(what)
    elif not sip.isdeleted(what):
        what.dismiss()
