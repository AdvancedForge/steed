"""The window's part for memory and tab lifecycle: memory policies, memory
pressure, freezing, discarding and disposing of tabs."""

import logging
from time import monotonic

from PyQt6 import sip
from PyQt6.QtCore import QTimer

from browser import webengine
from browser.page_tools import media_controls
from browser.window.tab import BrowserTab

logger = logging.getLogger(__name__)


class MemoryPart:
    """Memory and tab lifecycle (a part of BrowserWindow)."""

    def _apply_memory_policies(self):
        """Window parts of the memory mode: palette and background tabs."""
        if self._closing:
            return
        from browser.surfaces import html_menu

        if self._memory["keep_menu_ready"]:
            # The next menu's page, made ahead once the window has settled.
            QTimer.singleShot(html_menu.READY_MS, self._prepare_menu)
        else:
            self._prepare_menu()  # Memory saver: frees one made before.
        keep = self._memory["palette_keep_seconds"]
        if self._palette is not None:
            self._palette.keep_ms = keep * 1000
        elif keep < 0:
            # Preload so the palette (Ctrl+Shift+P) opens at once the first time.
            QTimer.singleShot(1500, lambda: self._closing or self._ensure_palette())
        if not hasattr(self, "_lifecycle_timer"):
            self._lifecycle_timer = QTimer(self)
            self._lifecycle_timer.setInterval(30000)
            self._lifecycle_timer.timeout.connect(self._apply_tab_lifecycle)
        if self._memory["tab_freeze_minutes"] or self._memory["tab_discard_minutes"]:
            self._lifecycle_timer.start()
        else:
            self._lifecycle_timer.stop()
        self._apply_tab_lifecycle()

    def _memory_pressure_changed(self, low):
        """Low system memory: follow Memory saver now, then restore settings."""
        from browser.engine import memory_modes

        if self._closing:
            return
        self._memory = memory_modes.apply_process_policies(self.config)
        self._apply_memory_policies()
        if low and self._memory["auto_saver"]:
            memory_modes.free_now([self], asked=False)

    def _tab_keeps_running(self, tab):
        """Tabs that must stay active whatever the memory mode says."""
        from browser.engine import page_sleep

        if (
            # Steed's own pages unload as web tabs do (browser/engine/page_sleep).
            (getattr(tab, "workspace_name", None) and not page_sleep.can_sleep(tab))
            or getattr(tab, "agent_panel", False)
            or getattr(tab, "keep_loaded", False)
            or tab is getattr(self, "split_tab", None)
        ):
            return True
        page = tab.page()
        if (
            page is None
            or page.recentlyAudible()
            or webengine.devtools_of(page) is not None
        ):
            return True
        if page.isLoading() and not getattr(tab, "load_settled", False):
            return True
        tasks = self.profile_manager.registry._tasks
        if tasks is not None and tasks.backend.live_session(tab) is not None:
            return True
        return False

    def _apply_tab_lifecycle(self):
        """Freeze, then unload, tabs left in the background."""
        if self._closing:
            return

        freeze = self._memory["tab_freeze_minutes"] * 60
        discard = self._memory["tab_discard_minutes"] * 60
        now = monotonic()
        for index, tab in enumerate(self.tabs):
            if index == self.current_tab_index or self._tab_keeps_running(tab):
                continue
            page = tab.page()
            idle = now - getattr(tab, "last_active", now)
            wanted = webengine.ACTIVE
            if discard and idle >= discard:
                wanted = webengine.UNLOADED
            elif freeze and idle >= freeze:
                wanted = webengine.FROZEN
            # Never go further than the engine recommends for this page.
            lightest = webengine.lightest_state(page)
            if webengine.deeper(wanted, lightest):
                wanted = lightest
            if webengine.deeper(wanted, tab.lifecycle()):
                if wanted == webengine.UNLOADED or (
                    # Steed's own pages don't freeze: they sleep when a web
                    # tab would freeze, and come back where they were at
                    # once. Frozen web tabs save CPU; Settings, Style and
                    # Memory kept about 80 MB each until the unload time
                    # (power, round 11).
                    wanted == webengine.FROZEN and getattr(tab, "workspace_name", None)
                ):
                    self._discard_tab(tab)
                elif not tab.page_released:  # Steed's pages unload, not freeze.
                    webengine.set_tab_state(page, wanted)

    def _discard_tab(self, tab):
        """Unload a background tab after letting the site save its state."""
        from browser.engine.page_unload import DISCARD_TIMEOUT_MS, run_unload_handlers

        if getattr(tab, "workspace_name", None):
            from browser.engine import page_sleep

            page_sleep.sleep(self, tab)
            return
        if getattr(tab, "unloading", False) or getattr(tab, "unload_failures", 0) >= 3:
            return
        tab.unloading = True
        page = tab.page()

        def discard(answered):
            tab.unloading = False
            if (
                self._closing
                or sip.isdeleted(tab)
                or tab not in self.tabs
                or self.tabs.index(tab) == self.current_tab_index
            ):
                return
            if not answered:
                # Unloading now could lose what the site saves on the way out
                # (Discord's sign-in). Keep it asleep and try at a later check;
                # after three tries it stays loaded for this session.
                tab.unload_failures = getattr(tab, "unload_failures", 0) + 1
                logger.info("Kept a tab loaded: it did not finish saving in time")
                if webengine.lightest_state(page) != webengine.ACTIVE:
                    webengine.set_tab_state(page, webengine.FROZEN)
                return
            # The session keeps its scroll position while it is unloaded.
            tab.pending_scroll = self._tab_scroll(tab)
            pid = webengine.renderer_pid(page)
            if webengine.lightest_state(page) == webengine.ACTIVE:
                # Waking it for the handlers made it active; unload next check.
                webengine.set_tab_state(page, webengine.FROZEN)
            webengine.set_tab_state(page, webengine.UNLOADED)
            # What the page held in Steed's own process (the engine keeps
            # several MB there for each loaded tab) is freed, but the C heap
            # keeps it until it is trimmed: measured, 100 MB after unloading
            # ten tabs. Once a burst of unloads is over, it goes back.
            from browser.engine import memory_modes, memory_trim

            memory_trim.schedule()
            memory_modes.events().tab_unloaded.emit()
            # Its site's service worker would keep the process, and all the
            # tab used, for half a minute more: the last tab of its site
            # ends it.
            memory_modes.end_leftover_soon(page, pid)

        run_unload_handlers([page], discard, DISCARD_TIMEOUT_MS)

    @staticmethod
    def _dispose_tab(tab: BrowserTab, unload: bool = True) -> None:
        """Stop a tab and detach its callbacks before scheduling deletion."""
        if tab.reader_panel is not None:
            tab.reader_panel.close_reader()
        mini = getattr(tab, "mini_player", None)
        if mini is not None and not sip.isdeleted(mini):
            mini.close()
        if media_controls.controller().tab is tab:
            media_controls.controller().forget()
        tab.browser_window._take_back_tab(tab, "closed")
        window = tab.browser_window
        window.permission_bubbles.page_gone(tab.page())
        window.devtools.close(tab)
        window._detach_workspace(tab, keep_page=False)  # It closes.
        window._return_agent_sidebar(tab)
        if window.web_chat_dock and window.web_chat_dock.view is tab:
            window.web_chat_dock.release()
        for signal in (
            tab.urlChanged,
            tab.titleChanged,
            tab.loadProgress,
            tab.loadStarted,
            tab.loadFinished,
            tab.iconChanged,
        ):
            signal.disconnect()
        tab.hide()
        from browser.engine.page_unload import run_unload_handlers

        def delete(*_):
            if not sip.isdeleted(tab):
                tab.stop()
                # BrowserPage is parented to the view and is destroyed with it.
                tab.deleteLater()

        # Sites save state on unload (Discord keeps its sign-in there).
        if unload:
            run_unload_handlers([tab.page()], delete)
        else:
            delete()
