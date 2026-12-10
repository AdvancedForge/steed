"""The window's part for what its tabs' pages say: their icons, sound,
addresses, titles and loading."""

import logging
from pathlib import Path
from time import monotonic

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QFileDialog

from browser import webengine
from browser.incognito import is_private
from browser.navigation import steed_history
from browser.newtab.start_pages import action_page, display_url, page_name
from browser.page_tools import media_controls
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.window.tab import BrowserTab

logger = logging.getLogger(__name__)

DICTATION_TIP_AFTER = 25  # web pages loaded before the dictation tip


# A load still going this long after it started, with its page already shown
# (parsed: DOMContentLoaded), is done as far as you can tell: its spinner
# stops and Memory saver may freeze or unload it. What still loads is a part
# that never finishes (power review, r11: NYT spun for over a minute, and the
# Memory page offered no Unload for it).
LOAD_SETTLE_MS = 10_000


# Ad blocking's hiding: once a page has loaded this far, and again this long
# after it finished (for ads added late).
COSMETIC_EARLY_PROGRESS = 40


COSMETIC_AGAIN_MS = 2500


def _settle_in_its_window(tab):
    """A long load's second look, by the window the tab is in by then (a tab
    can move to another window while it loads)."""
    window = getattr(tab, "browser_window", None)
    if window is not None and not sip.isdeleted(window):
        window._settle_load(tab)


def history_position(tab):
    """Where a tab is in its Back/Forward history: a new page moves it, the
    address rewritten in place does not. A tab keeps 50 pages; past them a
    new one drops the oldest, leaving the count and place as they were, and
    only the page to go Back to shows it moved on."""
    history = tab.history()
    return (
        history.count(),
        history.currentItemIndex(),
        history.backItem().url().toString(),
    )


# A status message that tells the person something is not replaced by a
# page's loading progress (or "Ready") for this long.
STATUS_TELL_MS = 4000


# How long after a tab the engine gives no icons moves to another site Steed
# looks for that site's icon, whether or not its load said it finished.
ICON_AGAIN_MS = 1500


class PageEventsPart:
    """Tab signals: icon, audio, address, title, load (a part of BrowserWindow)."""

    def _on_tab_icon(self, tab, icon):
        if not self._closing and tab in self.tabs:
            if icon.isNull():
                icon = tab.seen_icon()
            self.tab_bar.set_tab_icon(self.tabs.index(tab), icon)
            if not icon.isNull() and tab.url().scheme() in ("http", "https"):
                # New Tab's top sites show it on the site's tile.
                from browser.tabs.tab_strip import icon_data

                self.profile_manager.registry.start_pages.remember_icon(
                    self.profile_manager.current_profile_name,
                    tab.url().toString(),
                    icon_data(icon),
                )
            if tab is self._current_browser_tab():
                self._refresh_light()

    def _fetch_tab_icon(self, tab, url=None):
        """The engine reports no icon for a page that was ever unloaded (Qt
        6.11): the empty page under one of Steed's pages is let go, and
        Memory saver unloads tabs. YouTube typed into the Settings tab showed
        a globe in its tab, in History and on New Tab (everyday and ai
        reviews, round 13). Such a tab shows the icon Steed knows for the
        site, or the one the page names, fetched (browser/navigation/site_icons.py)."""
        from browser.navigation import site_icons
        from browser.newtab.start_pages import site_host
        from browser.surfaces.management_pages import png_icon

        if (
            self._closing
            or sip.isdeleted(tab)
            or tab not in self.tabs
            or (url is not None and tab.url().host() != url.host())
            or (tab._known_icon_host == tab.url().host() and not tab.icon().isNull())
        ):
            return  # Closed, gone elsewhere, or its icon shows already.
        url, profile = tab.url(), self.profile_manager.current_profile_name
        known = self.profile_manager.registry.start_pages.icons(profile).get(
            site_host(url.toString()), ""
        )
        icon = png_icon(known) if known else QIcon()

        def show(icon):
            if (
                icon.isNull()
                or self._closing
                or sip.isdeleted(tab)
                or tab not in self.tabs
                or tab.url().host() != url.host()
            ):
                return
            tab._known_icon, tab._known_icon_host = QIcon(icon), url.host()
            self._on_tab_icon(tab, icon)

        if not icon.isNull():
            show(icon)
            return
        agent = tab.page().profile().httpUserAgent()

        def named(candidates):
            if self._closing or sip.isdeleted(tab) or tab not in self.tabs:
                return
            addresses = site_icons.choose(candidates, url.toString())
            site_icons.fetcher().fetch(addresses, agent, show)

        webengine.run_script(
            tab.page(), site_icons.ICON_LINKS, named, world=webengine.STEED_WORLD
        )

    def _on_tab_audio(self, tab):
        if not self._closing and tab in self.tabs:
            page = tab.page()
            self.tab_bar.set_tab_state(
                self.tabs.index(tab),
                audible=page.recentlyAudible(),
                muted=page.isAudioMuted(),
            )
            media = media_controls.controller()
            if page.recentlyAudible():
                media.start_desktop()
                media.refresh_tab(self, tab)
            elif media.tab is tab:
                media.refresh()

    def _offer_old_pairing_cleanup(self):
        """Once: remove KeePassXC pairing files the built-in vault replaced."""
        from browser.passwords.password_service import old_pairings

        if self._closing or self.config.get("keepassxc_cleanup_asked", False):
            return
        files = old_pairings(self.config)
        if not files:
            return
        self.config.set("keepassxc_cleanup_asked", True)
        reply = QMessageBox.question(
            self,
            "Old KeePassXC connection",
            "Steed now keeps passwords in its own encrypted vault. Remove the old "
            f"KeePassXC connection files ({len(files)})? Your KeePassXC database "
            "is not touched. To bring its passwords over, export a CSV from "
            "KeePassXC and use Import on steed:passwords.",
        )
        if reply == QMessageBox.StandardButton.Yes:
            for path in files:
                try:
                    path.unlink()
                except OSError:
                    pass

    def _warn_codecs_replaced(self):
        """Say so when a pip update put back the engine without H.264/AAC."""
        from browser import build_codecs

        if self._closing:
            return
        try:
            version = build_codecs.qt_version()
            replaced = build_codecs.replaced_by_pip(build_codecs.wheel_dir())
        except Exception:
            logger.exception("Could not check the codec build")
            return
        if not replaced or self.config.get("codec_warning_ignored") == version:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Video codecs missing")
        box.setText(
            "A Python package update replaced Steed's engine with one that cannot "
            "play H.264 video or AAC audio, so many videos and GIFs will not play. "
            "To fix it, close Steed and run\n\n"
            "    .venv/bin/python -m browser.build_codecs install\n\n"
            f"from Steed's folder (or build, if Qt WebEngine {version} is new)."
        )
        details = box.addButton(
            "Open steed:features", QMessageBox.ButtonRole.ActionRole
        )
        ignore = box.addButton(
            "Don't remind me for this version", QMessageBox.ButtonRole.DestructiveRole
        )
        box.addButton("Close", QMessageBox.ButtonRole.RejectRole)

        def answered(button):
            if button is details:
                self._new_tab(url="steed:features")
            elif button is ignore:
                self.config.set("codec_warning_ignored", version)

        box.buttonClicked.connect(answered)
        box.setModal(False)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.codec_warning = box
        box.show()

    def _on_tab_lifecycle(self, tab):
        if not self._closing and tab in self.tabs:
            self.tab_bar.set_tab_state(self.tabs.index(tab), lifecycle=tab.lifecycle())

    def _set_keep_loaded(self, tab, keep):
        """Exempt one tab from freezing and unloading, and wake it if needed."""
        if tab not in self.tabs:
            return
        tab.keep_loaded = bool(keep)
        self.tab_bar.set_tab_state(self.tabs.index(tab), keep_loaded=tab.keep_loaded)
        if keep:
            webengine.wake(tab.page())

    def _toggle_tab_mute(self, index):
        if 0 <= index < len(self.tabs):
            page = self.tabs[index].page()
            page.setAudioMuted(not page.isAudioMuted())

    def _on_tab_url_changed(self, tab: BrowserTab, url: QUrl):
        if self._closing:
            return
        self._paint_page_base(tab, url)
        if tab in self.tabs and tab.workspace_name and steed_history.empty(url):
            # Its empty page has come, after the Steed page over it (Back to
            # where it was shown): it goes once loaded.
            from browser.engine import page_sleep

            page_sleep.release_under(self, tab)
        tip = getattr(self, "_tip", None)
        if (
            tip is not None
            and not sip.isdeleted(tip)
            and tip.key == "customize"
            and tab is self._current_browser_tab()
            and page_name(url) != "newtab"
        ):
            # Moved on from New Tab: its tip goes as the next page arrives,
            # not once that page has finished loading.
            tip.dismiss()
        if tab in self.tabs:
            self._navigation_event(
                tab,
                "onCommitted"
                if getattr(tab, "is_loading", False)
                else "onHistoryStateUpdated",
            )
            self.passkey_bar.page_changed(tab)
            left, tab.site_host = getattr(tab, "site_host", ""), url.host()
            if left and left != url.host():
                kept_in = getattr(tab, "container", "")
                QTimer.singleShot(0, lambda: self._site_left(left, container=kept_in))
            if not tab._engine_icon and tab._known_icon_host != url.host():
                # Another site in a tab the engine gives no icons (see
                # _fetch_tab_icon): not the last site's icon meanwhile, and
                # its own once it has had a moment to load, should its load
                # not say it finished (woken to load it, the page's own
                # about:blank can take that).
                tab._known_icon, tab._known_icon_host = QIcon(), url.host()
                self.tab_bar.set_tab_icon(self.tabs.index(tab), QIcon())
                if url.scheme() in ("http", "https"):
                    QTimer.singleShot(
                        ICON_AGAIN_MS, lambda: self._fetch_tab_icon(tab, url)
                    )
            # A Steed page (Settings, History…) shows its own name, not the
            # blank page it is drawn over.
            self.tab_bar.set_tab_state(self.tabs.index(tab), url=self._tab_url(tab))
            self._apply_site_zoom(tab)
            if tab.reader_panel is not None and url != tab.reader_panel.url:
                # Reader view belongs to one article; following a link leaves it.
                tab.reader_panel.close_reader()
            if url != getattr(tab, "readable_url", None):
                # Another page: Reader View's button waits for it to load
                # (or, for a single-page site moving on, looks again shortly).
                tab.readable, tab.readable_url = False, None
                if not getattr(tab, "is_loading", False):
                    QTimer.singleShot(1000, lambda: self._check_readable(tab))
                if tab is self._current_browser_tab():
                    self._update_reader_button()
            position = history_position(tab)
            moved = position != getattr(tab, "history_position", None)
            tab.history_position = position
            if moved and not tab.is_loading and tab.load_succeeded:
                # A single-page site moved on (pushState, a link within the
                # page, Back to such a page) without loading: no load finishes
                # to record it, so it is recorded here and its title follows.
                # Rewriting the address in place (replaceState) is no visit.
                self.history.record(url.toString(), tab.title())
        if not self.tabs or not (0 <= self.current_tab_index < len(self.tabs)):
            return

        if (
            tab == self.tabs[self.current_tab_index]
            and not getattr(tab, "agent_panel", False)
            and not tab.workspace_name
        ):
            # The star also counts the address asked for before a redirect.
            self.address_bar.set_url(display_url(url), self._asked_address(tab, url))
            self._update_window_title(url)
        if tab == self.tabs[self.current_tab_index]:
            self._agents_follow_page()
            self.store_bar.update_for(url)
            self.page_access_bar.update_for(url)
            self.keyword_bar.update_for(tab)
            self._fit_bookmarks_bar()
            self._update_history_buttons()
            # History can commit just after the address changes.
            QTimer.singleShot(0, self._update_history_buttons)

    def _agents_follow_page(self):
        """The page you are on changed: the agent panel's "Attach this page"
        follows it at once."""
        page_changed = getattr(
            getattr(self, "agent_sidebar", None), "page_changed", None
        )
        if page_changed is not None:
            page_changed()

    def _on_tab_title_changed(self, tab: BrowserTab, title: str):
        if (
            getattr(tab, "agent_panel", False)
            or tab.workspace_name
            or getattr(tab, "agent_page", None) is not None
        ):
            return
        if tab in self.tabs and not tab.is_loading and tab.load_succeeded:
            # A page shown (a single-page site's new one) naming itself.
            self.history.retitle(tab.url().toString(), title)
        if tab in self.tabs:
            idx = self.tabs.index(tab)
            if len(title) > 30:
                title = title[:27] + "..."
            self.tab_bar.set_tab_title(idx, title)
            if idx == self.current_tab_index:
                self._update_history_buttons()
                self._agents_follow_page()

    def _restyle_open_pages(self):
        """The filter lists' hiding rules again on every open web page."""
        if self._closing:
            return
        for tab in list(self.tabs):
            if (
                not sip.isdeleted(tab)
                and not tab.workspace_name
                and tab.url().scheme() in ("http", "https")
                # Frozen or unloaded pages (memory saver) stay asleep.
                and webengine.tab_state(tab.page()) == webengine.ACTIVE
            ):
                self.adblock.apply_cosmetic(tab)

    def _status_said(self, text):
        """When the status line last said something (its text, the time)."""
        self._told = (text or "", monotonic())

    def _status_telling(self):
        """Whether the status line is telling the person something (not
        loading progress or "Ready") said in the last STATUS_TELL_MS: the
        page's progress waits rather than replace it at once (a profile
        switch's "Global's tabs are kept… (Ctrl+Shift+1)" went in an instant
        under New Tab's "Loading… 0%")."""
        text, at = getattr(self, "_told", ("", 0.0))
        return (
            bool(text)
            and not text.startswith("Loading…")
            and text != "Ready"
            and self.status_bar.currentMessage() == text
            and monotonic() - at < STATUS_TELL_MS / 1000
        )

    def _on_load_progress(self, tab: BrowserTab, progress: int):
        tab.load_progress = max(0, min(100, progress))
        if (
            progress >= COSMETIC_EARLY_PROGRESS
            and getattr(tab, "cosmetic_early", True) is False
            and not self._closing
            and tab.url().scheme() in ("http", "https")
        ):
            # Most of the page is there: what the lists hide goes now, not
            # when its last image or ad script has loaded (the Guardian's
            # empty ad slot stood at the top for the whole load).
            tab.cosmetic_early = True
            self.adblock.apply_cosmetic(tab)
        if not self._closing and self.tabs and tab == self.tabs[self.current_tab_index]:
            # 100 can come after the load has finished.
            if progress < 100 and not self._status_telling():
                self.status_bar.showMessage(f"Loading… {progress}%")
            self._update_loading_indicator()

    def _on_load_started(self, tab):
        if tab.waking:
            return  # Its empty page loading again (page_sleep.keep_under).
        tab.is_loading = True
        tab.load_settled = False
        self._watch_long_load(tab)
        if not getattr(tab, "quiet_stop", False):
            # A link Steed handles (steed://action/…) loads nothing: the page
            # shown is still the one from before, and may need refreshing.
            tab.load_started_at = monotonic()
        tab.load_progress = 0
        tab.site_answered = False  # Until a load fails with the site's own page.
        tab.load_error = False  # Until it fails (_load_failed).
        tab.error_page = None  # Steed's page for a failed load (_show_error_page).
        self._cover_errors(tab)
        self.keyword_bar.loading(tab)
        tab.cosmetic_early = False  # Ads hidden once the page shows, not at its end.
        self._clear_crash_panel(tab)
        self._navigation_event(tab, "onBeforeNavigate")
        if not self._closing and tab in self.tabs:
            self.tab_bar.set_tab_state(self.tabs.index(tab), loading=True)
        if not self._closing and self.tabs and tab == self.tabs[self.current_tab_index]:
            self._update_loading_indicator()

    SAVE_FORMATS = {
        "Web page, single file (*.mhtml)": ".mhtml",
        "Web page, complete (*.html)": ".html",
        "PDF (*.pdf)": ".pdf",
    }

    def save_page_as(self, path=None, kind=None):
        """Save the current page as one file, as HTML with its files, or PDF."""
        import re

        tab = self._current_browser_tab()
        if (
            tab is None
            or tab.workspace_name
            or tab.url().scheme()
            not in (
                "http",
                "https",
                "file",
            )
        ):
            self.status_bar.showMessage("Only web pages can be saved.", 5000)
            return None
        if path is None:
            title = re.sub(r'[\\/:*?"<>|]+', " ", tab.title() or "page").strip()
            folder = self.config.get("download_dir", "") or str(Path.home())
            path, chosen = QFileDialog.getSaveFileName(
                self,
                "Save page as",
                str(Path(folder) / (title[:100] or "page")),
                ";;".join(self.SAVE_FORMATS),
            )
            if not path:
                return None
            kind = self.SAVE_FORMATS.get(chosen, ".mhtml")
        kind = kind or Path(path).suffix.lower() or ".mhtml"
        if Path(path).suffix.lower() != kind:
            path += kind
        page = tab.page()
        if kind == ".pdf":
            page.printToPdf(path)
            page.pdfPrintingFinished.connect(
                lambda done, ok: self.status_bar.showMessage(
                    f"Saved {Path(done).name}." if ok else "Could not save the PDF.",
                    6000,
                ),
                Qt.ConnectionType.SingleShotConnection,
            )
        else:
            webengine.save_page(page, path, "mhtml" if kind == ".mhtml" else "complete")
            self.status_bar.showMessage(f"Saving {Path(path).name}…", 6000)
        return path

    def _navigation_event(self, tab, event, error=None):
        """webNavigation for extensions that ask for it."""
        if (
            self._closing
            or tab.workspace_name
            or tab.url().scheme()
            not in (
                "http",
                "https",
            )
        ):
            return
        self.profile_manager.registry.extensions.bridges.navigation(
            self.profile_manager.current_profile_name,
            tab,
            event,
            tab.url().toString(),
            error,
        )

    def _on_load_finished(self, tab: BrowserTab, ok: bool):
        if self._closing or tab not in self.tabs or tab.waking:
            return  # Gone, or its empty page back (page_sleep.keep_under).
        if ok and self.config.get("remember_pages", False):
            QTimer.singleShot(2500, lambda: self._remember_page(tab))
        if ok and self.config.get("tab_previews", True) and not tab.workspace_name:
            # Keep its hover preview up to date once the page has painted.
            QTimer.singleShot(800, lambda: self._refresh_preview(tab))
        upgraded = getattr(tab.page().site_compatibility, "upgraded", None)
        if upgraded is not None:
            tab.page().site_compatibility.upgraded = None
            if not ok:
                from browser.privacy import privacy

                target = privacy.fallback(*upgraded)
                if target is not None:
                    # Not available over HTTPS: load what was asked for.
                    self.status_bar.showMessage(
                        f"{QUrl(target).host()} does not offer HTTPS; loading it "
                        "without encryption.",
                        6000,
                    )
                    tab.setUrl(QUrl(target))
                    return
        tab.is_loading = False
        tab.load_settled = False
        if (
            tab is self._current_browser_tab()
            and not tab.workspace_name
            and not getattr(tab, "agent_panel", False)
        ):
            # Committed by now: the star counts what it was asked for.
            self.address_bar.set_requested(self._asked_address(tab, tab.url()))
            self.address_bar.set_failed(not ok and getattr(tab, "load_error", False))
        if ok:
            self._focus_committed(tab)  # No title came: it committed by now.
        else:
            tab.focus_on_commit = False  # Still in the address bar to correct.
        tab.history_position = history_position(tab)
        self.tab_bar.set_tab_state(self.tabs.index(tab), loading=False)
        waiting = getattr(tab, "reload_when_loaded", None)
        if waiting:  # A reload asked for while it loaded: now, once.
            tab.reload_when_loaded = None
            QTimer.singleShot(0, lambda: self._reload_steed_page(tab, waiting))
        tab.load_succeeded = ok
        if ok:
            self._navigation_event(tab, "onDOMContentLoaded")
            self._navigation_event(tab, "onCompleted")
        else:
            self._navigation_event(tab, "onErrorOccurred", "net::ERR_FAILED")
        self.password_assistant.page_loaded(tab, ok)
        if ok:
            self._auto_zoom_small_text(tab)
            if not tab._engine_icon and tab.url().scheme() in ("http", "https"):
                self._fetch_tab_icon(tab)
            # Which document this is, as extensions' content scripts see it
            # (extension_bridge matches tabs by it).
            webengine.run_script(
                tab.page(),
                "performance.timeOrigin",
                lambda value, tab=tab: (
                    sip.isdeleted(tab) or setattr(tab, "time_origin", value)
                ),
                world=webengine.STEED_WORLD,
            )
        # A keyword search's page: a bar offers the web if it found nothing.
        searched, tab.keyword_search = getattr(tab, "keyword_search", None), None
        if ok and searched:
            self.keyword_bar.check(tab, *searched)
        if ok and getattr(self, "_lumen", False):
            self._read_theme_color(tab)
        if ok and tab is self._current_browser_tab():
            from browser.window import tips

            if page_name(tab.url()) == "newtab":
                # Only while that New Tab is still the page in front.
                gear_in_menu = self.profile_manager.registry.start_pages.state(
                    self.profile_manager.current_profile_name
                )["settings"]["gear_in_menu"]
                QTimer.singleShot(
                    1200,
                    lambda: tips.offer(
                        self,
                        "customize",
                        when=lambda: (
                            not sip.isdeleted(tab)
                            and tab is self._current_browser_tab()
                            and page_name(tab.url()) == "newtab"
                        ),
                        text=None if gear_in_menu else tips.CUSTOMIZE_GEAR,
                    ),
                )
            elif tab.url().scheme() in ("http", "https"):
                # Dictation is for later: after a good few pages, not the first.
                self._web_loads = getattr(self, "_web_loads", 0) + 1
                if self._web_loads >= DICTATION_TIP_AFTER:
                    # A bar above the page, as the Lots of tabs tip: over the
                    # toolbar it covered the address you were reading.
                    QTimer.singleShot(
                        1500, lambda: tips.offer(self, "dictation", bar=True)
                    )
        if tab == self.tabs[self.current_tab_index]:
            self._update_history_buttons()
            # One of Steed's own pages shown in place (New Tab's ☰ → Style): the
            # engine reports the load Steed refused for it as failed, with
            # nothing broken (design review, 2026-12-02): no status for it.
            if (ok or not getattr(tab, "quiet_stop", False)) and not tab.workspace_name:
                answered = ok or getattr(tab, "site_answered", False)
                if not (answered and self._status_telling()):
                    self.status_bar.showMessage(
                        "Ready" if answered else "Error loading page"
                    )
            self.find_bar.page_loaded()
            self._update_loading_indicator()
        tab.quiet_stop = False
        tip = getattr(self, "_tip", None)
        if (
            tip is not None
            and not sip.isdeleted(tip)
            and tip.key == "customize"
            and tab is self._current_browser_tab()
            and page_name(tab.url()) != "newtab"
        ):
            tip.dismiss()
        # Loaded again for an agent or Steed to read (a sleeping tab woken by
        # Summarise Tabs), not by you: no visit in History, no "when I visit".
        quiet, tab.quiet_history = getattr(tab, "quiet_history", False), False
        if ok:
            profile = self.profile_manager.current_profile_name
            if not quiet:
                self.history.record(tab.url().toString(), tab.title())
            if not quiet and not is_private(profile) and not tab.workspace_name:
                self.profile_manager.registry.automations.visited(
                    profile, tab.url().toString(), tab.title()
                )
            self.adblock.apply_cosmetic(tab)
            self._check_readable(tab)
            # Again a little later: ads and pop-ups a page adds once it has
            # loaded are hidden too.
            address = tab.url()
            QTimer.singleShot(
                COSMETIC_AGAIN_MS,
                lambda tab=tab, address=address: (
                    not self._closing
                    and not sip.isdeleted(tab)
                    and tab in self.tabs
                    and tab.url() == address
                    and self.adblock.apply_cosmetic(tab)
                ),
            )
            if page_name(tab.url()) == "newtab":
                from browser.newtab.start_pages import LIGHT_DISMISS

                webengine.run_script(
                    tab.page(), LIGHT_DISMISS, world=webengine.STEED_WORLD
                )
            elif action_page(tab.url()) == "welcome":  # On any of its #screens.
                from browser.newtab.start_pages import WELCOME_SLIDES

                webengine.run_script(
                    tab.page(), WELCOME_SLIDES, world=webengine.STEED_WORLD
                )
            if (
                page_name(tab.url()) == "newtab"
                and not self.profile_manager.registry.start_pages.state(
                    self.profile_manager.current_profile_name
                )["html"]
            ):
                webengine.run_in(tab.page(), "window.scrollTo(0, 0)")
        self._schedule_tab_save()

    def _watch_long_load(self, tab):
        """Look again LOAD_SETTLE_MS after a load starts (see _settle_load)."""
        timer = getattr(tab, "settle_timer", None)
        if timer is None:
            timer = QTimer(tab)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: _settle_in_its_window(tab))
            tab.settle_timer = timer
        timer.start(LOAD_SETTLE_MS)

    def _settle_load(self, tab):
        """A load still going: once the page itself is there (parsed), the
        tab counts as loaded (its spinner stops, Memory saver may freeze or
        unload it); until then, look again in a while."""
        if self._closing or sip.isdeleted(tab) or tab not in self.tabs:
            return
        if not tab.is_loading or tab.load_settled:
            return
        if webengine.tab_state(tab.page()) != webengine.ACTIVE:
            return  # Frozen or unloaded meanwhile: nothing runs to ask.

        def answered(state):
            if self._closing or sip.isdeleted(tab) or tab not in self.tabs:
                return
            if not tab.is_loading or tab.load_settled:
                return
            if state not in ("interactive", "complete"):
                tab.settle_timer.start(LOAD_SETTLE_MS // 2)
                return
            tab.load_settled = True
            self.tab_bar.set_tab_state(self.tabs.index(tab), loading=False)
            if tab is self._current_browser_tab():
                self._update_loading_indicator()

        webengine.run_script(
            tab.page(), "document.readyState", answered, world=webengine.STEED_WORLD
        )

    def _unsettle_load(self, tab):
        """A new page asked for in a tab whose last load never finished (the
        engine sends no loadStarted then): loading again, for a while."""
        if self._closing or sip.isdeleted(tab) or tab not in self.tabs:
            return
        if not tab.load_settled:
            return
        tab.load_settled = False
        self.tab_bar.set_tab_state(self.tabs.index(tab), loading=True)
        if tab is self._current_browser_tab():
            self._update_loading_indicator()
        self._watch_long_load(tab)

    def _update_loading_indicator(self):
        if not hasattr(self, "loading_indicator"):
            return
        tab = (
            self.tabs[self.current_tab_index]
            if 0 <= self.current_tab_index < len(self.tabs)
            else None
        )
        enabled = self.profile_manager.registry.page_style.get(
            self.profile_manager.current_profile_name
        )["loading"]
        active = (
            tab is not None
            and tab.is_loading
            and not getattr(tab, "load_settled", False)
            and not tab.workspace_name
            and not getattr(tab, "agent_panel", False)
        )
        self.loading_indicator.setValue(tab.load_progress if tab is not None else 0)
        # Compact mode floats the bars over the page: a bar in the layout
        # would push the page down a few pixels on every load.
        compact = getattr(self, "compact", None)
        floating = compact is not None and compact.active
        self.loading_indicator.setVisible(
            bool(enabled and active and not self.isFullScreen() and not floating)
        )
