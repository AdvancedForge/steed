"""Memory saver for Steed's own pages in background tabs (Settings, History,
Memory, Downloads…), as Chrome unloads its chrome:// tabs.

The page and its process go, with the empty page under it; the page's
controller stays, so its section, a draft and Back to Settings are kept, and
the page comes back where it was (scrolled there too) when its tab is shown
again (HtmlSurface.sleep and wake). A page you typed into stays loaded; tabs
are otherwise chosen as web tabs are (BrowserWindow._tab_keeps_running,
memory_modes.can_unload): the mode's timing, Free memory now and low memory.
"""

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer

from browser import webengine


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
    from browser import memory_trim

    memory_trim.schedule()


def keep_under(tab) -> None:
    """The tab leaves its Steed page: its own page is shown and works again."""
    if not tab.page_released:
        return
    tab.page_released = False
    page = tab.page()
    page.setVisible(tab.isVisible())
    webengine.wake(page)


def sleep(window, tab) -> None:
    """Unload a background tab's Steed page, unless you typed into it."""
    from ui.html_surface import SLEEP_CHECK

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
        if not found.sleep(check.get("scroll")):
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
        from browser import memory_modes, memory_trim

        memory_trim.schedule()
        memory_modes.events().tab_unloaded.emit()

    webengine.run_in(found.page, SLEEP_CHECK, answered)
