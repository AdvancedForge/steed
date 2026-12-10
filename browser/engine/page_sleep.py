"""Memory saver for Steed's own pages in background tabs (Settings, History,
Memory, Downloads…), as Chrome unloads its chrome:// tabs.

The page and its process go, with the empty page under it; the page's
controller stays, so its section, a draft and Back to Settings are kept, and
the page comes back where it was (scrolled there too) when its tab is shown
again (HtmlSurface.sleep and wake). What you typed into it is kept, and put
back in its fields when it wakes; it stays loaded for a password, a file,
rich text, a field that would not be there again (an editor opened with a
click), and on the Passwords page. Tabs are otherwise chosen as web tabs are
(BrowserWindow._tab_keeps_running, memory_modes.can_unload): the mode's
timing, Free memory now and low memory.
"""

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer

from browser import webengine

# Steed's pages whose typed text is never kept outside the page (secrets
# shown in plain text there): typed into, they stay loaded.
KEEP_TYPED_LOADED = ("passwords",)
# The most fields a sleeping page keeps drafts for.
MOST_DRAFTS = 200


def surface(tab):
    """The tab's Steed page, when it is one that can sleep, else None."""
    controller = getattr(tab, "workspace_controller", None)
    found = getattr(controller, "surface", None)
    if found is None or not hasattr(found, "sleep") or found.disposed:
        return None
    return found


def can_sleep(tab) -> bool:
    """Whether Memory saver may unload this tab's Steed page now (it has
    loaded and is not asleep already)."""
    found = surface(tab)
    return found is not None and found.ready and not found.asleep


# What an empty page under one of Steed's pages is at: nothing of a site's.
EMPTY_SCHEMES = ("steed", "about", "")


def release_under(window, tab) -> None:
    """Let the empty page under one of Steed's pages go while that page is in
    its tab, in front or not: with software drawing each view kept about
    12 MB in Steed's own process, and its page a process of its own
    (Settings, Memory and Style were three of them: power, round 10). Its
    Back and Forward stay with it; leaving the Steed page brings it back
    (keep_under). A web page under it, which Back returns to, stays."""
    page = tab.page()
    if (
        tab.page_released
        or not tab.workspace_name
        or page.url().scheme() not in EMPTY_SCHEMES
    ):
        return
    controller = tab.workspace_controller

    def later(*_):
        # A moment after it loaded, so what runs on a loaded page has run.
        QTimer.singleShot(RELEASE_DELAY_MS, release)

    def release():
        if (
            window._closing
            or sip.isdeleted(tab)
            or tab not in window.tabs
            or tab.workspace_controller is not controller
        ):
            return
        if tab.page().isLoading():
            later_on_load()
            return
        _release(tab)

    def later_on_load():
        tab.page().loadFinished.connect(later, Qt.ConnectionType.SingleShotConnection)

    if page.isLoading():
        later_on_load()
    else:
        later()


# How long after the empty page loaded it goes.
RELEASE_DELAY_MS = 1000


def _release(tab) -> None:
    page = tab.page()
    if (
        tab.page_released
        or not tab.workspace_name
        or page.url().scheme() not in EMPTY_SCHEMES
    ):
        return
    # Said first: the tab strip asks the tab's state as the page goes, and
    # the tab is its Steed page's (BrowserTab.lifecycle), not unloaded.
    tab.page_released = True
    page.setVisible(False)
    if webengine.tab_state(page) == webengine.ACTIVE:
        webengine.set_tab_state(page, webengine.FROZEN)
    webengine.set_tab_state(page, webengine.UNLOADED)
    if webengine.tab_state(page) != webengine.UNLOADED:
        # The engine kept it: it stays as it was.
        tab.page_released = False
        page.setVisible(tab.isVisible())
        webengine.wake(page)
        return
    tab.last_frame = None
    from browser.engine import memory_trim

    memory_trim.schedule()


def keep_under(tab) -> None:
    """The tab leaves its Steed page: its own page is shown and works again.

    An empty page that went (released, or unloaded with its sleeping Steed
    page) loads again first, and wherever the tab is sent waits for that
    (when_awake, BrowserTab.setUrl, and Back or Forward into a website):
    Qt 6.11 reports a page sent on while its unloaded page loads again as
    finishing with that old about:blank, never with the new page, so
    nothing that runs once a page has loaded ran for the first website
    typed into a former Steed page's tab, or gone to with Back or Forward
    (extensions' onCompleted, the password assistant, Reader View's check,
    focus). It loads again in about 20 ms; kept loaded instead, each such
    tab held about 19 MB more (its page's process and its drawing: measured
    offscreen, round 14)."""
    released, tab.page_released = tab.page_released, False
    page = tab.page()
    # Asked before it is shown: shown, an unloaded page loads again at once.
    empty = (
        webengine.tab_state(page) == webengine.UNLOADED
        and page.url().scheme() in EMPTY_SCHEMES
    )
    if empty:
        _wake_first(tab)
    if released:
        page.setVisible(tab.isVisible())
    if released or empty:
        webengine.wake(page)


# How long a tab whose empty page is loading again waits for it at most
# before going where it was sent (it takes about 20 ms).
WAKE_LIMIT_MS = 3000


def _wake_first(tab) -> None:
    page = tab.page()
    tab.waking = True
    tab.after_waking = tab.waiting_place = None

    def loaded(*_):
        # After every other slot has seen this load as the empty page's
        # (BrowserWindow passes over it).
        QTimer.singleShot(0, lambda: _woken(tab))

    page.loadFinished.connect(loaded, Qt.ConnectionType.SingleShotConnection)
    QTimer.singleShot(WAKE_LIMIT_MS, lambda: _woken(tab))


def _woken(tab) -> None:
    if sip.isdeleted(tab) or not tab.waking:
        return
    tab.waking = False
    step, tab.after_waking, tab.waiting_place = tab.after_waking, None, None
    if step is not None:
        step()


def step_sent(tab, index) -> None:
    """A Back or Forward has gone to the engine: until it lands (the page
    there loads, or the address changes), the next one waits for it
    (landing, after_landing)."""
    tab.step_sent = index

    def landed(*_):
        if not sip.isdeleted(tab) and getattr(tab, "step_sent", None) == index:
            tab.step_sent = None

    page = tab.page()
    page.loadFinished.connect(landed, Qt.ConnectionType.SingleShotConnection)
    page.urlChanged.connect(landed, Qt.ConnectionType.SingleShotConnection)


def landing(tab) -> bool:
    """Whether a Back or Forward sent to the engine is still on its way."""
    sent = getattr(tab, "step_sent", None)
    return (
        sent is not None
        and tab.page().isLoading()
        and tab.history().currentItemIndex() == sent
    )


def after_landing(tab, step, place) -> None:
    """Send the tab on (step) once the Back or Forward on its way has landed
    (landing): sent at once, the engine let the earlier one land after it
    (an empty page under a Steed page commits too soon to be stopped). Back
    and Forward meanwhile count from place, as when_awake's do."""
    if not getattr(tab, "waking", False):
        _wake_first(tab)
    when_awake(tab, step, place)


# How often a Back waiting for the empty page on its way under the Steed page
# it left looks whether that page has landed (after_arriving).
ARRIVING_POLL_MS = 20


def after_arriving(tab, step, place) -> None:
    """Send the tab on (step) once the empty page on its way under the Steed
    page it left has taken its place in Back and Forward and loaded (or after
    WAKE_LIMIT_MS): sent before, the engine let that page land after it, and
    the tab stayed on it. Its loadFinished alone came before its place, on a
    busy computer. Back and Forward meanwhile count from place, as
    when_awake's do."""
    import time

    from browser.navigation import steed_history

    tab.waking = True
    tab.after_waking, tab.waiting_place = step, place
    end = time.monotonic() + WAKE_LIMIT_MS / 1000

    def look():
        if sip.isdeleted(tab) or not tab.waking:
            return
        landed = steed_history.place(tab) is not None and not tab.page().isLoading()
        if landed or time.monotonic() >= end:
            _woken(tab)
        else:
            QTimer.singleShot(ARRIVING_POLL_MS, look)

    QTimer.singleShot(0, look)


def not_waiting(tab) -> None:
    """The tab goes on at once after all (Back or Forward to a Steed page
    kept in its history): nothing waits for its empty page."""
    tab.waking = False
    tab.after_waking = tab.waiting_place = None


def when_awake(tab, step, place=None) -> None:
    """Send the tab on (step) now, or once its empty page has loaded again
    (keep_under); the last place asked for wins, as a newly typed address
    does. place: the index in its Back and Forward a history step goes to,
    which Back and Forward count from while it waits (waiting_place)."""
    if getattr(tab, "waking", False):
        tab.after_waking, tab.waiting_place = step, place
    else:
        step()


def waiting_place(tab):
    """Where in its Back and Forward a Back or Forward waiting for the
    tab's empty page goes (when_awake), or None."""
    if getattr(tab, "waking", False) and tab.after_waking is not None:
        return getattr(tab, "waiting_place", None)
    return None


def drop_step(tab) -> None:
    """What was waiting for the empty page goes no further (a Forward
    after a Back that had not gone yet): the tab stays where it is."""
    tab.after_waking = tab.waiting_place = None


def drafts_of(check):
    """The drafts SLEEP_CHECK found ([place, text] each), checked."""
    found = check.get("drafts") if isinstance(check, dict) else None
    if not isinstance(found, list):
        return []
    return [
        [item[0], item[1]]
        for item in found[:MOST_DRAFTS]
        if isinstance(item, list)
        and len(item) == 2
        and isinstance(item[0], str)
        and isinstance(item[1], str)
        and 0 < len(item[0]) <= 2000
    ]


def sleep(window, tab) -> None:
    """Unload a background tab's Steed page, keeping what you typed into it
    to put back when it wakes (or staying loaded, see the module's note)."""
    from browser.surfaces.html_surface import SLEEP_CHECK

    found = surface(tab)
    if found is None or not found.ready or getattr(tab, "unloading", False):
        return
    tab.unloading = True
    controller = tab.workspace_controller

    def answered(check):
        tab.unloading = False
        if (
            window._closing
            or sip.isdeleted(tab)
            or tab not in window.tabs
            or tab.workspace_controller is not controller
            or window.tabs.index(tab) == window.current_tab_index
            or found.disposed
        ):
            return
        if not isinstance(check, dict) or check.get("typed"):
            return  # What you typed stays: the page stays loaded.
        drafts = drafts_of(check)
        if drafts and found.label in KEEP_TYPED_LOADED:
            return
        if not found.sleep(check.get("scroll"), drafts):
            return
        if tab.page_released:
            # Its empty page went already: the tab strip marks it unloaded.
            window._on_tab_lifecycle(tab)
        # The empty page under it (or the New Tab it took the place of)
        # goes too; its Back and Forward stay with it.
        tab.last_frame = None
        page = tab.page()
        if webengine.tab_state(page) == webengine.ACTIVE:
            webengine.set_tab_state(page, webengine.FROZEN)
        webengine.set_tab_state(page, webengine.UNLOADED)
        from browser.engine import memory_modes, memory_trim

        memory_trim.schedule()
        memory_modes.events().tab_unloaded.emit()

    webengine.run_in(found.page, SLEEP_CHECK, answered)
