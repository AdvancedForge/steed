"""A tab of the window (BrowserTab) and its page (BrowserPage), with the
helpers they use, and the window's two menu-item helpers (yours, placeholder)."""

from time import monotonic
from uuid import uuid4

from PyQt6 import sip
from PyQt6.QtCore import QEvent, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QWidget

from browser import webengine
from browser.i18n import tr
from browser.newtab.start_pages import action_page, workspace_name
from browser.webengine import (
    SiteCompatibilityInterceptor,
    configure_web_settings,
    google_login_user_agent,
)


class BrowserPage(webengine.Page):
    """Keep page console output out of the application's own logs.

    Page-controlled text must not reach the terminal log: a site could inject
    newlines or escape sequences and forge log entries. Messages are dropped;
    the browser is not a debugging tool for remote pages.
    """

    def __init__(self, profile, parent=None, config=None):
        super().__init__(profile, parent)
        self.config = config
        self.site_compatibility = SiteCompatibilityInterceptor(config, self)
        webengine.set_request_filter(self, self.site_compatibility)

    def cookie_banner_settings(self):
        from browser.privacy.cookie_banners import mode_for

        return mode_for(self.config), self.config

    def cookie_banner_answered(self, done):
        from browser.privacy.cookie_banners import said

        tab = self.parent()
        window = getattr(tab, "browser_window", None)
        if window is None or window._closing or tab not in window.tabs:
            return
        note = said(done)
        if tab is not window.tabs[window.current_tab_index] or not note:
            return
        if done.get("answer") == "unanswered":
            # Once a site in this window, not again on each of its pages.
            noted = window.__dict__.setdefault("_banner_left_open", set())
            if tab.url().host() in noted:
                return
            noted.add(tab.url().host())
        window.status_bar.showMessage(note, 3000)

    def console_message(self, level, message, line, source):
        """Steed's own messages from scripts it runs in pages go to Steed."""
        if not message.startswith("\x01steed"):
            super().console_message(level, message, line, source)
            return
        from browser.extensions.extension_bridge import WORLD_PREFIX
        from browser.passwords.passkeys import PASSKEY_PREFIX

        tab = self.parent()
        window = getattr(tab, "browser_window", None)
        from browser.navigation.error_page import PREFIX as ERROR_PREFIX

        if window is not None and message.startswith(ERROR_PREFIX):
            # A button on Steed's page for a failed load (browser/navigation/error_page.py).
            QTimer.singleShot(0, lambda: window._error_page_action(tab, message))
            return
        if window is not None and message.startswith(WORLD_PREFIX):
            window.profile_manager.registry.extensions.bridges.from_world(tab, message)
            return
        if window is not None and message.startswith(PASSKEY_PREFIX):
            window.profile_manager.registry.passkeys.request(tab, message)
            return
        from browser.privacy.privacy import STORAGE_PREFIX

        if window is not None and message.startswith(STORAGE_PREFIX):
            QTimer.singleShot(0, lambda: window._storage_access_asked(tab, message))
            return
        from browser.dictation.web_speech import PREFIX as SPEECH_PREFIX

        if window is not None and message.startswith(SPEECH_PREFIX):
            window.web_speech.request(tab, message)
            return
        from browser.reading.margin_notes import PREFIX as NOTE_PREFIX

        if window is not None and message.startswith(NOTE_PREFIX):
            # A margin note's button (browser/reading/margin_notes.py).
            QTimer.singleShot(0, lambda: window.margin_notes.received(tab, message))
            return
        from browser.navigation.link_hints import PREFIX as HINTS_PREFIX
        from browser.navigation.link_hints import parse as hinted

        if window is not None and message.startswith(HINTS_PREFIX):
            url = hinted(message)
            if url:
                QTimer.singleShot(0, lambda: window.open_in_background(tab, url))

    def navigation_allowed(self, url, kind, is_main_frame):
        window = getattr(self.parent(), "browser_window", None)
        if (
            window is not None
            and window.app_url
            and is_main_frame
            and kind == "link"
            and url.scheme() in ("http", "https")
        ):
            from browser.desktop.site_apps import site_key

            home = site_key(QUrl(window.app_url))
            here = site_key(url)
            if here != home and not here.endswith("." + home):
                QTimer.singleShot(
                    0, lambda: window.regular_window()._new_tab(url=url.toString())
                )
                return False
        # Dangerous sites (browser.privacy.safe_browsing): a warning instead.
        if window is not None and url.scheme() == "steed" and url.host() == "safety":
            tab = self.parent()
            QTimer.singleShot(0, lambda: window._safety_action(tab, url))
            return False
        if window is not None and url.scheme() in ("http", "https"):
            danger = window.profile_manager.registry.safe_browsing.check(url)
            if danger in ("phishing", "malware"):
                if is_main_frame:
                    tab = self.parent()
                    QTimer.singleShot(
                        0, lambda: window._show_safety_warning(tab, url, danger)
                    )
                return False
        if (
            is_main_frame
            and window is not None
            and kind in ("link", "typed")
            and url.scheme() in ("http", "https")
            and window.follow_site_rule(self.parent(), url)
        ):
            return False
        if (
            is_main_frame
            and window is not None
            and kind in ("link", "typed")
            and url.scheme() in ("http", "https")
        ):
            from browser.profiles import container_tabs

            # A site that always opens in a container (browser/profiles/containers.py).
            if container_tabs.follow_rule(window, self.parent(), url):
                return False
        if (
            is_main_frame
            and kind == "link"
            and webengine.is_local(self.url())
            and url.scheme() in ("http", "https")
        ):
            # A local page may not reach the web, and the engine counts a
            # download its link starts as reaching it, so such a link would do
            # nothing. Open it the way a typed address opens instead.
            tab = self.parent()
            QTimer.singleShot(0, lambda: sip.isdeleted(tab) or tab.setUrl(url))
            return False
        if is_main_frame:
            window = getattr(self.parent(), "browser_window", None)
            if window is not None:
                # Before the new document loads, so its settings apply to it.
                window._apply_site_settings(self, url)
            assistant = getattr(window, "password_assistant", None)
            if assistant is not None:
                # Collect a login its form is submitting before the page goes.
                assistant.navigating(self.parent())
        if is_main_frame and workspace_name(url.toString()):
            tab = self.parent()
            window = getattr(tab, "browser_window", None)
            if (
                window is not None
                and kind == "link"
                and (
                    (
                        action_page(self.url()) is not None
                        and not window.profile_manager.registry.start_pages.state(
                            window.profile_manager.current_profile_name
                        )[
                            "html"
                            if action_page(self.url()) == "newtab"
                            else "welcome_html"
                        ]
                    )
                    # Steed's own page for a steed: name that isn't one.
                    or window._missing_steed_page(self.url())
                )
            ):
                # The engine reports the link's stopped load as failed: the
                # Steed page taking the tab's place is no load error (design
                # review: "Error loading page" over Style, nothing broken).
                tab.quiet_stop = True
                QTimer.singleShot(
                    0, lambda: window._navigate_tab_to_url(tab, url.toString())
                )
            return False
        if url.scheme() == "steed" and url.host() == "action":
            tab = self.parent()
            window = getattr(tab, "browser_window", None)
            if (
                window is not None
                and is_main_frame
                and action_page(self.url()) is not None
                and kind in ("link", "form")
                and not window.profile_manager.registry.start_pages.state(
                    window.profile_manager.current_profile_name
                )["html" if action_page(self.url()) == "newtab" else "welcome_html"]
            ):
                QTimer.singleShot(0, lambda: window._start_page_action(tab, url))
            if is_main_frame:
                # Steed handles the link; the page stays. Its stopped load is
                # not an error.
                tab.quiet_stop = True
            return False
        compatibility = self.site_compatibility
        if (
            compatibility.enabled
            and is_main_frame
            and kind == "redirect"
            and compatibility.last_main_method == b"GET"
            and (
                google_login_user_agent(url) is not None
                or google_login_user_agent(compatibility.last_main_url) is not None
            )
        ):
            # Qt can retain the previous host's UA or revert to the profile UA
            # on redirects. Start a fresh GET so the target's header is applied.
            # Never replay a POST: doing so would lose its body or duplicate it.
            def follow_redirect():
                if not sip.isdeleted(self):
                    self.setUrl(url)

            QTimer.singleShot(0, follow_redirect)
            return False
        if is_main_frame and kind == "redirect" and url.scheme() in ("http", "https"):
            if _load_redirect_afresh(self, url):
                return False
            # The request filter leaves this one as it is (see there).
            compatibility.following = QUrl(url)
        tab = self.parent()
        if is_main_frame and getattr(tab, "load_settled", False):
            # The engine says nothing of a new load while the last one never
            # finished: Steed shows it loading until it settles in turn.
            window = getattr(tab, "browser_window", None)
            if window is not None:
                QTimer.singleShot(0, lambda: window._unsettle_load(tab))
        return True


def _load_redirect_afresh(page, url) -> bool:
    """A site redirecting to an address Steed or an extension's rule would
    change (tracking removed, HTTPS first, an extension's redirect) loads that
    address afresh, which the request filters then change as for any page. Qt
    WebEngine fails a redirect whose address a filter changes (ERR_FAILED,
    after the request went out unchanged anyway). Only after a GET, so no form
    is sent twice or lost."""
    from browser.extensions import extension_rules
    from browser.privacy import privacy

    compatibility = page.site_compatibility
    if compatibility.last_main_method != b"GET":
        return False
    asked = url.toString()
    target = privacy.navigation(asked, compatibility.config)
    if target != asked:
        # Never round and round: the fresh load must end where it settles.
        if privacy.navigation(target, compatibility.config) != target:
            return False
    else:
        # An extension's rule (the profile's filter applies them first).
        profile = page.profile()
        target = extension_rules.navigation_target(profile, url)
        if (
            target is None
            or extension_rules.navigation_target(profile, QUrl(target)) is not None
        ):
            return False
    # Not a failed HTTPS upgrade of the page that redirected.
    compatibility.upgraded = None
    QTimer.singleShot(0, lambda: sip.isdeleted(page) or page.setUrl(QUrl(asked)))
    return True


def yours(action):
    """Mark a menu item as something of yours (a profile, an extension, a
    skill's name): its label is never translated."""
    action.setProperty("steed_user_text", True)
    return action


def placeholder(menu, text):
    """A greyed line saying a menu is empty: not a command (shortcuts and the
    command palette leave it out). text in the language Steed is shown in."""
    action = menu.addAction(text)
    action.setEnabled(False)
    action.setProperty("placeholder", True)
    return action


# Site icons each profile has seen, by icon address (BrowserTab.seen_icon);
# kept in memory, at most this many per profile.
SEEN_ICONS = 300


def _seen_icons(profile) -> dict:
    seen = getattr(profile, "steed_seen_icons", None)
    if seen is None:
        seen = profile.steed_seen_icons = {}
    return seen


class BrowserTab(webengine.View):
    """Represents a single browser tab."""

    # The empty page under one of Steed's own pages, let go while that page is
    # shown (browser/engine/page_sleep.release_under): never seen, it kept a view's drawing
    # and a page process of its own.
    page_released = False
    # Its empty page is loading again before the tab goes where it was sent
    # (browser/engine/page_sleep.keep_under); where it was sent waits (after_waking),
    # and a Back or Forward waiting so, the place it goes to (waiting_place).
    waking = False
    after_waking = None
    waiting_place = None

    def setUrl(self, url):
        # Whatever it loads replaces what it was waiting to load (a
        # container's tab waiting for its copies of extensions: load_pending).
        self.pending_url = None
        if self.waking:
            from browser.engine import page_sleep

            page_sleep.when_awake(self, lambda: webengine.View.setUrl(self, url))
            return
        super().setUrl(url)

    def load(self, *request):
        if self.waking:
            from browser.engine import page_sleep

            page_sleep.when_awake(self, lambda: webengine.View.load(self, *request))
            return
        super().load(*request)

    def showEvent(self, event):
        if self.page_released:
            # Shown, the engine would load the empty page again: it stays gone.
            QWidget.showEvent(self, event)
            return
        super().showEvent(event)

    def __init__(
        self, profile, parent=None, window=None, initial_qurl: QUrl | None = None
    ):
        super().__init__(parent)
        self.profile = profile
        self.browser_window = window
        self.group = None
        self.group_id = None
        self.pinned = False
        # The container it is in (browser/profiles/containers.py), "" for none: its
        # profile is then the container's engine profile.
        self.container = ""
        self.native_panel = None
        self.reader_panel = None
        # Laid over the page: it crashed, or its site refused Steed.
        self.crash_panel = None
        # The page as last seen (JPEG), and the cover showing it while an
        # unloaded tab loads again.
        self.last_frame = None
        self.wake_cover = None
        self.workspace_name = None
        self.workspace_controller = None
        # The Steed pages left at places in its Back and Forward, by index
        # (browser/navigation/steed_history.py), and where each of its Steed pages was
        # (Settings' section), for Back to find it there.
        self.steed_places = {}
        self.steed_sections = {}
        self.load_progress = 100
        self.is_loading = False
        # Still loading, but its page is there (see _settle_load).
        self.load_settled = False
        self.load_succeeded = None
        # When you last had it in front of you (opening counts).
        self.last_active = monotonic()
        self.tab_id = uuid4().hex
        # A restored tab not loaded yet: its address and title until selected
        # (or, in a container, until its copies of extensions have loaded).
        self.pending_url = None
        self.pending_title = ""
        self._waiting_for_copies = False
        self.pending_scroll = None
        # And its Back and Forward pages, when it was kept with them (a
        # window switched to another profile and back): webengine history
        # bytes, as TabMenuPart._saved_history gives them.
        self.pending_history = b""
        # Its address while those load (the engine has none until then).
        self.restoring_url = None
        # Runtime references must stay distinct when windows restore saved IDs.
        self.agent_tab_id = uuid4().hex
        page = BrowserPage(
            profile, self, config=window.config if window is not None else None
        )
        self.setPage(page)
        # The site icon last shown, for when the page is unloaded (see icon()),
        # and the site it is of.
        self._known_icon = QIcon()
        self._known_icon_host = ""
        self._engine_icon = True  # False once the page has been unloaded.
        self._icon_url = ""  # Where the page's icon comes from.
        self.iconUrlChanged.connect(self._icon_url_changed)
        self.iconChanged.connect(self._remember_icon)
        webengine.on_tab_state(page, self._tab_state_changed)
        settings = self.settings()
        configure_web_settings(settings)
        # Local pages must not be able to read remote content. Nothing in the
        # browser needs it: the bundled codec fixture is self-contained.
        webengine.set_options(
            settings,
            insecure_content=False,
            local_files_reach_web=False,
            screen_capture=True,
            dark_pages=bool(window is not None and window.config.get("dark_pages")),
        )
        # A page's own Print button (window.print()).
        self.printRequested.connect(
            lambda: (
                self.browser_window is not None and self.browser_window.print_page(self)
            )
        )

        if initial_qurl is not None and initial_qurl.isValid():
            self.setUrl(initial_qurl)

    def url(self) -> QUrl:
        # Steed's own pages (History, Settings…) and the agents panel are
        # drawn over an empty view: their steed: address, not "about:blank",
        # wherever a tab's address is shown or passed on.
        if getattr(self, "agent_panel", False):
            return QUrl("steed:agents")
        if getattr(self, "workspace_name", None):
            return QUrl("steed:" + self.workspace_name)
        if self.pending_url is not None:
            return self.pending_url
        shown = super().url()
        if shown.isEmpty() and self.restoring_url is not None:
            return self.restoring_url
        return shown

    def title(self) -> str:
        # Steed's own pages (Passwords, Settings…) are drawn over an empty
        # view: their name, not "about:blank".
        agent_page = getattr(self, "agent_page", None)
        if agent_page is not None and not sip.isdeleted(agent_page):
            # An agent's page (browser/agents/chat/agent_pages).
            return agent_page.page_title()
        if getattr(self, "workspace_name", None):
            from browser.surfaces.management_pages import page_title

            return page_title(self.workspace_name)
        return self.pending_title if self.pending_url is not None else super().title()

    def load_pending(self) -> bool:
        """Load a lazily restored tab; True when it was waiting. One kept
        with its Back and Forward shows its page with them again. A tab whose
        engine profile is still loading copies of extensions (just made: a
        container's, or a profile's that brings in extensions from your other
        profiles) loads once they have, so their content scripts apply to its
        first page (browser/extensions/extension_copies.py); Steed's own pages
        and those with none loading don't wait."""
        if self.pending_url is None:
            return False
        if self._waiting_for_copies:
            return True
        from browser.extensions import extension_copies

        if extension_copies.reaches(self.pending_url) and extension_copies.when_loaded(
            self.page().profile(), self._copies_ready
        ):
            self._waiting_for_copies = True
            return True
        url, self.pending_url = self.pending_url, None
        pages, self.pending_history = self.pending_history, b""
        if pages and self.browser_window is not None:
            self.restoring_url = url
            self.browser_window._load_history(self, pages)
        else:
            self.setUrl(url)
        return True

    def _copies_ready(self):
        if sip.isdeleted(self):
            return
        self._waiting_for_copies = False
        window = self.browser_window
        if window is not None and self in getattr(window, "tabs", ()):
            self.load_pending()  # Unless it went elsewhere meanwhile.

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        # The engine's items in Chrome's words and Steed's language, found by
        # what they do (webengine.MENU_NAMES), before anything copies them.
        webengine.name_menu_items(menu, self.page())
        native = webengine.menu_action(self.page(), "inspect_element")
        if native in menu.actions():
            menu.removeAction(native)
        if self.browser_window is not None and webengine.is_local(self.url()):
            self.browser_window._local_download_actions(
                menu, self.page(), self.lastContextMenuRequest()
            )
        if self.browser_window is not None and not self.workspace_name:
            # The browser's usual items first, as in Chrome (Back… Print…,
            # Copy, Search for "…"); the agent's under one Ask Agent ▸.
            self.browser_window._chrome_menu_items(
                menu, self, self.lastContextMenuRequest()
            )
            self.browser_window._add_search_item(
                menu, self, self.lastContextMenuRequest()
            )
            self.browser_window._add_ask_agent_item(
                menu, self, self.lastContextMenuRequest()
            )
            self.browser_window._add_extension_menu_items(
                menu, self, self.lastContextMenuRequest()
            )
            # Next to View Page Source, as in Chrome.
            last = menu.actions()[-1] if menu.actions() else None
            if last is None or last is not webengine.menu_action(
                self.page(), "view_source"
            ):
                menu.addSeparator()
            menu.addAction(tr("Inspect")).triggered.connect(
                lambda: self.browser_window._inspect_page_element(self)
            )
        # Spelling suggestions, at the very top.
        request = self.lastContextMenuRequest()
        if request is not None and request.misspelledWord():
            first = menu.actions()[0] if menu.actions() else None
            suggestions = request.spellCheckerSuggestions()[:6]
            for word in suggestions:
                fix = QAction(word, menu)
                fix.triggered.connect(
                    lambda _=False, w=word: self.page().replaceMisspelledWord(w)
                )
                menu.insertAction(first, fix)
            if not suggestions:
                none = QAction(tr("No spelling suggestions"), menu)
                none.setEnabled(False)
                menu.insertAction(first, none)
            menu.insertSeparator(first)
        if self.browser_window is not None:
            self.browser_window._show_html_menu(menu, event.globalPos(), context=True)
        else:
            menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            menu.popup(event.globalPos())

    def _icon_url_changed(self, url):
        self._icon_url = url.toString()

    def _remember_icon(self, icon):
        if not icon.isNull():
            self._known_icon = QIcon(icon)
            self._known_icon_host = self.url().host()
            if self._icon_url:
                seen = _seen_icons(self.profile)
                seen.pop(self._icon_url, None)
                seen[self._icon_url] = QIcon(icon)
                while len(seen) > SEEN_ICONS:
                    del seen[next(iter(seen))]

    def seen_icon(self):
        """The icon this profile last saw at the page's icon address. Pages
        brought back with their Back and Forward (Reopen Closed Tab,
        Duplicate) name their icon, but the engine never fetches it (Qt
        6.11): without this, going back showed a blank globe."""
        if not self._icon_url:
            return QIcon()
        return QIcon(_seen_icons(self.profile).get(self._icon_url, QIcon()))

    def _tab_state_changed(self, state):
        if state == webengine.UNLOADED:
            self._engine_icon = False

    def lifecycle(self):
        """The tab's state as you see it (ACTIVE, FROZEN or UNLOADED): with the
        empty page under one of Steed's pages let go, that page's own."""
        if self.page_released:
            surface = getattr(self.workspace_controller, "surface", None)
            asleep = getattr(surface, "asleep", False)
            return webengine.UNLOADED if asleep else webengine.ACTIVE
        return webengine.tab_state(self.page())

    def cover_while_waking(self):
        """An unloaded tab coming back: the page as you last saw it, with a
        quiet note, until it has loaded again, instead of a blank page."""
        if not self.last_frame or self.wake_cover is not None:
            return
        from browser.tabs.tab_preview import WakeCover

        self.wake_cover = WakeCover(self, self.last_frame)
        self.wake_cover.setGeometry(self.rect())
        self.wake_cover.show()
        self.wake_cover.raise_()
        self.loadFinished.connect(self._loaded_under_cover)
        QTimer.singleShot(20000, self.uncover)  # Whatever happens, not for ever.

    def _loaded_under_cover(self, _ok):
        # A moment for the page to draw before the picture goes.
        QTimer.singleShot(150, self.uncover)

    def uncover(self):
        if sip.isdeleted(self):
            return
        cover, self.wake_cover = self.wake_cover, None
        if cover is None:
            return
        try:
            self.loadFinished.disconnect(self._loaded_under_cover)
        except TypeError:
            pass
        cover.hide()
        cover.deleteLater()

    def icon(self):
        """The site's icon. Asking the engine for the icon of a page that was
        ever unloaded crashes (Qt 6.11: what holds its icon is gone, even
        after it wakes and loads again), so such a tab answers with the last
        icon the page reported (iconChanged)."""
        page = self.page()
        if (
            page is None
            or not self._engine_icon
            or webengine.tab_state(page) == webengine.UNLOADED
        ):
            return QIcon(self._known_icon)
        found = super().icon()
        return found if not found.isNull() else self.seen_icon()

    def new_window(self, kind) -> "BrowserTab":
        window = self.browser_window
        if self._agent_has_it():
            # A tab you handed an agent, which is using it: what it opens
            # (its click, the page's own scripts) waits behind the tab you
            # are on, never in front of it nor in a window of its own
            # (round 22). Yours to look at, or to hand over too.
            return window._new_tab(
                return_tab=True,
                index=window._background_tab_index(self),
                container=self.container,
                background=True,
            )
        if window.app_url:
            # A site app opens other windows and tabs in a normal window.
            regular = window.regular_window()
            return regular._new_tab(return_tab=True) if regular is not None else None
        if kind == "window":
            # "Open Link in New Window" (and shift-click): a real window.
            opened = window._open_window(
                window.profile_manager.current_profile_name, states=[]
            )
            if opened is None or not opened.tabs:
                return None
            if not self.container:
                # Its first tab takes the link (the engine loads it there).
                return opened.tabs[0]
            # From a container's tab: a tab of that container takes it (a
            # page opens others only in its own engine profile).
            placeholder = opened.tabs[0]
            tab = opened._new_tab(
                url="about:blank", return_tab=True, container=self.container
            )
            if tab is not None and tab is not placeholder:
                opened._close_tab(opened.tabs.index(placeholder), remember=False)
            return tab
        if kind == "background_tab":
            current = window.tabs[window.current_tab_index] if window.tabs else None
            opener = self if self in window.tabs else current
            run = window._opened_run
            tab = window._new_tab(
                return_tab=True,
                index=window._background_tab_index(opener),
                container=self.container,
            )
            if current in window.tabs:
                window._switch_tab(window.tabs.index(current))
            # Shown for a moment while it opened: still the same row.
            window._opened_run = run
            window._remember_opened(opener, tab)
            return tab
        # Links, sign-in pop-ups and the rest a container's page opens stay
        # in its container, as in Firefox.
        return window._new_tab(return_tab=True, container=self.container)

    def _agent_has_it(self):
        """Whether an agent is using this tab now (you handed it over and
        haven't taken it back or the control for a moment)."""
        tasks = getattr(self.browser_window.profile_manager.registry, "_tasks", None)
        if tasks is None or tasks._closed:
            return False
        session = tasks.backend.live_session(self)
        if session is None:
            return False
        try:
            return tasks.backend.inspect(session).control_owner == "agent"
        except (KeyError, RuntimeError):
            return False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.native_panel is not None:
            self.native_panel.setGeometry(self.rect())
        if self.reader_panel is not None:
            self.reader_panel.setGeometry(self.rect())
        if self.crash_panel is not None:
            self.crash_panel.setGeometry(self.rect())
        if self.wake_cover is not None:
            self.wake_cover.setGeometry(self.rect())

    def childEvent(self, event):
        super().childEvent(event)
        if event.type() == QEvent.Type.ChildAdded:
            # The engine adds a new drawing surface for the page now and then
            # (after full screen, say); a new child goes on top, so Steed's
            # page, Reader View or the crash panel would end up under it.
            QTimer.singleShot(0, self._keep_panels_on_top)

    def _keep_panels_on_top(self):
        if sip.isdeleted(self):
            return
        for panel in (
            self.native_panel,
            self.reader_panel,
            self.crash_panel,
            self.wake_cover,
        ):
            if (
                panel is not None
                and not sip.isdeleted(panel)
                and panel.parent() is self
            ):
                panel.raise_()
