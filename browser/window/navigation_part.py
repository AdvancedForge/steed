"""The window's part for going places: navigating, Back and Forward and the
history steps, what the address bar suggests from, and failed loads and
crashed pages."""

import secrets

from PyQt6 import sip
from PyQt6.QtCore import Qt, QUrl

from browser import webengine
from browser.config import DEFAULT_SEARCH_ENGINE
from browser.incognito import is_private
from browser.navigation import steed_history
from browser.newtab.start_pages import (
    NEW_TAB,
    display_url,
    workspace_name,
    workspace_section,
)
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.window.tab import BrowserTab

SEARCH_NAMES = {
    "duckduckgo": "DuckDuckGo",
    "google": "Google",
    "bing": "Bing",
    "startpage": "Startpage",
    "kagi": "Kagi",
    "search.brave": "Brave Search",
    "ecosia": "Ecosia",
}


def search_engine_name(config):
    host = QUrl(config.get("search_engine", DEFAULT_SEARCH_ENGINE)).host().lower()
    host = host.removeprefix("www.")
    for key, name in SEARCH_NAMES.items():
        if host.startswith(key + "."):
            return name
    return host or "the web"


class NavigationPart:
    """Navigation, address bar sources, errors and crashes (a part of
    BrowserWindow)."""

    def _navigate_to_url(self, url_text: str):
        tip = getattr(self, "_tip", None)
        if tip is not None and not sip.isdeleted(tip) and tip.key == "address":
            tip.dismiss()  # You typed and went: the address bar tip is done.
        elif tip is not None and not sip.isdeleted(tip) and tip.key == "customize":
            tip.dismiss()  # Going elsewhere: New Tab's tip goes with it.
        if not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        if getattr(tab, "agent_page", None) is not None and not url_text.startswith(
            "@"
        ):
            # An agent's page is its own (browser/agents/chat/agent_pages): where you go
            # opens in a tab of yours.
            tab = self._new_tab(url="about:blank", return_tab=True)
        # Typed and gone: the keyboard moves to the page once it commits.
        tab.focus_on_commit = not url_text.startswith("@")
        self._navigate_tab_to_url(tab, url_text)

    def _focus_committed(self, tab):
        """The page entered in the address bar committed: the keyboard goes to
        it (Space and the arrow keys scroll it, its own field takes typing),
        unless you went on in the address bar meanwhile (a correction,
        Escape) or clicked elsewhere."""
        if not getattr(tab, "focus_on_commit", False):
            return
        tab.focus_on_commit = False
        field = self.address_bar.address_input
        if (
            not self._closing
            and tab in self.tabs
            and tab is self.tabs[self.current_tab_index]
            and field.hasFocus()
            and not field.touched
        ):
            self._focus_tab_content(tab)

    def _navigate_tab_to_url(self, tab: BrowserTab, url_text: str):
        if tab not in self.tabs or self._closing:
            return
        if (
            url_text.startswith("@")
            and self.address_bar.ask_agents
            and self.profile_manager.is_private()
        ):
            # Agents are off in incognito: an "@" question is searched like
            # anything else you type (your words kept), and a note says why.
            url_text = url_text.lstrip("@").strip()
            self.status_bar.showMessage(
                f"Agents are off in {self._private_place()}, so this was searched"
                " instead.",
                6000,
            )
            if not url_text:
                return
        if url_text.startswith("@") and self.address_bar.ask_agents:
            self.ask_typed(tab, url_text)
            self.address_bar.set_url(display_url(tab.url()))
            return
        from browser.navigation.navigation_service import (
            config_address,
            extensions_address,
            settings_address,
        )

        if config_address(url_text):
            # about:config: Steed's own, every setting by name.
            self._navigate_tab_to_url(tab, "steed:config")
            return
        if settings_address(url_text):
            # about:preferences and the like: Settings, its search ready.
            self._navigate_tab_to_url(tab, "steed:settings")
            if self.settings_dialog is not None:
                self.settings_dialog.open_section("general", intent="search")
            return
        if extensions_address(url_text):
            # steed:extensions (chrome://extensions…): Manage Extensions; the
            # tab stays where it was (typed, it was ERR_FAILED: round 10).
            self.address_bar.set_url(display_url(tab.url()))
            self._open_extensions()
            return
        tab.workspace_exit_token = None
        self._take_back_tab(tab)
        workspace = workspace_name(url_text)
        section = workspace_section(url_text)
        if section:
            # steed:layout: Style, at its Layout section.
            self._navigate_tab_to_url(tab, "steed:" + workspace)
            if self.tabs:
                self._show_section(self.tabs[self.current_tab_index], section)
            return
        if workspace and workspace != "agents":
            existing = next(
                (t for t in self.tabs if t.workspace_name == workspace), None
            )
            if existing is not None:
                self._switch_tab(self.tabs.index(existing))
                return
            home = self._settings_tab() if workspace == "settings" else None
            if home is not None and home is not tab:
                # Settings keeps its one tab: typed elsewhere, it shows there.
                self._switch_tab(self.tabs.index(home))
                self._show_workspace_in(home, workspace)
                self._focus_tab_content(home, field=True)
                return
        if workspace:
            if workspace == "agents":
                if self.agent_tab in self.tabs:
                    self._switch_tab(self.tabs.index(self.agent_tab))
                    return
                self._leave_steed_page(tab, ahead=False)
                steed_history.forget_ahead(tab)
                self.navigation.navigate(tab, QUrl("about:blank"))
                self._embed_agent_sidebar(tab)
            elif tab.workspace_name:
                # From one of Steed's pages to another: Back returns to it.
                self._show_workspace_in(tab, workspace)
            else:
                if getattr(tab, "agent_panel", False):
                    self._return_agent_sidebar(tab)
                tab.workspace_back = tab.workspace_forward = []
                self._detach_workspace(tab)
                steed_history.forget_ahead(tab)
                self.navigation.navigate(tab, QUrl("about:blank"))
                self._embed_workspace(tab, workspace)
            self._schedule_tab_save()
            return
        # Back from the website returns to the Steed page it replaced.
        self._leave_steed_page(tab, ahead=False)
        steed_history.forget_ahead(tab)
        self._settings_maybe_unused()
        if getattr(tab, "agent_panel", False):
            self._return_agent_sidebar(tab)
        target = self._text_to_qurl(url_text)
        # A keyword search ("w steed"): its page is looked at once it loads,
        # and a bar offers the web if it found nothing (browser/navigation/keyword_bar.py).
        tab.keyword_search = self._keyword_search(url_text, target)
        self.navigation.navigate(tab, target)
        self._update_page_actions()
        self._update_zoom()

    def _keyword_search(self, url_text, target):
        """(the keyword's site name, the words searched) when url_text is a
        keyword search of a site, not of the web itself ("g", "ddg")."""
        from browser.navigation import search_keywords

        matched = search_keywords.match(url_text, self.config)
        if matched is None:
            return None
        host = target.host().lower().removeprefix("www.")
        engine = QUrl(self.config.get("search_engine", DEFAULT_SEARCH_ENGINE)).host()
        if host == engine.lower().removeprefix("www.") or any(
            host.startswith(key + ".") for key in SEARCH_NAMES
        ):
            return None
        return matched[1], matched[2]

    def _text_to_qurl(self, url_text: str) -> QUrl:
        from browser.navigation import search_keywords

        keyword = search_keywords.search_url(url_text, self.config)
        if keyword is not None:
            return QUrl(keyword)
        search = self.config.get("search_engine", DEFAULT_SEARCH_ENGINE)
        return self.navigation.address_url(url_text, search)

    def _go_back(self):
        if self.tabs:
            self._take_back_current_tab()
            tab = self.tabs[self.current_tab_index]
            tab.workspace_exit_token = None
            if self._step_workspace(tab, back=True):
                self._update_history_buttons()
                return
            self._step_history(tab, -1)

    def _go_forward(self):
        if self.tabs:
            self._take_back_current_tab()
            tab = self.tabs[self.current_tab_index]
            tab.workspace_exit_token = None
            if self._step_workspace(tab, back=False):
                self._update_history_buttons()
                return
            self._step_history(tab, 1)

    def _step_history(self, tab, direction):
        """Back (-1) or Forward (1) in tab's own history: to the page there,
        or to the Steed page shown there (never the empty page under it);
        past an empty page with nothing to show. Nowhere to go: nothing
        happens (a Steed page opened in a new tab, as in Chrome)."""
        target = self._history_step(tab, direction)
        if target is None:
            self._update_history_buttons()
            return
        from browser.engine import page_sleep

        # Back from a Steed page whose empty page is still loading (History
        # opened over New Tab, then Back at once): it lands after this, and
        # would leave the tab on it. While each Steed page had an engine
        # profile of its own, deleting it (in _leave_steed_page) ran the
        # engine's ready work, which landed the empty page first by chance.
        arriving = (
            steed_history.arriving(tab)
            and page_sleep.waiting_place(tab) is None
            and steed_history.empty(tab.page().url())
        )
        self._leave_steed_page(tab)
        if getattr(tab, "agent_panel", False):
            self._return_agent_sidebar(tab)
        history = tab.history()
        shown = steed_history.at(tab, target)
        if arriving:
            # Back goes once the empty page has landed.
            page_sleep.after_arriving(tab, lambda: self._send_step(tab, target), target)
        elif target == history.currentItemIndex():
            # Back and then Forward before the Back had gone (it waited for
            # the empty page, below): the tab is still where it leads.
            page_sleep.drop_step(tab)
        elif page_sleep.landing(tab):
            # The step before is still landing (Back to a Steed page: its
            # empty page commits too soon to be stopped): this one goes once
            # it has. Sent at once, the engine let the Back land after it,
            # leaving the tab on the empty page under the Steed page it had
            # left (round 18).
            page_sleep.after_landing(tab, lambda: self._send_step(tab, target), target)
        elif shown is None and tab.waking:
            # Into a website from a Steed page whose empty page had gone:
            # once that page has loaded again (about 20 ms). Sent at once,
            # Qt 6.11 often reported the step as finishing with the empty
            # page, never the website, so nothing that runs once a page has
            # loaded ran for it (page_sleep.keep_under). Back and Forward
            # meanwhile count from where this one goes (waiting_place).
            page_sleep.when_awake(
                tab, lambda: history.goToItem(history.itemAt(target)), target
            )
        else:
            # A Steed page kept there goes at once, through an empty page
            # coming back too.
            page_sleep.not_waiting(tab)
            self._send_step(tab, target)
        if shown is not None:
            # The Steed page kept there, at once: never the empty page.
            self._show_place(tab, shown)
            self._focus_tab_content(tab, field=True)
        self._update_page_actions()
        self._update_zoom()
        self._update_history_buttons()

    def _send_step(self, tab, target):
        """Send tab to the place target in its Back and Forward, minding it
        until it lands (page_sleep.landing)."""
        from browser.engine import page_sleep

        if sip.isdeleted(tab) or tab not in self.tabs:
            return
        history = tab.history()
        if 0 <= target < history.count():
            history.goToItem(history.itemAt(target))
            page_sleep.step_sent(tab, target)

    def _history_step(self, tab, direction):
        """Where Back (-1) or Forward (1) leads in tab's own history (an
        index), or None (steed_history.step)."""
        from browser.engine import page_sleep

        return steed_history.step(
            tab,
            direction,
            lambda shown: self._can_show_place(tab, shown),
            start=page_sleep.waiting_place(tab),
        )

    def _steed_section(self, tab):
        """The part of the Steed page in tab it is at (Settings' section,
        Style's), or None."""
        if tab.workspace_name == "settings" and self.settings_dialog is not None:
            return getattr(self.settings_dialog, "_section", None)
        if tab.workspace_name == "style":
            return getattr(tab.workspace_controller, "section", None)
        return None

    def _leave_steed_page(self, tab, ahead=True):
        """tab leaves its Steed page for its own page (a website, Back or
        Forward): the empty page under it keeps the Steed page, for Back or
        Forward to show again. ahead: the pages it led to in place stay
        ahead of it (Back from it), else they go (a new page)."""
        if tab.workspace_name:
            steed_history.remember(
                tab,
                steed_history.Shown(
                    tab.workspace_name,
                    tuple(getattr(tab, "workspace_back", ())),
                    tuple(getattr(tab, "workspace_forward", ())) if ahead else (),
                ),
            )
        tab.workspace_back = tab.workspace_forward = []
        self._detach_workspace(tab)

    def _steed_kept(self, tab):
        """What a closed tab keeps of its Steed pages, for Reopen Closed Tab
        to show them as they were: where each was (Settings' section, Style's),
        the pages shown in place before and after the one it showed, and
        those it left at places in its Back and Forward."""
        sections = dict(tab.steed_sections)
        section = self._steed_section(tab)
        if section:
            sections[tab.workspace_name] = section
        return {
            "sections": sections,
            "back": list(getattr(tab, "workspace_back", ())),
            "forward": list(getattr(tab, "workspace_forward", ())),
            "places": dict(tab.steed_places),
        }

    def _steed_restored(self, tab, kept):
        """A reopened tab's Steed pages as they were (_steed_kept): Settings
        at the section it was on (it came back at General: power, round 12),
        Style at its own, with their way Back and Forward."""
        tab.steed_places = dict(kept.get("places", {}))
        tab.steed_sections.update(kept.get("sections", {}))
        if not tab.workspace_name:
            return
        tab.workspace_back = self._steps_here(tab, kept.get("back", ()))
        tab.workspace_forward = self._steps_here(tab, kept.get("forward", ()))
        self._show_section(tab, tab.steed_sections.get(tab.workspace_name))
        self._update_history_buttons()

    def _steps_here(self, tab, names):
        """Steed's pages to step through in place in tab: Settings only when
        no other tab has it (Settings keeps its one tab)."""
        elsewhere = self._settings_tab() not in (None, tab)
        return [name for name in names if not (elsewhere and name == "settings")]

    def _can_show_place(self, tab, shown):
        """Whether the Steed page kept at a place in tab can show there now:
        Settings keeps its one tab."""
        return shown.name != "settings" or self._settings_tab() in (None, tab)

    def _show_place(self, tab, shown):
        """Back or Forward came to a place where tab showed a Steed page: it
        shows again as it was (Settings at its section), with its own Back
        and Forward."""
        tab.workspace_back = self._steps_here(tab, shown.back)
        tab.workspace_forward = self._steps_here(tab, shown.forward)
        self._embed_workspace(tab, shown.name)
        self._schedule_tab_save()

    def _reload(self):
        if self.tabs:
            self._take_back_current_tab()
            tab = self.tabs[self.current_tab_index]
            if tab.workspace_name:
                host = tab.workspace_controller
                if getattr(getattr(host, "source", None), "page_unavailable", False):
                    name = tab.workspace_name
                    self._detach_workspace(tab, keep_page=False)
                    self._embed_workspace(tab, name)
                else:
                    host.surface.reload()
            else:
                self.navigation.action(tab, "reload")

    def _refresh_address_history(self):
        self.address_bar.set_history(self.history.entries())
        self._refresh_address_sources()

    def _refresh_address_sources(self):
        """Bookmarks (in incognito, those it shows and saves to) and the search
        engine's name for address suggestions and the star."""
        source = self._bookmarks_profile()
        try:
            state = self.profile_manager.registry.start_pages.state(source)
            bookmarks = [(b["title"], b["url"]) for b in state.get("bookmarks", [])]
        except (OSError, ValueError, KeyError, TypeError):
            bookmarks = []
        self.address_bar.set_bookmarks(bookmarks)
        self.address_bar.set_search_name(search_engine_name(self.config))
        # Typed text goes to the search engine only when allowed, never from
        # incognito.
        from browser.navigation import search_keywords

        self.address_bar.keyword_source = lambda text: search_keywords.match(
            text, self.config
        )
        self.address_bar.address_input.autocomplete = bool(
            self.config.get("address_autocomplete", True)
        )
        self.address_bar.set_search_suggestions(
            self.config.get("search_engine", DEFAULT_SEARCH_ENGINE),
            bool(self.config.get("search_suggestions", True))
            and not self.profile_manager.is_private(),
        )

    def _suggestion_tabs(self):
        """Open tabs of this profile in every window: (title, url, key)."""
        rows = []
        for window in [self, *self._same_profile_windows()]:
            for tab in window.tabs:
                if getattr(tab, "agent_panel", False):
                    continue
                rows.append(
                    (
                        tab.title(),
                        window._tab_url(tab),
                        window.browser_window_id + ":" + tab.tab_id,
                    )
                )
        return rows

    def _switch_to_tab_key(self, key):
        window_id, _, tab_id = key.partition(":")
        for window in [self, *self._same_profile_windows()]:
            if window.browser_window_id != window_id:
                continue
            for index, tab in enumerate(window.tabs):
                if tab.tab_id == tab_id:
                    window._switch_tab(index)
                    window.raise_()
                    window.activateWindow()
                    window._focus_tab_content(tab)
                    return

    def _clear_browsing_history(self):
        # Its own step is where it turns red (History's Clear history… is
        # neutral: design review), with Cancel first.
        if QMessageBox.confirm(
            self,
            "Clear browsing history",
            "Clear browsing history and address suggestions for this profile?",
            "Clear history",
        ):
            self.history.clear()

    def _go_home(self):
        home = self.config.get("home_page", NEW_TAB) or NEW_TAB
        self._navigate_to_url(home)

    def _tab_crashed(self, tab, status, code):
        """A page process ended: say so over the tab, and log it."""
        from browser.navigation import crash_log
        from browser.navigation.crash_panel import CrashPanel

        reason = webengine.crash_reason(status)
        if (
            reason == "normal"
            or self._closing
            or sip.isdeleted(tab)
            or tab not in self.tabs
        ):
            return  # A normal end (the page closed): nothing went wrong.
        private = self.profile_manager.is_private()
        crash_log.record(
            self.config.config_dir,
            ("incognito" if self.profile_manager.is_search_profile() else "private")
            if private
            else tab.url().host(),
            reason,
            code,
        )
        if tab.crash_panel is None:
            tab.crash_panel = CrashPanel(self, tab, reason)
            tab.crash_panel.show()
            tab.crash_panel.raise_()
        self.status_bar.showMessage("A tab crashed; Reload brings it back.", 8000)

    def _load_failed(self, tab, url, code, name="", error_page=False):
        """A page that didn't load: Steed's own error page in place of the
        engine's (_show_error_page). A site that turned Steed away (Akamai's
        reset or Access Denied page): say so over the tab, with the page a
        click away in another browser, rather than leave a bare error."""
        if self._closing or sip.isdeleted(tab) or tab not in self.tabs:
            return
        if error_page and code not in (webengine.ABORTED, webengine.HTTP2_RESET):
            self._show_error_page(tab, url, code, name)
        if code < 0 and code != webengine.ABORTED:
            # The engine's error page shows: the address bar says so.
            tab.load_error = True
            if tab is self._current_browser_tab() and not tab.workspace_name:
                self.address_bar.set_failed(True)
        if code > 0:
            # The site answered with a page of its own (a 403 or 503 with its
            # check, as Cloudflare's "Just a moment…"): that page shows, as in
            # Chrome, and loading it is not an error to report.
            tab.site_answered = True
            if (
                tab is self._current_browser_tab()
                and self.status_bar.currentMessage() == "Error loading page"
            ):
                self.status_bar.showMessage("Ready")
        if code == webengine.HTTP2_RESET:
            self._site_refused(tab, url)
        elif code == 403:
            webengine.run_script(
                tab.page(),
                webengine.ACCESS_DENIED,
                lambda denied: denied is True and self._site_refused(tab, url),
                world=webengine.STEED_WORLD,
            )

    def _show_error_page(self, tab, url, code, name):
        """Steed's page in place of the engine's for a page that didn't load
        (browser/navigation/error_page.py): what happened, Try again, Search for it, Ask
        agent, a site you know a typo away, an archived copy, and the
        error's code under Details."""
        from browser.config import agent_features
        from browser.look.lumen import level
        from browser.navigation import error_page

        manager = self.profile_manager
        profile = manager.current_profile_name
        addresses = [entry.url for entry in self.history.entries()[:2000]]
        addresses += [
            bookmark.get("url", "")
            for bookmark in manager.registry.start_pages.state(profile)["bookmarks"]
        ]
        page = error_page.describe(
            url,
            code,
            name,
            known=error_page.known_hosts(addresses)[:500],
            agents=not is_private(profile) and agent_features(self.config),
            back=tab.history().canGoBack(),
        )
        token = secrets.token_hex(16)
        tab.error_page = {**page, "token": token, "url": QUrl(url)}
        style = manager.registry.page_style
        dark = style.dark(profile)
        webengine.run_script(
            tab.page(),
            error_page.script(
                page,
                token,
                dark=dark,
                css=style.css(profile, dark=dark),
                effects=level(self.config),
            ),
            world=webengine.STEED_WORLD,
        )

    def _error_page_action(self, tab, message):
        """A button on Steed's error page: Steed decides where it leads."""
        from browser.navigation import error_page

        found = error_page.parse(message)
        shown = getattr(tab, "error_page", None)
        if found is None or not shown or self._closing or tab not in self.tabs:
            return
        token, action = found
        if not secrets.compare_digest(token, shown["token"]):
            return
        url = shown["url"]
        offered = {key for key, _label in shown["actions"]}
        target = None
        if action == "retry":
            tab.reload()
        elif action == "back" and action in offered:
            self._step_history(tab, -1)
        elif action == "search" and action in offered:
            engine = self.config.get("search_engine", DEFAULT_SEARCH_ENGINE)
            target = error_page.search_url(engine, url)
        elif action == "ask" and action in offered:
            self.agent_message(error_page.ask_text(url, shown["code"]))
        elif action == "suggestion" and shown["suggestion"]:
            target = error_page.with_host(url, shown["suggestion"])
        elif action == "archive" and shown["archive"]:
            target = error_page.archive_url(url)
        if target is not None:
            self.navigation.navigate(tab, target)

    def _cover_errors(self, tab):
        """Keep the engine's own error page from showing in tab before
        Steed's (browser/navigation/error_page.cover), in the page's colour as it is now."""
        from browser.navigation import error_page

        style = self.profile_manager.registry.page_style
        profile = self.profile_manager.current_profile_name
        dark = style.dark(profile)
        colors = {**style.base_palette(profile, dark), **style.own_colors(profile)}
        background = colors.get("bg", "#151b25" if dark else "#f5f7fb")
        if getattr(tab, "error_cover", None) != background:
            tab.error_cover = background
            error_page.cover(tab.page(), background)

    def _site_refused(self, tab, url):
        from browser.navigation.crash_panel import RefusedPanel

        if (
            self._closing
            or sip.isdeleted(tab)
            or tab not in self.tabs
            or tab.url().host() != url.host()
            or tab.crash_panel is not None
        ):
            return
        tab.crash_panel = RefusedPanel(self, tab, url)
        tab.crash_panel.show()
        tab.crash_panel.raise_()

    def _clear_crash_panel(self, tab):
        if getattr(tab, "crash_panel", None) is not None:
            tab.crash_panel.deleteLater()
            tab.crash_panel = None

    def _open_crash_log(self):
        from browser.navigation.crash_panel import CrashLogDialog

        dialog = CrashLogDialog(self.config.config_dir, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)
