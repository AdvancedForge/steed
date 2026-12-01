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
