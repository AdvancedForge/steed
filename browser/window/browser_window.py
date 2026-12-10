"""Main browser window."""

import json
import logging
import secrets
import sqlite3
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qsl, quote
from uuid import uuid4

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QIcon, QKeySequence, QPalette
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from browser import webengine
from browser.config import DEFAULT_SEARCH_ENGINE, Config
from browser.i18n import fill, tr, trn
from browser.incognito import PRIVATE_NAME, SEARCH_NAME, is_private
from browser.incognito import commands as incognito_commands
from browser.incognito import mode as incognito_mode
from browser.incognito import offered as offered_kinds
from browser.look.chrome_style import (
    bar_stylesheet,
    browser_colors,
    menu_stylesheet,
    more_contrast,
    scrollbar_stylesheet,
)
from browser.look.layout_preferences import (
    LayoutConflict,
    LayoutPreferences,
    preferences_from_config,
)
from browser.menus.shortcuts import shown as shown_keys
from browser.menus.shortcuts import with_keys
from browser.navigation import steed_history
from browser.navigation.address_bar import AddressBar
from browser.navigation.find_bar import FindBar
from browser.newtab.start_pages import (
    NEW_TAB,
    WELCOME,
    action_page,
    display_url,
    page_name,
    profile_title,
    workspace_name,
    workspace_section,
    your_page_name,
)
from browser.page_tools import media_controls
from browser.page_tools.devtools import DevToolsHost, DevToolsUnavailable
from browser.profiles.cookie_manager import CookieManager
from browser.profiles.media_dialog import DesktopMediaDialog
from browser.profiles.permission_service import PermissionService
from browser.profiles.profile_manager import ProfileManager, registry_open
from browser.profiles.site_permissions import FEATURES
from browser.profiles.site_permissions_ui import PermissionBubbles
from browser.profiles.site_settings import site_key
from browser.settings.settings_dialog import SettingsDialog
from browser.surfaces.prompts import InputDialog as QInputDialog
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.tabs.tab_manager import (
    GROUP_COLORS,
    TabManager,
    TabState,
    group_color_hex,
    group_color_value,
)
from browser.tabs.tab_strip import TabStrip
from browser.webengine import (
    SiteCompatibilityInterceptor,
    configure_web_settings,
    google_login_user_agent,
)

logger = logging.getLogger(__name__)
# How often a profile's open windows are recorded (only when they changed).
SESSION_SNAPSHOT_MS = 10 * 60 * 1000
# When the desktop's look may have changed (its high contrast): a theme
# change (QEvent::ThemeChange, 210, which PyQt6 doesn't name), a new
# palette, or coming back to the window.
DESKTOP_LOOK_EVENTS = (
    QEvent.Type(210),
    QEvent.Type.ApplicationPaletteChange,
    QEvent.Type.ApplicationFontChange,
    QEvent.Type.WindowActivate,
)
DICTATION_TIP_AFTER = 25  # web pages loaded before the dictation tip
# Tabs along the top narrower than this on average (pixels): their titles
# are cut to a word, and a tip offers tabs down the side, once.
NARROW_TABS = 130
# A load still going this long after it started, with its page already shown
# (parsed: DOMContentLoaded), is done as far as you can tell: its spinner
# stops and Memory saver may freeze or unload it. What still loads is a part
# that never finishes (power review, r11: NYT spun for over a minute, and the
# Memory page offered no Unload for it).
LOAD_SETTLE_MS = 10_000


# Enough to merge a redirect chain or a SPA's boot sequence into one write.
TAB_SAVE_DEBOUNCE_MS = 750
# The notes a window shows about its profile (a new profile's window, a
# profile open in another window): gone when the window switches again.
PROFILE_NOTE = "profile"
AGENT_CONNECT_MS = 60000  # A new chat's text waits this long to be sent.
# Ad blocking's hiding: once a page has loaded this far, and again this long
# after it finished (for ads added late).
COSMETIC_EARLY_PROGRESS = 40
COSMETIC_AGAIN_MS = 2500


def reorder_menus(menubar, menus: dict, order) -> None:
    """Reorder a menu bar, keeping every menu present and visible.

    A layout may move menus around but never hides one, so Settings and Reset
    Layout stay reachable. Unknown identifiers are ignored and menus missing
    from the order keep their relative position at the end.
    """
    wanted = [menus[name] for name in order if name in menus]
    wanted.extend(menu for name, menu in menus.items() if menu not in wanted)
    actions = {menu.menuAction() for menu in wanted}
    for action in list(menubar.actions()):
        if action in actions:
            menubar.removeAction(action)
    for menu in wanted:
        menubar.addMenu(menu)


# The floating find box's widest, about Chrome's.
FIND_BOX_WIDTH = 400
# The agent's banner at the foot of the page: at most this wide, so it stays
# a small pill (its words wrap rather than spread across the page).
LIVE_BAR_WIDTH = 640

# Ask Agent ▸ in the page menu: ready-made requests, in the person's words.
# Round 11 (ai): "from what you know about me" promised details Steed keeps
# nowhere; the agent said it had none. It asks for them, all at once.
FILL_FORM = (
    "Fill in the form on this page for me, with any details I gave you here. "
    "Ask me for the rest it needs in one message, and don't send the form: "
    "I'll check it first."
)
EXTRACT_SELECTION = "Pull the key facts out of this into a short table I can copy."
# For a selection: what people ask about a word or a passage (Fill a Form
# there was beside the point: design review). Each waits in the message box
# with the words quoted, as Extract This does.
EXPLAIN_SELECTION = "Explain this in plain words."
DEFINE_SELECTION = "What does this mean? A short definition, and how it's used here."
TRANSLATE_SELECTION = "Translate this into {language}."
MORE_LIKE_SELECTION = "Find a few more pages about this on the web, with their links."
# A selection this short (words) is a term to define.
DEFINE_WORDS = 4
# New Tab's errands (each asks its questions in a dialog of its own).
ERRANDS = ("price", "tabs", "form")
EXTRACT_PAGE = (
    "Pull the main facts and figures on this page into a short table I can copy."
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


def _settle_in_its_window(tab):
    """A long load's second look, by the window the tab is in by then (a tab
    can move to another window while it loads)."""
    window = getattr(tab, "browser_window", None)
    if window is not None and not sip.isdeleted(window):
        window._settle_load(tab)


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
        # A restored tab not loaded yet: its address and title until selected.
        self.pending_url = None
        self.pending_title = ""
        self.pending_scroll = None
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
        return self.pending_url if self.pending_url is not None else super().url()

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
        """Load a lazily restored tab; True when it was waiting."""
        if self.pending_url is None:
            return False
        url, self.pending_url = self.pending_url, None
        self.setUrl(url)
        return True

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


# One-time tokens for tabs being dragged out of a strip: token -> (window, tab).
# Another window's strip can only claim a tab through a token issued here.
_TAB_DRAGS: dict = {}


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


def unique_keys(*keys):
    """Distinct key sequences from text and platform standard keys."""
    sequences = []
    for key in keys:
        found = (
            QKeySequence.keyBindings(key)
            if isinstance(key, QKeySequence.StandardKey)
            else [QKeySequence(key)]
        )
        for sequence in found:
            if not sequence.isEmpty() and sequence not in sequences:
                sequences.append(sequence)
    return sequences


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


def last_used_window(registry):
    """The window you used last of this Steed's windows, else another open
    one; never an incognito window, where agents, watches and their notes
    are off."""
    owner = getattr(registry, "last_active_owner", None)
    managers = [owner] if owner is not None else []
    managers += list(getattr(registry, "owners", ()))
    return next(
        (
            window
            for window in (manager.parent() for manager in managers)
            if isinstance(window, BrowserWindow)
            and not sip.isdeleted(window)
            and not window._closing
            and window.isVisible()
            and not window.profile_manager.is_private()
        ),
        None,
    )


# After Steed starts: what its watches found while it was closed is told.
WHILE_CLOSED_MS = 3000
# How long "↓ Done" shows after a download, and the downloads icon after it.
DOWNLOAD_DONE_MS = 5000
# A status message that tells the person something is not replaced by a
# page's loading progress (or "Ready") for this long.
STATUS_TELL_MS = 4000
# Media paused this long (seconds) shows its play icon alone in the toolbar.
MEDIA_PAUSED_QUIET = 120
DOWNLOADS_ICON_MS = 60 * 60 * 1000
# How long after a tab the engine gives no icons moves to another site Steed
# looks for that site's icon, whether or not its load said it finished.
ICON_AGAIN_MS = 1500


class BrowserWindow(QMainWindow):
    """Main browser window."""

    # A site app's window (site_apps.py); set per window in __init__.
    app_url = None

    def __init__(
        self,
        profile_name: str | None = None,
        restore_states: list | None = None,
        app_url: str | None = None,
        incognito=None,
    ):
        """incognito: the incognito window's engine profile this window
        shares (one opened from it); else an incognito window starts empty."""
        super().__init__()
        from browser.look.chrome_style import quick_tooltips

        # Tooltips after 400 ms, not Qt's 700 (design reviews).
        quick_tooltips(QApplication.instance())
        # A site app's window (site_apps.py): one site, no tabs or address bar.
        self.app_url = app_url
        self.browser_window_id = uuid4().hex
        # The window that opened this one; None for the application's root window.
        self._opener = None
        # Background tabs opened from one tab (middle-clicked links): (that
        # tab, the tabs it opened), so each new one goes after the last, in
        # click order, as in Chrome. Switching tabs starts afresh.
        self._opened_run = None
        # Closing as part of quitting keeps this window in the saved session.
        self._keep_session = False
        self.config = Config()
        # Placed where it was last time (_apply_frame): shown there.
        self._framed = False
        # The first window of a start brings back the windows of every profile
        # that had one open when Steed last closed (or crashed, or was
        # stopped), as Chrome does; it shows one of them itself.
        self._reopen_profiles = []
        if (
            profile_name is None
            and restore_states is None
            and not app_url
            and self.config.get("restore_tabs_on_startup", True)
            and not registry_open(self.config)
        ):
            self._reopen_profiles = self._last_open_profiles()
            if (
                self._reopen_profiles
                and self.config.default_profile not in self._reopen_profiles
            ):
                profile_name = self._reopen_profiles[0]
        self.profile_manager = ProfileManager(
            self.config, profile_name, self, incognito=incognito
        )
        self.config = self.profile_manager.config
        self.download_manager = self.profile_manager.registry.downloads
        self.download_manager.blocked.connect(self._download_blocked)
        self.profile_manager.registry.updates.changed.connect(self._updates_known)
        self.adblock = self.profile_manager.registry.adblock
        # New lists (the annoyances list turned on): open pages hide at once
        # what they now cover. BBC's "Subscribe now" bar went only on reload
        # (everyday review, round 10).
        self.adblock.installed.connect(self._restyle_open_pages)
        self.navigation = self.profile_manager.registry.navigation
        self.tab_manager = None
        self.cookie_manager = None
        self.history = None
        self.tabs: list[BrowserTab] = []
        self.agent_tab = None
        self.web_chat_dock = None
        self.chatbot_relay_dialog = None
        self.file_library_dialog = None
        self.current_tab_index = 0
        self._restoring_tabs = False
        # The tab a Steed page is being opened from (see _open_from).
        self._opened_from = None
        self.closed_tabs = self.profile_manager.registry.closed_tabs
        self._child_windows: list[BrowserWindow] = []
        self._palette = None
        # The tab map (Tab Map): built on first use, freed when idle.
        self._tab_map = None
        self.agent_sidebar = None
        self.data_panels_dock = None
        self.app_panel = None
        self.agent_setup_dialog = None
        self.settings_dialog = None
        self._menu_anchor = None
        self._html_menu = None
        self._dictation = None
        self._dictation_dialog = None
        self._web_speech = None
        self._html_dialogs = []
        # Websites' questions (location, notifications…), never in your way.
        self.permission_bubbles = PermissionBubbles(self)
        self.setup_window()
        self.setup_menus()
        self.setup_ui()
        # With one of its menus open (the profile button's), the window's
        # shortcuts close it and run.
        self._keys_through_menus()
        self.apply_dark_mode()
        # Manual layout is presentation only and is shared by every window.
        self.layout_preferences = preferences_from_config(self.config)
        self.apply_layout(self.layout_preferences)
        self.show_shortcut_keys()
        self.profile_manager.registry.layout_changed.connect(self._layout_committed)
        self.profile_manager.registry.settings_changed.connect(self._settings_changed)
        self._apply_agent_features()

        self._was_fullscreen = False
        self._pending_desktop_request = None
        self._tab_save_pending = False
        self._saved_window_state = None
        self._saved_geometry = None
        self._fullscreen_page = None
        self._fullscreen_hidden = []
        self._closing = False

        # Connect profile signals
        self.profile_manager.profile_changed.connect(self._on_profile_changed)
        self.profile_manager.registry.site_settings_changed.connect(
            lambda profile, host: (
                profile == self.profile_manager.current_profile_name
                and self._site_settings_changed(host)
            )
        )
        self.profile_manager.registry.page_style.changed.connect(
            self._appearance_changed
        )
        # A container renamed, recoloured or deleted (browser/profiles/containers.py).
        self.profile_manager.registry.containers.changed.connect(
            self._containers_changed
        )
        self.profile_manager.profiles_updated.connect(self._update_profile_shortcuts)
        self.profile_manager.registry.start_pages.photos.changed.connect(
            self._newtab_photo_changed
        )
        self.profile_manager.registry.start_pages.photos.failed.connect(
            self._newtab_photo_failed
        )
        self.profile_manager.registry.start_pages.changed.connect(
            self._start_page_changed
        )
        self._apply_page_style()
        self.profile_manager.registry.start_pages.news_changed.connect(
            self._start_news_changed
        )
        self.profile_manager.registry.start_pages.site_icon_found.connect(
            self._show_site_icon
        )
        # The initial profile was selected before the menu/signals existed.
        self._update_profile_shortcuts()
        # Initialize profile and managers
        self._initialize_profile(self.profile_manager.current_profile_name)
        # Restore or create initial tab
        registry = self.profile_manager.registry
        if self._reopen_profiles:
            # Recorded once they are all open (see _record_open_profiles).
            registry.reopening = True
        try:
            if app_url:
                self._new_tab(url=app_url)
            elif restore_states is not None:
                self._restore_states(restore_states)
            elif self.config.get("restore_tabs_on_startup", True):
                self._restore_tabs(reopen_windows=True)
            else:
                self._new_tab(url=self._startup_page())
            for profile in self._reopen_profiles:
                if profile != self.profile_manager.current_profile_name:
                    self._open_window(profile)
        finally:
            if self._reopen_profiles:
                registry.reopening = False
        self._record_open_profiles()
        # Ctrl+Shift+T can bring back a window closed before (no tab yet).
        self._closed_tabs_changed()
        QTimer.singleShot(0, lambda: not self._closing and self._watch_alerts())
        if app_url:
            self._enter_app_mode()

    def _initialize_profile(self, profile_name: str):
        registry = self.profile_manager.registry
        profile = self.profile_manager.get_profile(profile_name)
        # An incognito window's history and closed tabs are its own.
        session = registry.session(self.profile_manager.incognito_profile)
        self.closed_tabs = (
            session.closed_tabs if session is not None else registry.closed_tabs
        )
        if self.history is not None:
            self.history.changed.disconnect(self._refresh_address_history)
        self.history = registry.get_history(profile_name, profile)
        self.history.changed.connect(self._refresh_address_history)
        QTimer.singleShot(
            0, lambda: not self._closing and self._refresh_bookmarks_bar()
        )
        self._refresh_address_history()
        if self.cookie_manager is not None:
            self.cookie_manager.close()
        if self.tab_manager is not None:
            self.tab_manager.deleteLater()
        profile_path = self.profile_manager.get_profile_path(profile_name)
        self.tab_manager = TabManager(
            profile_path, self, window_id=self.browser_window_id
        )
        registry.ensure_inspection(profile_name, profile)
        snapshot = registry.snapshot(profile_name, profile)
        self.cookie_manager = CookieManager(profile, self, snapshot)
        # Connect signals for tab groups
        if self.tab_manager:
            self.tab_manager.group_data_updated.connect(
                self._refresh_all_tab_bar_groups
            )

    def setup_window(self):
        self.setWindowTitle("Custom Browser")
        self.setGeometry(
            100,
            100,
            self.config.get("window_width", 1200),
            self.config.get("window_height", 800),
        )

    def setup_menus(self):
        menubar = self.menuBar()
        # Stable identifiers let a saved layout reorder the menu bar.
        self._layout_menus = {
            "general": menubar.addMenu("Tools"),
            "profile": menubar.addMenu("Profile"),
            "tabs": menubar.addMenu("Tabs"),
            "view": menubar.addMenu("View"),
            "cookies": menubar.addMenu("Bookmarks and history"),
            "agents": menubar.addMenu("Agents"),
        }
        general_menu = self._layout_menus["general"]
        profile_menu = self._layout_menus["profile"]
        tabs_menu = self._layout_menus["tabs"]
        view_menu = self._layout_menus["view"]
        cookies_menu = self._layout_menus["cookies"]
        agents_menu = self._layout_menus["agents"]
        new_tab_action = QAction("New tab", self)
        new_tab_action.setShortcut(QKeySequence("Ctrl+T"))
        new_tab_action.triggered.connect(self.new_tab_from_you)
        tabs_menu.addAction(new_tab_action)
        # Tabs with their own sign-ins within this profile (browser/profiles/containers.py).
        from browser.profiles import container_tabs

        self.containers_menu = tabs_menu.addMenu("Containers")
        from browser.menus.commands import name as named_command

        named_command(self.containers_menu.menuAction(), "containers")
        # As Firefox's containers add-on: Ctrl+. and the container's letter.
        pick = self.pick_container_action = QAction("New tab in container…", self)
        pick.setShortcut(QKeySequence("Ctrl+."))
        pick.triggered.connect(lambda: container_tabs.pick(self))
        container_tabs.fill_menu(self)
        self.saved_groups_menu = tabs_menu.addMenu("Saved groups")
        self.workspaces_menu = tabs_menu.addMenu("Workspaces")
        self.workspaces_menu.aboutToShow.connect(self._fill_workspaces_menu)
        switch_space = self.switch_workspace_action = QAction("Switch workspace…", self)
        switch_space.setShortcut(QKeySequence("Ctrl+Alt+W"))
        switch_space.triggered.connect(self.choose_workspace)
        self.addAction(switch_space)
        self.saved_groups_menu.aboutToShow.connect(self._fill_saved_groups_menu)
        reopen_window = self.reopen_window_action = QAction(
            "Reopen closed window", self
        )
        reopen_window.triggered.connect(self.reopen_closed_window)
        # Greyed out with no window to bring back, as Reopen closed tab is.
        reopen_window.setEnabled(False)
        tabs_menu.addAction(reopen_window)
        # This profile's windows shown nowhere: closed, switched to another
        # profile, or from the last session; any can come back.
        self.closed_windows_menu = tabs_menu.addMenu("Recently closed windows")
        self.closed_windows_menu.aboutToShow.connect(self._fill_closed_windows_menu)
        topics_action = QAction("Group my recent history into topics…", self)
        topics_action.triggered.connect(self.history_topics)
        tabs_menu.addAction(topics_action)
        history_action = QAction("Session history…", self)
        history_action.triggered.connect(self._open_session_history)
        tabs_menu.addAction(history_action)
        # Named sessions (browser/tabs/named_sessions.py): saved and opened by you.
        save_session = QAction("Save session…", self)
        save_session.triggered.connect(lambda: self.open_sessions(save=True))
        tabs_menu.addAction(save_session)
        sessions_action = QAction("Sessions…", self)
        sessions_action.triggered.connect(lambda: self.open_sessions())
        tabs_menu.addAction(sessions_action)
        self._session_timer = QTimer(self)
        self._session_timer.setInterval(SESSION_SNAPSHOT_MS)
        self._session_timer.timeout.connect(lambda: self._record_session("snapshot"))
        self._session_timer.start()
        save_all = QAction("Save all tabs as group…", self)
        save_all.triggered.connect(lambda: self.save_all_tabs_as_group())
        tabs_menu.addAction(save_all)
        restore_tab_action = QAction("Reopen closed tab", self)
        restore_tab_action.setShortcut(QKeySequence("Ctrl+Shift+T"))
        restore_tab_action.triggered.connect(self._restore_closed_tab)
        self.restore_tab_action = restore_tab_action
        restore_tab_action.setEnabled(False)
        tabs_menu.addAction(restore_tab_action)
        close_tab_action = QAction("Close tab", self)
        close_tab_action.setShortcut(QKeySequence("Ctrl+W"))
        close_tab_action.triggered.connect(self._close_current_tab)
        tabs_menu.addAction(close_tab_action)
        # What the tab menu does to a tab, for the current one: commands in
        # the palette and the shortcut editor too, so each can take a key
        # (Tabs → More Tab Tools).
        self.duplicate_tab_action = QAction("Duplicate tab", self)
        self.duplicate_tab_action.triggered.connect(
            lambda: self._current_tab_do(self._duplicate_tab)
        )
        self.pin_tab_action = QAction("Pin tab", self)
        self.pin_tab_action.setCheckable(True)
        self.pin_tab_action.triggered.connect(
            lambda: self._current_tab_do(lambda t: self._set_pinned(t, not t.pinned))
        )
        self.mute_tab_action = QAction("Mute tab", self)
        self.mute_tab_action.setCheckable(True)
        self.mute_tab_action.triggered.connect(
            lambda: self._current_tab_do(
                lambda t: self._toggle_tab_mute(self.tabs.index(t))
            )
        )
        self.move_tab_action = QAction("Move tab to new window", self)
        self.move_tab_action.triggered.connect(
            lambda: self._current_tab_do(self._move_tab_to_new_window)
        )
        for action in (
            self.duplicate_tab_action,
            self.pin_tab_action,
            self.mute_tab_action,
            self.move_tab_action,
        ):
            tabs_menu.addAction(action)
        tabs_menu.aboutToShow.connect(self._sync_tab_commands)
        self.back_action = QAction("Back", self)
        # A key registered twice is ambiguous and fires nothing, and the
        # platform's Back key is often Alt+Left itself.
        self.back_action.setShortcuts(
            unique_keys("Alt+Left", QKeySequence.StandardKey.Back)
        )
        self.back_action.triggered.connect(self._go_back)
        tabs_menu.addAction(self.back_action)
        self.forward_action = QAction("Forward", self)
        self.forward_action.setShortcuts(
            unique_keys("Alt+Right", QKeySequence.StandardKey.Forward)
        )
        self.forward_action.triggered.connect(self._go_forward)
        tabs_menu.addAction(self.forward_action)
        self.reload_action = QAction("Reload", self)
        self.reload_action.setShortcuts([QKeySequence("Ctrl+R"), QKeySequence("F5")])
        self.reload_action.triggered.connect(self._reload)
        tabs_menu.addAction(self.reload_action)
        # Home stays reachable here even if the address bar button is hidden.
        home_action = QAction("Home", self)
        home_action.setShortcut(QKeySequence("Ctrl+Shift+H"))
        home_action.triggered.connect(self._go_home)
        tabs_menu.addAction(home_action)
        focus_address_action = QAction("Go to address bar", self)
        focus_address_action.setShortcut(QKeySequence("Ctrl+L"))
        focus_address_action.triggered.connect(lambda: self.address_bar.focus_address())
        view_menu.addAction(focus_address_action)
        # F6 moves the keyboard to the window's next part (the address bar,
        # the page, the agent sidebar, the tabs), as in Chrome and Firefox:
        # the only way to the tabs and the sidebar without a mouse.
        self.next_pane_action = QAction("Next part of the window", self)
        self.next_pane_action.setShortcut(QKeySequence("F6"))
        self.next_pane_action.triggered.connect(lambda: self._cycle_pane(1))
        view_menu.addAction(self.next_pane_action)
        self.previous_pane_action = QAction("Previous part of the window", self)
        self.previous_pane_action.setShortcut(QKeySequence("Shift+F6"))
        self.previous_pane_action.triggered.connect(lambda: self._cycle_pane(-1))
        view_menu.addAction(self.previous_pane_action)
        # The site button's menu (this site's permissions), from the keyboard.
        self.site_menu_action = QAction("This site's settings…", self)
        self.site_menu_action.triggered.connect(self._show_site_menu)
        view_menu.addAction(self.site_menu_action)
        # Ctrl+K and Ctrl+E search from the address bar, as in Chrome and
        # Firefox: an empty box whose text goes to your search engine.
        web_search_action = QAction("Web search", self)
        web_search_action.setShortcuts([QKeySequence("Ctrl+K"), QKeySequence("Ctrl+E")])
        web_search_action.triggered.connect(lambda: self.address_bar.focus_search())
        view_menu.addAction(web_search_action)
        read_action = QAction("Search what you've read…", self)
        read_action.setShortcut(QKeySequence("Ctrl+Shift+F"))
        read_action.triggered.connect(self.search_what_you_read)
        cookies_menu.addAction(read_action)
        find_action = QAction("Find a page I saw…", self)
        find_action.triggered.connect(self.find_in_history)
        cookies_menu.addAction(find_action)
        history_action = cookies_menu.addAction("Browsing history…")
        history_action.setShortcut(QKeySequence("Ctrl+H"))
        history_action.triggered.connect(lambda: self._open_management("history"))
        # Your other computers' open tabs, through sync (browser/settings/synced_tabs.py).
        self.synced_tabs_menu = cookies_menu.addMenu("Tabs from other devices")
        self.synced_tabs_menu.aboutToShow.connect(self._fill_synced_tabs_menu)
        clear_history_action = QAction("Clear browsing history…", self)
        clear_history_action.triggered.connect(self._clear_browsing_history)
        cookies_menu.addAction(clear_history_action)
        cookies_menu.addSeparator()
        passwords_action = QAction("Passwords…", self)
        passwords_action.triggered.connect(
            lambda: self._new_tab(url="steed:passwords", return_tab=True)
        )
        general_menu.addAction(passwords_action)
        bitwarden_action = QAction("Bitwarden…", self)
        bitwarden_action.triggered.connect(self._open_bitwarden)
        general_menu.addAction(bitwarden_action)
        fill_login_action = QAction("Fill login", self)
        fill_login_action.setShortcut(QKeySequence("Ctrl+Shift+L"))
        fill_login_action.triggered.connect(
            lambda: self.password_assistant.fill_current()
        )
        general_menu.addAction(fill_login_action)
        downloads_action = QAction("Downloads…", self)
        downloads_action.setShortcut(QKeySequence("Ctrl+J"))
        downloads_action.triggered.connect(lambda: self._open_management("downloads"))
        general_menu.addAction(downloads_action)
        import_action = QAction("Import from another browser…", self)
        import_action.triggered.connect(self._open_import)
        general_menu.addAction(import_action)
        dictation_menu = general_menu.addMenu("Dictation")
        self.dictate_action = QAction("Dictate", self)
        # The window's key filter handles the keys (tap to toggle, or hold).
        self.dictate_action.setShortcut(QKeySequence("Ctrl+Shift+Space"))
        self.dictate_action.triggered.connect(lambda: self.dictation.toggle())
        dictation_menu.addAction(self.dictate_action)
        dictation_settings_action = QAction("Dictation settings…", self)
        dictation_settings_action.triggered.connect(
            lambda: self.open_dictation_settings()
        )
        dictation_menu.addAction(dictation_settings_action)
        self.extensions_menu = general_menu.addMenu("Extensions")
        self.extensions_menu.aboutToShow.connect(self._fill_extensions_menu)
        clear_action = QAction("Clear browsing data…", self)
        clear_action.setShortcut(QKeySequence("Ctrl+Shift+Delete"))
        clear_action.triggered.connect(self._open_clear_data)
        general_menu.addAction(clear_action)
        crash_action = QAction("Crash log…", self)
        crash_action.triggered.connect(self._open_crash_log)
        general_menu.addAction(crash_action)
        sync_action = QAction("Sync…", self)
        sync_action.triggered.connect(self._open_sync)
        general_menu.addAction(sync_action)
        export_settings = QAction("Export settings…", self)
        export_settings.triggered.connect(self.export_settings)
        general_menu.addAction(export_settings)
        import_settings = QAction("Import settings…", self)
        import_settings.triggered.connect(lambda: self.import_settings())
        general_menu.addAction(import_settings)
        keywords_action = QAction("Search keywords…", self)
        keywords_action.triggered.connect(self._open_search_keywords)
        general_menu.addAction(keywords_action)
        scripts_action = QAction("User scripts && styles…", self)
        scripts_action.triggered.connect(
            lambda: self._new_tab(url="steed:userscripts", return_tab=True)
        )
        general_menu.addAction(scripts_action)
        adblock_action = QAction("Ad blocking…", self)
        adblock_action.triggered.connect(lambda: self._open_management("adblock"))
        general_menu.addAction(adblock_action)
        general_menu.addSeparator()
        settings_action = QAction("Settings…", self)
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.triggered.connect(self._open_settings)
        general_menu.addAction(settings_action)
        # Steed's about:config: found in the command palette (">config"),
        # kept out of the menu (menu_layout.PALETTE_ONLY); Settings →
        # Everything lists it too.
        config_action = QAction("Every setting by name (steed:config)…", self)
        config_action.triggered.connect(
            lambda: self._new_tab(url="steed:config", return_tab=True)
        )
        general_menu.addAction(config_action)
        style_action = QAction("Page style…", self)
        style_action.triggered.connect(self._open_page_style)
        view_menu.addAction(style_action)
        unsplit = QAction("Close split view", self)
        unsplit.triggered.connect(self.close_split_view)
        view_menu.addAction(unsplit)
        split = QAction("Split view with next tab", self)
        split.triggered.connect(self.split_with_next)
        view_menu.addAction(split)

        # One of the two, as the window is: split it, or close the split.
        def split_items():
            in_split = getattr(self, "split_tab", None) is not None
            unsplit.setVisible(in_split)
            split.setVisible(not in_split)

        view_menu.aboutToShow.connect(split_items)
        self.side_tabs_action = QAction("Tabs on the side", self)
        self.side_tabs_action.setCheckable(True)
        self.side_tabs_action.triggered.connect(self.set_side_tabs)
        view_menu.addAction(self.side_tabs_action)
        view_menu.aboutToShow.connect(
            lambda: self.side_tabs_action.setChecked(
                self.layout_preferences.tabs["position"] in ("left", "right")
            )
        )
        unsplit.setVisible(False)
        save_page = QAction("Save page as…", self)
        save_page.setShortcut(QKeySequence("Ctrl+S"))
        save_page.triggered.connect(lambda: self.save_page_as())
        view_menu.addAction(save_page)
        shots = view_menu.addMenu("Take screenshot")
        for label, whole, copy, key in (
            ("Save full page…", True, False, "Ctrl+Shift+S"),
            ("Save visible area…", False, False, ""),
            ("Copy full page", True, True, ""),
            ("Copy visible area", False, True, ""),
            ("Edit full page…", True, "edit", ""),
            ("Edit visible area…", False, "edit", ""),
        ):
            action = shots.addAction(label)
            if key:
                action.setShortcut(QKeySequence(key))
                self.addAction(action)
            action.triggered.connect(
                lambda _=False, whole=whole, copy=copy: self.take_screenshot(
                    whole, copy
                )
            )
        save_later = QAction("Save to reading list", self)
        save_later.triggered.connect(lambda: self.save_to_reading_list())
        view_menu.addAction(save_later)
        reading = QAction("Reading list…", self)
        reading.triggered.connect(self._open_reading_list)
        view_menu.addAction(reading)
        self.translate_action = QAction("Translate page", self)
        self.translate_action.triggered.connect(self.translate_page)
        view_menu.addAction(self.translate_action)
        # Your own commands: user scripts set to run when chosen.
        your_pages_action = QAction("Your pages…", self)
        your_pages_action.triggered.connect(self.manage_your_pages)
        view_menu.addAction(your_pages_action)
        packs_action = QAction("Packs…", self)
        packs_action.triggered.connect(self.manage_packs)
        view_menu.addAction(packs_action)
        self.commands_menu = view_menu.addMenu("Your commands")
        media_action = QAction("Play or pause media", self)
        media_action.triggered.connect(lambda: media_controls.controller().toggle())
        view_menu.addAction(media_action)
        mini_action = QAction("Mini player", self)
        mini_action.triggered.connect(lambda: self.open_mini_player())
        view_menu.addAction(mini_action)
        self.reader_action = QAction("Reader view", self)
        self.reader_action.setShortcut(QKeySequence("F9"))
        self.reader_action.triggered.connect(self._toggle_reader)
        view_menu.addAction(self.reader_action)
        self.addAction(self.reader_action)
        memory_action = QAction("Memory && performance…", self)
        # Chrome's task manager key; it works with the menus hidden too.
        memory_action.setShortcut(QKeySequence("Shift+Esc"))
        memory_action.triggered.connect(
            lambda: self._new_tab(url="steed:memory", return_tab=True)
        )
        view_menu.addAction(memory_action)
        self.addAction(memory_action)
        features_action = QAction("Engine && features…", self)
        features_action.triggered.connect(
            lambda: self._new_tab(url="steed:features", return_tab=True)
        )
        view_menu.addAction(features_action)
        reset_style = QAction("Reset page style…", self)
        reset_style.setShortcut(QKeySequence("Ctrl+Alt+Shift+R"))
        reset_style.triggered.connect(self._reset_page_style)
        view_menu.addAction(reset_style)
        self.menu_bar_action = QAction("Show top menu bar", self, checkable=True)
        self.menu_bar_action.setShortcut(QKeySequence("Ctrl+Shift+M"))
        self.menu_bar_action.triggered.connect(
            lambda checked: self._set_bar("menu_bar", checked)
        )
        self.status_bar_action = QAction("Show bottom status bar", self, checkable=True)
        self.status_bar_action.triggered.connect(
            lambda checked: self._set_bar("status_bar", checked)
        )
        self.compact_action = QAction("Compact mode", self, checkable=True)
        self.compact_action.setShortcut(QKeySequence("Ctrl+Shift+K"))
        self.compact_action.triggered.connect(
            lambda checked: self._set_bar("compact", checked)
        )
        self.addAction(self.compact_action)
        self.glass_action = QAction("Liquid glass", self, checkable=True)
        self.glass_action.triggered.connect(
            lambda checked: self._set_bar("glass", checked)
        )
        for action in (self.menu_bar_action, self.status_bar_action):
            view_menu.addAction(action)
            self.addAction(action)
        view_menu.addAction(self.glass_action)
        view_menu.addAction(self.compact_action)
        general_menu.addAction("Customize New Tab…").triggered.connect(
            self._customize_new_tab
        )
        general_menu.addAction("Welcome to Steed").triggered.connect(
            lambda: self._new_tab(url=WELCOME)
        )
        bookmark_action = QAction("Bookmark this page…", self)
        bookmark_action.setShortcut(QKeySequence("Ctrl+D"))
        bookmark_action.triggered.connect(self._bookmark_current)
        cookies_menu.addAction(bookmark_action)
        phone = QAction("Send to your phone…", self)
        phone.triggered.connect(
            lambda: self.tabs and self.send_to_phone(self.tabs[self.current_tab_index])
        )
        tabs_menu.addAction(phone)
        manage_bookmarks_action = QAction("Manage bookmarks…", self)
        manage_bookmarks_action.setShortcut(QKeySequence("Ctrl+Shift+O"))
        manage_bookmarks_action.triggered.connect(self._manage_bookmarks)
        cookies_menu.addAction(manage_bookmarks_action)
        layout_action = QAction("Layout settings…", self)
        layout_action.setToolTip(
            "Reorder or hide address bar buttons, reorder menus, and choose "
            "the agent sidebar side, width and control spacing"
        )
        layout_action.triggered.connect(self._open_layout_settings)
        general_menu.addAction(layout_action)
        import_layout = QAction("Import layout…", self)
        import_layout.triggered.connect(self._import_layout)
        view_menu.addAction(import_layout)
        export_layout = QAction("Export layout…", self)
        export_layout.triggered.connect(self._export_layout)
        view_menu.addAction(export_layout)
        recover_layout = QAction("Recover previous layout", self)
        recover_layout.triggered.connect(self._recover_layout)
        view_menu.addAction(recover_layout)
        general_menu.addSeparator()
        exit_action = QAction("Quit Steed", self)
        exit_action.setShortcut(QKeySequence("Ctrl+Q"))
        exit_action.triggered.connect(self.quit_steed)
        close_window_action = QAction("Close window", self)
        close_window_action.setShortcut(QKeySequence("Ctrl+Shift+W"))
        close_window_action.triggered.connect(self.close)
        # With New Window and Close Tab (Tools had no room for it).
        tabs_menu.addAction(close_window_action)
        new_window_action = QAction("New window", self)
        new_window_action.setShortcut(QKeySequence("Ctrl+N"))
        new_window_action.triggered.connect(self.new_window)
        tabs_menu.addAction(new_window_action)
        keys_action = QAction("Keyboard shortcuts…", self)
        keys_action.triggered.connect(self.edit_shortcuts)
        general_menu.addAction(keys_action)
        print_action = QAction("Print…", self)
        print_action.setShortcut(QKeySequence("Ctrl+P"))
        print_action.triggered.connect(
            lambda: self.tabs and self.print_page(self.tabs[self.current_tab_index])
        )
        general_menu.addAction(print_action)
        self.full_screen_action = QAction("Full screen", self)
        self.full_screen_action.setCheckable(True)
        self.full_screen_action.setShortcut(QKeySequence("F11"))
        self.full_screen_action.triggered.connect(self.toggle_full_screen)
        view_menu.addAction(self.full_screen_action)
        # When the bookmarks bar shows, as Firefox offers it: always, on New
        # Tab only (until you choose) or never. It showed on New Tab and in
        # incognito but not on other pages, with no setting in sight (power
        # review, round 12). Ctrl+Shift+B turns Always on and off.
        bar_menu = view_menu.addMenu("Bookmarks bar")
        self.bookmarks_bar_action = QAction("Always show bookmarks bar", self)
        self.bookmarks_bar_action.setCheckable(True)
        self.bookmarks_bar_action.setShortcut(QKeySequence("Ctrl+Shift+B"))
        self.bookmarks_bar_action.toggled.connect(self.show_bookmarks_bar)
        self.bookmarks_bar_new_tab_action = QAction(
            "Show bookmarks bar on New Tab only", self
        )
        self.bookmarks_bar_never_action = QAction("Never show bookmarks bar", self)
        for action, mode in (
            (self.bookmarks_bar_new_tab_action, "newtab"),
            (self.bookmarks_bar_never_action, "never"),
        ):
            action.setCheckable(True)
            action.triggered.connect(
                lambda _=False, mode=mode: self.set_bookmarks_bar_mode(mode)
            )
        bar_menu.addActions(
            [
                self.bookmarks_bar_action,
                self.bookmarks_bar_new_tab_action,
                self.bookmarks_bar_never_action,
            ]
        )
        self._check_bookmarks_bar_mode()
        hints_action = QAction("Follow a link with the keyboard", self)
        hints_action.setShortcut(QKeySequence("Ctrl+;"))
        hints_action.triggered.connect(lambda: self.link_hints(new_tab=False))
        view_menu.addAction(hints_action)
        hints_tab_action = QAction("Open a link in a new tab with the keyboard", self)
        hints_tab_action.setShortcut(QKeySequence("Ctrl+Shift+;"))
        hints_tab_action.triggered.connect(lambda: self.link_hints(new_tab=True))
        view_menu.addAction(hints_tab_action)
        read_aloud_action = QAction("Read aloud", self)
        read_aloud_action.setShortcut(QKeySequence("Ctrl+Shift+U"))
        read_aloud_action.triggered.connect(self.read_aloud)
        view_menu.addAction(read_aloud_action)
        read_aloud_voice_action = QAction("Read aloud voice…", self)
        read_aloud_voice_action.triggered.connect(self.open_read_aloud_settings)
        view_menu.addAction(read_aloud_voice_action)
        source_action = QAction("View page source", self)
        source_action.setShortcut(QKeySequence("Ctrl+U"))
        source_action.triggered.connect(self.view_source)
        view_menu.addAction(source_action)
        access_action = QAction("Agent permissions…", self)
        access_action.triggered.connect(
            lambda: self._new_tab(url="steed:access", return_tab=True)
        )
        agents_menu.addAction(access_action)
        task_action = QAction("Approvals…", self)
        task_action.triggered.connect(self._open_tasks)
        agents_menu.addAction(task_action)
        tour_action = QAction("What can my assistant do?", self)
        tour_action.triggered.connect(
            lambda: self._new_tab(url="steed:welcome#tour", return_tab=True)
        )
        agents_menu.addAction(tour_action)
        activity_action = QAction("Agent activity", self)
        activity_action.triggered.connect(
            lambda: self._new_tab(url="steed:activity", return_tab=True)
        )
        agents_menu.addAction(activity_action)
        # Not in the menu (the palette finds it): YOLO, as Settings → Agents
        # chooses it, after the same confirmation.
        self.auto_approval_action = QAction("Approve all agent requests (unsafe)", self)
        self.auto_approval_action.setCheckable(True)
        self.auto_approval_action.toggled.connect(self._toggle_auto_approval)
        self.pause_agents_action = QAction("Pause all agents", self)
        self.pause_agents_action.setCheckable(True)
        self.pause_agents_action.setShortcut(QKeySequence("Ctrl+Alt+P"))
        self.pause_agents_action.toggled.connect(self._toggle_agents_paused)
        agents_menu.addAction(self.pause_agents_action)
        self.auto_approval_notice = QLabel(
            "YOLO: agents don't ask (sites set to ask still do)", self
        )
        # A warning pill in the status bar (bar_stylesheet styles it).
        self.auto_approval_notice.setObjectName("WarningNotice")
        if self.profile_manager.registry._tasks is not None:
            self.profile_manager.registry._tasks.changed.connect(
                self._refresh_auto_approval
            )
        self._refresh_auto_approval()
        site_action = QAction("Website permissions…", self)
        site_action.triggered.connect(lambda: self._open_management("permissions"))
        general_menu.addAction(site_action)
        apps_action = QAction("App connections…", self)
        apps_action.triggered.connect(self._open_app_connections)
        agents_menu.addAction(apps_action)
        self.file_library_action = QAction("Agent file library…", self)
        self.file_library_action.triggered.connect(self._open_file_library)
        self.file_library_action.setEnabled(not self.profile_manager.is_private())
        agents_menu.addAction(self.file_library_action)
        # Says what it does, as access is now (_show_agent_access).
        self.agent_access_action = QAction("Enable local agent access", self)
        registry = self.profile_manager.registry
        registry.agent_access_changed.connect(self._show_agent_access)
        self.agent_access_action.triggered.connect(
            lambda: self._set_agent_access(
                not self.profile_manager.registry.outside_agent_access
            )
        )
        agents_menu.addAction(self.agent_access_action)
        setup_agent_action = QAction("Agent connection setup…", self)
        setup_agent_action.triggered.connect(self._open_agent_setup)
        agents_menu.addAction(setup_agent_action)
        view_menu.addSeparator()
        self.find_action = QAction("Find in page…", self)
        self.find_action.setShortcut(QKeySequence("Ctrl+F"))
        self.find_action.triggered.connect(self._open_find)
        view_menu.addAction(self.find_action)
        next_match = QAction("Find next", self)
        next_match.setShortcuts([QKeySequence("F3"), QKeySequence("Ctrl+G")])
        next_match.triggered.connect(lambda: self.find_bar.find_next())
        view_menu.addAction(next_match)
        previous_match = QAction("Find previous", self)
        previous_match.setShortcuts(
            [QKeySequence("Shift+F3"), QKeySequence("Ctrl+Shift+G")]
        )
        previous_match.triggered.connect(lambda: self.find_bar.find_next(True))
        view_menu.addAction(previous_match)
        # Find as a small box over the page (as in Chrome), or as a bar across
        # the window above the page (as in Firefox).
        self.find_bar_across_action = QAction("Find bar across the page", self)
        self.find_bar_across_action.setCheckable(True)
        self.find_bar_across_action.setChecked(self.config.get("find_bar") == "bar")
        self.find_bar_across_action.setStatusTip(
            "Find in page as a bar across the window instead of a small box"
        )
        self.find_bar_across_action.toggled.connect(self._set_find_bar_across)
        view_menu.addAction(self.find_bar_across_action)
        agents_menu.addSeparator()
        self.agent_sidebar_action = QAction("Agent sidebar", self)
        self.agent_sidebar_action.setCheckable(True)
        self.agent_sidebar_action.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self.agent_sidebar_action.triggered.connect(self._toggle_agent_sidebar)
        agents_menu.addAction(self.agent_sidebar_action)
        ask_page_action = QAction("Ask about this page", self)
        ask_page_action.triggered.connect(self._ask_about_current_page)
        agents_menu.addAction(ask_page_action)
        # The sidebar's Give tab control…, and the banner's Take back tab
        # while an agent uses the tab in front: in the menu, so the palette
        # finds them too (walk r10a: ">give tab" found nothing).
        give_tab_action = QAction("Give tab control…", self)
        give_tab_action.triggered.connect(self._give_tab_control)
        agents_menu.addAction(give_tab_action)
        self.take_back_action = QAction("Take back tab", self)
        self.take_back_action.triggered.connect(self._take_back_current_tab)
        self.take_back_action.setVisible(False)
        agents_menu.addAction(self.take_back_action)
        # The rest of what agents can do is listed in Settings → Agents (and
        # found in the command palette): the menu keeps the everyday items.
        agent_settings_action = QAction("Agent settings…", self)
        agent_settings_action.triggered.connect(lambda: self._open_settings("agents"))
        agents_menu.addAction(agent_settings_action)
        # Agents → Skills: each skill is also in the command palette.
        self.skills_menu = agents_menu.addMenu("Skills")
        # Agents → Automations: likewise, each one runnable from the palette.
        self.automations_menu = agents_menu.addMenu("Automations")
        add_assistant_action = QAction("Add an assistant…", self)
        add_assistant_action.triggered.connect(self._add_assistant)
        agents_menu.addAction(add_assistant_action)
        # Routines are automations now; the old entry leads there.
        routines_action = QAction("Routines…", self)
        routines_action.triggered.connect(self.manage_automations)
        routines_action.setVisible(False)
        self.addAction(routines_action)
        watches_action = QAction("Watches…", self)
        watches_action.triggered.connect(
            lambda: self._new_tab(url="steed:watches", return_tab=True)
        )
        agents_menu.addAction(watches_action)
        self.app_panel_action = QAction("App panel", self)
        self.app_panel_action.setCheckable(True)
        self.app_panel_action.triggered.connect(self._toggle_app_panel)
        view_menu.addAction(self.app_panel_action)
        self.data_panels_action = QAction("Agent dashboards", self)
        self.data_panels_action.setCheckable(True)
        self.data_panels_action.setEnabled(not self.profile_manager.is_private())
        self.data_panels_action.triggered.connect(self._toggle_data_panels)
        agents_menu.addAction(self.data_panels_action)
        agents_tab_action = QAction("Agents in a tab", self)
        agents_tab_action.triggered.connect(lambda: self._open_agent_tab())
        agents_menu.addAction(agents_tab_action)
        web_chats_menu = self.web_chats_menu = agents_menu.addMenu("Website chats")
        from browser.agents.chat.website_chats import WEB_CHATS

        for label, url in WEB_CHATS.items():
            action = yours(web_chats_menu.addAction(label))  # Their own names.
            # In the chat sidebar, beside your agent chat, as promised.
            action.triggered.connect(
                lambda checked=False, url=url: self._open_website_assistant(url)
            )
        web_chats_menu.addSeparator()
        web_chats_menu.addAction("Current tab in chat sidebar").triggered.connect(
            self._dock_web_chat
        )
        web_chats_menu.addAction("Share instructions with a chat…").triggered.connect(
            self._choose_web_chat
        )
        web_chats_menu.addAction("Chatbot relay…").triggered.connect(
            lambda: self._open_chatbot_relay()
        )
        for label, key, mode in (
            ("Command palette…", "Ctrl+Shift+P", ""),
            ("Search tabs…", "Ctrl+Shift+E", "%"),
            ("Search history…", "Ctrl+Shift+Y", "#"),
        ):
            action = QAction(label, self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(
                lambda _=False, mode=mode: self._open_palette(mode)
            )
            view_menu.addAction(action)
            if mode == "%":
                search_tabs_action = action
            elif not mode:
                palette_action = action
        for label, keys, step in (
            ("Next tab", ("Ctrl+Tab", "Ctrl+PgDown"), 1),
            ("Previous tab", ("Ctrl+Shift+Tab", "Ctrl+PgUp"), -1),
        ):
            action = QAction(label, self)
            action.setShortcuts([QKeySequence(key) for key in keys])
            action.triggered.connect(lambda _=False, step=step: self._cycle_tab(step))
            tabs_menu.addAction(action)
        # Ctrl+1–8 open that tab and Ctrl+9 the last one, as in Chrome.
        for number in range(1, 10):
            action = QAction(f"Go to tab {number}", self)
            action.setShortcut(QKeySequence(f"Ctrl+{number}"))
            action.triggered.connect(lambda _=False, n=number: self._jump_to_tab(n))
            self.addAction(action)
        devtools_menu = view_menu.addMenu("Developer tools")
        for label, shortcuts, handler in (
            ("Toggle developer tools", ("F12", "Ctrl+Shift+I"), self._toggle_devtools),
            ("JavaScript console", ("Ctrl+Shift+J",), self._devtools_console),
            ("Inspect element", ("Ctrl+Shift+C",), self._devtools_pick),
        ):
            action = QAction(label, self)
            action.setShortcuts([QKeySequence(key) for key in shortcuts])
            action.triggered.connect(handler)
            devtools_menu.addAction(action)
            self.addAction(action)
        devtools_menu.addSeparator()
        for label, side in (
            ("Dock to right", "right"),
            ("Dock to bottom", "bottom"),
            ("Separate window", "window"),
        ):
            devtools_menu.addAction(label).triggered.connect(
                lambda _=False, side=side: self.devtools.set_side(side)
            )
        view_menu.addSeparator()
        self.zoom_in_action = QAction("Zoom in", self)
        self.zoom_in_action.setShortcuts(
            [QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")]
        )
        self.zoom_in_action.triggered.connect(lambda: self._zoom(1))
        view_menu.addAction(self.zoom_in_action)
        self.zoom_out_action = QAction("Zoom out", self)
        self.zoom_out_action.setShortcut(QKeySequence("Ctrl+-"))
        self.zoom_out_action.triggered.connect(lambda: self._zoom(-1))
        view_menu.addAction(self.zoom_out_action)
        self.zoom_reset_action = QAction("Reset zoom", self)
        self.zoom_reset_action.setShortcut(QKeySequence("Ctrl+0"))
        self.zoom_reset_action.triggered.connect(lambda: self._zoom())
        view_menu.addAction(self.zoom_reset_action)
        # Reset Layout stays in View whatever the toolbar shows, so a layout
        # can always be recovered without a visible control.
        reset_layout_action = QAction("Reset layout", self)
        reset_layout_action.triggered.connect(self.reset_layout)
        view_menu.addAction(reset_layout_action)
        new_profile_action = QAction("New profile…", self)
        new_profile_action.triggered.connect(self._create_profile)
        profile_menu.addAction(new_profile_action)
        switch_profile_action = QAction("Switch profile…", self)
        switch_profile_action.triggered.connect(self._switch_profile)
        profile_menu.addAction(switch_profile_action)
        manage_profiles = QAction("Manage profiles…", self)
        manage_profiles.triggered.connect(self._manage_profiles)
        profile_menu.addAction(manage_profiles)
        rename_profile_action = QAction("Rename profile…", self)
        rename_profile_action.triggered.connect(self._rename_profile)
        profile_menu.addAction(rename_profile_action)
        delete_profile_action = QAction("Delete profile…", self)
        delete_profile_action.triggered.connect(self._delete_profile)
        profile_menu.addAction(delete_profile_action)
        profile_menu.addSeparator()
        # Incognito, the private profile or both, as Settings → Privacy →
        # Incognito windows offers them, each with its own words and keys
        # (_apply_incognito_mode).
        pop_search_action = self.new_incognito_action = QAction(
            "New incognito window", self
        )
        pop_search_action.setShortcut(QKeySequence("Ctrl+Shift+N"))
        pop_search_action.triggered.connect(
            lambda: self._pop_out_profile_named(SEARCH_NAME)
        )
        profile_menu.addAction(pop_search_action)
        self.new_private_action = QAction("New private profile window", self)
        self.new_private_action.triggered.connect(
            lambda: self._pop_out_profile_named(PRIVATE_NAME)
        )
        profile_menu.addAction(self.new_private_action)
        search_profile_action = self.incognito_action = QAction(
            "Switch to incognito and back", self
        )
        search_profile_action.setShortcut(QKeySequence("Ctrl+Shift+0"))
        search_profile_action.triggered.connect(lambda: self.toggle_incognito())
        profile_menu.addAction(search_profile_action)
        self.private_switch_action = QAction("Switch to private profile and back", self)
        self.private_switch_action.triggered.connect(
            lambda: self.toggle_incognito(PRIVATE_NAME)
        )
        profile_menu.addAction(self.private_switch_action)
        self.forget_private_action = QAction("Forget private profile", self)
        self.forget_private_action.triggered.connect(self.forget_private_profile)
        profile_menu.addAction(self.forget_private_action)
        # On while there is a private profile to forget.
        registry = self.profile_manager.registry
        for signal in (registry.private_profile_made, registry.profile_usage_changed):
            signal.connect(self._forget_private_shown)
        self.rename_profile_action = rename_profile_action
        self.delete_profile_action = delete_profile_action
        profile_menu.aboutToShow.connect(self._profile_menu_showing)
        # Quick shortcuts submenu
        self.profile_shortcuts_menu = QMenu("Quick switch", self)
        profile_menu.addMenu(self.profile_shortcuts_menu)
        # Any profile in a window of its own, beside this one, as Ctrl+Shift+N
        # does for incognito; this window keeps its profile.
        self.profile_windows_menu = QMenu("Open profile in new window", self)
        self.profile_windows_menu.aboutToShow.connect(self._fill_profile_windows_menu)
        profile_menu.addMenu(self.profile_windows_menu)
        new_profile_window = QAction("New profile in new window…", self)
        new_profile_window.setShortcut(QKeySequence("Ctrl+Alt+N"))
        new_profile_window.triggered.connect(self._new_profile_window)
        profile_menu.addAction(new_profile_window)
        # Three ways to a profile's window, each saying which it is.
        for action, text in (
            (
                manage_profiles,
                "All your profiles in Settings: switch, open one in a new window, "
                "rename or delete (its data is kept)",
            ),
            (
                self.profile_windows_menu.menuAction(),
                "Open one of your profiles in a window of its own; this window "
                "keeps its profile",
            ),
            (
                new_profile_window,
                "Make a new profile and open it in a window of its own; this "
                "window keeps its profile",
            ),
            (
                delete_profile_action,
                "Delete a profile in Settings; its data is kept, so it can be "
                "recovered",
            ),
        ):
            action.setStatusTip(text)
            action.setToolTip(text)
        profile_menu.setToolTipsVisible(True)
        general_menu.addSeparator()
        general_menu.addAction(exit_action)
        tabs_menu.addSeparator()
        group_menu = tabs_menu.addMenu("Tab groups")
        # Every tab at once, zoomed out and clustered, where groups are made
        # by dragging (Safari's Show All Tabs key; Ctrl+Shift+Space is
        # Dictation's). Tabs and View are full (at most 18 and 24 items).
        self.tab_map_action = QAction("Tab map", self)
        self.tab_map_action.setShortcut(QKeySequence("Ctrl+Shift+\\"))
        self.tab_map_action.triggered.connect(self.show_tab_map)
        group_menu.addAction(self.tab_map_action)
        group_menu.addSeparator()
        group_menu.addAction("Set current tab group…").triggered.connect(
            lambda: self._handle_group_rename_request(self.current_tab_index)
        )
        group_menu.addAction("Remove current tab from group").triggered.connect(
            lambda: self._clear_tab_group(self.current_tab_index)
        )
        toggle_group_action = group_menu.addAction("Collapse / expand current group")
        toggle_group_action.triggered.connect(self._toggle_current_tab_group)
        group_menu.aboutToShow.connect(
            lambda: toggle_group_action.setEnabled(
                0 <= self.current_tab_index < len(self.tabs)
                and self.tabs[self.current_tab_index].group_id
                in self.tab_manager.groups
            )
        )
        group_menu.addSeparator()
        manage_groups_action = QAction("Manage tab groups…", self)
        manage_groups_action.triggered.connect(self._manage_tab_groups)
        group_menu.addAction(manage_groups_action)
        install_app_action = QAction("Install this site as an app…", self)
        install_app_action.triggered.connect(self.install_site_app)
        tabs_menu.addAction(install_app_action)
        site_apps_action = QAction("Site apps…", self)
        site_apps_action.triggered.connect(self.manage_site_apps)
        tabs_menu.addAction(site_apps_action)
        organize_action = QAction("Organize tabs with agent…", self)
        organize_action.triggered.connect(self.organize_tabs)
        tabs_menu.addAction(organize_action)
        compare_action = QAction("Compare tabs with agent…", self)
        compare_action.triggered.connect(self.compare_tabs)
        tabs_menu.addAction(compare_action)
        # Hidden with the rest of the agent features (_apply_agent_features).
        self._agent_tab_actions = (organize_action, compare_action)
        view_cookies_action = QAction("View cookies…", self)
        view_cookies_action.triggered.connect(self._view_cookies)
        cookies_menu.addAction(view_cookies_action)
        clear_cookies_action = QAction("Clear all cookies", self)
        clear_cookies_action.triggered.connect(self._clear_all_cookies)
        cookies_menu.addAction(clear_cookies_action)
        use_global_action = QAction("Use global cookies for this site…", self)
        use_global_action.triggered.connect(self._use_global_cookies)
        cookies_menu.addAction(use_global_action)
        # Commands whose shortcut tooltips and labels name (show_shortcut_keys).
        self._keyed_actions = {
            "new_tab": new_tab_action,
            "reload": self.reload_action,
            "zoom_reset": self.zoom_reset_action,
            "bookmark": bookmark_action,
            "fill_login": fill_login_action,
            "workspace": switch_space,
            "downloads": downloads_action,
            "search_tabs": search_tabs_action,
            "palette": palette_action,
            "reader": self.reader_action,
            "agents": self.agent_sidebar_action,
            "bookmarks_bar": self.bookmarks_bar_action,
        }
        self.shortcut_keys = {}
        self._native_layout_actions = {
            "new_tab": new_tab_action,
            "reload": self.reload_action,
            "home": home_action,
            "address": focus_address_action,
            "find": self.find_action,
            "zoom_in": self.zoom_in_action,
            "zoom_out": self.zoom_out_action,
            "zoom_reset": self.zoom_reset_action,
            "agents": self.agent_sidebar_action,
            "downloads": downloads_action,
            "passwords": passwords_action,
            "layout_settings": layout_action,
        }

        def register_actions(menu):
            # Hidden menu bars must not disable ordinary browsing shortcuts.
            for action in menu.actions():
                self.addAction(action)
                if action.menu() is not None:
                    register_actions(action.menu())

        from browser.menus import commands
        from browser.menus.menu_layout import arrange

        # Each command by its id from here on (its label is display text).
        commands.name(self.zoom_reset_action, "reset_zoom")
        commands.assign(self._layout_menus)
        self._apply_incognito_mode(keys=False)
        self._show_agent_access()
        # Put in Workspaces as it fills.
        commands.adopt(self.switch_workspace_action, "switch_workspace")
        arrange(self._layout_menus)
        from browser.menus import shortcuts

        self._fill_commands_menu()
        self._fill_skills_menu()
        self._fill_automations_menu()
        shortcuts.apply(self)
        for menu in self._layout_menus.values():
            register_actions(menu)
        editors = {
            "Downloads",
            "Ad blocking",
            "Settings",
            "Page style",
            "Passwords",
            "Website permissions",
            "Layout settings",
            "Customize New Tab",
            "Manage bookmarks",
            "Bookmark this page",
            "Approvals",
            "App connections",
            "Agent file library",
            "Agent connection setup",
            "New profile",
            "Switch profile",
            "Rename profile",
            "Delete profile",
            "Manage profiles",
            "Manage tab groups",
            "View cookies",
        }
        for action in self.actions():
            if commands.english(action).replace("…", "").strip() in editors:
                action.setProperty("steed_editor", True)

    def setup_ui(self):
        central = QWidget()
        central.setObjectName("SteedCentral")
        self.setCentralWidget(central)
        # Side tab strips sit beside the whole browser column, so the column
        # (address bar, bars, page) lives inside a horizontal row.
        self.chrome_row = QHBoxLayout(central)
        self.chrome_row.setContentsMargins(0, 0, 0, 0)
        self.chrome_row.setSpacing(0)
        self.chrome_column = QWidget(central)
        self.chrome_column.setObjectName("SteedColumn")
        layout = QVBoxLayout(self.chrome_column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.chrome_layout = layout
        self.chrome_row.addWidget(self.chrome_column, 1)
        # Tab strip. The native one needs no renderer process; switching applies
        # to windows opened afterwards.
        from browser.engine import memory_modes
        from browser.surfaces.interface_mode import native

        self._memory = memory_modes.apply_process_policies(self.config)
        QTimer.singleShot(0, self._apply_memory_policies)
        from browser.engine import page_unload

        page_unload.ENABLED = bool(self.config.get("save_before_closing", True))
        # Mouse back/forward side buttons over any part of this window.
        QApplication.instance().installEventFilter(self)
        if len(self.profile_manager.registry.owners) == 1:
            QTimer.singleShot(1500, self._offer_old_pairing_cleanup)
            QTimer.singleShot(2500, self._warn_codecs_replaced)
        memory_modes.monitor().changed.connect(self._memory_pressure_changed)
        memory_modes.monitor().start()
        strip = TabStrip
        if native():
            from browser.tabs.native_tab_strip import NativeTabStrip

            strip = NativeTabStrip
        self.tab_bar = strip(self.chrome_column)
        self.tab_bar.new_tab_requested.connect(self.new_tab_from_you)
        # List all tabs: the tab search (Ctrl+Shift+E).
        self.tab_bar.list_requested.connect(lambda: self._open_palette("%"))
        # Zoomed out on the strip (Ctrl+wheel, a pinch): the tab map.
        self.tab_bar.overview_requested.connect(self.show_tab_map)
        self.tab_bar.page_focus_requested.connect(self._focus_clicked_tab)
        self.tab_bar.tab_changed.connect(self._switch_tab)
        self.tab_bar.tab_close_requested.connect(self._close_tab)
        self.tab_bar.tab_moved.connect(self._on_tab_moved)
        dropped = getattr(self.tab_bar, "tab_dropped", None)
        if dropped is not None:  # The HTML strip's drags (Chrome's groups).
            dropped.connect(self._regroup_dropped)
        self.tab_bar.group_rename_requested.connect(self._handle_group_rename_request)
        self.tab_bar.group_set_requested.connect(self._set_tab_group_existing)
        self.tab_bar.group_clear_requested.connect(self._clear_tab_group)
        self.tab_bar.group_toggle_requested.connect(self._toggle_named_group)
        self.tab_bar.context_requested.connect(self._show_tab_menu)
        self.tab_bar.tab_hovered.connect(self._show_tab_preview)
        self.tab_bar.hover_ended.connect(self._hide_tab_preview)
        self.tab_bar.group_context_requested.connect(self._show_group_menu)
        self.tab_bar.mute_toggled.connect(self._toggle_tab_mute)
        self.tab_bar.drag_started.connect(self._tab_drag_started)
        self.tab_bar.tab_received.connect(self._tab_dropped_here)
        self.tab_bar.detach_requested.connect(self._tear_off_tab)
        self.tab_bar.width_chosen.connect(self._commit_tab_width)
        layout.addWidget(self.tab_bar)
        # Address bar
        self.address_bar = AddressBar()
        self.address_bar.url_changed.connect(self._navigate_to_url)
        self.address_bar.tab_switch_requested.connect(self._switch_to_tab_key)
        self.address_bar.tab_source = self._suggestion_tabs
        self.address_bar.agent_source = self._suggestion_agents
        self.address_bar.ask_pages_source = self.named_pages_words
        self.address_bar.back_requested.connect(self._go_back)
        self.address_bar.forward_requested.connect(self._go_forward)
        self.address_bar.reload_requested.connect(self._reload)
        self.address_bar.home_requested.connect(self._go_home)
        self.address_bar.passwords_requested.connect(
            lambda: self.password_assistant.show_menu()
        )
        self.address_bar.reset_zoom_requested.connect(lambda: self._zoom())
        self.address_bar.resume_agents_requested.connect(
            lambda: self._toggle_agents_paused(False)
        )
        self.address_bar.zoom_offer_accepted.connect(self._accept_zoom_offer)
        self.address_bar.site_menu_requested.connect(self._show_site_menu)
        self.address_bar.container_requested.connect(self._container_label_clicked)
        # The desktop's high-contrast setting as last seen: turned while
        # Steed runs, it arrives as a theme change (see event()).
        from browser.look.lumen import desktop_contrast, desktop_text_scale

        self._desktop_contrast = desktop_contrast()
        # And its text size (Settings → View → Text size: Follow the desktop).
        self._desktop_text = desktop_text_scale()
        self.address_bar.bookmark_requested.connect(self._bookmark_current)
        self.address_bar.reader_requested.connect(self._toggle_reader)
        self.address_bar.downloads_requested.connect(self._show_downloads_menu)
        self.address_bar.media_requested.connect(self._show_media_menu)
        self.address_bar.extensions_requested.connect(self._show_extensions_menu)
        self.profile_manager.registry.extensions.changed.connect(
            self._extensions_changed
        )
        self.profile_manager.registry.extensions.bridges.badges_changed.connect(
            self._extensions_changed
        )
        # Media paused a while: its button settles to an icon alone.
        self._media_quiet_timer = QTimer(self)
        self._media_quiet_timer.setSingleShot(True)
        self._media_quiet_timer.timeout.connect(self._media_changed)
        # After a download: a tick for a moment, then the downloads icon
        # alone for an hour (as in Chrome), then nothing.
        self._downloads_recent = QTimer(self)
        self._downloads_recent.setSingleShot(True)
        self._downloads_recent.setInterval(DOWNLOADS_ICON_MS)
        self._downloads_recent.timeout.connect(self._downloads_changed)
        self._downloads_settle = QTimer(self)
        self._downloads_settle.setSingleShot(True)
        self._downloads_settle.setInterval(DOWNLOAD_DONE_MS)
        self._downloads_settle.timeout.connect(self._downloads_settled)
        self.download_manager.changed.connect(self._downloads_changed)
        self.download_manager.finished.connect(self._download_finished)
        self.browser_menu = QMenu(self)
        from browser.menus.commands import name as command_named
        from browser.menus.menu_layout import EVERYDAY_LAST, everyday

        # Zoom − 100% + as one row of the ☰ menu (its buttons in Steed's
        # menu; a sub-menu of the three in a plain one).
        self.zoom_row = QMenu(tr("Zoom"), self)
        command_named(self.zoom_row.menuAction(), "zoom")
        self.zoom_row.addActions(
            [self.zoom_out_action, self.zoom_reset_action, self.zoom_in_action]
        )
        self.zoom_row.menuAction().setProperty("steed_zoom", True)
        # Settings, History, Downloads and the like at the top; the rest in
        # the menus below them, and Quit last.
        for group in everyday(self._layout_menus, {"zoom": self.zoom_row.menuAction()}):
            self.browser_menu.addActions(group)
            self.browser_menu.addSeparator()
        for menu in self._layout_menus.values():
            self.browser_menu.addMenu(menu)
        self._browser_menu_last = [
            action
            for group in everyday(self._layout_menus, groups=(EVERYDAY_LAST,))
            for action in group
        ]
        self._browser_menu_tail()
        self._fit_browser_menu()
        # Steed's own ☰ menu (its zoom row, Quit last), not the Qt menu: a
        # QMenu here was cut off below Tabs on a laptop screen.
        self.address_bar.menu_btn.clicked.connect(self._show_browser_menu)
        from browser.surfaces.html_menu import attach

        # Steed's menu under it, as every menu (setMenu showed a Qt one).
        attach(self.address_bar.workspace_btn, self.workspaces_menu, self)
        # The profile menu is Steed's menu too (a Qt one here was the small
        # square style, and didn't take the keyboard: design review).
        attach(self.address_bar.profile_btn, self._layout_menus["profile"], self)
        self._show_profile_button()
        # A window opened incognito has no extensions to show either.
        self.address_bar.show_extensions(self._extensions_here())
        self._show_workspace()
        layout.addWidget(self.address_bar)
        from browser.bookmarks.bookmarks_bar import BookmarksBar

        self.bookmarks_bar = BookmarksBar(self.chrome_column)
        self.bookmarks_bar.opened.connect(self._open_bookmark)
        self.bookmarks_bar.import_requested.connect(self._open_import)
        self.bookmarks_bar.setVisible(self._bookmarks_bar_mode() == "always")
        # Right-click: when it shows, as in Chrome and Firefox.
        self.bookmarks_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.bookmarks_bar.customContextMenuRequested.connect(
            self._show_bookmarks_bar_menu
        )
        layout.addWidget(self.bookmarks_bar)
        self.loading_indicator = QProgressBar()
        self.loading_indicator.setRange(0, 100)
        self.loading_indicator.setAccessibleName("Page loading progress")
        self.loading_indicator.hide()
        layout.addWidget(self.loading_indicator)
        self.find_bar = FindBar(self.navigation)
        self.find_bar.apply_style(self.address_bar.colors)
        self.find_bar.closed.connect(self._focus_page)
        self.find_bar.shown.connect(self._place_find_box)
        self.find_bar.matched.connect(self._keep_find_box_off_match)
        # The floating box moved to the left, off the match it covered.
        self._find_box_left = False
        layout.addWidget(self.find_bar)
        # Who is using the tab, with Take Back: a small pill over the foot of
        # the page, as Claude in Chrome shows it, not a bar above it, so
        # handing a tab over never moves the page under the pointer
        # (everyday, round 9), nor covers a site's header (its Donate link:
        # walk, round 10).
        self.live_bar = QFrame(self)
        self.live_bar.setObjectName("AgentControlBar")
        self.live_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        live_layout = QHBoxLayout(self.live_bar)
        live_layout.setContentsMargins(14, 5, 6, 5)
        live_layout.setSpacing(10)
        self.live_label = QLabel()
        self.live_label.setTextFormat(Qt.TextFormat.PlainText)
        self.live_label.setWordWrap(True)
        live_layout.addWidget(self.live_label, 1)
        from browser.agents.access.tab_control import TAKE_BACK, TAKE_BACK_TIP

        self.take_back_button = QPushButton(TAKE_BACK)
        self.take_back_button.setToolTip(TAKE_BACK_TIP)
        self.take_back_button.setProperty("primary", True)
        self.take_back_button.clicked.connect(self._take_back_current_tab)
        # What the chat may do besides this tab, each grant with Revoke
        # (browser/agents/access/chat_access).
        self.access_button = QPushButton("What it may do")
        self.access_button.setToolTip(
            "Everything this chat's agent may do now, with Revoke on each"
        )
        self.access_button.clicked.connect(self._show_tab_agent_access)
        live_layout.addWidget(self.access_button)
        live_layout.addWidget(self.take_back_button)
        self.live_bar.hide()
        self._live_tasks = None
        # Chats whose reply finished while they hold tabs here: the banner
        # says they are done (control stays until Take Back).
        self._agents_done = set()
        # Tab container
        self.tab_container = QWidget()
        self.tab_container.setObjectName("SteedPages")
        self.tab_container.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        # Side by side: only the current tab shows, and in split view the
        # tab beside it.
        self.tab_layout = QHBoxLayout(self.tab_container)
        self.tab_layout.setContentsMargins(0, 0, 0, 0)
        self.tab_layout.setSpacing(0)
        self._arrange_find_bar()
        # Split view: the two tabs shown side by side, [left, right]. They
        # show together whenever either is selected; any other tab shows alone.
        self.split_pair = None
        # The left side's share of the width (the divider moves it).
        self.split_share = 0.5
        self.split_divider = None
        QApplication.instance().focusChanged.connect(self._focus_changed)
        # Pages share a splitter with docked Developer Tools.
        from browser.passwords.password_assistant import PasswordAssistant

        self.password_assistant = PasswordAssistant(self)
        layout.addWidget(self.password_assistant.bar)
        layout.addWidget(self.password_assistant.forms.bar)
        from browser.agents.pages.handoff_prompt import HandoffBar

        self.handoff_bar = HandoffBar(self)
        layout.addWidget(self.handoff_bar)
        from browser.navigation.mouse_gestures import MouseGestures

        self.mouse_gestures = MouseGestures(self)
        from browser.extensions.extension_install import ExtensionInstaller, StoreBar

        self.extension_installer = ExtensionInstaller(self)
        self.store_bar = StoreBar(self)
        layout.addWidget(self.store_bar)
        from browser.agents.access.page_access_bar import PageAccessBar

        self.page_access_bar = PageAccessBar(self)
        layout.addWidget(self.page_access_bar)
        from browser.navigation.keyword_bar import KeywordSearchBar

        self.keyword_bar = KeywordSearchBar(self)
        layout.addWidget(self.keyword_bar)
        from browser.passwords.passkey_prompt import PasskeyBar

        self.passkey_bar = PasskeyBar(self)
        layout.addWidget(self.passkey_bar)
        self._style_page_bars(self.address_bar.colors)
        self.content_area = QSplitter(Qt.Orientation.Horizontal)
        self.content_area.setObjectName("SteedContent")
        self.content_area.setChildrenCollapsible(False)
        self.content_area.addWidget(self.tab_container)
        # Docked panels (the agent sidebar…) sit beside the pages, below the
        # tab strip, toolbar and bars, which keep the window's whole width (as
        # Chrome's side panel does): the pages and their docks share a main
        # window of their own inside the browser column.
        self.dock_host = QMainWindow(self.chrome_column)
        # A main window is made a window of its own; this one is a part.
        self.dock_host.setWindowFlags(Qt.WindowType.Widget)
        self.dock_host.setObjectName("SteedDocks")
        self.dock_host.setDockOptions(self.dockOptions())
        self.dock_host.setCentralWidget(self.content_area)
        layout.addWidget(self.dock_host, 1)
        self.devtools = DevToolsHost(self, self.content_area)
        # Status bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        # With the status bar hidden, its messages show briefly over the page.
        from browser.window.status_overlay import StatusOverlay

        self.status_overlay = StatusOverlay(self)
        self.status_bar.messageChanged.connect(self.status_overlay.show_message)
        self.status_bar.messageChanged.connect(self._status_said)
        self._told = ("", 0.0)
        self.status_bar.addPermanentWidget(self.auto_approval_notice)
        # Permission and download signals are connected per tab in _new_tab

    def apply_dark_mode(self):
        self._style_bookmarks_bar()
        self._apply_dark_mode()

    def _page_base_color(self):
        """The colour under Steed's own pages (root.css's --bg, or the page
        background you chose in Style), in this window's theme."""
        from PyQt6.QtGui import QColor

        from browser.look.page_style import palette

        styles = self.profile_manager.registry.page_style
        profile = self.profile_manager.current_profile_name
        dark = styles.dark(profile)
        try:
            # As the pages wear them now: the New Tab photo's, then yours.
            colors = {
                **styles.base_palette(profile, dark),
                **styles.own_colors(profile),
            }
        except (OSError, ValueError, KeyError):
            colors = palette(dark)
        color = QColor(colors.get("bg", ""))
        return color if color.isValid() else QColor("white")

    def _paint_page_base(self, tab, url):
        """What a tab shows before its page draws, and under a page that
        draws no background: Steed's colour for New Tab and Steed's pages,
        the engine's white for websites (which expect it, as in Chrome)."""
        from PyQt6.QtGui import QColor

        page = tab.page()
        if page is None or sip.isdeleted(page):
            return
        steed = (
            url.isEmpty()
            or url.scheme() == "steed"
            or getattr(tab, "workspace_name", None)
            or getattr(tab, "agent_panel", False)
        )
        color = self._page_base_color() if steed else QColor("white")
        if page.backgroundColor() != color:
            page.setBackgroundColor(color)

    def _apply_dark_mode(self):
        for tab in getattr(self, "tabs", ()):
            self._paint_page_base(tab, tab.url())
        styles = self.profile_manager.registry.page_style
        # The palette's fields and your own CSS's :root colours: the frame,
        # tabs and toolbar follow them as Steed's pages do (an accent alone
        # in your CSS changes only the accent: the photo's colours stay).
        own = styles.own_colors(self.profile_manager.current_profile_name)
        fields = styles.get(self.profile_manager.current_profile_name)["colors"]
        colors = own if fields or "bg" in own else {}
        if colors:
            from browser.look.page_style import palette

            chosen = {
                **palette(styles.dark(self.profile_manager.current_profile_name)),
                **colors,
            }
            self.setStyleSheet(
                "QWidget {background:" + chosen["bg"] + ";color:" + chosen["ink"] + ";}"
                "QLineEdit, QComboBox, QPushButton {background:"
                + chosen["surface"]
                + ";color:"
                + chosen["ink"]
                + ";border:1px solid "
                + chosen["border"]
                + ";padding:4px 8px;}"
                "QPushButton:hover {background:" + chosen["soft"] + ";}"
                "QMenu::item:selected {background:" + chosen["soft"] + ";}"
                "QMenu {menu-scrollable: 1;}"
            )
        elif self.profile_manager.registry.page_style.dark(
            self.profile_manager.current_profile_name
        ):
            self.setStyleSheet("""
                QMainWindow {background-color:#1e1e1e;color:#fff;}
                QWidget {background-color:#1e1e1e;color:#fff;}
                QLineEdit {background:#2d2d2d;color:#fff;border:1px solid #3d3d3d;padding:4px;}
                QPushButton {background:#2d2d2d;color:#fff;border:1px solid #3d3d3d;padding:4px 8px;}
                QPushButton:hover {background:#3d3d3d;}
                QPushButton:pressed {background:#1d1d1d;}
                QMenuBar {background:#1e1e1e;color:#fff;}
                QMenu {background:#2d2d2d;color:#fff;menu-scrollable:1;}
                QMenu::item:selected {background:#3d3d3d;}
                QStatusBar {background:#1e1e1e;color:#fff;}
            """)
        else:
            self.setStyleSheet("")

        sidebar = getattr(self, "agent_sidebar", None)
        if sidebar is not None:
            sidebar._apply_style()
        styles = self.profile_manager.registry.page_style
        profile = self.profile_manager.current_profile_name
        dark = styles.dark(profile)
        accent = None
        tint = (
            None
            if colors
            else self.profile_manager.registry.start_pages.theme_tint(profile)
        )
        if colors:
            from browser.look.contrast import is_dark

            toolbar = chosen["bg"]
            accent = colors.get("accent")
            # Light text on a dark background you chose, whatever the theme.
            dark = is_dark(toolbar)
        elif tint:  # Colours from the new tab's photo.
            from browser.look.chrome_style import tint_colors

            toolbar, accent = tint_colors(tint, dark)
        elif dark:
            toolbar = "#1e1e1e"
        else:
            toolbar = QApplication.palette().color(QPalette.ColorRole.Window).name()
        accent = own.get("accent", accent)
        style = styles.get(profile)
        glass, chosen = style["glass"], style["chrome"]
        # What the theme or photo gives (shown in Style), then the user's own.
        self.automatic_colors = browser_colors(toolbar, dark, accent, glass)
        colors = browser_colors(toolbar, dark, accent, glass, chosen)
        # Lumen, Steed's look, unless liquid glass (the photo) is chosen.
        # Lumen: the page as a card; with liquid glass it floats over the
        # frosted photo instead of the light.
        colors["lumen"] = True
        from browser.look import lumen

        # More contrast (Settings → View → Contrast, or the desktop's) for
        # the toolbar, the address field and the tab strip, as for the pages.
        if lumen.contrast(self.config) == "more":
            colors = more_contrast(colors)
        # Text size, for the sizes the bars' stylesheets give in pixels.
        colors["text_scale"] = lumen.text_scale(self.config)
        # And the toolbar's buttons and icons, with a size chosen.
        colors["icon_scale"] = lumen.icon_scale(self.config)
        colors["glide"] = not glass and lumen.level(self.config) != "minimal"
        if glass and not {"toolbar", "strip"} & set(chosen):
            colors.update(self._frost(profile, colors, dark))
        self.tab_bar.set_chrome(
            colors["toolbar"], dark, glass, colors["accent"], colors, sorted(chosen)
        )
        # Settings → View → Text size: the tab strip's titles and rows too.
        apply_text_scale = getattr(self.tab_bar, "apply_text_scale", None)
        if apply_text_scale is not None:
            apply_text_scale(
                lumen.text_scale(self.config), lumen.icon_scale(self.config)
            )
        # Incognito's New Tabs wear its mask in the tab strip.
        set_private = getattr(self.tab_bar, "set_private", None)
        if set_private is not None:
            name = self.profile_manager.current_profile_name
            set_private(
                ("private" if name == PRIVATE_NAME else "incognito")
                if is_private(name)
                else False
            )
        previous = getattr(self, "_shown_colors", None)
        self._shown_colors = colors
        fade = (
            previous is not None
            and self.isVisible()
            and previous.get("glass") == colors.get("glass")
            and (previous["toolbar"], previous["accent"])
            != (colors["toolbar"], colors["accent"])
        )
        if fade:  # A new photo's colours: ease into them.
            self._fade_colors(previous, colors)
        else:
            self._fade_stop()
            self.address_bar.apply_style(colors)
        if getattr(self, "find_bar", None) is not None:
            self.find_bar.apply_style(colors)
        self._style_page_bars(colors)
        bars = bar_stylesheet(colors)
        # Scroll bars in dialogs and panels match the web pages' ones.
        self.setStyleSheet(self.styleSheet() + scrollbar_stylesheet(colors))
        menus = menu_stylesheet(colors)
        for menu in (
            getattr(self, "browser_menu", None),
            *getattr(self, "_layout_menus", {}).values(),
        ):
            if menu is not None:
                menu.setStyleSheet(menus)
        self.menuBar().setStyleSheet(bars)
        self.status_bar.setStyleSheet(bars)
        self._apply_lumen(colors)
        self._restyle_surfaces()
        if hasattr(self, "layout_preferences"):
            self._apply_layout_text()

    def _restyle_surfaces(self):
        """Steed's open HTML parts (pages in tabs, the agent sidebar, dialogs,
        Settings) take new colours, style and motion now, not when reopened.
        (Each publishes only if something changed.)"""
        if getattr(self, "_closing", False):
            return
        for tab in getattr(self, "tabs", ()):
            controller = getattr(tab, "workspace_controller", None)
            if tab.workspace_name and controller is not None:
                # Settings names it _publish; the other pages publish.
                update = getattr(controller, "publish", None) or getattr(
                    controller, "_publish", None
                )
                if update is not None:
                    update()
        for host in getattr(self, "_html_dialogs", ()):
            if not sip.isdeleted(host) and not host.closed:
                host.publish()
        sidebar = getattr(self, "agent_sidebar", None)
        if sidebar is not None and not sip.isdeleted(sidebar):
            sidebar._publish()

    # ---------- Lumen: the page as a card in the light ----------

    def _apply_lumen(self, colors):
        from browser.look import lumen

        on = bool(colors.get("lumen"))
        self._lumen = on
        if on:
            self.setStyleSheet(self.styleSheet() + lumen.WINDOW_STYLE)
        from browser.look.page_style import lumen_settings

        styles = self.profile_manager.registry.page_style
        self._lumen_style = lumen_settings(
            styles.get(self.profile_manager.current_profile_name)["lumen"]
        )
        lumen.apply_font(QApplication.instance(), self._lumen_style["font"])
        # Settings → View → Text size, chosen: the window's Qt parts too.
        lumen.apply_text_size(QApplication.instance(), self.config)
        if not hasattr(self, "_card_corners"):
            self._card_corners = []
            self._light_animator = lumen.LightAnimator(self)
        # Compact mode is all page (the bars float over it): no card there.
        compact = getattr(getattr(self, "compact", None), "active", False)
        self._card_shown(
            on and not compact and not getattr(self, "_was_fullscreen", False)
        )
        if not on:
            self.light = None
            self.tab_bar.set_light(None)
            self.update()
            return
        if colors.get("glass"):
            # The frosted picture is the backdrop; the tab strip has its own.
            self._light_animator.goal = None
            self.light = lumen.Light.flat(colors)
            self.tab_bar.set_light(None)
            self.update()
            return
        self._refresh_light(animate=False)

    def _card_shown(self, shown):
        """The page as a floating card (Lumen), or edge to edge."""
        from browser.look import lumen

        style = getattr(self, "_lumen_style", {})
        margin = style.get("card_margin", lumen.CARD_MARGIN) if shown else 0
        self._card_margin = margin
        self.content_area.setContentsMargins(margin, 0, margin, margin)
        # Split view: the gap between its sides is as wide.
        divider = getattr(self, "split_divider", None)
        if divider is not None:
            divider.setFixedWidth(max(8, margin))
        # Docked panels (the agent sidebar…) are cards in the light too.
        for dock in self.findChildren(QDockWidget):
            self._card_dock(dock, shown)
        self._cards_on = shown and style.get("card_radius", lumen.CARD_RADIUS) > 0
        self._place_card_corners()

    def _card_dock(self, dock, shown):
        content = dock.widget()
        if content is None or sip.isdeleted(dock):
            return
        margin = getattr(self, "_card_margin", 0) if shown else 0
        left = self.dockWidgetArea(dock) == Qt.DockWidgetArea.LeftDockWidgetArea
        content.setContentsMargins(
            margin if left else 0, 0, 0 if left else margin, margin
        )
        if dock.property("lumenCard") != bool(shown):
            dock.setProperty("lumenCard", bool(shown))
            dock.style().unpolish(dock)
            dock.style().polish(dock)
            content.style().unpolish(content)
            content.style().polish(content)

    def _refresh_light(self, animate=True):
        """Light the window in the current site's colour (its icon's), or the
        browser's accent; it flows there unless motion is off."""
        if (
            not getattr(self, "_lumen", False)
            or getattr(self, "_closing", False)
            or self._shown_colors.get("glass")
        ):
            return
        from browser.look import lumen

        colors = self._shown_colors
        effects = lumen.level(self.config)
        if effects == "minimal":
            target = lumen.Light.flat(colors, getattr(self, "_lumen_style", {}))
        else:
            tab = self._current_browser_tab()
            site = None
            if tab is not None and tab.url().scheme() in ("http", "https"):
                # The colour the site declares for itself, else its icon's.
                site = getattr(tab, "theme_color", None) or lumen.site_color(tab.icon())
            style = getattr(self, "_lumen_style", {})
            target = lumen.Light.of(
                colors, site if style.get("follow_site", True) else None, style
            )
        if not target.same(self._light_animator.goal):
            self._light_animator.go(
                target, animate=animate and effects != "minimal" and self.isVisible()
            )
        self.tab_bar.set_light(
            {
                **target.css(),
                "origin": [self.tab_bar.x(), self.tab_bar.mapTo(self, QPoint()).y()],
                "size": [self.width(), self.height()],
                "motion": effects != "minimal",
            }
        )

    def _read_theme_color(self, tab):
        """A site's own colour (<meta name="theme-color">, the one for the
        current theme if it gives two) for the light around its page."""
        tab.theme_color = None
        if tab.url().scheme() not in ("http", "https"):
            return
        from browser.look import lumen

        def found(value):
            if sip.isdeleted(tab) or self._closing:
                return
            tab.theme_color = lumen.theme_color(value)
            if tab is self._current_browser_tab():
                self._refresh_light()

        webengine.run_script(
            tab.page(),
            "(() => { for (const m of document.querySelectorAll('meta[name=theme-color]')) {"
            " if (!m.media || matchMedia(m.media).matches) return m.content; } return null; })()",
            found,
            world=webengine.STEED_WORLD,
        )

    def light_changed(self):
        """The light moved on a step: repaint everything outside the page."""
        from PyQt6.QtGui import QRegion

        card = self._card_rect()
        self.update(
            QRegion(self.rect()).subtracted(QRegion(card.adjusted(16, 16, -16, -16)))
        )
        for corner in getattr(self, "_card_corners", ()):
            corner.update()

    def _card_rect(self):
        area = self.content_area
        inner = area.contentsRect()
        return QRect(area.mapTo(self, inner.topLeft()), inner.size())

    @property
    def card_radius(self):
        from browser.look.lumen import CARD_RADIUS

        return getattr(self, "_lumen_style", {}).get("card_radius", CARD_RADIUS)

    def _cards(self):
        """The cards floating in the light, in window coordinates: the page
        (each side of split view) and docked panels."""
        if not getattr(self, "_lumen", False) or getattr(
            self, "_was_fullscreen", False
        ):
            return []
        cards = []
        if self.split_tab is not None:
            for tab in self.tabs:
                if tab.isVisible() and tab.parentWidget() is self.tab_container:
                    cards.append(QRect(tab.mapTo(self, QPoint()), tab.size()))
        if not cards:
            cards.append(self._card_rect())
        for dock in self.findChildren(QDockWidget):
            content = dock.widget()
            if (
                dock.isVisible()
                and not dock.isFloating()
                and content is not None
                and dock.property("lumenCard")
            ):
                inner = content.contentsRect()
                cards.append(QRect(content.mapTo(self, inner.topLeft()), inner.size()))
        return [card for card in cards if card.width() > 0 and card.height() > 0]

    def _place_card_corners(self):
        from browser.look.lumen import CardCorner

        cards = self._cards() if getattr(self, "_cards_on", False) else []
        radius = self.card_radius
        corners = self._card_corners
        while len(corners) < 4 * len(cards):
            corners.append(CardCorner(self, ("tl", "tr", "bl", "br")[len(corners) % 4]))
        for index, corner in enumerate(corners):
            if index >= 4 * len(cards):
                corner.hide()
                continue
            card = cards[index // 4]
            corner.resize(radius, radius)
            x = card.left() if "l" in corner.corner else card.right() + 1 - radius
            y = card.top() if "t" in corner.corner else card.bottom() + 1 - radius
            corner.move(x, y)
            corner.show()
            corner.raise_()
            corner.update()

    def paintEvent(self, event):
        light = getattr(self, "light", None)
        if light is None or not getattr(self, "_lumen", False):
            return super().paintEvent(event)
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QPainter

        painter = QPainter(self)
        self.paint_backdrop(painter, QRectF(event.rect()))
        painter.end()

    def paint_backdrop(self, painter, rect, origin=None):
        """The light, and the page card's shadow and rim, into rect; the
        painter's (0, 0) is `origin` in the window (corner pieces paint
        their bit of the same picture)."""
        from PyQt6.QtCore import QPointF, QRectF
        from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen

        origin = origin or QPointF(0, 0)
        radius = self.card_radius
        shadow = getattr(self, "_lumen_style", {}).get("card_shadow", 100) / 100
        frosted = getattr(self, "_glass_backdrop", None)
        if self._shown_colors.get("glass") and frosted is not None:
            painter.fillRect(rect, QColor(self._shown_colors["toolbar"]))
            painter.drawImage(rect, frosted, rect.translated(origin))
        else:
            self.light.paint(painter, rect, self.size(), origin)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(rect)
        painter.translate(-origin)
        dark = bool(self._shown_colors.get("dark"))
        for card in map(QRectF, self._cards()):
            for step, alpha in enumerate(
                (46, 30, 19, 11, 6, 3) if dark else (22, 14, 8, 4, 2)
            ):
                shade = QPainterPath()
                grown = card.adjusted(-step, -step + 1, step, step + 2)
                shade.addRoundedRect(grown, radius + step, radius + step)
                painter.setPen(
                    QPen(QColor(0, 0, 0, min(255, round(alpha * shadow))), 1.2)
                )
                painter.drawPath(shade)
            rim = QPainterPath()
            rim.addRoundedRect(
                card.adjusted(-0.5, -0.5, 0.5, 0.5), radius + 0.5, radius + 0.5
            )
            painter.setPen(
                QPen(QColor(255, 255, 255, 26) if dark else QColor(20, 30, 50, 30), 1)
            )
            painter.drawPath(rim)
        focused = self._focused_card()
        if focused is not None:
            # Split view: the side you are on glows in the accent.
            accent = QColor(self._shown_colors.get("accent") or "#8caaff")
            # Lit: a muted accent (a photo's) would vanish in the dark gap.
            hue, saturation, value, _ = accent.getHsvF()
            accent = QColor.fromHsvF(
                max(hue, 0.0),
                max(saturation, 0.5),
                max(value, 0.95) if dark else min(value, 0.75),
            )
            for step, alpha in enumerate((235, 120, 60, 28, 12)):
                glow = QPainterPath()
                grown = focused.adjusted(
                    -step - 0.5, -step - 0.5, step + 0.5, step + 0.5
                )
                glow.addRoundedRect(grown, radius + step + 0.5, radius + step + 0.5)
                accent.setAlpha(alpha)
                painter.setPen(QPen(accent, 1.6 if step == 0 else 1.2))
                painter.drawPath(glow)
        painter.restore()

    def _focused_card(self):
        """In split view with cards, the current side's card (window
        coordinates), else None."""
        from PyQt6.QtCore import QRectF

        if self.split_tab is None or not getattr(self, "_cards_on", False):
            return None
        if not 0 <= self.current_tab_index < len(self.tabs):
            return None
        tab = self.tabs[self.current_tab_index]
        if not tab.isVisible() or tab.parentWidget() is not self.tab_container:
            return None
        return QRectF(QRect(tab.mapTo(self, QPoint()), tab.size()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Glass bars show the picture at the window's size: redo them once
        # the resizing stops.
        if getattr(self, "_frost_cache", None) is not None:
            timer = getattr(self, "_frost_timer", None)
            if timer is None:
                timer = self._frost_timer = QTimer(self)
                timer.setSingleShot(True)
                timer.setInterval(250)
                timer.timeout.connect(self._resized)
            timer.start()

    def _resized(self):
        if self._closing:
            return
        self._canvas_moved = False
        self.apply_dark_mode()
        if self._canvas_moved:
            self._refresh_newtabs()

    def _fade_colors(self, old, new, duration=420):
        """Change the toolbar's colours smoothly from old to new (the tab
        strip eases along with a CSS transition)."""
        from PyQt6.QtCore import QEasingCurve, QVariantAnimation

        from browser.look.chrome_style import mix

        self._fade_stop()

        def blend(amount):
            mixed = dict(new)
            for key, value in new.items():
                before = old.get(key)
                if (
                    isinstance(value, str)
                    and isinstance(before, str)
                    and value.startswith("#")
                    and before.startswith("#")
                    and len(value) == len(before) == 7
                ):
                    mixed[key] = mix(before, value, amount)
            return mixed

        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(duration)
        animation.setEasingCurve(QEasingCurve.Type.InOutCubic)

        def step(amount):
            if not self._closing:
                colors = blend(float(amount))
                self.address_bar.apply_style(colors)
                self.address_bar.colors = new  # The colours it is heading for.
                bars = bar_stylesheet(colors)
                self.menuBar().setStyleSheet(bars)
                self.status_bar.setStyleSheet(bars)

        def finished():
            step(1.0)
            if getattr(self, "_fade", None) is animation:
                self._fade = None
            animation.deleteLater()

        animation.valueChanged.connect(step)
        animation.finished.connect(finished)
        self._fade = animation
        self.address_bar.colors = new  # Readable at once; painting catches up.
        animation.start()

    def _style_page_bars(self, colors):
        from browser.look.chrome_style import page_bar_stylesheet

        sheet = page_bar_stylesheet(colors)
        assistant = getattr(self, "password_assistant", None)
        tip = getattr(self, "_tip", None)  # A tip shown as a bar (TipBar).
        if tip is not None and (sip.isdeleted(tip) or not getattr(tip, "bar", False)):
            tip = None
        for bar in (
            getattr(assistant, "bar", None),
            getattr(self, "passkey_bar", None),
            getattr(self, "store_bar", None),
            getattr(self, "page_access_bar", None),
            getattr(self, "keyword_bar", None),
            tip,
        ):
            if bar is not None:
                bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
                bar.setStyleSheet(sheet)
        live = getattr(self, "live_bar", None)
        if live is not None:
            # The agent's banner over the page: the same colours, as a
            # rounded card edged in the accent, so it reads as Steed's.
            live.setStyleSheet(
                sheet.replace("QFrame#PasswordBar", "QFrame#AgentControlBar")
                + "QFrame#AgentControlBar { border: 1px solid "
                + colors["accent"]
                + "; border-radius: 16px; }"
            )

    def _fade_stop(self):
        animation = getattr(self, "_fade", None)
        if animation is not None:
            animation.stop()
            animation.deleteLater()
            self._fade = None

    def _frost(self, profile, colors, dark):
        """The New Tab picture as the background of the whole window: the
        bars (above the page, beside it, or over it in compact mode) show it
        frosted, the New Tab page the rest, lined up. {"frost_menu",
        "frost_toolbar": file paths, "frost_strip": a data URL}, or {}
        without a picture."""
        import base64
        import hashlib

        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QRect

        from browser.look.chrome_style import glass_canvas

        pages = self.profile_manager.registry.start_pages
        found = pages.background_image(profile)
        if found is None:
            return {}

        def place(widget, shown=True):
            if not shown or widget.isHidden() or widget.width() < 1:
                return None
            return QRect(widget.mapTo(self, QPoint(0, 0)), widget.size())

        content = self.tab_container.mapTo(self, QPoint(0, 0))
        width = max(self.width(), 1)
        # The whole window: tabs on the side reach below the page (its
        # card's margin), and a picture ending at the page left them a black
        # band there.
        height = max(
            self.height(), content.y() + self.tab_container.height(), content.y() + 1
        )
        regions = {
            "menu": place(self.menuBar(), self.menuBar().isVisible()),
            "strip": place(self.tab_bar),
            "toolbar": place(self.address_bar),
        }
        regions = {name: rect for name, rect in regions.items() if rect is not None}
        # Lumen: the whole window behind the page card (its margins and
        # corners show the same frosted picture as the bars).
        regions["window"] = QRect(0, 0, width, height)
        # The New Tab page shifts its picture by where it starts.
        canvas = (content.x(), content.y(), width, height)
        if pages.canvas != canvas:
            # Pages render with it from now on (style changes reload them);
            # after a resize, _resized shows open ones again.
            pages.canvas = canvas
            self._canvas_moved = True
        key = (
            found[0],
            canvas,
            tuple((name, rect.getRect()) for name, rect in regions.items()),
            dark,
        )
        if getattr(self, "_frost_cache", (None,))[0] == key:
            self._glass_backdrop = self._frost_cache[2]
            return self._frost_cache[1]
        pieces = glass_canvas(found[1], width, height, regions, dark, ("toolbar",))
        self._glass_backdrop = pieces.get("window")
        folder = self.config.config_dir / "frost"
        folder.mkdir(parents=True, exist_ok=True)
        name = hashlib.sha1(repr(key).encode()).hexdigest()[:16]
        result = {}
        for part in ("menu", "toolbar"):
            if part in pieces:
                path = folder / f"{part}-{name}.png"
                pieces[part].save(str(path))
                result["frost_" + part] = path.as_posix()
        if "strip" in pieces:
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            pieces["strip"].save(buffer, "JPEG", 85)
            result["frost_strip"] = "data:image/jpeg;base64," + base64.b64encode(
                bytes(data)
            ).decode("ascii")
        # Earlier slices: no longer shown (stylesheets name the new files).
        for old in folder.glob("*.png"):
            if name not in old.name:
                old.unlink(missing_ok=True)
        self._frost_cache = (key, result, self._glass_backdrop)
        return result

    # ---------- Manual layout ----------

    # Docked panels live in the dock host beside the pages (see setup_ui), so
    # the tab strip and toolbar above keep the whole width; these keep the
    # window's own dock calls working there.
    def _docks(self):
        host = getattr(self, "dock_host", None)
        return host if host is not None and not sip.isdeleted(host) else None

    def addDockWidget(self, area, dock, *args):
        host = self._docks()
        if host is None:
            return super().addDockWidget(area, dock, *args)
        return host.addDockWidget(area, dock, *args)

    def removeDockWidget(self, dock):
        host = self._docks()
        return (host or super()).removeDockWidget(dock)

    def dockWidgetArea(self, dock):
        host = self._docks()
        return (host or super()).dockWidgetArea(dock)

    def tabifyDockWidget(self, first, second):
        host = self._docks()
        return (host or super()).tabifyDockWidget(first, second)

    def tabifiedDockWidgets(self, dock):
        host = self._docks()
        return (host or super()).tabifiedDockWidgets(dock)

    def resizeDocks(self, docks, sizes, orientation):
        host = self._docks()
        return (host or super()).resizeDocks(docks, sizes, orientation)

    def page_area(self):
        """The pages' area, beside any docked panel (for placing popups)."""
        area = getattr(self, "content_area", None)
        return area if area is not None and not sip.isdeleted(area) else None

    def _page_block(self):
        """What holds the pages in the browser column (with their docks)."""
        return self._docks() or self.content_area

    def _sidebar_dock_area(self):
        """Return the dock area the saved layout asks for."""
        preferences = getattr(self, "layout_preferences", None)
        side = preferences.sidebar_side if preferences else "right"
        return (
            Qt.DockWidgetArea.LeftDockWidgetArea
            if side == "left"
            else Qt.DockWidgetArea.RightDockWidgetArea
        )

    def _apply_menu_order(self, order) -> None:
        """Reorder the menu bar and the ☰ menu's sub-menus (where people look
        with the menu bar hidden, the default), keeping every menu visible."""
        menus = getattr(self, "_layout_menus", {})
        reorder_menus(self.menuBar(), menus, order)
        browser_menu = getattr(self, "browser_menu", None)
        if browser_menu is not None:
            reorder_menus(browser_menu, menus, order)
            self._browser_menu_tail()

    def _browser_menu_tail(self) -> None:
        """Quit at the very end of the ☰ menu, after its sub-menus (moved
        menus are added after it), with a line above it."""
        menu, last = self.browser_menu, getattr(self, "_browser_menu_last", [])
        if not last:
            return
        if getattr(self, "_browser_menu_line", None) is None:
            self._browser_menu_line = QAction(self)
            self._browser_menu_line.setSeparator(True)
        for action in (self._browser_menu_line, *last):
            menu.removeAction(action)
            menu.addAction(action)

    def _apply_sidebar_layout(self) -> None:
        """Move and resize the docked agent sidebar to match the layout.

        The sidebar may not exist yet, and while it is embedded in an agent
        tab it belongs to that tab rather than the window; in both cases the
        saved layout is applied when the sidebar returns to the dock.
        """
        sidebar = getattr(self, "agent_sidebar", None)
        preferences = getattr(self, "layout_preferences", None)
        if sidebar is None or preferences is None or self.agent_tab is not None:
            return
        if sidebar.parent() not in (self, getattr(self, "dock_host", None)):
            return
        self.addDockWidget(self._sidebar_dock_area(), sidebar)
        self.resizeDocks(
            [sidebar], [preferences.sidebar_width], Qt.Orientation.Horizontal
        )

    def apply_layout(self, preferences: LayoutPreferences) -> None:
        """Show a layout in this window without saving it."""
        from browser.look.layout_panel import chrome_font

        self.layout_preferences = preferences
        self.setFont(chrome_font(preferences.text_size))
        self._apply_menu_order(preferences.menu_order)
        self.address_bar.apply_toolbar(
            preferences.toolbar_order, preferences.hidden_toolbar
        )
        self.address_bar.apply_density(preferences.density)
        self.tab_bar.apply_density(preferences.density)
        if getattr(self, "_shown_density", None) not in (None, preferences.density):
            # Steed's pages take the new density (root.css's tokens) at once.
            from browser.surfaces.html_surface import HtmlSurface

            for surface in self.findChildren(HtmlSurface):
                if surface.ready and not surface.disposed:
                    surface.publish(surface._state, force=True)
        self._shown_density = preferences.density
        self.tab_bar.apply_appearance(preferences.tabs)
        self._place_tab_strip(preferences.tabs["position"])
        self._apply_sidebar_layout()
        self._apply_layout_panels()
        self._apply_layout_text()

    def _place_tab_strip(self, position):
        """Move the tab strip to an edge without recreating it."""
        tip = getattr(self, "_tip", None)
        if (
            position in ("left", "right")
            and tip is not None
            and not sip.isdeleted(tip)
            and tip.key == "side_tabs"
        ):
            tip.dismiss()  # Tabs on the side another way: its offer is answered.
        for layout in (self.chrome_layout, self.chrome_row):
            if layout.indexOf(self.tab_bar) >= 0:
                layout.removeWidget(self.tab_bar)
        if position in ("left", "right"):
            self.tab_bar.setParent(self.centralWidget())
            index = 0 if position == "left" else self.chrome_row.count()
            self.chrome_row.insertWidget(index, self.tab_bar)
        else:
            self.tab_bar.setParent(self.chrome_column)
            index = (
                0
                if position == "top"
                else self.chrome_layout.indexOf(
                    getattr(self, "dock_host", None) or self.content_area
                )
                + 1
            )
            self.chrome_layout.insertWidget(index, self.tab_bar)
        if not getattr(self, "_was_fullscreen", False) and not getattr(
            self, "app_url", None
        ):
            self.tab_bar.show()
        compact = getattr(self, "compact", None)
        if compact is not None and compact.active and not compact.moving:
            compact.resync()

    def _apply_layout_text(self):
        from browser.look.layout_panel import apply_chrome_font

        roots = [self.menuBar(), self.address_bar, self.tab_bar]
        roots.extend(getattr(self, name, None) for name in ("find_bar", "status_bar"))
        roots.extend(getattr(self, "_layout_panels", []))
        roots.append(getattr(self, "data_panels_dock", None))
        for root in roots:
            if root is not None:
                apply_chrome_font(root, self.layout_preferences.text_size)

    def _apply_layout_panels(self):
        from browser.look.layout_panel import QuickActionsPanel

        if not hasattr(self, "tab_container"):
            return
        layout = self.chrome_layout
        for panel in getattr(self, "_layout_panels", []):
            layout.removeWidget(panel)
            panel.hide()
            panel.deleteLater()
        self._layout_panels = []
        for placement in ("top", "bottom"):
            position = (
                layout.indexOf(self.address_bar) + 1
                if placement == "top"
                else layout.indexOf(
                    getattr(self, "dock_host", None) or self.content_area
                )
                + 1
            )
            for definition in self.layout_preferences.panels:
                if definition["placement"] != placement:
                    continue
                panel = QuickActionsPanel(
                    definition, self._native_layout_actions, self.chrome_column
                )
                self._layout_panels.append(panel)
                layout.insertWidget(position, panel)
                position += 1

    def _open_layout_settings(self):
        """Layout (the address bar's buttons, menus, sidebar, panels) is part
        of Style: open Style there."""
        return self._open_page_style(section="layout")

    def _layout_committed(self, preferences) -> None:
        self.apply_layout(preferences.copy())

    def reset_layout(self) -> None:
        """Restore today's appearance and keep the saved layout files."""
        preferences = preferences_from_config(self.config)
        preferences.reset()
        self.profile_manager.registry.commit_layout(preferences)

    def _import_layout(self):
        from browser.look.layout_format import MAX_LAYOUT_BYTES, parse_layout
        from browser.look.layout_review import LayoutReviewDialog

        filename, _ = QFileDialog.getOpenFileName(
            self, "Import browser layout", "", "Layout JSON (*.json)"
        )
        if not filename:
            return
        try:
            with Path(filename).open("rb") as handle:
                source = handle.read(MAX_LAYOUT_BYTES + 1).decode("utf-8")
            definition = parse_layout(source)
            dialog = LayoutReviewDialog(self.profile_manager.registry, definition, self)
            dialog.exec()
            dialog.deleteLater()
        except (OSError, ValueError):
            QMessageBox.warning(
                self,
                "Import layout",
                "Choose a valid Steed layout JSON file of at most 16 KiB.",
            )

    def _export_layout(self):
        from browser.look.layout_format import export_layout

        filename, _ = QFileDialog.getSaveFileName(
            self, "Export browser layout", "steed-layout.json", "Layout JSON (*.json)"
        )
        if not filename:
            return
        try:
            source = export_layout(preferences_from_config(self.config))
            with Path(filename).open("x", encoding="utf-8") as handle:
                handle.write(source)
        except (OSError, ValueError):
            QMessageBox.warning(
                self,
                "Export layout",
                "The layout could not be exported. Choose a new filename; existing files are preserved.",
            )

    def _recover_layout(self):
        from browser.look.layout_preferences import LAYOUT_VERSION

        previous = self.config.get("layout_previous")
        if (
            not isinstance(previous, dict)
            or type(previous.get("version")) is not int
            or previous["version"] not in (1, LAYOUT_VERSION)
        ):
            QMessageBox.information(
                self, "Previous layout", "There is no previous saved layout to recover."
            )
            return
        current = preferences_from_config(self.config)
        recovered = current.to_dict()
        recovered["layout"] = LayoutPreferences(previous).to_dict()["layout"]
        recovered["active"] = None
        self.profile_manager.registry.commit_layout(LayoutPreferences(recovered))

    # ---------- Profile handling ----------
    def _fill_skills_menu(self):
        """Agents → Skills: one entry per skill, so each is in the palette."""
        menu = getattr(self, "skills_menu", None)
        if menu is None or getattr(self, "_closing", False):
            return
        menu.clear()
        skills = self.profile_manager.registry.skills
        if not getattr(skills, "_menu_hooked", False):
            skills._menu_hooked = True
            skills.changed.connect(self._skills_changed)
        for skill in skills.list():
            action = menu.addAction(fill(tr("Skill: {name}"), name=skill["name"]))
            # By its id: its name is yours to change.
            action.setProperty("steed_command", "skill:" + skill["id"])
            action.triggered.connect(
                lambda _=False, identity=skill["id"]: self.run_skill(identity)
            )
        menu.addSeparator()
        menu.addAction(tr("Manage skills…")).triggered.connect(self.manage_skills)

    def _fill_automations_menu(self):
        menu = getattr(self, "automations_menu", None)
        if menu is None or getattr(self, "_closing", False):
            return
        menu.clear()
        automations = self.profile_manager.registry.automations
        if not getattr(automations, "_menu_hooked", False):
            automations._menu_hooked = True
            automations.changed.connect(self._automations_changed)
        for action in getattr(self, "_automation_shortcuts", ()):
            self.removeAction(action)
        self._automation_shortcuts = []
        profile = self.profile_manager.current_profile_name
        for item in automations.list():
            action = menu.addAction(
                fill(tr("Run automation: {name}"), name=item["name"])
            )
            action.setProperty("steed_command", "automation:" + item["id"])
            action.triggered.connect(
                lambda _=False, identity=item["id"]: automations.run(identity)
            )
            trigger = item["trigger"]
            if (
                trigger["kind"] == "shortcut"
                and not item["paused"]
                and item["profile"] == profile
            ):
                action.setShortcut(QKeySequence(trigger["keys"]))
                self.addAction(action)
                self._automation_shortcuts.append(action)
        if menu.actions():
            menu.addSeparator()
        else:
            placeholder(menu, tr("No automations yet"))
        menu.addAction(tr("Manage automations…")).triggered.connect(
            self.manage_automations
        )

    def _automations_changed(self):
        for window in QApplication.topLevelWidgets():
            if isinstance(window, BrowserWindow) and not window._closing:
                window._fill_automations_menu()

    def manage_automations(self):
        """Agents → Automations: a steed:automations tab."""
        return self._open_management("automations")

    def _skills_changed(self):
        for window in QApplication.topLevelWidgets():
            if isinstance(window, BrowserWindow) and not window._closing:
                window._fill_skills_menu()
                if window.agent_sidebar is not None:
                    window.agent_sidebar._publish()

    def manage_your_pages(self):
        """View → Your Pages: a steed:pages tab."""
        return self._open_management("pages")

    def manage_packs(self):
        """View → Packs: a steed:packs tab."""
        return self._open_management("packs")

    def manage_skills(self):
        """Agents → Skills → Manage Skills: a steed:skills tab."""
        return self._open_management("skills")

    def run_skill(self, skill_id, tabs=(), extra=""):
        """Run a skill: its saved steps first (by Steed, no model), then the
        ask, with this page if the skill looks at it, in the agent chat."""
        from browser.automation.skills import message

        if self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Skills are not available in {self._private_place()}.", 5000
            )
            return
        skill = self.profile_manager.registry.skills.get(skill_id)
        if skill is None:
            return
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        state = {"page": None, "read": [], "stopped": None, "waiting": 0}

        def deliver():
            if state["waiting"]:
                return
            text = message(skill, state["page"], state["read"], state["stopped"])
            if extra:  # From an automation: what its earlier steps found.
                text += "\n\n[From the automation]\n" + extra[:6000]
            self.agent_message(text, send=True)

        if (
            skill["context"] == "page"
            and tab is not None
            and tab.url().scheme() in ("http", "https", "file")
        ):
            state["waiting"] += 1

            about = (tab.title(), tab.url().toString())

            def read(text):
                # None: the tab did not answer in time, and the ask says so
                # (as it does when the page gave no text).
                body = UNREAD if text is None else " ".join(text.split())[:5000]
                body = body or NO_TEXT
                state["page"] = (*about, body)
                state["waiting"] -= 1
                deliver()

            from browser.reading.page_text import NO_TEXT, UNREAD, read_tab_text

            read_tab_text(tab, self.config, read)
        if skill.get("steps"):
            from browser.automation.routine_steps import StepRunner

            state["waiting"] += 1
            runner = StepRunner(
                self.profile_manager.current_profile, skill["steps"], self
            )

            def stepped(pages, stopped):
                state["read"] = [
                    (title, url, " ".join(text.split())[:3000])
                    for title, url, text in pages
                ]
                state["stopped"] = stopped
                runner.deleteLater()
                state["waiting"] -= 1
                deliver()

            runner.finished.connect(stepped)
            runner.start()
        deliver()

    def _fill_commands_menu(self):
        """View → Your Commands: one entry per command script, so each is
        also in the command palette and can take a shortcut."""
        from browser.menus import shortcuts

        menu = getattr(self, "commands_menu", None)
        if menu is None or getattr(self, "_closing", False):
            return
        menu.clear()
        name = self.profile_manager.current_profile_name
        scripts = (
            None
            if self.profile_manager.is_private()
            else self.profile_manager.registry.user_scripts(name)
        )
        if scripts is not None and not getattr(scripts, "_menu_hooked", None):
            scripts._menu_hooked = True
            scripts.changed.connect(self._commands_changed)
        entries = scripts.commands() if scripts is not None else []
        for entry in entries:
            action = yours(menu.addAction(entry["name"]))
            action.setProperty("steed_command", "command:" + entry["id"])
            action.triggered.connect(
                lambda _=False, identity=entry["id"]: self.run_command(identity)
            )
        if not entries:
            placeholder(
                menu,
                tr("No commands yet: add a user script set to run when you choose it"),
            )
        menu.addSeparator()
        menu.addAction(
            tr("Manage commands…"),
            lambda: self._new_tab(url="steed:userscripts", return_tab=True),
        )
        shortcuts.apply(self)

    def _commands_changed(self):
        from PyQt6.QtWidgets import QApplication

        for window in QApplication.topLevelWidgets():
            if hasattr(window, "_fill_commands_menu") and not getattr(
                window, "_closing", True
            ):
                window._fill_commands_menu()

    def run_command(self, identity):
        from browser.custom.user_scripts import run_command

        if self._closing or self.profile_manager.is_private():
            return
        scripts = self.profile_manager.registry.user_scripts(
            self.profile_manager.current_profile_name
        )
        entry = scripts.get(identity)
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        if entry is None or tab is None or tab.page() is None:
            return
        run_command(entry, tab.page())

    def _on_profile_changed(self, profile_name: str):
        self._fill_commands_menu()
        from browser.profiles import container_tabs

        container_tabs.fill_menu(self)  # This profile's containers.
        self.address_bar.show_extensions(self._extensions_here())
        self._refresh_extension_pins()
        self._refresh_extension_shortcuts()
        for host in list(self._html_dialogs):
            host.reject()
        if self._html_menu is not None:
            self._html_menu.close()
        self._apply_page_style()
        self.apply_dark_mode()
        self._update_window_title()
        self._update_profile_shortcuts()
        self.file_library_action.setEnabled(not is_private(profile_name))
        self.data_panels_action.setEnabled(not is_private(profile_name))
        if self.data_panels_dock is not None:
            self.data_panels_dock.refresh()
            if is_private(profile_name):
                self.data_panels_dock.hide()

        if self.agent_sidebar is not None:
            self.agent_sidebar.set_private(is_private(profile_name))
            # This profile's chats, not the last one's.
            self.agent_sidebar.refresh()

    def _ensure_app_panel(self):
        if self.app_panel is None:
            from browser.custom.app_panel import AppPanelDock

            self.app_panel = AppPanelDock(self)
            self.addDockWidget(self._sidebar_dock_area(), self.app_panel)
            self.app_panel.visibilityChanged.connect(self.app_panel_action.setChecked)
        return self.app_panel

    def _toggle_app_panel(self, visible):
        if self._closing:
            return
        if visible:
            panel = self._ensure_app_panel()
            panel.refresh()
            panel.show()
            panel.raise_()
        elif self.app_panel is not None:
            self.app_panel.hide()

    def _show_panel_app(self, identity):
        """Open a panel app in this window's App Panel."""
        if not self._closing:
            self._ensure_app_panel().show_app(identity)

    def _toggle_data_panels(self, visible):
        if self._closing or self.profile_manager.is_private():
            self.data_panels_action.setChecked(False)
            return
        if self.data_panels_dock is None and visible:
            from browser.agents.panels.data_panels_ui import DataPanelDock

            self.data_panels_dock = DataPanelDock(
                self.profile_manager.registry.tasks, self
            )
            self.addDockWidget(self._sidebar_dock_area(), self.data_panels_dock)
            self.data_panels_dock.visibilityChanged.connect(
                self.data_panels_action.setChecked
            )
            if (
                self.agent_sidebar is not None
                and self.agent_tab is None
                and not self.agent_sidebar.isFloating()
                and self.dockWidgetArea(self.agent_sidebar)
                == self.dockWidgetArea(self.data_panels_dock)
            ):
                self.tabifyDockWidget(self.agent_sidebar, self.data_panels_dock)
        if self.data_panels_dock is not None:
            self.data_panels_dock.refresh()
            self.data_panels_dock.setVisible(visible)
            if visible:
                self.data_panels_dock.raise_()

    # ---------- Asking your agent from anywhere ----------

    def _add_search_item(self, menu, tab, request):
        """Search <engine> for "the selection", in a tab beside this one."""
        selection = " ".join((request.selectedText() or "").split()) if request else ""
        if not selection:
            return
        shown = selection if len(selection) <= 30 else selection[:29] + "…"
        action = QAction(
            fill(
                tr("Search {engine} for “{words}”"),
                engine=search_engine_name(self.config),
                words=shown,
            ),
            menu,
        )
        engine = self.config.get("search_engine", DEFAULT_SEARCH_ENGINE)
        target = engine + quote(selection[:1000], safe="")
        action.triggered.connect(
            lambda: (
                self._new_tab(url=target, index=self.tabs.index(tab) + 1)
                if tab in self.tabs
                else self._new_tab(url=target)
            )
        )
        # Right after Copy (the engine's, found by what it does), as in Chrome;
        # otherwise first.
        actions = menu.actions()
        copy = webengine.menu_action(tab.page(), "copy")
        if copy in actions:
            after = actions.index(copy) + 1
            menu.insertAction(actions[after] if after < len(actions) else None, action)
            return
        first = actions[0] if actions else None
        menu.insertAction(first, action)
        menu.insertSeparator(first)

    def _chrome_menu_items(self, menu, tab, request):
        """The page menu's own items as Chrome has them: Chrome's names; a
        page's Save Page As… (Steed's, with its formats), Print… and Select
        All; Copy first over a selection; and over a link or an image only
        what is about it (no Back or Reload). The agent's items had crowded
        the usual ones out (round 9 reviews)."""
        from browser.menus.menu_layout import tidy_separators

        page = tab.page()
        link = request.linkUrl() if request is not None else QUrl()
        media = request.mediaUrl() if request is not None else QUrl()
        # The engine's items found by what they do, not by their (English)
        # names: a translated menu kept none of them.
        beside = webengine.menu_action(page, "open_link_new_window")
        if (
            beside in menu.actions()
            and link.scheme() in ("http", "https")
            and not self.profile_manager.is_private()
        ):
            # As in Chrome (the everyday review missed it, round 10): each
            # kind Settings → Privacy offers, in its own words.
            address = link.toString()
            actions = menu.actions()
            after = actions.index(beside) + 1
            anchor = actions[after] if after < len(actions) else None
            for kind in offered_kinds(self.config):
                private = QAction(
                    tr("Open link in incognito window")
                    if kind == SEARCH_NAME
                    else tr("Open link in private profile window"),
                    menu,
                )
                private.triggered.connect(
                    lambda _=False, k=kind: self.open_in_incognito(address, k)
                )
                menu.insertAction(anchor, private)
            from browser.profiles import container_tabs

            # After it: a tab of one of this profile's containers.
            choices = container_tabs.link_menu(self, menu, tab, link)
            if choices is not None:
                actions = menu.actions()
                after = actions.index(private) + 1
                menu.insertMenu(
                    actions[after] if after < len(actions) else None, choices
                )
        editable = request is not None and request.isContentEditable()
        selection = (request.selectedText() or "").strip() if request else ""
        navigation = [
            webengine.menu_action(page, name)
            for name in ("back", "forward", "reload", "save_page")
        ]
        for engine, direction in zip(navigation[:2], (-1, 1), strict=True):
            if engine in menu.actions():
                # Steed's Back and Forward: to a Steed page the tab showed,
                # never the empty page under it (steed_history).
                ours = QAction(engine.text(), menu)
                ours.setEnabled(self._history_step(tab, direction) is not None)
                ours.triggered.connect(
                    lambda _=False, d=direction: (
                        tab in self.tabs and self._step_history(tab, d)
                    )
                )
                menu.insertAction(engine, ours)
                menu.removeAction(engine)
                navigation[navigation.index(engine)] = ours
        save = navigation[-1]
        if (link.isValid() and not link.isEmpty()) or (
            media.isValid() and not media.isEmpty()
        ):
            # A link's or an image's menu is about it.
            for action in navigation:
                if action in menu.actions():
                    menu.removeAction(action)
        elif not editable and save in menu.actions():
            ours = QAction(tr("Save page as…"), menu)
            ours.triggered.connect(lambda: self.save_page_as())
            menu.insertAction(save, ours)
            menu.removeAction(save)
            printing = QAction(tr("Print…"), menu)
            printing.triggered.connect(lambda: self.print_page(tab))
            actions = menu.actions()
            after = actions.index(ours) + 1
            following = actions[after] if after < len(actions) else None
            menu.insertAction(following, printing)
            if not selection:
                select_all = webengine.menu_action(page, "select_all")
                select_all.setText(tr("Select all"))
                menu.insertSeparator(following)
                menu.insertAction(following, select_all)
        if selection and not editable:
            copy = webengine.menu_action(page, "copy")
            actions = menu.actions()
            if copy in actions:
                menu.removeAction(copy)
            first = menu.actions()[0] if menu.actions() else None
            menu.insertAction(first, copy)
            menu.insertSeparator(first)
        tidy_separators(menu)

    def history_topics(self):
        """Your past week grouped into topics by your assistant, on request."""
        from browser.history.history_topics import HistoryTopicsDialog

        if self.profile_manager.is_private():
            self.status_bar.showMessage(f"Not in {self._private_place()}.", 4000)
            return
        from browser.agents.providers.assistant_choice import ensure

        def chosen(command):
            if self._closing:
                return
            if command is None:
                self.status_bar.showMessage(
                    "Add an assistant first (Agents → Add an assistant…).", 6000
                )
                return
            self._present_dialog(HistoryTopicsDialog(self, command), modal=False)

        ensure(self, chosen)

    def find_in_history(self):
        """Describe a page you saw; your assistant picks it out of history."""
        if self.profile_manager.is_private():
            self.status_bar.showMessage(f"Not in {self._private_place()}.", 4000)
            return
        from browser.agents.providers.assistant_choice import ensure
        from browser.history.history_find import FindInHistoryDialog

        if self.config.get("find_page_with", "assistant") == "embeddings":
            self._present_dialog(FindInHistoryDialog(self, None), modal=False)
            return

        def chosen(command):
            if self._closing:
                return
            # Without an assistant it still opens: it looks in pages you read
            # on this computer, or by meaning with your embeddings service,
            # and says how to add an assistant.
            self._present_dialog(FindInHistoryDialog(self, command), modal=False)

        ensure(self, chosen)

    def help_me_write(self, tab):
        """Your assistant rewrites the focused text field, shown first."""
        from browser.agents.providers.assistant_choice import ensure

        ensure(
            self,
            lambda command: (
                not self._closing
                and tab in self.tabs
                and self._help_me_write_with(tab, command)
            ),
        )

    def _help_me_write_with(self, tab, command):
        from browser.page_tools.writing_help import READ_FIELD, WritingHelpDialog

        if command is None:
            self.status_bar.showMessage(
                "Add an assistant first (Agents → Add an assistant…).", 6000
            )
            return

        def read(field):
            if not isinstance(field, dict) or tab not in self.tabs:
                return
            if field.get("error") == "sensitive":
                self.status_bar.showMessage(
                    "Password and card fields are yours to write.", 5000
                )
                return
            if "text" not in field:
                self.status_bar.showMessage("Click into a text field first.", 5000)
                return
            self._present_dialog(
                WritingHelpDialog(self, tab, field, command), modal=False
            )

        webengine.run_script(tab.page(), READ_FIELD, read, world=webengine.STEED_WORLD)

    def _add_ask_agent_item(self, menu, tab, request):
        """Ask Agent ▸ in the page menu: about the selection, link or page,
        its errands, automations and Watch, together under one entry after
        the browser's usual items (they had crowded those out: round 9)."""
        from browser.config import agent_features

        if self.profile_manager.is_private():
            return
        if not agent_features(self.config):
            return
        editable = getattr(request, "isContentEditable", None)
        if editable is not None and editable():
            first = menu.actions()[0] if menu.actions() else None
            write = QAction(tr("Help me write…"), menu)
            write.triggered.connect(lambda: self.help_me_write(tab))
            menu.insertAction(first, write)
        selection = (request.selectedText() or "").strip() if request else ""
        # A drag that stopped inside a word quotes the whole word: the page
        # says what the selection's ends cut off, by the time the menu is used.
        from browser.reading.page_text import WHOLE_WORDS, whole_words

        around = []
        if selection:
            webengine.run_script(
                tab.page(), WHOLE_WORDS, around.append, world=webengine.STEED_WORLD
            )

        def selected():
            return whole_words(selection, around[0] if around else None)

        link = request.linkUrl() if request else QUrl()
        if selection:
            label, kind, value = tr("About selection"), "selection", selection
        elif link.isValid() and link.scheme() in ("http", "https"):
            label, kind, value = tr("About this link"), "link", link.toString()
        else:
            label, kind, value = tr("About this page"), "page", ""
        # The agent's items come after the ordinary ones (Back, Reload, Save…),
        # just before View Page Source and Inspect (found by what they do).
        developer = [
            webengine.menu_action(tab.page(), name)
            for name in ("view_source", "inspect_element")
        ]
        first = next((a for a in menu.actions() if a in developer), None)
        if first is not None:
            index = menu.actions().index(first)
            if index and menu.actions()[index - 1].isSeparator():
                first = menu.actions()[index - 1]
        menu.insertSeparator(first)
        agent = QMenu(tr("Ask agent"), menu)
        action = agent.addAction(label)
        action.setStatusTip(
            tr("Opens your agent's chat with this attached, for your question")
        )
        action.triggered.connect(
            lambda: self.ask_agent(
                tab, **{kind: selected() if kind == "selection" else value}
            )
        )
        menu.insertMenu(first, agent)
        web = tab.url().scheme() in ("http", "https")
        in_field = editable is not None and editable()
        if selection and not in_field:
            # About a word or a passage: explain it, define a term, translate
            # it, find more like it.
            def ask(question, label=None):
                if label is None:
                    return lambda: self.ask_agent(
                        tab, selection=selected(), question=question
                    )
                # Answered beside the words (a margin note), where the page
                # can show one and the setting says so.
                return lambda: self.answer_beside(tab, selected(), question, label)

            agent.addAction(tr("Explain"), ask(EXPLAIN_SELECTION, tr("Explain")))
            if len(selection.split()) <= DEFINE_WORDS:
                agent.addAction(tr("Define"), ask(DEFINE_SELECTION, tr("Define")))
            from PyQt6.QtCore import QLocale

            from browser.reading.page_translation import target_language

            code = target_language(self.config)
            language = QLocale.languageToString(
                QLocale(code.replace("-", "_")).language()
            )
            into = fill(tr("Translate into {language}"), language=language)
            agent.addAction(
                into, ask(TRANSLATE_SELECTION.format(language=language), into)
            )
            if web:
                agent.addAction(tr("Find more like this"), ask(MORE_LIKE_SELECTION))
        if web:
            if not selection or in_field:
                agent.addAction(
                    tr("Fill this form")
                    if in_field
                    else tr("Fill a form on this page"),
                    lambda: self.ask_agent(tab, question=FILL_FORM),
                )
            # Like About This Page, its ask waits in the message box: you
            # may say what to pull out before it goes.
            agent.addAction(
                tr("Extract this"),
                lambda: self.ask_agent(
                    tab,
                    selection=selected() if selection else "",
                    question=EXTRACT_SELECTION if selection else EXTRACT_PAGE,
                ),
            )
            others = [
                t
                for t in self.tabs
                if t is not tab and t.url().scheme() in ("http", "https")
            ]
            if others and not selection:
                agent.addAction(tr("Compare with other tabs…"), self.compare_tabs)
        on_page = self.profile_manager.registry.automations.for_trigger(
            "page", self.profile_manager.current_profile_name
        )
        if on_page and tab.url().scheme() in ("http", "https"):
            runs = QMenu(tr("Run automation"), agent)
            for item in on_page:
                runs.addAction(item["name"]).triggered.connect(
                    lambda _=False, identity=item["id"]: self.run_automation_on_page(
                        tab, identity
                    )
                )
            agent.addMenu(runs)
        if tab.url().scheme() in ("http", "https"):
            agent.addSeparator()
            watch = QAction(
                tr("Watch this…") if selection else tr("Watch this page…"),
                agent,
            )
            watch.setStatusTip(
                tr(
                    "Steed checks the part you selected in the background and "
                    "tells you when it changes"
                )
                if selection
                else tr(
                    "Steed checks this page in the background and tells you "
                    "when it changes"
                )
            )
            watch.triggered.connect(lambda: self.watch_page(tab))
            agent.addAction(watch)

    @property
    def margin_notes(self):
        """This window's margin notes (browser/reading/margin_notes.py)."""
        notes = self.__dict__.get("_margin_notes")
        if notes is None:
            from browser.reading.margin_notes import MarginNotes

            notes = self._margin_notes = MarginNotes(self)
        return notes

    def answer_beside(self, tab, words, question, label):
        """Explain, Define, Translate: the answer as a note beside the words
        where the page can show one (and Settings → Agents says so), else in
        the sidebar, as Ask Agent's questions always went."""
        if self._closing or self.profile_manager.is_private():
            return
        if not self.margin_notes.ask(tab, words, question, label):
            self.ask_agent(tab, selection=words, question=question)

    def keep_note_in_chat(self, tab, note):
        """A margin note kept (Keep in chat): its question and answer in a
        chat about the page, in the sidebar, to carry on there. True once
        kept."""
        from browser.reading.page_text import quoted_selection

        about = tab.url().adjusted(QUrl.UrlFormattingOption.RemoveFragment).toString()
        task = self.agent_message("", about=about)
        keep = getattr(self.agent_sidebar, "keep_exchange", None)
        if task is None or keep is None:
            return False
        title = (note.title or tab.title() or "").strip()
        short = title if len(title) <= 60 else title[:59].rstrip() + "…"
        words, _ = quoted_selection(note.words)
        quoted = "\n".join("> " + line for line in words.splitlines())
        head = f"From “{short}”:" if short else "On the page:"
        return keep(
            task, f"{head}\n{quoted}\n\n{note.question}", note.answer, note.agent
        )

    def run_automation_on_page(self, tab, automation_id):
        """An automation started from the page menu: the page is its {last}."""
        if self._closing or self.profile_manager.is_private():
            return
        automations = self.profile_manager.registry.automations

        def read(text):
            if sip.isdeleted(tab) or self._closing:
                return
            body = " ".join(text.split())[:15000] if isinstance(text, str) else ""
            url = tab.url().toString()
            if automations.run(
                automation_id, start=f"### {tab.title() or url}\n{url}\n\n{body}"
            ):
                self.status_bar.showMessage(
                    "Running the automation on this page…", 4000
                )

        webengine.run_script(
            tab.page(),
            "document.body ? document.body.innerText : ''",
            read,
            world=webengine.STEED_WORLD,
        )

    def watch_page(self, tab):
        """Keep an eye on this page (or the selected part) for you."""
        from browser.watches.watches import SELECTION_PATH

        if self._closing or self.profile_manager.is_private():
            return
        if tab not in self.tabs or tab.url().scheme() not in ("http", "https"):
            return

        def located(found):
            if sip.isdeleted(tab) or self._closing:
                return
            from browser.watches.watch_dialog import WatchDialog

            part = found if isinstance(found, dict) else None
            text = part["text"] if part else None

            def page_text(value):
                if sip.isdeleted(tab) or self._closing:
                    return
                dialog = WatchDialog(
                    self.profile_manager.registry.watches,
                    tab.url().toString(),
                    self.profile_manager.current_profile_name,
                    tab.title(),
                    part["selector"] if part else None,
                    value if isinstance(value, str) else "",
                    selected=text,
                    parent=self,
                )

                def watched(watch):
                    from browser.agents.providers.assistant_choice import ensure
                    from browser.desktop.notifications import show_toast
                    from browser.watches.background_watches import mode
                    from browser.watches.watches import INTERVAL_LABELS

                    every = INTERVAL_LABELS.get(watch["every"], "").lower()
                    asked = watch["instruction"]
                    when = (
                        "while it's open"
                        if mode(self.config) == "off"
                        else "even while it's closed"
                    )
                    show_toast(
                        self,
                        f"Watching {watch['title'][:80]}",
                        f"Steed looks {every} {when} and tells you "
                        + (f"“{asked[:80]}”." if asked else "about any change.")
                        + " Click to see your watches.",
                        lambda: self._new_tab(url="steed:watches", return_tab=True),
                    )
                    # Watches ask the helper in the background: settle who, now.
                    ensure(self, lambda _command: None)

                dialog.watched.connect(watched)
                self._present_dialog(dialog, modal=False)

            if text is not None:
                page_text(text)
            else:
                webengine.run_script(
                    tab.page(),
                    "document.body ? document.body.innerText : ''",
                    page_text,
                    world=webengine.STEED_WORLD,
                )

        webengine.run_script(
            tab.page(), SELECTION_PATH, located, world=webengine.STEED_WORLD
        )

    def _watch_alerts(self):
        """One desktop notification per watch that fires, for all windows."""
        registry = self.profile_manager.registry
        if getattr(registry, "_watch_notifier", None) is not None:
            return
        from browser.desktop.notifications import notifications_for

        notifier = registry._watch_notifier = notifications_for(registry)

        def window_for(watch):
            return last_used_window(registry)

        def act(watch, summary):
            from browser.watches.watches import then_prompt

            window = window_for(watch)
            if window is not None:
                window.agent_message(then_prompt(watch, summary), send=True)
                window.raise_()
                window.activateWindow()

        def fired(watch, summary):
            def open_it():
                window = window_for(watch)
                if window is not None:
                    window._new_tab(url=watch["url"])
                    window.raise_()
                    window.activateWindow()

            if watch.get("while_closed"):
                # Found while Steed was closed, and told on the desktop then:
                # what waits for you now is its Then….
                if not watch.get("then"):
                    return
                summary = f"While Steed was closed: {summary}"
            if not watch.get("then"):
                notifier.notify(watch["title"], summary, on_click=open_it)
            elif watch.get("then_mode") == "now":
                act(watch, summary)
                notifier.notify(
                    watch["title"],
                    f"{summary} Your agent is on it: {watch['then']}",
                    on_click=open_it,
                )
            else:
                notifier.notify(
                    watch["title"],
                    f"{summary} Click to have your agent start on: {watch['then']}",
                    on_click=lambda: act(watch, summary),
                )

        registry.watches.fired.connect(fired)

        def found_while_closed(tries=5):
            """What the checks while Steed was closed found, once a window is
            up: each watch's Then… and automations as if it fired now, and a
            note of what changed (click: your watches)."""
            window = window_for(None)
            if window is None:
                if tries:
                    QTimer.singleShot(2000, lambda: found_while_closed(tries - 1))
                return
            fires = registry.watches.closed_fires()
            if not fires:
                return
            getattr(registry, "automations", None)  # Its watch triggers hear too.
            for watch, summary, _when in fires:
                registry.watches.fired.emit({**watch, "while_closed": True}, summary)
            from browser.desktop.notifications import settings, show_toast

            if settings(registry.config)[0] == "off":
                return
            if len(fires) == 1:
                watch, summary, _when = fires[0]
                said = f"{watch['title']}: {summary}"
            else:
                titles = [watch["title"] for watch, *_ in fires]
                more = f" and {len(titles) - 3} more" if len(titles) > 3 else ""
                said = f"{len(titles)} watches changed: {', '.join(titles[:3])}{more}."
            show_toast(
                window,
                "While Steed was closed",
                f"{said} Click to see your watches.",
                lambda: window._new_tab(url="steed:watches", return_tab=True),
            )

        QTimer.singleShot(WHILE_CLOSED_MS, found_while_closed)

        def signed_out(watch):
            def open_it():
                window = window_for(watch)
                if window is not None:
                    window._new_tab(url=watch["url"])
                    window.raise_()
                    window.activateWindow()

            notifier.notify(
                f"Sign in again to keep watching {watch['title']}",
                "The page now asks you to sign in. Steed keeps looking and picks "
                "up where it left off once you do.",
                on_click=open_it,
                kind="needs_me",
            )

        registry.watches.signed_out.connect(signed_out)

        def added(_watch):
            # The first watch: keep checking while Steed is closed? Asked
            # once, after the watch is saved (its form or an agent's).
            from browser.watches import keep_checking

            if keep_checking.should_ask(registry.config):
                window = window_for(None)
                if window is not None:
                    registry.config.set("watch_background_asked", True)
                    QTimer.singleShot(
                        0, lambda: keep_checking.ask(window, registry.config)
                    )

        registry.watches.added.connect(added)
        # As Steed starts: the timer (when on) still runs this checkout.
        from browser.watches import background_watches

        try:
            background_watches.refresh(registry.config)
        except (OSError, ValueError) as error:
            logger.warning("Could not update the watch timer: %s", error)

        def routine_ran(routine, text):
            window = window_for(routine)
            if window is None:
                return
            if window.agent_message(text, send=True, new_chat=True) is None:
                notifier.notify(
                    f"Routine “{routine['name']}” could not start",
                    "No agent is set up. Choose Agents → Add an assistant…",
                    kind="needs_me",
                )
                return
            notifier.notify(
                f"Routine “{routine['name']}” is running",
                "Your agent's answer will be in the agent sidebar.",
                on_click=lambda: (window.raise_(), window.activateWindow()),
            )

        registry.routines.ran.connect(routine_ran)

        automations = registry.automations

        def automation_chat(automation, text):
            window = window_for(automation)
            if (
                window is not None
                and window.agent_message(text, send=True, new_chat=True) is not None
            ):
                notifier.notify(
                    f"Automation “{automation['name']}” started a chat",
                    "Your agent's answer will be in the agent sidebar.",
                )

        def automation_skill(automation, skill, text):
            window = window_for(automation)
            found = registry.skills.get(skill) or registry.skills.find(skill)
            if window is not None and found is not None:
                window.run_skill(found["id"], extra=text)

        def automation_open(url):
            window = window_for(None)
            if window is not None:
                window._new_tab(url=url)

        automations.chat.connect(automation_chat)
        automations.skill.connect(automation_skill)

        def automation_notified(automation, title, text):
            # A long result shows its start; clicking shows all of it.
            from browser.automation.automations import notification_body

            def show_all():
                window = window_for(automation)
                if window is not None:
                    from browser.automation.automations_dialog import show_history

                    window.showNormal()
                    window.raise_()
                    window.activateWindow()
                    show_history(window, automation["id"])

            notifier.notify(title, notification_body(text), on_click=show_all)

        automations.notified.connect(automation_notified)
        automations.open_page.connect(automation_open)

        def routine_needs_you(routine, url):
            def open_it():
                window = window_for(routine)
                if window is not None:
                    window._new_tab(url=url)
                    window.raise_()
                    window.activateWindow()

            notifier.notify(
                f"Routine “{routine['name']}” needs you to sign in",
                f"{QUrl(url).host()} asks you to sign in, so your agent gets the "
                "rest without it. Sign in and the next run will read it.",
                on_click=open_it,
                kind="needs_me",
            )

        registry.routines.needs_you.connect(routine_needs_you)

        def routine_noticed(routine, summary):
            notifier.notify(f"Routine “{routine['name']}”: something changed", summary)

        registry.routines.noticed.connect(routine_noticed)

    def _suggestion_agents(self):
        """[(token, name)] for "@" in the address bar: the chat's agent
        first, else the agent for new chats (the one chosen in setup), then
        every other one set up (none in incognito). Round 11: a new profile's
        window, with no chat open, listed Codex first, and Enter asked Codex
        though Claude Code was chosen."""
        self._agent_keys = []
        if self._closing or self.profile_manager.is_private():
            return []
        from browser.navigation.address_bar import agent_token

        providers = self.profile_manager.registry.agent_providers
        try:
            choices = [
                (key, name)
                for key, name in providers.agent_choices()
                if not key.startswith("web:")
            ]
        except (OSError, ValueError, RuntimeError):
            choices = []
        sidebar = self.agent_sidebar
        shown = getattr(sidebar, "_task_id", None)
        current = providers.chats.get(shown, {}).get("agent_key")
        chosen = self.config.get("new_chat_agent")
        choices.sort(key=lambda choice: (choice[0] != current, choice[0] != chosen))
        found = []
        for key, name in choices:
            token = agent_token(name)
            if token and token not in dict(found):
                found.append((token, name))
                self._agent_keys.append((token, key))
        return found

    def ask_agent(
        self,
        tab,
        *,
        selection="",
        link="",
        page="",
        question="",
        send=False,
        agent=None,
        follow_up=False,
        tabs=(),
    ):
        """Bring your agent in on what you are looking at: a selection or link
        if given, else the page itself, whose text goes with your message so
        the agent need not ask for the tab (tabs: the ones a typed question
        named, sent instead). Drafts the message in the sidebar
        for you to finish and send; with send (a typed "@" question) it goes
        at once. It goes to the chat shown when that chat is about this page
        (or nothing was sent in it yet), else to a new chat; follow_up (an
        "@" question): to the chat shown, whatever it is about."""
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return None
        from browser.window import tips

        # The agent tip teaches this ("choose Ask Agent"): used, it has
        # nothing left to say, so it neither shows now nor later.
        tips.seen(self.config, "agent")
        shown = getattr(self, "_tip", None)
        if shown is not None and not sip.isdeleted(shown) and shown.key == "agent":
            shown.dismiss()
        title = (tab.title() or "").strip() if tab in self.tabs else ""
        address = tab.url().toString() if tab in self.tabs else ""
        # Which page a chat is about (its address, without a #part). An "@"
        # question follows on in the chat you are in (its sidebar open on
        # it); with the sidebar closed, a question about the page in front is
        # one like any other: a chat about another page is left to itself
        # and a new chat starts (round 12, everyday: "@ summarise this page"
        # on a BBC article went into the earlier headphones chat).
        about = (
            None
            if tab not in self.tabs
            or (follow_up and (self._in_chat() or not self.asks_with_page(tab)))
            else tab.url().adjusted(QUrl.UrlFormattingOption.RemoveFragment).toString()
        )
        parts = [question] if question else []
        quote, words = None, ""
        source = f"On the page “{title}”" if title else "On the page"
        if address and not address.startswith("steed:"):
            source += f" ({address})"
        web = self.asks_with_page(tab)
        if selection:
            # A short quote under the page's title, not its whole address:
            # the page goes along (attached), so the agent has it all.
            short = title if len(title) <= 60 else title[:59].rstrip() + "…"
            from browser.reading.page_text import quoted_selection

            words, shortened = quoted_selection(selection)
            quoted = "\n".join("> " + line for line in words.splitlines())
            head = (
                f"From “{short}” (page attached)"
                if web
                else f"On the page “{short}”"
                if title
                else "On the page"
            )
            # The quote is a chip above the message box (the page's is
            # beside it), not text in it: the box is empty for your question,
            # and the words go before it when you send.
            quote = f"{head}:\n{quoted}"
            if shortened:
                quote += (
                    f"\n\n(Your selection was shortened to its first "
                    f"{len(words) - 2:,} of {len(selection):,} characters"
                    + ("; the whole page is attached.)" if web else ".)")
                )
        elif link:
            parts.append(f"About this link: {link}\n{source}")
        elif send and (web or tabs):
            # A typed "@" question: send it with the page's text at once (or
            # the tabs it named, the page in front labelled as such).
            sources = [t for t in tabs if t in self.tabs] or [tab]
            pages = {}

            def got(index, body):
                if self._closing or index in pages:
                    return
                page = sources[index]
                pages[index] = (
                    (page.title() or "").strip() if page in self.tabs else "",
                    page.url().toString() if page in self.tabs else "",
                    body,
                    "This page" if page is tab else "Attached tab",
                )
                if len(pages) < len(sources):
                    return
                # Cut to fit one message, so it can always be sent; a page
                # that could not be read in time goes with a note (body None).
                message = attached_pages(
                    "\n\n".join(parts), [pages[i] for i in range(len(sources))]
                )
                self.agent_message(message, send=True, agent=agent, about=about)

            from browser.reading.page_text import attached_pages, read_tab_text

            for index, page in enumerate(sources):
                read_tab_text(
                    page, self.config, lambda body, index=index: got(index, body)
                )
            return None
        elif web:
            parts.append(f"About “{title}” (page attached)" if title else source)
        elif not (
            (follow_up or (question and send))
            and tab.url().scheme() in ("steed", "about", "")
        ):
            # A question typed with "@" on New Tab (or another of Steed's
            # pages), or "@" alone there, isn't about that page: it goes as
            # you wrote it.
            parts.append(source)
        # Nothing to say yet ("@" alone on New Tab): an empty message box.
        text = "\n\n".join(parts) + ("" if send or not parts else "\n\n")
        task = self.agent_message(text, send=send, agent=agent, about=about)
        if task is not None and web and not link:
            # The page goes with the message, as for Ask Agent About This
            # Page: a question about a selection needs the rest of it.
            self.agent_sidebar.attach_tab(task, tab)
        if task is not None and quote is not None:
            self.agent_sidebar.attach_quote(task, quote, words)
        return task

    def _in_chat(self):
        """Whether you are in a chat: the agent sidebar is open on one."""
        sidebar = self.agent_sidebar
        return bool(
            sidebar is not None
            and getattr(sidebar, "_task_id", None) is not None
            and sidebar.isVisible()
        )

    def asks_with_page(self, tab):
        """Whether a question asked on this tab takes its page along: a web
        page does; New Tab and Steed's other pages have none to send."""
        return (
            tab in self.tabs
            and not getattr(tab, "workspace_name", None)
            and not getattr(tab, "agent_panel", False)
            and tab.url().scheme() in ("http", "https")
        )

    def named_tabs(self, question, tab):
        """The open web tabs an "@" question names, instead of the page in
        front (tab): "Using my RTINGS tab…" sends that tab (round 10: the
        Guardian in front went instead). The one in front goes too, first,
        when it is named as well or the question says "this" or "here". []
        when the question names no other tab."""
        from browser.reading.page_text import named_tabs

        pages = [t for t in self.tabs if self.asks_with_page(t)]
        keys = named_tabs(
            question,
            [(index, t.title(), t.url().toString()) for index, t in enumerate(pages)],
            pages.index(tab) if tab in pages else None,
        )
        return [pages[key] for key in keys]

    def named_pages_words(self, question):
        """What goes with an "@" question, in words for its suggestion
        ("your rtings.com tab", "this page and your bbc.com tab"), or "" when
        it is the page in front, as always."""
        from browser.navigation.address_bar import site_of

        tab = self.tabs[self.current_tab_index] if self.tabs else None
        named = self.named_tabs(question, tab)
        if not named:
            return ""
        others = [
            site_of(t.url().toString()) or "another" for t in named if t is not tab
        ]
        sites = " and ".join(dict.fromkeys(others)) if len(others) < 3 else ""
        words = (
            f"your {sites} tab{'s' if len(others) > 1 else ''}"
            if sites
            else f"{len(others)} of your tabs"
        )
        return ("this page and " if tab in named else "") + words

    def ask_typed(self, tab, text):
        """An "@" question typed in the address bar or the command palette:
        "@question" asks your agent about this page (or about the tabs it
        names: named_tabs), "@codex question" asks Codex, and "@" alone
        starts a draft."""
        from browser.navigation.address_bar import ask_rows

        agent, question = None, text[1:].strip()
        named = ask_rows(text, self._suggestion_agents())
        typed = text[1:].lower()
        if (
            len(named) == 1
            and named[0][0]
            # Named in what you typed, not just the only one set up.
            and (typed == named[0][0] or typed.startswith(named[0][0] + " "))
        ):
            token, _, question = named[0]
            agent = dict(self._agent_keys).get(token)
        if question:
            return self.ask_agent(
                tab,
                question=question,
                send=True,
                agent=agent,
                follow_up=True,
                tabs=self.named_tabs(question, tab),
            )
        return self.ask_agent(tab, page="", agent=agent, follow_up=True)

    def agent_message(
        self, text, *, send=False, new_chat=False, agent=None, about=None
    ):
        """Open the agent sidebar on a conversation (the one shown, else any
        connected one, else a new chat; new_chat: always a new one) with
        text: as a draft for you to finish (the message box takes the
        keyboard), or sent. A new chat is still starting, so the text waits
        there as a draft and is sent once the agent is connected. agent: only
        a chat with that agent (key), or a new one with it. about: the page
        the text is about; a chat about another one is left to itself and a
        new chat starts."""
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return None
        self._show_agent_panel()
        sidebar = self.agent_sidebar
        if sidebar is None:
            return None
        providers = self.profile_manager.registry.agent_providers
        service = self.profile_manager.registry.tasks

        def wanted(task):
            if agent is None:
                return True
            return providers.chats.get(task, {}).get("agent_key") == agent

        task = None if new_chat else sidebar._task_id
        if not new_chat and (task not in service.external_tasks or not wanted(task)):
            # Only this window's profile's chats: another profile's is not
            # this window's to bring a page into.
            owns = getattr(sidebar, "owns", lambda _task: True)
            task = next(
                (
                    t
                    for t in providers.chats
                    if t in service.external_tasks and wanted(t) and owns(t)
                ),
                None,
            )
        if task is not None and about and not self._chat_about(task, about):
            task = None
        if task is None:
            # The agent for new chats, unless the question named another.
            task = sidebar.start_chat(agent) if agent else sidebar.start_chat()
            if task is None:
                return None  # No agent could start a chat.
            # What you had typed in an empty chat it replaced came along: it
            # stays yours, after this text or back once this text is sent.
            carried = getattr(sidebar, "draft", "")
            hold = getattr(sidebar, "hold_message", None)
            if send and hold is not None:
                # Shown at once as your message, sending, while the chat
                # connects, and sent once it has (round 13, ai: the question
                # sat in the message box under "Connecting to Codex…", as if
                # nothing had happened); what you had typed stays in the box.
                self._chat_now_about(task, about)
                providers.hold(task)
                hold(task, text)
                return task
            # Sent once the chat connects; meanwhile the message box shows
            # your words, never the pages attached (their raw text: power
            # review, round 11).
            from browser.reading.page_text import request_part

            shown = request_part(text) if send else text
            # A draft for you to finish: Enter adds to it until you type.
            if send or not carried.strip():
                sidebar.set_draft(shown, prepared=not send)
            elif text.strip():
                sidebar.set_draft(f"{text.rstrip()}\n\n{carried}", prepared=True)
            self._chat_now_about(task, about)
            if send:
                # Taken from now on: no other new chat reuses it meanwhile.
                providers.hold(task)
                self._send_when_ready(task, text, keep=carried, shown=shown)
            else:
                self._type_in_chat(sidebar)
            return task
        sidebar.select_task(task)
        self._chat_now_about(task, about)
        if send:
            try:
                service.send_message(task, text)
                return task
            except (ValueError, OSError, RuntimeError) as error:
                self.status_bar.showMessage(str(error), 5000)
        if text.strip():  # Nothing to add: what you had typed stays.
            sidebar.set_draft(text, prepared=True)
        self._type_in_chat(sidebar)
        return task

    def _chat_about(self, task, about):
        """Whether to bring a page into this chat rather than a new one: it
        was about that page, nothing was sent in it yet, Steed doesn't run
        it (an outside agent's, which only that agent can start), or there is
        no room for another chat (all going and busy: one waiting for you
        rests or closes to make room)."""
        providers = self.profile_manager.registry.agent_providers
        chat = providers.chats.get(task)
        return (
            chat is None
            or providers.unused(task)
            or about in chat.get("pages", ())
            or (
                providers.full(self.agent_sidebar)
                and not providers.idle(self.agent_sidebar)
            )
        )

    def _chat_now_about(self, task, about):
        chat = self.profile_manager.registry.agent_providers.chats.get(task)
        if chat is not None and about:
            chat.setdefault("pages", set()).add(about)

    def _type_in_chat(self, sidebar):
        """The keyboard goes to the message box with the draft just put there."""
        focus = getattr(sidebar, "focus_composer", None)
        if focus is not None:
            focus()

    def _send_when_ready(self, task, text, waited=0, keep="", shown=None):
        """Send text to a chat that is still connecting (up to a minute);
        meanwhile the chat's draft is shown (text without its attached
        pages), which stays if it never connects. Once sent, the chat's
        draft is keep (what you had typed there). A draft you changed
        meanwhile is yours: it waits for you to send it, so nothing goes
        twice or before you are done."""
        if self._closing:
            return
        shown = text if shown is None else shown
        service = self.profile_manager.registry.tasks
        sidebar = self.agent_sidebar
        if sidebar is not None and sidebar.draft_of(task) != shown:
            return
        if task not in service.external_tasks:
            if waited < AGENT_CONNECT_MS:
                QTimer.singleShot(
                    250,
                    lambda: self._send_when_ready(
                        task, text, waited + 250, keep, shown
                    ),
                )
            return
        try:
            service.send_message(task, text)
        except (ValueError, OSError, RuntimeError) as error:
            self.status_bar.showMessage(str(error), 5000)
            return
        # Sent: the text it was held as goes from the chat's draft, shown or
        # not.
        if sidebar is not None:
            sidebar.set_draft_for(task, keep)

    def _agent_alerts(self):
        """One desktop notifier for every window: an agent replied or needs
        you while Steed is not in front (or that conversation is not shown)."""
        registry = self.profile_manager.registry
        if getattr(registry, "_agent_notifier", None) is not None:
            return
        from browser.desktop.notifications import (
            notifications_for,
            plain_text,
            settings,
        )

        notifier = registry._agent_notifier = notifications_for(registry)
        providers = registry.agent_providers

        def showing(task):
            """Whether you can see the chat already: a window's sidebar shows
            it. A note inside Steed would sit over that window, so it counts
            whenever the window is on screen; on the desktop, while you are
            in that window (or a dialog of its own in front of it)."""
            inside = settings(self.config)[0] == "steed"
            front = QApplication.activeWindow()
            for window in QApplication.topLevelWidgets():
                in_front = front is not None and (
                    front is window
                    or (
                        front.parentWidget() is not None
                        and front.parentWidget().window() is window
                    )
                )
                if (
                    isinstance(window, BrowserWindow)
                    and not window._closing
                    and window.isVisible()
                    and not window.isMinimized()
                    and (inside or in_front)
                    and window.agent_sidebar is not None
                    and window.agent_sidebar.isVisible()
                    and window.agent_sidebar._task_id == task
                ):
                    return True
            return False

        def bring_up(task):
            # The chat's own profile's window: another's doesn't show it.
            window = last_used_window(registry)
            try:
                profile = registry.tasks.store.chat_profile(task)
            except (KeyError, ValueError, sqlite3.Error):
                profile = None
            if profile and (
                window is None or window.profile_manager.current_profile_name != profile
            ):
                window = next(
                    (
                        w
                        for w in QApplication.topLevelWidgets()
                        if isinstance(w, BrowserWindow)
                        and not w._closing
                        and w.profile_manager.current_profile_name == profile
                    ),
                    window,
                )
            if window is None:
                return
            window.showNormal()
            window.raise_()
            window.activateWindow()
            window._show_agent_panel()
            if window.agent_sidebar is not None:
                window.agent_sidebar.refresh()
                window.agent_sidebar.select_task(task)

        def alert(task, title, body, kind="news"):
            if self.config.get("agent_notifications", True) and not showing(task):
                notifier.notify(
                    title,
                    body,
                    on_click=lambda: bring_up(task),
                    kind=kind,
                    about=task,
                )

        def replied(task):
            name = providers.agent_label_for(task)
            try:
                messages = registry.tasks.messages.read(task)["messages"]
            except (KeyError, ValueError, OSError, sqlite3.Error):
                messages = []
            last = next(
                (m["text"] for m in reversed(messages) if m.get("role") == "agent"), ""
            )
            # Plain words first: its Markdown marks go before lines are joined.
            alert(task, f"{name} replied", " ".join(plain_text(last).split())[:200])

        def requested(task, _request, payload):
            name = (payload or {}).get("agent") or providers.agent_label_for(task)
            alert(
                task,
                f"{name} needs your approval",
                "Open Steed to allow or deny it.",
                "needs_me",
            )

        providers.replied.connect(replied)
        providers.requested.connect(requested)

        def answered():
            # A note that an agent needs you goes once nothing is waiting.
            for window in QApplication.topLevelWidgets():
                for toast in list(getattr(window, "_toasts", None) or ()):
                    if (
                        toast.stays
                        and toast.about is not None
                        and not providers.chats.get(toast.about, {}).get("requests")
                    ):
                        toast.dismiss()

        providers.changed.connect(answered)

        def over_budget(spent, limit):
            # Always shown: you asked for it, whatever else is in front.
            notifier.notify(
                "Agents passed today's cost limit",
                f"Reported today: ${spent:.2f} (your limit: ${limit:.0f}). "
                "Agents keep working; Pause all agents stops them.",
                on_click=lambda: self._new_tab(url="steed:activity"),
                kind="needs_me",
            )
            for window in QApplication.topLevelWidgets():
                if isinstance(window, BrowserWindow) and not window._closing:
                    window.status_bar.showMessage(
                        f"Agents have reported ${spent:.2f} today, past your "
                        f"${limit:.0f} limit.",
                        10000,
                    )

        providers.cost_alert.connect(over_budget)

        def cost_held(task, spent, limit):
            # It waits for your word: always said, whatever is in front.
            name = providers.agent_label_for(task)
            notifier.notify(
                f"Your {name} chat waits for you",
                f"It has used ${spent:.2f}, past the ${limit:g} you chose to be "
                "asked at. Open it to keep going or stop it.",
                on_click=lambda: bring_up(task),
                kind="needs_me",
            )

        providers.cost_held.connect(cost_held)

    def _show_agent_panel(self):
        """Bring your agent chats up where you keep them: their tab when
        they are open in one (it is not closed for the sidebar), else the
        sidebar."""
        if self.agent_tab in self.tabs:
            self._switch_tab(self.tabs.index(self.agent_tab))
            return
        self._toggle_agent_sidebar(True)

    def _toggle_agent_sidebar(self, visible):
        if visible:
            from browser.window import tips

            QTimer.singleShot(
                800,
                lambda: (
                    not self._closing
                    and tips.offer(self, "agent", getattr(self, "agent_sidebar", None))
                ),
            )
        if self.agent_tab is not None and visible:
            # Asked for the sidebar: the chats leave their tab for it.
            tab = self.agent_tab
            self._return_agent_sidebar(tab)
            if len(self.tabs) > 1:
                self._close_tab(self.tabs.index(tab))
            self.status_bar.showMessage(
                "Your agent chats moved from their tab to the sidebar.", 5000
            )
        if self.agent_sidebar is None and visible:
            from browser.agents.chat.agent_sidebar import AgentSidebar

            try:
                self.agent_sidebar = AgentSidebar(
                    self.profile_manager.registry.tasks,
                    self,
                    providers=self.profile_manager.registry.agent_providers,
                )
            except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
                from browser.agents.tasks.task_store import plain_failure

                self.agent_sidebar_action.setChecked(False)
                QMessageBox.warning(
                    self,
                    "Agents",
                    plain_failure(error, "The agent sidebar could not be opened."),
                )
                return
            self.agent_sidebar.setTitleBarWidget(QWidget(self.agent_sidebar))
            self.addDockWidget(self._sidebar_dock_area(), self.agent_sidebar)
            self._agent_alerts()
            if (
                self.data_panels_dock is not None
                and not self.data_panels_dock.isFloating()
                and self.dockWidgetArea(self.agent_sidebar)
                == self.dockWidgetArea(self.data_panels_dock)
            ):
                self.tabifyDockWidget(self.data_panels_dock, self.agent_sidebar)
            preferences = getattr(self, "layout_preferences", None)
            if preferences is not None:
                self.resizeDocks(
                    [self.agent_sidebar],
                    [preferences.sidebar_width],
                    Qt.Orientation.Horizontal,
                )
            self.agent_sidebar.setup_requested.connect(self._open_agent_setup)
            self.agent_sidebar.visibilityChanged.connect(
                lambda shown: self.agent_sidebar_action.setChecked(
                    shown and self.agent_tab is None
                )
            )
        if self.agent_sidebar is not None:
            self.agent_sidebar.set_private(self.profile_manager.is_private())
            self.agent_sidebar.setVisible(visible)
            if visible:
                self.agent_sidebar.raise_()

    def _status_bar_wanted(self):
        """The bar setting, or always while unsafe auto-approval is on."""
        service = self.profile_manager.registry._tasks
        if service is not None and service.auto_approve_requests:
            return True
        styles = self.profile_manager.registry.page_style
        return bool(styles.get(self.profile_manager.current_profile_name)["status_bar"])

    def _toggle_agents_paused(self, paused):
        service = self.profile_manager.registry.tasks
        try:
            service.set_agents_paused(paused)
        except (RuntimeError, ValueError, OSError) as error:
            self.status_bar.showMessage(
                f"Could not change the agent pause: {error}", 6000
            )
        self._refresh_auto_approval()

    def _refresh_auto_approval(self):
        service = self.profile_manager.registry._tasks
        paused = bool(service and service.agents_paused)
        self.pause_agents_action.blockSignals(True)
        self.pause_agents_action.setChecked(paused)
        self.pause_agents_action.blockSignals(False)
        enabled = bool(service and service.auto_approve_requests)
        self.auto_approval_action.blockSignals(True)
        self.auto_approval_action.setChecked(enabled)
        self.auto_approval_action.blockSignals(False)
        self.auto_approval_notice.setVisible(enabled)
        # The warning must be seen: the status bar shows while it is on,
        # whatever the bar setting.
        if hasattr(self, "status_bar") and not self.isFullScreen():
            self.status_bar.setVisible(self._status_bar_wanted())
        if hasattr(self, "address_bar"):
            # Paused: its own pill beside the menu says so, with Resume.
            self.address_bar.show_paused(paused)
            self.address_bar.set_menu_badge("⚠ YOLO" if enabled else "")
            self.address_bar.menu_btn.setToolTip(
                "Browser menu · YOLO: agents don't ask first"
                if enabled
                else "Browser menu"
            )

    def _toggle_auto_approval(self, enabled):
        """Approve All Agent Requests (palette): YOLO on, or back to the mode
        you had before it."""
        if enabled:
            self.set_agent_mode("yolo")
        else:
            from browser.agents.access import access_levels

            before = self.config.get("agent_mode_before_yolo", "")
            self.set_agent_mode(
                before
                if before in access_levels.MODES and before != "yolo"
                else "public"
            )

    def _confirm_yolo(self):
        """YOLO, said once in plain words before it is on: "on", "clear" (on,
        and the starter list of sites that ask is removed) or None."""
        from browser.agents.access import access_levels

        asking = [
            r for r in access_levels.site_rules(self.config) if r["rule"] == "ask"
        ]
        starters = [r for r in asking if r["starter"]]
        box = QMessageBox(self)
        box.setWindowTitle("Let agents do everything without asking?")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            "In YOLO, nothing asks: agents may use your tabs, press buttons, send "
            "forms, sign in and download files, in every chat. Websites and what "
            "agents read can contain harmful instructions, so turn it on only for "
            "agents you trust.\n\n"
            "The banner over a tab an agent uses stays, with Take back tab, and "
            "Pause all agents stops everything. Your saved passwords are never handed to "
            "agents: Steed types them in itself.\n\n"
            "Your site rules still apply: sites set to Never stay off, and "
            + (
                f"{len(asking)} sites set to Ask every time still ask"
                + (
                    f" ({len(starters)} from the starter list: banking, payments, "
                    "health, email and password sites)"
                    if starters
                    else ""
                )
                + "."
                if asking
                else "none are set to Ask every time."
            )
        )
        on = box.addButton("Turn on YOLO", QMessageBox.ButtonRole.AcceptRole)
        clear = (
            box.addButton(
                "Turn on and remove the starter list",
                QMessageBox.ButtonRole.DestructiveRole,
            )
            if starters
            else None
        )
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        # The safe choice is the highlighted one, and Enter presses it.
        cancel.setProperty("primary", True)
        box.setDefaultButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        if clicked is None:
            return None
        return "on" if clicked is on else "clear" if clicked is clear else None

    def set_agent_mode(self, mode):
        """Settings → Agents and Agent permissions: how much agents ask
        first. YOLO is confirmed once in plain words. True once set."""
        from browser.agents.access import access_levels

        if mode not in access_levels.MODES:
            raise ValueError(
                "Choose Always ask, Read public sites, Read everything or YOLO."
            )
        current = access_levels.agent_mode(self.config)
        if mode == "yolo" and current != "yolo":
            answer = self._confirm_yolo()
            if answer is None:
                self._refresh_auto_approval()
                return False
            if answer == "clear":
                access_levels.clear_starters(self.config)
            self.config.set("agent_mode_before_yolo", current)
        access_levels.set_agent_mode(self.config, mode)
        registry = self.profile_manager.registry
        try:
            registry.tasks.set_auto_approval(mode == "yolo")
        except (RuntimeError, ValueError, sqlite3.Error, OSError):
            QMessageBox.warning(
                self,
                "Agent permissions",
                "The mode was saved, but running chats couldn't be told; check "
                "Approvals.",
            )
        registry.settings_changed.emit()
        self._refresh_auto_approval()
        return True

    def _open_agent_tab(self):
        if self.agent_tab in self.tabs:
            self._switch_tab(self.tabs.index(self.agent_tab))
            return self.agent_tab
        return self._new_tab(url="steed:agents", title="Agents", return_tab=True)

    def _embed_agent_sidebar(self, tab):
        self._toggle_agent_sidebar(True)
        if self.agent_sidebar is None:
            return
        self.removeDockWidget(self.agent_sidebar)
        tab.agent_panel = True
        self._steed_page_took_over(tab)
        self.agent_tab = tab
        # The web view owns its internal layout; overlay the native panel
        # without replacing or deleting that engine-owned layout.
        self.agent_sidebar.setParent(tab)
        tab.native_panel = self.agent_sidebar
        self.agent_sidebar.setTitleBarWidget(QWidget(self.agent_sidebar))
        self.agent_sidebar.setGeometry(tab.rect())
        self.agent_sidebar.show()
        self.agent_sidebar.raise_()
        surface = getattr(self.agent_sidebar, "surface", None)
        if surface is not None:
            QTimer.singleShot(0, surface.fit)
        self._update_page_actions()
        self.agent_sidebar_action.setChecked(False)
        self.tab_bar.set_tab_title(self.tabs.index(tab), "Agents")
        self.address_bar.set_url("steed:agents")
        self.agent_sidebar._publish()  # Now a tab: no sidebar close button.

    def _return_agent_sidebar(self, tab):
        if tab is not self.agent_tab:
            return
        self.agent_tab = None
        tab.agent_panel = False
        tab.native_panel = None
        self.agent_sidebar.setParent(self)
        # Its own header carries the title and close; no Qt title bar.
        self.agent_sidebar.setTitleBarWidget(QWidget(self.agent_sidebar))
        self.addDockWidget(self._sidebar_dock_area(), self.agent_sidebar)
        self.agent_sidebar._publish()
        preferences = getattr(self, "layout_preferences", None)
        if preferences is not None:
            self.resizeDocks(
                [self.agent_sidebar],
                [preferences.sidebar_width],
                Qt.Orientation.Horizontal,
            )
        self.agent_sidebar.hide()
        self._update_page_actions()

    def _give_tab_control(self):
        """Agents → Give Tab Control… (and the palette): the agent sidebar's
        Give tab control… for the tab in front, starting a chat when none is
        open."""
        if self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return None
        tab = self._current_browser_tab()
        if tab is not None and tab.container:
            # Its sign-ins stay apart from agents (browser/profiles/containers.py).
            self.status_bar.showMessage(
                "Tabs in a container are not handed to agents. To hand this one "
                "over, right-click its tab: Containers → Reopen in container → "
                "No container.",
                8000,
            )
            return None
        if tab is None or tab.url().scheme() not in ("http", "https"):
            self.status_bar.showMessage(
                "Open a website first: Give tab control hands the tab in front to "
                "your agent.",
                5000,
            )
            return None
        self._show_agent_panel()
        sidebar = self.agent_sidebar
        if sidebar is None:
            return None
        if sidebar.state.get("can_delegate"):
            return sidebar.delegate_tabs()
        task = sidebar.start_chat()
        if task is not None:
            # A new chat connects first: the popup comes once it can take a
            # tab (walk r11a: from the palette with no chat open, a chat
            # started and nothing asked).
            self._delegate_when_ready(task)
        return None

    def _delegate_when_ready(self, task, waited=0):
        """Give tab control… in a chat still connecting, once it is
        connected (up to a minute), unless you went to another chat."""
        sidebar = self.agent_sidebar
        if self._closing or sidebar is None or sidebar._task_id != task:
            return
        if sidebar.state.get("can_delegate"):
            sidebar.delegate_tabs()
        elif waited < AGENT_CONNECT_MS:
            QTimer.singleShot(
                250, lambda: self._delegate_when_ready(task, waited + 250)
            )

    def _ask_about_current_page(self):
        """Agents → Ask About This Page: the page goes with your question, as
        from the page's own menu."""
        tab = self._current_browser_tab()
        if tab is None or tab.url().scheme() not in ("http", "https"):
            self.status_bar.showMessage(
                "Open a website first: Ask about this page asks about the page in "
                "front.",
                5000,
            )
            return
        self.ask_agent(tab, page="")

    def _add_assistant(self):
        """Agents → Add an Assistant…: the gallery, from the agent sidebar."""
        if self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return
        self._show_agent_panel()
        if self.agent_sidebar is not None:
            self.agent_sidebar.add_assistant()

    def _open_bitwarden(self):
        from browser.passwords.bitwarden_dialog import BitwardenDialog

        dialog = BitwardenDialog(self.profile_manager.registry, self)
        self._present_dialog(dialog, modal=False)

    def agent_bridge(self):
        """The one pairing link for cloud agents, shared by every window."""
        registry = self.profile_manager.registry
        bridge = getattr(registry, "agent_bridge_link", None)
        if bridge is None:
            from PyQt6.QtCore import QCoreApplication

            from browser.agents.gateway.agent_bridge import AgentBridge

            bridge = registry.agent_bridge_link = AgentBridge(registry, registry)
            QCoreApplication.instance().aboutToQuit.connect(bridge.stop)
            registry.agent_access_changed.connect(
                lambda on: on or bridge.stop("Agent access was turned off.")
            )
            tasks = registry._tasks
            bridge.changed.connect(lambda: tasks is not None and tasks.changed.emit())
        return bridge

    def _open_bridge(self):
        if self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return
        from browser.agents.gateway.bridge_dialog import BridgeDialog

        dialog = BridgeDialog(self.agent_bridge(), self)
        present = getattr(self, "_present_dialog", None)
        if present is not None:
            present(dialog, modal=False)
        else:
            dialog.show()

    def _choose_website_assistant(self):
        """Add a chatbot website as an assistant, and open it in the sidebar."""
        from browser.agents.chat.website_chats import WEB_CHATS, clean_website_chat

        other = "Another chat website…"
        choice, ok = QInputDialog.getItem(
            self,
            "Add a chatbot website",
            "Which chat website? You sign in to it as usual.",
            [*WEB_CHATS, other],
            0,
            False,
        )
        if not ok:
            return
        if choice == other:
            url, ok = QInputDialog.getText(
                self, "Add a chatbot website", "Its address (https://…):"
            )
            if not ok:
                return
            name = QUrl(url.strip()).host().removeprefix("www.") or url
        else:
            name, url = choice, WEB_CHATS[choice]
        try:
            site = clean_website_chat({"name": name[:40], "url": url.strip()})
        except ValueError as error:
            QMessageBox.information(self, "Add a chatbot website", str(error))
            return
        sites = [
            s
            for s in self.config.get("website_chats", []) or []
            if isinstance(s, dict) and s.get("name") != site["name"]
        ]
        self.config.set("website_chats", (sites + [site])[-12:])
        if self.agent_sidebar is not None:
            self.agent_sidebar.set_agent("web:" + site["name"])
            self.agent_sidebar._publish()
        self._open_website_assistant(site["url"])

    def _open_website_assistant(self, url):
        """A chatbot website in the sidebar's place, beside the agent chat.
        The tab you were on stays in front."""
        here = self.tabs[self.current_tab_index] if self.tabs else None
        view = self._new_tab(url=url, return_tab=True)
        self._dock_web_chat(view, keep=here)
        if self.web_chat_dock is not None and self.agent_sidebar is not None:
            if self.agent_sidebar.isVisible():
                self.tabifyDockWidget(self.agent_sidebar, self.web_chat_dock)
            self.web_chat_dock.show()
            self.web_chat_dock.raise_()

    def _dock_web_chat(self, view=None, keep=None):
        """A tab's website chat in the sidebar. The tab in front stays (keep:
        the one you were on before the chat's tab opened); when the chat's
        own tab was in front, the tab you used before it takes its place,
        not the first tab (round 9: opening ChatGPT pulled the window back
        to it)."""
        from browser.agents.chat.web_chat import WebChatDock

        if not self.tabs:
            return
        chosen = view is not None
        view = view or self.tabs[self.current_tab_index]
        if getattr(view, "agent_panel", False) or (
            not chosen and view.url().scheme() != "https"
        ):
            QMessageBox.information(
                self, "Website chat", "Open an HTTPS chat website first."
            )
            return
        if self.web_chat_dock is None:
            self.web_chat_dock = WebChatDock(self)
            self.addDockWidget(
                Qt.DockWidgetArea.RightDockWidgetArea, self.web_chat_dock
            )
        current = self.tabs[self.current_tab_index]
        others = [t for t in self.tabs if t is not view]
        if not others:
            others = [self._new_tab(url="about:blank", return_tab=True)]
        self.web_chat_dock.adopt(view)
        # Beside the pages at the sidebar's width, not across them: with the
        # agent sidebar closed it took the whole width and hid the page.
        preferences = getattr(self, "layout_preferences", None)
        if preferences is not None:
            self.resizeDocks(
                [self.web_chat_dock],
                [preferences.sidebar_width],
                Qt.Orientation.Horizontal,
            )
        if keep not in others:
            keep = (
                current
                if current in others
                else max(others, key=lambda t: getattr(t, "last_active", 0))
            )
        self._switch_tab(self.tabs.index(keep))

    def _choose_web_chat(self):
        from browser.agents.chat.website_chats import WEB_CHATS

        hosts = {QUrl(url).host() for url in WEB_CHATS.values()}
        choices = [
            t
            for t in self.tabs
            if t.url().scheme() == "https" and t.url().host() in hosts
        ]
        if (
            self.web_chat_dock
            and self.web_chat_dock.view not in choices
            and self.web_chat_dock.view
        ):
            choices.append(self.web_chat_dock.view)
        if not choices:
            QMessageBox.information(
                self, "Website chat", "Open a chat from View → Website chats first."
            )
            return
        labels = [
            f"{i + 1}. {t.url().host()} — {t.title()[:80]}"
            for i, t in enumerate(choices)
        ]
        label, ok = QInputDialog.getItem(
            self, "Share instructions", "Choose destination chat:", labels, 0, False
        )
        if ok:
            self._share_web_chat(choices[labels.index(label)])

    def _share_web_chat(self, view):
        from browser.agents.chat.web_chat import WebChatPromptDialog

        dialog = WebChatPromptDialog(self, view)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()

    def _open_chatbot_relay(self, target=None):
        from browser.agents.gateway.chatbot_relay_ui import ChatbotRelayDialog

        if self.chatbot_relay_dialog is None:
            dialog = ChatbotRelayDialog(self, target)
            self.chatbot_relay_dialog = dialog
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.finished.connect(lambda: setattr(self, "chatbot_relay_dialog", None))
        self.chatbot_relay_dialog.show()
        return self.chatbot_relay_dialog

    def _open_agent_setup(self):
        return self._open_management("agent-setup")

    def _open_file_library(self):
        return self._open_management("library")

    def _update_window_title(self, url=None):
        profile_name = self.profile_manager.current_profile_name
        label = profile_title(profile_name)
        title = f"Steed - {label}"
        from browser.config import own_data_dir

        if own_data_dir():
            # A second Steed on its own data: say which, so they're told apart.
            title += f" [{self.config.config_dir.name}]"
        if getattr(self, "tab_manager", None) is not None:
            self._workspaces()  # Loads which workspace these tabs are.
        space = getattr(self, "workspace", None)
        if space and space != "Main":
            title += f" ({space})"
        if url is None and 0 <= self.current_tab_index < len(self.tabs):
            url = self.tabs[self.current_tab_index].url()
        # Desktop password managers' auto-type can match this host. Page titles must not
        # be able to masquerade as another site's window-title association.
        if url is not None and url.scheme() in ("http", "https") and url.host():
            title += f" - {url.host()}"
        self.setWindowTitle(title)

    def _switch_profile(self):
        self._open_settings("profile", intent="switch")

    def _private_place(self):
        """Where an incognito or private profile window is, as messages say
        it: "incognito" or "the private profile"."""
        if self.profile_manager.current_profile_name == PRIVATE_NAME:
            return "the private profile"
        return "incognito"

    def _private_windows(self):
        """ "Incognito windows" or "Private profile windows", for messages."""
        if self.profile_manager.current_profile_name == PRIVATE_NAME:
            return "Private profile windows"
        return "Incognito windows"

    def _nothing_to_clear(self):
        """What Clear browsing data says in incognito or the private profile."""
        if self.profile_manager.current_profile_name == PRIVATE_NAME:
            return (
                "The private profile keeps nothing on disk: Profile → Forget"
                " private profile forgets it now."
            )
        return "Incognito windows keep nothing to clear."

    def _extensions_here(self):
        """Whether this window shows extensions: never incognito, and the
        private profile only once extensions are brought into it."""
        name = self.profile_manager.current_profile_name
        if name == PRIVATE_NAME:
            return self.profile_manager.registry.extensions.available(name)
        return name != SEARCH_NAME

    def toggle_incognito(self, kind=SEARCH_NAME):
        """Into incognito (kind: or the private profile), or back to the
        profile you were using before."""
        current = self.profile_manager.current_profile_name
        if current == kind:
            back = getattr(self, "_before_incognito", None)
            profiles = self.profile_manager.list_profiles()
            if back not in profiles:
                back = "global" if "global" in profiles else profiles[0]
            self._switch_to_profile(back)
        else:
            if not is_private(current):
                self._before_incognito = current
            self._switch_to_profile(kind)

    def _apply_incognito_mode(self, keys=True):
        """Settings → Privacy → Incognito windows: the menus offer incognito,
        the private profile or both, each under its own words, with Steed's
        keys for that choice (yours replace them: keys applies them now)."""
        from browser.menus import commands

        actions = {
            "new_incognito_window": self.new_incognito_action,
            "switch_to_incognito": self.incognito_action,
            "new_private_window": self.new_private_action,
            "switch_to_private": self.private_switch_action,
            "forget_private_profile": self.forget_private_action,
        }
        for command, (offered, defaults) in incognito_commands(self.config).items():
            action = actions[command]
            commands.name(action, command)
            action.setVisible(offered)
            # Neither listed in Keyboard shortcuts nor the palette meanwhile.
            action.setProperty("steed_not_offered", not offered)
            action.setProperty("steed_default_shortcuts", defaults)
            if not keys:
                action.setShortcuts([QKeySequence(k) for k in defaults])
        if keys:
            from browser.menus import shortcuts

            shortcuts.apply(self)
        self._incognito_mode = incognito_mode(self.config)
        self._fit_browser_menu()
        self._profile_menu_showing()

    def _fit_browser_menu(self):
        """The ☰ menu lists one new private window, what Ctrl+Shift+N opens:
        with both, New private profile window is in Profile only (with its
        keys), so the ☰ menu fits an 800-pixel-high window in every mode (a
        fourth row made it scroll: the walk after round 20)."""
        menu = getattr(self, "browser_menu", None)
        if menu is None or sip.isdeleted(menu):
            return
        action = self.new_private_action
        listed = action in menu.actions()
        if incognito_mode(self.config) == "both":
            if listed:
                menu.removeAction(action)
            return
        if not listed:
            actions = menu.actions()
            after = actions.index(self.new_incognito_action) + 1
            menu.insertAction(actions[after] if after < len(actions) else None, action)

    def _forget_private_shown(self, *_):
        """Forget private profile: on while there is one, and offered while
        there is one even once Settings no longer offers the private profile
        (its windows still open, or kept until Steed quits)."""
        if getattr(self, "_closing", False) or sip.isdeleted(
            self.forget_private_action
        ):
            return
        exists = self.profile_manager.registry.private_profile is not None
        self.forget_private_action.setVisible(
            exists or PRIVATE_NAME in offered_kinds(self.config)
        )
        self.forget_private_action.setEnabled(exists)

    def forget_private_profile(self, say=True):
        """Profile → Forget private profile (and Settings → Privacy): its
        windows close (asked first while any is open) and it is forgotten
        once they are gone; its next window starts empty. It says so once:
        in this window (say: unless Settings says it, where its button
        is), or, when this window was one of the private profile's, in a
        window that remains."""
        registry = self.profile_manager.registry
        windows = [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow)
            and not sip.isdeleted(w)
            and not w._closing
            and w.profile_manager.current_profile_name == PRIVATE_NAME
        ]
        if registry.private_profile is None and not windows:
            self.status_bar.showMessage(
                tr("The private profile keeps nothing now."), 4000
            )
            return False
        if windows:
            # Its buttons say what they do: Forget, or Cancel (Enter).
            if not QMessageBox.confirm(
                self,
                tr("Forget private profile"),
                fill(
                    trn(
                        "Close the private profile's window and forget its sign-ins,"
                        " history and site data now?",
                        "Close the private profile's {n} windows and forget its"
                        " sign-ins, history and site data now?",
                        len(windows),
                    ),
                    n=len(windows),
                ),
                tr("Forget"),
            ):
                return False
            for window in windows:
                window.close()
        if not registry.forget_private_profile():
            return False  # A window of it stayed open.
        note = self.private_forgotten_note()
        if not self._closing:
            if say:
                self.status_bar.showMessage(note, 5000)
        else:
            remaining = self._window_still_open()
            if remaining is not None:
                remaining.status_bar.showMessage(note, 5000)
        return True

    def _window_still_open(self):
        """Another window of Steed's still open, the one used last first."""
        registry = self.profile_manager.registry
        last = getattr(registry, "last_active_owner", None)
        windows = [last.parent()] if last is not None else []
        windows += QApplication.topLevelWidgets()
        return next(
            (
                w
                for w in windows
                if isinstance(w, BrowserWindow)
                and w is not self
                and not sip.isdeleted(w)
                and not w._closing
                and w.isVisible()
            ),
            None,
        )

    def private_forgotten_note(self):
        """What Forget private profile says once done: its next window only
        where a key or menu still opens one."""
        if PRIVATE_NAME in offered_kinds(self.config):
            return tr("The private profile is forgotten: its next window starts empty.")
        return tr("The private profile is forgotten.")

    def _switch_to_profile(self, profile_name: str):
        """Show profile_name in this window; returns how many of the old
        profile's tabs are kept for switching back (0: none, or incognito's)."""
        self._workspace_store = None  # Workspaces belong to each profile.
        self.workspace = "Main"
        try:
            self.profile_manager.registry.check_user_profile(profile_name)
        except ValueError as error:
            QMessageBox.warning(self, "Profile in use", str(error))
            return 0
        self.find_bar.close_find(clear_query=True)
        self.find_bar.set_page(None)
        # Notes about the profile it showed are old news now.
        from browser.desktop.notifications import dismiss_toasts

        dismiss_toasts(self, PROFILE_NOTE)
        # Save current tabs, then leave that profile's session: they stay in
        # it, kept for when this window switches back.
        leaving = self.profile_manager.current_profile_name
        kept = 0
        if self.tab_manager:
            self._save_current_tabs()
            if self._only_new_tabs(self.tab_manager.tab_states):
                # Nothing to come back to (as Chrome keeps no closed window
                # of New Tabs alone): not listed as a window to reopen.
                self.tab_manager.release()
            else:
                kept = self.tab_manager.park()
        # Switch profile
        self.profile_manager.switch_to_profile(profile_name)
        # Reinitialize managers for new profile
        self._initialize_profile(profile_name)
        # Clean current tabs UI
        for tab in self.tabs:
            self._dispose_tab(tab)
        self.tabs.clear()
        self.tab_bar.clear_all_tabs()
        # Restore tabs for new profile
        shown = self._restore_tabs()
        self._closed_tabs_changed()
        self._profile_menu_showing()
        self._record_open_profiles()
        if shown == "beside":
            self._say_open_beside(profile_name)
        if kept:
            self._profile_windows_changed(leaving)
            keys = self._quick_switch_keys(leaving)
            if is_private(profile_name):
                # Back from incognito (or the private profile) is its own
                # item's key, not the profile's quick switch (Ctrl+Shift+0
                # there, where the note said Ctrl+Shift+1: the walk after
                # round 20).
                from browser.menus.shortcuts import keys_text

                keys = keys_text(
                    self.incognito_action
                    if profile_name == SEARCH_NAME
                    else self.private_switch_action
                )
            many = kept != 1
            self.status_bar.showMessage(
                f"{profile_title(leaving)}'s {kept} tab{'s' * many} "
                + ("are" if many else "is")
                + " kept for this window: switch back"
                + (f" ({keys})" if keys else "")
                + (" to see them again." if many else " to see it again."),
                8000,
            )
        return kept

    @staticmethod
    def _only_new_tabs(states):
        """Whether a window's tabs are New Tabs, Welcome and blank pages alone."""
        from browser.newtab.start_pages import NEW_TAB, page_name

        return all(
            state.url in ("", "about:blank", NEW_TAB, "steed:welcome")
            or page_name(QUrl(state.url)) is not None
            for state in states
        )

    def _profile_menu_showing(self):
        """In incognito (or the private profile) the same item (and shortcut)
        takes you back, and Rename and Delete, which never apply to it, are
        not offered (design review, 2026-12-02); Manage Profiles… still has
        them. Forget private profile is on once there is one."""
        name = self.profile_manager.current_profile_name
        kinds = offered_kinds(self.config)
        # A window of a kind Settings no longer offers can still leave it.
        self.incognito_action.setVisible(SEARCH_NAME in kinds or name == SEARCH_NAME)
        self.private_switch_action.setVisible(
            PRIVATE_NAME in kinds or name == PRIVATE_NAME
        )
        self._forget_private_shown()
        private = is_private(name)
        self.rename_profile_action.setVisible(not private)
        self.delete_profile_action.setVisible(not private)

    def _keys_through_menus(self, menu=None):
        """The window's shortcuts work while its Qt menus are open (menu and
        its sub-menus, or every menu the window has)."""
        from browser.menus.menu_keys import MenuKeys

        keys = getattr(self, "_menu_keys", None)
        if keys is None:
            keys = self._menu_keys = MenuKeys(self)
        menus = [menu] if menu is not None else []
        for found in (menu if menu is not None else self).findChildren(QMenu):
            menus.append(found)
        for each in menus:
            keys.install(each)

    def _say_open_beside(self, profile):
        """Switched to a profile another window shows: its tabs are there,
        and a click brings that window forward (one opened over this one
        looked like this window having lost them: power review, round 13)."""
        others = self._same_profile_windows()
        if not others:
            return
        from browser.desktop.notifications import show_toast

        other = others[-1]

        def show():
            if sip.isdeleted(other) or other._closing:
                return
            if other.isMinimized():
                other.showNormal()
            other.raise_()
            other.activateWindow()

        show_toast(
            self,
            f"{profile_title(profile)} is open in another window too",
            "Its tabs are there; this window starts with a new tab. "
            "Click to show that window.",
            on_click=show,
            about=PROFILE_NOTE,
        )

    def _quick_switch_keys(self, profile):
        """The keys that switch this window to profile ("Ctrl+Shift+1"), or ""."""
        title = profile_title(profile)
        for action in self.profile_shortcuts_menu.actions():
            if action.text() == title and not action.shortcut().isEmpty():
                return action.shortcut().toString(
                    QKeySequence.SequenceFormat.NativeText
                )
        return ""

    def _create_profile(self):
        self._open_settings("profile", intent="create")

    def _rename_profile(self):
        self._open_settings("profile", intent="rename")

    def _delete_profile(self):
        self._open_settings("profile", intent="archive")

    def _manage_profiles(self):
        self._open_settings("profile")

    def _fill_profile_windows_menu(self):
        menu = self.profile_windows_menu
        menu.clear()
        current = self.profile_manager.current_profile_name
        for name in self.profile_manager.list_profiles():
            action = yours(
                menu.addAction(
                    fill(
                        tr("{profile} (this window's profile)"),
                        profile=profile_title(name),
                    )
                    if name == current
                    else profile_title(name)
                )
            )
            action.triggered.connect(
                lambda _=False, n=name: self._pop_out_profile_named(n)
            )
        menu.addSeparator()
        for kind in offered_kinds(self.config):
            action = menu.addAction(
                tr("Incognito") if kind == SEARCH_NAME else tr("Private profile")
            )
            action.triggered.connect(
                lambda _=False, k=kind: self._pop_out_profile_named(k)
            )
            # New incognito (or private profile) window, again: Keyboard
            # shortcuts lists that one, not a bare "Incognito" beside it.
            action.setProperty("steed_alias", True)

    def _new_profile_window(self):
        """Make a profile and open it in a new window straight away."""
        name, ok = QInputDialog.getText(
            self, "New profile in a new window", "Name for the new profile:"
        )
        if not ok or not name.strip():
            return
        from browser.utils import sanitize_profile_name

        clean = sanitize_profile_name(name.strip())
        if not self.profile_manager.create_profile(name.strip()):
            QMessageBox.information(
                self,
                "New profile",
                "That name is taken or cannot be used. Choose another name.",
            )
            return
        # As this window looks, bringing in its extensions (Settings → Profile
        # offers Steed's look, and copies of them or none, instead). Copies
        # came without a word of choice, listed as its own: round 21's walk.
        here = self.profile_manager.current_profile_name
        self.profile_manager.start_like(clean, here)
        from browser.extensions import extensions_from

        added = (
            extensions_from.bring_in_all(self.profile_manager.registry, clean, here)
            if not is_private(here)
            else []
        )
        self._update_profile_shortcuts()
        window = self._pop_out_profile_named(clean)
        if window is not None:
            window.come_forward()
        self._opened_new_profile(window, clean)
        if added and window is not None:
            window.status_bar.showMessage(
                fill(
                    tr(
                        "{profile} brings in {source}'s extensions: {names}, each "
                        "its own copy. Manage extensions stops using any of them."
                    ),
                    profile=clean,
                    source=profile_title(here),
                    names=", ".join(added),
                ),
                10000,
            )

    def _opened_new_profile(self, window, name):
        """A new profile's window, opened over this one, says so: one in front
        of this window looked like this window switching and losing its tabs
        (power review, round 13). A click brings this window forward."""
        if window is None:
            return
        from browser.desktop.notifications import show_toast

        def show():
            if sip.isdeleted(self) or self._closing:
                return
            if self.isMinimized():
                self.showNormal()
            self.raise_()
            self.activateWindow()

        here = profile_title(self.profile_manager.current_profile_name)
        show_toast(
            window,
            f"{profile_title(name)} opened in a new window",
            f"Your {here} window is still open with its tabs. Click to show it.",
            on_click=show,
            about=PROFILE_NOTE,
        )

    def _pop_out_profile_named(self, profile: str):
        try:
            self.profile_manager.registry.check_user_profile(profile)
        except ValueError as error:
            QMessageBox.warning(self, "Profile in use", str(error))
            return None
        # A new incognito window starts empty, even opened from one.
        return self._open_window(profile, fresh=True)

    def link_hints(self, new_tab=False):
        """Letters on the links you can see; typing one follows it."""
        from browser.navigation.link_hints import script

        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        tab.setFocus()

        def shown(count):
            if not count:
                self.status_bar.showMessage("No links to follow here.", 3000)

        webengine.run_script(
            tab.page(), script(new_tab), shown, world=webengine.STEED_WORLD
        )

    @staticmethod
    def _incognito_window(kind=SEARCH_NAME):
        """The incognito window (kind: or private profile window) you used
        last, or None when none is open."""
        windows = [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow)
            and not sip.isdeleted(w)
            and not w._closing
            and not w.app_url
            and w.profile_manager.current_profile_name == kind
        ]
        return max(windows, key=lambda w: w.profile_manager.active_at, default=None)

    def open_in_incognito(self, url, kind=SEARCH_NAME):
        """Open Link in Incognito Window (kind: or Private Profile Window): a
        new tab in front in the one you used last, else a new window, as in
        Chrome."""
        if self._closing or not url:
            return None
        target = self._incognito_window(kind)
        if target is None:
            target = self._open_window(kind, states=[], fresh=True)
            if target is not None and target.tabs:
                target._navigate_tab_to_url(target.tabs[0], url)
            return target
        target._new_tab(url=url, index=len(target.tabs))
        target.raise_()
        target.activateWindow()
        return target

    def open_in_background(self, tab, url):
        """A new tab beside tab, leaving tab in front."""
        if self._closing:
            return
        index = self.tabs.index(tab) + 1 if tab in self.tabs else None
        current = self.tabs[self.current_tab_index] if self.tabs else None
        self._new_tab(url=url, index=index)
        if current in self.tabs:
            self._switch_tab(self.tabs.index(current))

    def read_aloud(self):
        """Read the selection or the article aloud; again stops it."""
        reader = self.read_aloud_reader()
        if reader.active:
            reader.stop()
        elif self.tabs:
            reader.start(self.tabs[self.current_tab_index])

    def read_aloud_reader(self):
        from browser.reading.read_aloud import ReadAloud

        if getattr(self, "_read_aloud", None) is None:
            self._read_aloud = ReadAloud(self)
        return self._read_aloud

    def open_read_aloud_settings(self):
        """View → Media → Read Aloud Voice…: the desktop's voices or your own service."""
        from browser.reading.read_aloud_dialog import ReadAloudVoiceDialog

        reader = getattr(self, "_read_aloud", None)
        dialog = ReadAloudVoiceDialog(self, getattr(reader, "engine_name", None))
        host = self._present_dialog(dialog, modal=False)
        if host is not None:
            host.finished.connect(lambda _: dialog.deleteLater())
        return host

    def show_bookmarks_bar(self, shown):
        """Every window's bookmarks bar, on or off (kept for next time):
        Always Show (Ctrl+Shift+B) on, or off: Never Show."""
        self.set_bookmarks_bar_mode("always" if shown else "never")

    def set_bookmarks_bar_mode(self, mode):
        """When every window's bookmarks bar shows (kept for next time):
        "always", "newtab" (on New Tab only) or "never". Incognito windows
        follow it too."""
        if mode not in ("always", "newtab", "never"):
            return
        self.config.set(
            "bookmarks_bar",
            True if mode == "always" else False if mode == "never" else "newtab",
        )
        for window in QApplication.topLevelWidgets():
            if isinstance(window, BrowserWindow) and not window._closing:
                bar = getattr(window, "bookmarks_bar", None)
                if bar is None:
                    continue
                window._check_bookmarks_bar_mode()
                if mode != "newtab":
                    bar.setVisible(mode == "always")
                window._refresh_bookmarks_bar()
                window._fit_bookmarks_bar()

    def _check_bookmarks_bar_mode(self):
        """View → Bookmarks Bar ticks the choice in force."""
        mode = self._bookmarks_bar_mode()
        for action, value in (
            (self.bookmarks_bar_action, "always"),
            (getattr(self, "bookmarks_bar_new_tab_action", None), "newtab"),
            (getattr(self, "bookmarks_bar_never_action", None), "never"),
        ):
            if action is not None:
                action.blockSignals(True)
                action.setChecked(mode == value)
                action.blockSignals(False)

    def _bookmarks_bar_mode(self):
        """always (Always Show), never (Never Show), or newtab: on New Tab
        only, chosen or not chosen yet (as in Chrome and Firefox, so people
        find it: with nothing imported it was simply missing)."""
        chosen = self.config.get("bookmarks_bar", None)
        if chosen is None or chosen == "newtab":
            return "newtab"
        return "always" if chosen is True else "never"

    def _fit_bookmarks_bar(self):
        """On New Tab only (the default): shown while a New Tab is in front."""
        bar = getattr(self, "bookmarks_bar", None)
        if bar is None or self._closing or getattr(self, "app_url", None):
            return
        mode = self._bookmarks_bar_mode()
        bar.set_new_tab_only(mode == "newtab")
        if mode != "newtab" or getattr(self, "_was_fullscreen", False):
            return
        tab = self._current_browser_tab() if self.tabs else None
        compact = getattr(self, "compact", None)
        shown = (
            tab is not None
            and not tab.workspace_name
            and page_name(tab.url()) == "newtab"
            # Compact mode gives the page the whole window.
            and not (compact is not None and compact.active)
        )
        if shown != (not bar.isHidden()):
            bar.setVisible(shown)
            if shown:
                self._refresh_bookmarks_bar()

    def _bookmarks_bar_menu(self):
        menu = QMenu(self)
        menu.addAction("Manage bookmarks…", self._manage_bookmarks)
        menu.addSeparator()
        menu.addActions(
            [
                self.bookmarks_bar_action,
                self.bookmarks_bar_new_tab_action,
                self.bookmarks_bar_never_action,
            ]
        )
        return menu

    def _show_bookmarks_bar_menu(self, position):
        self._show_html_menu(
            self._bookmarks_bar_menu(),
            self.bookmarks_bar.mapToGlobal(position),
            context=True,
        )

    def bookmarks_imported(self, added):
        """After an import brings bookmarks in, the bookmarks bar shows them,
        as in Chrome, unless you have turned it off yourself."""
        if added and self.config.get("bookmarks_bar") is None:
            self.show_bookmarks_bar(True)

    def _style_bookmarks_bar(self):
        """Quiet buttons in the toolbar's own colours, like its other parts."""
        bar = getattr(self, "bookmarks_bar", None)
        colors = getattr(getattr(self, "address_bar", None), "colors", None) or {}
        if bar is None:
            return
        ink = colors.get("ink", "palette(text)")
        hover = colors.get("hover", "palette(midlight)")
        muted = colors.get("muted", "palette(mid)")
        bar.setStyleSheet(
            "#BookmarksBar { background: transparent; }"
            f"#BookmarksBar QToolButton {{ background: transparent; border: none;"
            f" border-radius: 8px; padding: 3px 9px; color: {ink};"
            # At Text size (Settings → View), as the window's other parts.
            f" font-size: {12.5 * colors.get('text_scale', 1.0):g}px; }}"
            f"#BookmarksBar QToolButton:hover {{ background: {hover}; }}"
            # What the empty bar says, readable on the toolbar (glass too).
            f"#BookmarksBar QToolButton:disabled {{ color: {muted}; }}"
            "#BookmarksBar QToolButton::menu-indicator { image: none; width: 0; }"
        )

    def _bookmarks_profile(self):
        """Whose bookmarks the bookmarks bar shows and Ctrl+D saves to: this
        profile's, and in incognito those of the profile it was opened from
        (incognito's own would not be kept)."""
        name = self.profile_manager.current_profile_name
        if not is_private(name):
            return name
        profiles = self.profile_manager.list_profiles()
        back = getattr(self, "_before_incognito", None)
        if back in profiles:
            return back
        return "global" if "global" in profiles else (profiles or [None])[0]

    def _refresh_bookmarks_bar(self):
        self._style_bookmarks_bar()
        bar = getattr(self, "bookmarks_bar", None)
        # Off, that is (not merely in a window that is not shown yet).
        if bar is None or bar.isHidden():
            return
        source = self._bookmarks_profile()
        private = self.profile_manager.is_private()
        bar.can_import = not private
        # Incognito shows the bookmarks of the profile it came from: say whose.
        bar.setToolTip(
            f"{profile_title(source)}'s bookmarks: the profile this "
            + ("incognito" if self.profile_manager.is_search_profile() else "private")
            + " window was opened from"
            if private and source
            else ""
        )
        try:
            bookmarks = (
                self.profile_manager.registry.start_pages.state(source).get(
                    "bookmarks", []
                )
                if source
                else []
            )
        except (OSError, ValueError, KeyError, TypeError):
            bookmarks = []
        bar.set_bookmarks(bookmarks)

    def _open_bookmark(self, url, how="here"):
        """A bookmark opened as its click asks (bookmarks_bar.how_to_open),
        as in Chrome: "here" in this tab, "background" in a tab at the end
        of the strip with this one staying in front, "tab" in a tab in
        front, "window" in a new window."""
        if self._closing:
            return
        if how == "window":
            window = self._open_window(
                self.profile_manager.current_profile_name, states=[]
            )
            if window is not None and window.tabs:
                window._navigate_tab_to_url(window.tabs[0], url)
            return
        if how in ("background", "tab") or not self.tabs:
            current = self.tabs[self.current_tab_index] if self.tabs else None
            self._new_tab(url=url, index=len(self.tabs))
            if how == "background" and current in self.tabs:
                self._switch_tab(self.tabs.index(current))
            return
        self._navigate_tab_to_url(self.tabs[self.current_tab_index], url)

    # -- site apps (site_apps.py)

    def _enter_app_mode(self):
        """One site, no tab strip or address bar; the site's name and icon."""
        self.tab_bar.hide()
        self.address_bar.hide()
        self.bookmarks_bar.hide()
        tab = self.tabs[0] if self.tabs else None
        if tab is None:
            return
        tab.iconChanged.connect(
            lambda icon: not icon.isNull() and self.setWindowIcon(icon)
        )

    def regular_window(self):
        """A normal window of this profile (opened if there is none)."""
        profile = self.profile_manager.current_profile_name
        for window in QApplication.topLevelWidgets():
            if (
                isinstance(window, BrowserWindow)
                and not window._closing
                and not window.app_url
                and window.isVisible()
                and window.profile_manager.same_profile(self.profile_manager)
            ):
                return window
        return self._open_window(profile)

    def open_site_app(self, url):
        """A site app's window, in this profile."""
        return self._open_window(
            self.profile_manager.current_profile_name, states=None, app_url=url
        )

    def install_site_app(self):
        """Tabs → Install This Site as an App…"""
        from browser.desktop.site_apps import SiteApps

        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        url = tab.url()
        if url.scheme() not in ("http", "https"):
            self.status_bar.showMessage("Only websites can be installed as apps.", 5000)
            return
        name, ok = QInputDialog.getText(
            self,
            "Install as app",
            "Name in your applications menu:",
            text=(tab.title() or url.host())[:80],
        )
        if not ok:
            return
        try:
            app = SiteApps(self.config.config_dir).install(
                url.toString(), name, tab.icon()
            )
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "Install as app", str(error))
            return
        self.open_site_app(app["url"])
        self.status_bar.showMessage(
            f"{app['name']} is in your applications menu.", 6000
        )

    def _remember_page(self, tab):
        """Keep the page's text for Search What You've Read (page_memory)."""
        from browser.history.page_memory import READ, excluded

        if (
            self._closing
            or tab not in self.tabs
            or tab.workspace_name
            or self.profile_manager.is_private()
            or self.history is None
            or tab.url().scheme() not in ("http", "https")
        ):
            return
        sites = [
            s.strip().lower()
            for s in str(self.config.get("remember_pages_except", "")).split(",")
            if s.strip()
        ]
        url = tab.url()
        if excluded(url.host(), sites):
            return
        history = self.history

        def got(raw):
            try:
                data = json.loads(raw) if isinstance(raw, str) else {}
            except ValueError:
                return
            if (
                sip.isdeleted(tab)
                or tab.url() != url
                or not isinstance(data, dict)
                or data.get("password")  # Sign-in pages are not kept.
            ):
                return
            history.memory.remember(url.toString(), tab.title(), data.get("text") or "")

        webengine.run_script(tab.page(), READ, got, world=webengine.STEED_WORLD)

    def search_what_you_read(self):
        from browser.history.read_search_dialog import ReadSearchDialog

        self._present_dialog(ReadSearchDialog(self), modal=False)

    def manage_routines(self):
        """Routines are automations now."""
        self.manage_automations()

    def show_shortcut_keys(self):
        """Tooltips and labels that name a shortcut show the one its command
        has now (Keyboard Shortcuts can change any of them)."""
        from browser.menus.shortcuts import keys_text

        self.shortcut_keys = {
            name: keys_text(action)
            for name, action in getattr(self, "_keyed_actions", {}).items()
        }
        if getattr(self, "bookmarks_bar", None) is None:
            return  # Still being built: shown once the bars are.
        self.address_bar.show_keys(self.shortcut_keys)
        self.tab_bar.show_keys(self.shortcut_keys)
        self.bookmarks_bar.show_keys(self.shortcut_keys)
        for tab in getattr(self, "tabs", []):
            if getattr(tab, "reader_panel", None) is not None:
                tab.reader_panel.publish()
        if getattr(self, "agent_sidebar", None) is not None:
            self.agent_sidebar._publish()  # Its close button's tip.

    def edit_shortcuts(self):
        from browser.menus.shortcuts_dialog import ShortcutsDialog

        self._present_dialog(ShortcutsDialog(self), modal=False)

    def manage_site_apps(self):
        from browser.desktop.site_apps_dialog import SiteAppsDialog

        self._present_dialog(SiteAppsDialog(self), modal=False)

    def new_window(self):
        """A new window of this profile, starting with a New Tab."""
        return self._open_window(self.profile_manager.current_profile_name, states=[])

    def quit_steed(self):
        """Close every window; all of them come back at the next start."""
        windows = [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow) and not w._closing
        ]
        for window in windows:
            window._keep_session = True
        for window in windows:
            window.close()

    def toggle_full_screen(self, *_):
        if self._was_fullscreen:  # A video in full screen: F11 leaves it.
            self._leave_fullscreen()
        elif self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
        self.full_screen_action.setChecked(self.isFullScreen())

    def view_source(self):
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        if tab is None or tab.url().scheme() not in ("http", "https", "file"):
            return
        source = self._new_tab(return_tab=True, index=self.tabs.index(tab) + 1)
        if source is not None:
            source.setUrl(QUrl("view-source:" + tab.url().toString()))

    def print_page(self, tab):
        """The system print dialog for a tab (Ctrl+P, or the page's own
        Print button)."""
        from PyQt6.QtPrintSupport import QPrintDialog, QPrinter

        if self._closing or tab not in self.tabs:
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(tab.title() or tab.url().host())
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle(f"Print {tab.title() or 'page'}")
        self._offer_pdf_file(dialog, tab)
        if dialog.exec() != QPrintDialog.DialogCode.Accepted or tab not in self.tabs:
            return
        if (
            printer.outputFormat() == QPrinter.OutputFormat.PdfFormat
            and printer.outputFileName()
        ):
            # Print to File (PDF): the engine's own PDF, as Chrome's Save as
            # PDF writes it (text stays text, pictures go in as they came).
            # Through the printer every page became a 1200 dpi picture: an
            # 83 MB PDF of a long recipe, and about half a gigabyte of memory
            # a page while it was made (everyday walk, round 18).
            self._print_to_pdf_file(tab, printer)
            return
        from browser.page_tools import printing

        chosen = printing.way(self.config, printer)
        if chosen != "pictures":
            # A printer: the engine's own PDF, handed to the print system
            # with the dialog's choices, as Chrome and Firefox print. Drawn
            # by the engine, each page was a 1200 dpi picture: about half a
            # gigabyte of memory a page (everyday walk, round 18).
            self._print_through_system(tab, printer, chosen)
            return
        # Drawn as pictures (chosen, or no print command): at 300 dpi, sharp
        # on paper, not the printer's 1200 (0.5 GB an A4 page).
        printer.setResolution(printing.PICTURE_DPI)
        # The printer must outlive the job, which finishes later.
        tab._printer = printer

        def finished(ok):
            tab.printFinished.disconnect(finished)
            tab._printer = None
            if not ok:
                self.status_bar.showMessage(tr("The page could not be printed."), 5000)

        tab.printFinished.connect(finished)
        tab.print(printer)

    def _print_through_system(self, tab, printer, chosen):
        """The page's PDF, with the paper, margins, orientation and pages
        chosen in the print dialog, to the printer through its command (lp,
        or your own); the PDF goes once the command has ended."""
        from browser.page_tools import printing

        title = tab.title() or tab.url().toString()
        name = printing.destination(printer)

        printing_text = fill(tr("Printing “{title}”…"), title=title[:60])

        def said(ok, words=""):
            if self._closing or sip.isdeleted(self):
                return
            if ok:
                text = fill(
                    tr("Sent “{title}” to {printer}."), title=title[:60], printer=name
                )
            elif words:
                text = fill(tr("The page could not be printed: {reason}"), reason=words)
            else:
                text = tr("The page could not be printed.")
            # Said once, in a note: not in the status line too, whose own
            # note at the window's foot said it a second time (round 19);
            # "Printing …" there is done with now.
            from browser.desktop.notifications import show_toast

            if self.status_bar.currentMessage() == printing_text:
                self.status_bar.clearMessage()
            show_toast(self, text)

        # Everything the dialog chose is read now, while it is the dialog's.
        folder = printing.new_folder()
        path = str(Path(folder) / "page.pdf")
        argv = printing.command(chosen, self.config, printer, title, path)
        if argv is None:
            printing.remove_folder(folder)
            said(False, tr("the print command could not be read"))
            return

        def made(data):
            pdf = bytes(data) if data is not None else b""
            if not pdf:
                printing.remove_folder(folder)
                said(False)
                return
            Path(path).write_bytes(pdf)
            # The job outlives this window: closing it mid-job must not stop
            # the command that is handing the pages to the printer.
            job = printing.PrintJob(argv, folder, QApplication.instance())
            job.done.connect(said)
            job.start()

        self.status_bar.showMessage(printing_text, 4000)
        tab.page().printToPdf(made, printer.pageLayout(), printer.pageRanges())

    def _offer_pdf_file(self, dialog, tab):
        """Print to File's file, as Chrome's Save as PDF names it: the page's
        title in Downloads, never over a file there. Qt's own was the home
        folder with no file name (sandbox walk, round 19), or, on X11,
        print.pdf in whatever folder Steed was started from."""
        from PyQt6.QtWidgets import QLineEdit

        from browser.downloads import download_manager
        from browser.page_tools import printing

        field = dialog.findChild(QLineEdit, "filename")  # Qt's Output file.
        if field is None:
            return
        name = printing.pdf_name(tab.title() or tab.url().host())
        try:
            folder = download_manager.download_folder()
        except OSError:
            return
        field.setText(download_manager.free_path(folder, name))

    def _print_to_pdf_file(self, tab, printer):
        """The page as a PDF file, with the paper, margins, orientation and
        pages chosen in the print dialog; a note says where it went (the
        status bar is hidden unless asked for)."""
        from browser.desktop.notifications import show_toast

        path = printer.outputFileName()

        def finished(_path, ok):
            if self._closing or sip.isdeleted(self):
                return
            # Said once, in a note that says where (and shows it): not in the
            # status line too, whose own note at the window's foot said
            # "Saved …" a second time (round 19's walk).
            if not ok:
                text = fill(tr("“{name}” could not be saved."), name=Path(path).name)
                show_toast(self, text, tr("Check that its folder exists and is yours."))
                return

            def reveal():
                from browser.downloads.download_dialog import reveal_file

                reveal_file(path)

            show_toast(
                self,
                fill(tr("Saved “{name}”"), name=Path(path).name),
                fill(
                    tr("In {folder}. Click to show it in its folder."),
                    folder=str(Path(path).parent),
                ),
                on_click=reveal,
            )

        page = tab.page()
        page.pdfPrintingFinished.connect(
            finished, Qt.ConnectionType.SingleShotConnection
        )
        page.printToPdf(path, printer.pageLayout(), printer.pageRanges())

    def _open_window(self, profile, states=None, app_url=None, frame=None, fresh=False):
        """Open a window this one owns; states restores specific tabs, and
        frame (a saved window's) puts it where it was. An incognito window
        opened from an incognito window shares its profile, unless fresh (a
        new incognito window: Ctrl+Shift+N)."""
        joining = None
        if profile == "search" and not fresh:
            joining = self.profile_manager.incognito_profile
        win = BrowserWindow(
            profile_name=profile,
            restore_states=states,
            app_url=app_url,
            incognito=joining,
        )
        win._apply_frame(frame)
        win._opener = self
        if is_private(profile):
            # Incognito (or the private profile) from here: its bookmarks bar
            # shows this profile's, and Leave Incognito comes back to it.
            here = self.profile_manager.current_profile_name
            win._before_incognito = (
                here
                if not is_private(here)
                else getattr(self, "_before_incognito", None)
            )
            win._refresh_bookmarks_bar()
            win._show_profile_button()  # Its badge names whose bookmarks.
        # Free a closed pop-out now instead of when its opener closes.
        win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # The size of the window it came from, as in other browsers: opened at
        # another size and then fitted (by a window manager that maximizes or
        # tiles), its first page showed a moment at the old width.
        if win._framed:
            win.show()  # A restored window: where it was, maximized if it was.
        elif self.isMaximized() or self.isFullScreen():
            win.showMaximized()
        else:
            win.resize(self.size())
            win.show()
        win.focus_opened()
        self._child_windows = [w for w in self._child_windows if not sip.isdeleted(w)]
        self._child_windows.append(win)
        return win

    def come_forward(self):
        """In front of Steed's other windows and active, as a window you just
        opened is in Chrome; again once what was closing meanwhile (the
        dialog that asked for it, giving its own window the keyboard back) is
        gone, so the window you came from never ends up in front of it."""

        def forward():
            if sip.isdeleted(self) or self._closing or not self.isVisible():
                return
            if self.isMinimized():
                self.showNormal()
            self.raise_()
            self.activateWindow()

        forward()
        QTimer.singleShot(0, forward)

    def focus_opened(self):
        """A window just shown: the keyboard goes to the address bar on a New
        Tab (Ctrl+N, Ctrl+Shift+N), as Ctrl+T does, and otherwise to the
        page; never to the first toolbar button, where typing went nowhere."""

        def focus():
            if self._closing or not self.tabs:
                return
            if page_name(self.tabs[self.current_tab_index].url()) == "newtab":
                self.address_bar.focus_address()
            else:
                self._focus_page()

        focus()
        # Once the window and its page are shown, the keyboard is still there.
        QTimer.singleShot(0, focus)

    def _show_profile_button(self):
        """The toolbar names the window's profile when there is more than one,
        and marks incognito windows."""
        bar = getattr(self, "address_bar", None)
        if bar is None:
            return
        name = self.profile_manager.current_profile_name
        private = is_private(name)
        source = self._bookmarks_profile() if private else None
        bar.show_profile(
            profile_title(name),
            private=private,
            until_quit=name == PRIVATE_NAME,
            shown=len(self.profile_manager.list_profiles()) > 1,
            bookmarks=profile_title(source) if source else "",
        )

    def _update_profile_shortcuts(self):
        self._show_profile_button()
        for action in self.profile_shortcuts_menu.actions():
            self.removeAction(action)
            action.deleteLater()
        self.profile_shortcuts_menu.clear()
        profiles = self.profile_manager.quick_switch_profiles()
        current = self.profile_manager.current_profile_name
        for i, name in enumerate(profiles[:9]):
            action = yours(QAction(profile_title(name), self))
            action.setShortcut(QKeySequence(f"Ctrl+Shift+{i + 1}"))
            # The profile this window shows is checked; choosing it again
            # keeps it (and its tabs) as they are.
            action.setCheckable(True)
            action.setChecked(name == current)
            action.triggered.connect(
                lambda checked, n=name, a=action: (
                    a.setChecked(True)
                    if n == self.profile_manager.current_profile_name
                    else self._switch_to_profile(n)
                )
            )
            self.profile_shortcuts_menu.addAction(action)
            self.addAction(action)

    # ---------- Tab handling ----------
    def new_tab_from_you(self):
        """Ctrl+T or +: a New Tab at the end of the strip, as in other
        browsers, with the cursor in the address bar to type at once."""
        self._new_tab(index=len(self.tabs))
        self.address_bar.focus_address()
        # Once the page is shown, the address bar still has the keyboard.
        QTimer.singleShot(0, self.address_bar.focus_address)

    def _new_tab(
        self,
        url: str | None = None,
        title: str | None = None,
        return_tab: bool = False,
        index: int | None = None,
        defer: bool = False,
        scroll: list[float] | None = None,
        container: str = "",
    ):
        """Open a tab; defer=True waits to load it until it is selected;
        container: the container it opens in (browser/profiles/containers.py), "" for
        none. Steed's own pages are in none."""
        if not url:
            url = self.config.get("new_tab_page", NEW_TAB) or NEW_TAB
        section = workspace_section(url)
        if section:
            # steed:layout: Style, at its Layout section.
            opened = self._new_tab(
                url="steed:" + workspace_name(url),
                title=title,
                return_tab=True,
                index=index,
                defer=defer,
                scroll=scroll,
            )
            self._show_section(opened, section)
            return opened if return_tab else None

        workspace = workspace_name(url)
        agent_panel = workspace == "agents"
        if workspace and workspace != "agents":
            home = self._settings_tab()
            if (
                home is not None
                and index is None
                and not self._restoring_tabs
                and (workspace == "settings" or self._opened_from is home)
            ):
                # Opened from Settings, or from a page shown in its tab, a
                # page takes its place there, as in Chrome's settings (Back
                # returns to it). Settings itself keeps its one tab.
                self._switch_tab(self.tabs.index(home))
                self._show_workspace_in(home, workspace)
                self._focus_tab_content(home, field=True)
                return home if return_tab else None
            # Opened on its own (a menu, a shortcut, New Tab…): a tab of its
            # own, the one already showing it if there is one. Tabs restored
            # show what they showed, two of one page too (Settings has one).
            existing = next(
                (
                    t
                    for t in self.tabs
                    if t.workspace_name == workspace
                    and (not self._restoring_tabs or workspace == "settings")
                ),
                None,
            )
            if existing is not None:
                self._switch_tab(self.tabs.index(existing))
                self._focus_tab_content(existing, field=True)
                return existing if return_tab else None
            blank = self._new_tab_page_in_front()
            if blank is not None and index is None and not self._restoring_tabs:
                # As in Chrome: opened from New Tab, a Steed page takes its
                # place (Back returns to it) instead of adding another tab.
                # A tip about New Tab or its address bar goes with it, as it
                # does when you switch tabs.
                tip = getattr(self, "_tip", None)
                if tip is not None and not sip.isdeleted(tip):
                    tip.dismiss()
                self._navigate_tab_to_url(blank, url)
                self._focus_tab_content(blank, field=True)
                return blank if return_tab else None
        source_tab = self.tabs[self.current_tab_index] if self.tabs else None
        if source_tab is not None and (
            source_tab.workspace_name or getattr(source_tab, "agent_panel", False)
        ):
            source_tab = next(
                (
                    t
                    for t in reversed(self.tabs)
                    if not t.workspace_name and not getattr(t, "agent_panel", False)
                ),
                None,
            )
        if agent_panel and self.agent_tab in self.tabs:
            self._switch_tab(self.tabs.index(self.agent_tab))
            return self.agent_tab if return_tab else None
        qurl = self._text_to_qurl("about:blank" if workspace else url)

        profile = self.profile_manager.current_profile
        engine = None if workspace or agent_panel else self._container_engine(container)
        tab = BrowserTab(engine or profile, self.tab_container, self)
        tab.container = container if engine is not None else ""
        # Before its first page draws: Steed's colour under New Tab and
        # Steed's pages (a new window flashed white first in a dark theme).
        self._paint_page_base(tab, QUrl("steed:" + workspace) if workspace else qurl)
        tab.agent_source = source_tab if workspace else None
        self.tab_layout.addWidget(tab)
        self._connect_tab(tab)
        # Determine insertion index
        if index is None:
            index = self.current_tab_index + 1
        # Ordinary tabs never open inside the pinned block at the start.
        index = max(self._pinned_count(), min(index, len(self.tabs)))
        # Between two tabs of one group a tab would split it under two
        # headers. Steed's own pages open after the group; a web page joins
        # it (as in Chrome), unless the group is folded away.
        inside = None if self._restoring_tabs else self._group_between(index)
        if inside is not None and (workspace or agent_panel or inside.collapsed):
            while (
                index < len(self.tabs) and self.tabs[index].group_id == inside.group_id
            ):
                index += 1
            inside = None
        if inside is not None:
            tab.group, tab.group_id = inside.name, inside.group_id

        self.tabs.insert(index, tab)
        self.tab_bar.insert_tab(index, title or "New tab")
        if tab.container:
            from browser.profiles import container_tabs

            container_tabs.mark(self, tab)
        self._switch_tab(index)
        self._sync_tab_group_labels()

        if scroll:
            self._restore_scroll(tab, qurl, scroll)
        # Start loading only after signals and tab bookkeeping are ready.
        if defer and not workspace and not agent_panel:
            tab.pending_url = qurl
            tab.pending_title = title or qurl.toString()
        else:
            self.navigation.navigate(tab, qurl)
        if agent_panel:
            self._embed_agent_sidebar(tab)
        elif workspace:
            self._embed_workspace(tab, workspace)
            if not self._restoring_tabs:
                # Opened (Ctrl+H, a menu…): typing goes to the page at once,
                # on its search box when it has one.
                self._focus_tab_content(tab, field=True)

        if not self._restoring_tabs:
            self._save_current_tabs()
            self._offer_side_tabs()
        if return_tab:
            return tab

    def _containers_changed(self, profile):
        if not self._closing and profile == self.profile_manager.current_profile_name:
            from browser.profiles import container_tabs

            container_tabs.refresh(self)

    def _container_label_clicked(self):
        from browser.profiles import container_tabs

        container_tabs.label_menu(self)

    def _container_engine(self, key):
        """The engine profile of this window's profile's container key, made
        when a tab first uses it; None for no container, one that is gone, an
        incognito window or a site app's."""
        if not key or self.app_url or self.profile_manager.is_private():
            return None
        return self.profile_manager.registry.containers.engine(
            self.profile_manager.current_profile_name, key
        )

    def _settings_tab(self):
        """The Settings tab: the one showing Settings, or a page opened from
        it in its place (Back or Forward leads to Settings); None if none."""
        for tab in self.tabs:
            steps = (
                *getattr(tab, "workspace_back", ()),
                *getattr(tab, "workspace_forward", ()),
            )
            if tab.workspace_name and "settings" in (tab.workspace_name, *steps):
                return tab
        return None

    def _open_from(self, source, opener):
        """Call opener, which opens one of Steed's pages, as asked from source
        (a tab, or the controller of the Steed page in one). From Settings,
        or a page shown in its tab, the page shows there in place; from
        anywhere else it opens on its own, in a tab of its own."""
        tab = next(
            (t for t in self.tabs if source is t or t.workspace_controller is source),
            None,
        )
        previous, self._opened_from = self._opened_from, tab
        try:
            return opener()
        finally:
            self._opened_from = previous

    def _show_workspace_in(self, tab, name):
        """Show Steed's page name in tab, in place of the Steed page there;
        Back returns to that one, Forward comes back here."""
        current = tab.workspace_name
        if current == name:
            return
        if current:
            tab.workspace_back = [*getattr(tab, "workspace_back", []), current][-50:]
        tab.workspace_forward = []
        self._detach_workspace(tab, keep_page=False)
        self._embed_workspace(tab, name)
        self._schedule_tab_save()

    def _step_workspace(self, tab, back):
        """Back or Forward between Steed's pages shown in place in tab; False
        when there is no such step (the tab's own history takes it)."""
        if not tab.workspace_name:
            return False
        source = "workspace_back" if back else "workspace_forward"
        other = "workspace_forward" if back else "workspace_back"
        steps = list(getattr(tab, source, []))
        if not steps:
            return False
        name = steps.pop()
        setattr(tab, source, steps)
        setattr(tab, other, [*getattr(tab, other, []), tab.workspace_name])
        self._detach_workspace(tab, keep_page=False)
        self._embed_workspace(tab, name)
        self._focus_tab_content(tab, field=True)
        self._schedule_tab_save()
        return True

    def _open_in_new_tab(self, controller):
        """Open in new tab, on a page shown in place of another (opened from
        Settings): it moves to a tab of its own, beside, and its tab goes
        back to the page it came from."""
        tab = next((t for t in self.tabs if t.workspace_controller is controller), None)
        if tab is None or not getattr(tab, "workspace_back", None):
            return None
        name = tab.workspace_name
        self._step_workspace(tab, back=True)
        # Forward no longer leads to it there: it has a tab of its own.
        tab.workspace_forward = tab.workspace_forward[:-1]
        self._update_history_buttons()
        return self._new_tab(url="steed:" + name, return_tab=True)

    def _new_tab_page_in_front(self):
        """The tab in front when it shows New Tab (a Steed page opened from
        there replaces it), else None."""
        tab = self._current_browser_tab()
        if (
            tab is None
            or tab.workspace_name
            or getattr(tab, "agent_panel", False)
            or tab.pinned
            or page_name(QUrl(self._tab_url(tab))) != "newtab"
        ):
            return None
        return tab

    def _background_tab_index(self, opener):
        """Where a background tab opened from opener goes: after the tabs
        opener already opened in a row (five links middle-clicked left to
        right line up in that order), else just after opener."""
        if opener not in self.tabs:
            return None
        index = self.tabs.index(opener) + 1
        run = self._opened_run
        if run is not None and run[0] is opener:
            while index < len(self.tabs) and self.tabs[index] in run[1]:
                index += 1
        return index

    def _remember_opened(self, opener, tab):
        if opener not in self.tabs or tab not in self.tabs:
            return
        run = self._opened_run
        if run is None or run[0] is not opener:
            run = self._opened_run = (opener, [])
        run[1].append(tab)

    def _group_between(self, index):
        """The group whose tabs are on both sides of index, or None."""
        if not 0 < index < len(self.tabs):
            return None
        left, right = self.tabs[index - 1].group_id, self.tabs[index].group_id
        if left is None or left != right or self.tab_manager is None:
            return None
        return self.tab_manager.groups.get(left)

    def _close_tab(self, index: int, remember: bool = True):
        if not 0 <= index < len(self.tabs):
            return
        if len(self.tabs) == 1:
            # Closing the last tab closes the window and its profile session,
            # as in other browsers; the last window closing quits Steed.
            QTimer.singleShot(0, self.close)
            return
        from browser.engine import memory_trim

        memory_trim.schedule()
        active = self.tabs[self.current_tab_index]
        tab = self.tabs.pop(index)
        if self.split_pair and tab in self.split_pair:
            self.split_pair = None  # Closing either side ends the split.
        left, kept_in = tab.url().host(), getattr(tab, "container", "")
        QTimer.singleShot(0, lambda: self._site_left(left, container=kept_in))
        state = TabState(
            "steed:agents"
            if getattr(tab, "agent_panel", False)
            else (
                "steed:" + tab.workspace_name
                if tab.workspace_name
                else tab.url().toString() or tab.page().requestedUrl().toString()
            ),
            tab.title() or self.tab_bar.tab_text(index),
            tab.group,
            tab.tab_id,
            tab.group_id,
            tab.pinned,
            getattr(tab, "keep_loaded", False),
            container=tab.container,
        )
        held = self.focusWidget()
        had_keyboard = held is not None and tab.isAncestorOf(held)
        profile_name = self.profile_manager.current_profile_name
        # An agent's page (browser/agents/chat/agent_pages) is its own, not one of your tabs.
        remember = remember and getattr(tab, "agent_page", None) is None
        if remember and not self._blank_new_tab(tab, typing=tab is active):
            # Its Back and Forward come back with it (Ctrl+Shift+T).
            pages = (
                b""
                if tab.workspace_name
                or getattr(tab, "agent_panel", False)
                or tab.pending_url is not None
                else self._saved_history(tab)
            )
            self.closed_tabs.push(
                profile_name, state, index, pages, self._steed_kept(tab)
            )
            if self._closed_tabs_shown(profile_name):
                self._start_page_changed(profile_name)
        self.tab_bar.remove_tab(index)
        self._dispose_tab(tab)
        self._settings_maybe_unused()
        self.current_tab_index = (
            self.tabs.index(active) if active in self.tabs else max(0, index - 1)
        )
        self._switch_tab(self.current_tab_index)
        if had_keyboard:  # Ctrl+W: typing goes on in the tab now shown.
            self._focus_tab_content(self.tabs[self.current_tab_index])
        self._save_current_tabs()
        self._sync_tab_group_labels()
        self._closed_tabs_changed()

    def _blank_new_tab(self, tab, *, typing=False):
        """A New Tab closed as it opened: it went nowhere, and nothing was
        typed for it (typing: its address bar is the one shown). As in Chrome
        and Firefox it is not kept in Recently closed, which listed a blank
        "New Tab" (design review, 2026-12-02)."""
        if (
            tab.workspace_name
            or getattr(tab, "agent_panel", False)
            or getattr(tab, "workspace_back", None)
            or getattr(tab, "workspace_forward", None)
            or page_name(QUrl(self._tab_url(tab))) != "newtab"
            or tab.history().count() > 1
        ):
            return False
        field = self.address_bar.address_input
        return not (typing and field.editing() and field.text().strip())

    def _closed_tabs_changed(self):
        """Reopen Closed Tab (Ctrl+Shift+T) follows the profile's closed tabs
        and windows in each of its windows: a tab closed in one can be
        reopened from any, and a closed window when no tab closed since.
        Reopen Closed Window is on only while there is a window to reopen."""
        window_back = self._window_to_reopen() is not None
        available = (
            self.closed_tabs.available(self.profile_manager.current_profile_name)
            or window_back
        )
        for window in (self, *self._same_profile_windows()):
            window.restore_tab_action.setEnabled(available)
            window.reopen_window_action.setEnabled(window_back)
        # Extensions asking for recently closed tabs hear of it (onChanged).
        extensions = getattr(self.profile_manager.registry, "extensions", None)
        if extensions is not None:
            extensions.bridges.data.sessions_changed(
                self.profile_manager.current_profile_name
            )

    def _profile_windows_changed(self, profile):
        """A window of profile closed or switched away: its other windows'
        Ctrl+Shift+T can bring it back now."""
        for window in QApplication.topLevelWidgets():
            if (
                isinstance(window, BrowserWindow)
                and window is not self
                and not sip.isdeleted(window)
                and not window._closing
                and window.profile_manager.current_profile_name == profile
            ):
                window._closed_tabs_changed()
                return

    def _close_current_tab(self):
        self._close_tab(self.current_tab_index)

    def _restore_closed_tab(self, tab_id=None):
        profile = self.profile_manager.current_profile_name
        if not isinstance(tab_id, str):
            # As in Chrome: whichever closed last, a tab or a window (one
            # switched to another profile too: its tabs left this profile).
            window = self._window_to_reopen()
            last = self.closed_tabs.last(profile)
            if window is not None and (last is None or window["when"] > last.closed_at):
                self.reopen_window_entry(window["id"])
                return
        closed = (
            self.closed_tabs.pop_id(profile, tab_id)
            if isinstance(tab_id, str)
            else self.closed_tabs.pop(profile)
        )
        if closed is not None:
            state = closed.state
            before = list(self.tabs)
            tab = self._new_tab(
                url="about:blank" if closed.history else state.url,
                title=state.title,
                index=closed.index,
                return_tab=True,
                container=state.container,
            )
            if closed.history:
                self._load_history(tab, closed.history)
            if tab is not None and tab not in before:
                self._steed_restored(tab, closed.steed)
            tab.group = state.group
            tab.group_id = state.group_id
            tab.tab_id = state.tab_id
            if state.pinned:
                self._set_pinned(tab, True)
            if state.keep_loaded:
                self._set_keep_loaded(tab, True)
            # A collapsed group hides its tabs; restoring into one would
            # keep the new tab invisible, so expand it deliberately.
            group = self.tab_manager.groups.get(state.group_id)
            if group is not None and group.collapsed:
                group.collapsed = False
                self.tab_manager.save_groups()
            self._sync_tab_group_labels()
            self._save_current_tabs()
        self._closed_tabs_changed()
        if self._closed_tabs_shown(profile):
            self._start_page_changed(profile)

    def _on_tab_moved(self, from_idx: int, to_idx: int):
        tab = self.tabs.pop(from_idx)
        self.tabs.insert(to_idx, tab)
        self.current_tab_index = self.tab_bar.get_current_index()
        self._save_current_tabs()
        self._sync_tab_group_labels()

    def _regroup_dropped(self, index: int):
        """A tab you dropped between two tabs of a group joins the group, and
        one dragged out of its group's run leaves it, as in Chrome."""
        if not 0 <= index < len(self.tabs) or self.tabs[index].pinned:
            return
        tab = self.tabs[index]
        left = self.tabs[index - 1] if index > 0 else None
        right = self.tabs[index + 1] if index + 1 < len(self.tabs) else None
        beside = {t.group_id for t in (left, right) if t is not None and t.group_id}
        joined = (
            left is not None
            and right is not None
            and left.group_id
            and left.group_id == right.group_id
            and left.group_id != tab.group_id
        )
        if joined:
            group = self.tab_manager.groups.get(left.group_id)
            if group is None:
                return
            tab.group, tab.group_id = group.name, group.group_id
        elif tab.group_id and tab.group_id not in beside:
            if not any(t.group_id == tab.group_id for t in self.tabs if t is not tab):
                return  # Its group's only tab: the group goes where it goes.
            tab.group = tab.group_id = None
        else:
            return
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def _switch_tab(self, index: int):
        if not (0 <= index < len(self.tabs)):
            return
        previous = (
            self.tabs[self.current_tab_index]
            if 0 <= self.current_tab_index < len(self.tabs)
            else None
        )
        if self._opened_run is not None and self._opened_run[0] is not self.tabs[index]:
            # Another tab chosen: tabs opened next go beside it afresh.
            self._opened_run = None
        # The keyboard was in the tab being left (Ctrl+Tab, Ctrl+H from a
        # page…): it goes to the one shown, not to whatever Qt picks next
        # once that tab hides (the tab strip).
        held = self.focusWidget()
        follow = (
            previous is not None
            and previous is not self.tabs[index]
            and held is not None
            and previous.isAncestorOf(held)
        )
        if (
            getattr(self.tabs[index], "agent_panel", False)
            and previous is not self.tabs[index]
            and not getattr(previous, "agent_panel", False)
            and not getattr(previous, "workspace_name", None)
        ):
            self.tabs[index].agent_source = previous
        if (
            previous is not None
            and previous is not self.tabs[index]
            and previous.isVisible()
            and getattr(self, "_lumen", False)
        ):
            from browser.look import lumen

            if lumen.level(self.config) == "full":
                lumen.Dissolve(self.tab_container, self.tab_container.grab())
        # Another tab: the video in full screen leaves it.
        if getattr(self, "_was_fullscreen", False) and (
            self._fullscreen_view(self._fullscreen_page) is not self.tabs[index]
        ):
            self._leave_fullscreen()
        self.current_tab_index = index
        folded = (
            self.tab_manager.groups.get(self.tabs[index].group_id)
            if self.tab_manager is not None and self.tabs[index].group_id
            else None
        )
        if folded is not None and folded.collapsed:
            # A tab of a folded group chosen (tab search, Ctrl+1…, a link
            # to it): its group opens, as in Chrome.
            folded.collapsed = False
            self.tab_manager.save_groups()
            self._sync_tab_group_labels()
        # What was typed for the tab being left: its suggestions go with it.
        if previous is not self.tabs[index]:
            self.address_bar.close_suggestions()

        for touched in (previous, self.tabs[index]):
            if touched is not None:
                touched.last_active = monotonic()
        # A frozen tab resumes; an unloaded one reloads its page (showing it
        # as you last saw it meanwhile); a restored one loads for the first time.
        # The empty page under one of Steed's pages stays let go.
        if not self.tabs[index].page_released and not self.tabs[index].load_pending():
            if webengine.tab_state(self.tabs[index].page()) == webengine.UNLOADED:
                self.tabs[index].cover_while_waking()
            webengine.wake(self.tabs[index].page())
        if self.web_chat_dock and self.web_chat_dock.view is self.tabs[index]:
            self.web_chat_dock.release()
        self.password_assistant.tab_changed()
        self.handoff_bar.tab_changed()
        self.store_bar.update_for(self.tabs[index].url())
        self.page_access_bar.update_for(self.tabs[index].url())
        self.keyword_bar.update_for(self.tabs[index])
        self._fit_bookmarks_bar()
        self.passkey_bar.tab_changed(self.tabs[index])
        if (
            previous is not self.tabs[index]
            and media_controls.controller().window is self
        ):
            # Paused media in the tab behind: its button goes quiet.
            self._media_changed()
        self._update_reader_button()
        if self.address_bar.extension_pins:
            self._refresh_extension_pins()  # Badges can differ per tab.
        self.tab_bar.set_current_tab(index)
        self.devtools.show_for(self.tabs[index])
        from browser.profiles import container_tabs

        container_tabs.show_in_front(self)

        # A picture of the tab being left: a small one for hover previews,
        # and the whole page to show if it is unloaded and comes back.
        if (
            previous is not None
            and previous is not self.tabs[index]
            and not previous.workspace_name
            and not getattr(previous, "agent_panel", False)
        ):
            from browser.tabs.tab_preview import frames

            small, whole = frames(previous)
            previous.last_frame = whole or previous.last_frame
            if self.config.get("tab_previews", True):
                previous.preview = small
        self._hide_tab_preview()
        # A tab's website question shows while you are on that tab.
        self.permission_bubbles.update()
        # Selecting a tab shown in the Mini Player brings it back; another
        # tab's place no longer says it plays there.
        for t in self.tabs:
            mini = getattr(t, "mini_player", None)
            if mini is None or sip.isdeleted(mini):
                continue
            if t is self.tabs[index] and t is not previous:
                mini.close()
            elif t is not self.tabs[index]:
                mini.leave_place()
        # Show the chosen tab, and in split view the other tab of its pair.
        if self.split_pair and any(t not in self.tabs for t in self.split_pair):
            self.split_pair = None
        beside = self.split_tab
        if beside is not None and not beside.load_pending():
            webengine.wake(beside.page())
        self._show_stale_steed_page(self.tabs[index])
        self._show_stale_steed_page(beside)
        self._arrange_split(beside)
        self._mark_split_tabs()
        for i, t in enumerate(self.tabs):
            if getattr(t, "mini_player", None) is not None:
                continue
            t.setVisible(
                i == index
                or t is beside
                or bool(self.web_chat_dock and self.web_chat_dock.view is t)
            )
        if self.tabs[index].page_released:
            # Its Steed page woke as it was shown: no longer marked unloaded.
            self._on_tab_lifecycle(self.tabs[index])
        # Update address bar and navigation buttons
        cur = self.tabs[index]
        self._update_page_actions()
        self._update_zoom()
        if getattr(cur, "agent_panel", False):
            self.address_bar.set_url("steed:agents")
        elif getattr(cur, "agent_page", None) is not None:
            from browser.agents.chat import agent_pages

            agent_pages.update_tab(cur.agent_page)
        elif cur.workspace_name:
            self.address_bar.set_url("steed:" + cur.workspace_name)
        else:
            self.address_bar.set_url(
                display_url(cur.url()), self._asked_address(cur, cur.url())
            )
            self.address_bar.set_failed(getattr(cur, "load_error", False))
        self._update_history_buttons()
        self._update_window_title(cur.url())
        if follow:
            self._focus_tab_content(cur)
        self.status_bar.showMessage(f"Tab {index + 1} of {len(self.tabs)}")
        self._refresh_live_control()
        self._agents_follow_page()
        self._update_loading_indicator()
        self._refresh_light()
        # A tip about the page left behind goes with it.
        tip = getattr(self, "_tip", None)
        if tip is not None and not sip.isdeleted(tip) and previous is not cur:
            tip.dismiss()
        # One card or two (split view): the corners follow once laid out,
        # and the light marks the side you are on.
        QTimer.singleShot(0, self._place_card_corners)
        self.update()

    # When you last pressed a key or a mouse button anywhere in Steed.
    input_at = 0.0

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress):
            BrowserWindow.input_at = monotonic()
        if kind in (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
        ) and watched is getattr(self, "dock_host", None):
            self._dock_edge_mouse(event)
        if (
            kind in (QEvent.Type.Resize, QEvent.Type.Move)
            and watched is getattr(self, "tab_container", None)
            and getattr(self, "find_bar", None) is not None
            and self.find_bar.floating
        ):
            # The pages' area moved (a sidebar opened): the find box follows.
            QTimer.singleShot(0, self._place_find_box)
        if (
            kind in (QEvent.Type.Resize, QEvent.Type.Move)
            and watched is getattr(self, "tab_container", None)
            and getattr(self, "live_bar", None) is not None
            and not self.live_bar.isHidden()
        ):
            QTimer.singleShot(0, self._place_live_bar)
        if kind in (QEvent.Type.Resize, QEvent.Type.Move) and watched is getattr(
            self, "tab_container", None
        ):
            # A tip over the page follows it (TipBubble.follow): the sidebar
            # dragged wider ran under one that stayed put (walk, round 19).
            tip = getattr(self, "_tip", None)
            if tip is not None and not sip.isdeleted(tip) and hasattr(tip, "follow"):
                QTimer.singleShot(0, tip.follow)
        if (
            kind
            in (
                QEvent.Type.Resize,
                QEvent.Type.Move,
                QEvent.Type.Show,
                QEvent.Type.Hide,
            )
            and getattr(self, "_lumen", False)
            and (
                watched is getattr(self, "content_area", None)
                or (
                    isinstance(watched, QDockWidget)
                    and watched.parentWidget()
                    in (self, getattr(self, "dock_host", None))
                )
                or (
                    self.split_tab is not None
                    and isinstance(watched, QWidget)
                    and watched.parentWidget() is getattr(self, "tab_container", None)
                )
            )
        ):
            if isinstance(watched, QDockWidget) and kind == QEvent.Type.Show:
                self._card_dock(watched, not getattr(self, "_was_fullscreen", False))
            self._place_card_corners()
            self.update()
            QTimer.singleShot(0, self._refresh_light)
        if (
            kind in self._KEY_EVENTS
            and isinstance(watched, QWidget)
            and not sip.isdeleted(self)
            and not self._closing
            # Not watched.window(): some panels keep a .window attribute.
            and QWidget.window(watched) is self
            and (
                self._fullscreen_key(event)
                or self._dictation_key(event)
                or self._shifted_key(event)
            )
        ):
            return True
        if (
            kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
            and event.button()
            in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton)
            and isinstance(watched, QWidget)
            and not sip.isdeleted(self)
            and not self._closing
            and QWidget.window(watched) is self
        ):
            if kind == QEvent.Type.MouseButtonRelease:
                if event.button() == Qt.MouseButton.BackButton:
                    self._go_back()
                else:
                    self._go_forward()
            return True
        return super().eventFilter(watched, event)

    _KEY_EVENTS = (
        QEvent.Type.ShortcutOverride,
        QEvent.Type.KeyPress,
        QEvent.Type.KeyRelease,
    )

    def _fullscreen_key(self, event):
        """Esc leaves a page's full screen, whichever part of the page has
        the keyboard (the page itself never passes it on). True when the key
        was taken."""
        if event.key() != Qt.Key.Key_Escape or not getattr(
            self, "_was_fullscreen", False
        ):
            return False
        # Accepting the override turns a shortcut on Esc into a key press.
        event.accept()
        if event.type() == QEvent.Type.KeyPress:
            self._leave_fullscreen()
        return True

    def _shifted_key(self, event):
        """A shortcut with Shift whose key arrived as its shifted character
        (Ctrl+Shift+\\ as Ctrl+Shift+|, from a key sent by a program, which
        carries no key code for Qt to match): it runs, once. True when the key
        was taken."""
        if event.type() == QEvent.Type.KeyRelease:
            return False
        from browser.menus.menu_keys import shifted_shortcut

        run = shifted_shortcut(self, event)
        if run is None:
            return False
        # Accepting the override turns the shortcut into a key press here.
        event.accept()
        if event.type() == QEvent.Type.KeyPress:
            run()
        return True

    def _dictation_key(self, event):
        """Ctrl+Shift+Space: tap to start/finish, or hold while talking; Esc
        cancels. True when the key was dictation's."""
        key = event.key()
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        controller = self._dictation
        if key == Qt.Key.Key_Space:
            if event.type() == QEvent.Type.KeyRelease:
                if controller is None or controller.pressed_at is None:
                    return False
                controller.key_released(event.isAutoRepeat())
                return True
            wanted = (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
            )
            if modifiers != wanted:
                return False
            # Accepting the override turns the shortcut into a key press here.
            event.accept()
            if event.type() == QEvent.Type.KeyPress:
                self.dictation.key_pressed(event.isAutoRepeat())
            return True
        if (
            key == Qt.Key.Key_Escape
            and event.type() == QEvent.Type.KeyPress
            and controller is not None
            and controller.busy
        ):
            controller.cancel()
            return True
        speech = self._web_speech
        if (
            key == Qt.Key.Key_Escape
            and event.type() == QEvent.Type.KeyPress
            and speech is not None
            and speech.active
        ):
            speech.abort()
            return True
        return False

    @property
    def web_speech(self):
        """Websites' speech recognition in this window's tabs."""
        if self._web_speech is None:
            from browser.dictation.web_speech_ui import WebSpeech

            self._web_speech = WebSpeech(self)
        return self._web_speech

    @property
    def dictation(self):
        if self._dictation is None:
            from browser.dictation.dictation_ui import WindowDictation

            self._dictation = WindowDictation(self)
        return self._dictation

    def open_dictation_settings(self, note=""):
        from browser.dictation.dictation_dialog import DictationDialog

        dialog = self._dictation_dialog
        host = None
        if dialog is not None and not sip.isdeleted(dialog):
            host = getattr(dialog, "_html_host", None)
        if host is not None and not sip.isdeleted(host) and not host.closed:
            dialog.note.setText(note)
            dialog.note.setVisible(bool(note))
            host.raise_()
            host.activateWindow()
            return host
        dialog = DictationDialog(self.config, self, note)
        self._dictation_dialog = dialog
        host = self._present_dialog(dialog, modal=False)
        host.finished.connect(lambda _: dialog.deleteLater())
        return host

    def _update_history_buttons(self):
        """Back/forward follow the current tab's history after every navigation."""
        if self._closing or not (0 <= self.current_tab_index < len(self.tabs)):
            return
        tab = self.tabs[self.current_tab_index]
        # Steed's pages shown in place in a tab (Settings → Watches) step
        # among themselves; then the tab's own history, where a Steed page
        # left for a website is found again (never the empty page under it).
        shown = bool(tab.workspace_name)
        back = (shown and bool(getattr(tab, "workspace_back", None))) or (
            self._history_step(tab, -1) is not None
        )
        forward = (shown and bool(getattr(tab, "workspace_forward", None))) or (
            self._history_step(tab, 1) is not None
        )
        # Only the buttons show availability. The shortcuts stay enabled: a
        # disabled one would swallow a key press made before history updates.
        self.address_bar.set_back_enabled(back)
        self.address_bar.set_forward_enabled(forward)

    def _update_page_actions(self):
        tab = (
            self.tabs[self.current_tab_index]
            if 0 <= self.current_tab_index < len(self.tabs)
            else None
        )
        page_available = tab is not None and not getattr(tab, "agent_panel", False)
        for action in (
            self.reload_action,
            self.find_action,
            self.zoom_in_action,
            self.zoom_out_action,
            self.zoom_reset_action,
        ):
            action.setEnabled(page_available)
        self.address_bar.reload_btn.setEnabled(page_available)
        self.address_bar.zoom_btn.setEnabled(page_available)
        if not getattr(self, "_closing", False):
            self.find_bar.set_page(self._visible_page(tab) if page_available else None)

    @staticmethod
    def _visible_page(tab):
        return (
            tab.workspace_controller.surface.page if tab.workspace_name else tab.page()
        )

    def _panes(self):
        """The parts of the window F6 moves between, in order, each as
        (what holds it, what gives it the keyboard): the address bar, the
        page, the agent sidebar (when open beside it) and the tabs."""
        panes = [(self.address_bar, self.address_bar.focus_address)]
        if self.tabs and not self._closing:
            tab = self.tabs[self.current_tab_index]
            controller = tab.workspace_controller if tab.workspace_name else None
            if controller is not None and getattr(controller, "surface", None):
                panes.append((tab, controller.surface.focus_content))
            else:
                panes.append((tab, tab.setFocus))
        sidebar = self.agent_sidebar
        if sidebar is not None and sidebar.isVisible() and not self._agent_in_tab():
            panes.append((sidebar, sidebar.focus_composer))
        strip = self.tab_bar
        if strip.isVisible():
            surface = getattr(strip, "surface", None)
            panes.append(
                (strip, lambda: surface.focus_content(field=True))
                if surface is not None
                else (strip, strip.setFocus)
            )
        return panes

    def _desktop_contrast_changed(self):
        """The desktop's high contrast or text size, changed: Steed's pages
        follow them (unless Settings → View → Contrast or Text size says
        otherwise)."""
        from browser.look.lumen import desktop_contrast, desktop_text_scale

        if sip.isdeleted(self) or self._closing:
            return
        contrast, text = desktop_contrast(), desktop_text_scale()
        follows = (
            contrast != self._desktop_contrast
            and self.config.get("contrast", "auto") == "auto"
        ) or (
            text != getattr(self, "_desktop_text", text)
            and self.config.get("text_size", "auto") == "auto"
        )
        self._desktop_contrast, self._desktop_text = contrast, text
        if follows:
            self.apply_dark_mode()
            self._start_page_changed(self.profile_manager.current_profile_name)

    def _agent_in_tab(self):
        return self.agent_tab is not None and self.agent_tab in self.tabs

    def _cycle_pane(self, step=1):
        """F6: the keyboard to the window's next part (Shift+F6: the one
        before), from wherever it is now."""
        panes = self._panes()
        focused = QApplication.focusWidget()
        here = next(
            (
                index
                for index, (holder, _) in enumerate(panes)
                if focused is not None
                and (focused is holder or holder.isAncestorOf(focused))
            ),
            None,
        )
        if here is None:
            here = -1 if step > 0 else 0
        panes[(here + step) % len(panes)][1]()

    def _bind_live_tasks(self, service):
        if self._live_tasks is service:
            return
        self._live_tasks = service
        service.changed.connect(self._refresh_live_control)
        self._refresh_live_control()

    def _follow_agent_replies(self):
        """The banner says when the agent is done, and again when it works:
        it follows the chats' replies as well as their access."""
        providers = self.profile_manager.registry._agent_providers
        if providers is not None and getattr(self, "_banner_providers", None) is not (
            providers
        ):
            self._banner_providers = providers
            providers.changed.connect(self._refresh_live_control)
            providers.replied.connect(self._agent_replied)

    def _agent_replied(self, task_id):
        if not self._closing:
            self._agents_done.add(task_id)
            self._refresh_live_control()

    def _refresh_live_control(self):
        if self._closing:
            return
        self._follow_agent_replies()
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        service = self._live_tasks
        session_id = (
            service.backend.live_session(tab)
            if service is not None and tab is not None
            else None
        )
        self.live_bar.setVisible(session_id is not None and not self._closing)
        action = getattr(self, "take_back_action", None)
        if action is not None:
            action.setVisible(session_id is not None)
        if session_id is not None:
            snapshot = service.backend.inspect(session_id)
            self.live_label.setText(self._live_control_text(service, snapshot.task_id))
            self._place_live_bar()

    def _live_control_text(self, service, task_id):
        """Who is using the tab, in words: "Codex is using this tab…", or once
        its reply is done (control stays until Take back tab): "Codex is done
        · Take back tab, or ask it something else"."""
        providers = self.profile_manager.registry._agent_providers
        name = providers.agent_names.get(task_id) if providers is not None else None
        activity = providers.activity(task_id) if providers is not None else None
        if activity is None or activity["state"] != "ready" or activity["queued"]:
            self._agents_done.discard(task_id)  # Working again.
        elif name and task_id in self._agents_done:
            from browser.agents.access.tab_control import TAKE_BACK

            return f"{name} is done · {TAKE_BACK}, or ask it something else"
        if name:
            who = f"{name} is using this tab"
        else:
            # An agent connected from elsewhere: say what it set out to do.
            try:
                objective = " ".join(service.store.get(task_id).objective.split())
            except KeyError:
                objective = ""
            who = "An agent is using this tab" + (
                f" for “{objective[:80]}”" if objective else ""
            )
        from browser.agents.access.chat_grants import TABS

        live = service._grants.slot(task_id, TABS)
        if live is not None and "submit" not in live[1].scope.actions:
            from browser.agents.access.tab_control import YOU_PRESS

            # The same words as the choice you made giving it the tab.
            return f"{who}. {YOU_PRESS}."
        return who + ". You can keep browsing."

    def _take_back_tab(self, tab, reason="taken_back"):
        if self._live_tasks is not None:
            self._live_tasks.live_tabs.release_id(tab.agent_tab_id, tab, reason)

    def _show_tab_agent_access(self):
        """The banner's What it may do: the access of the chat using the tab
        in front, in its compact view (browser/agents/access/chat_access)."""
        service = self._live_tasks
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        session = (
            service.backend.live_session(tab)
            if service is not None and tab is not None
            else None
        )
        if session is None:
            return None
        task_id = service.backend.inspect(session).task_id
        sidebar = self.agent_sidebar
        if sidebar is not None:
            return sidebar.show_access(task_id)
        from browser.agents.access.chat_access import ChatAccessDialog

        providers = self.profile_manager.registry._agent_providers
        names = getattr(providers, "agent_names", None) or {}
        dialog = ChatAccessDialog(
            service, task_id, names.get(task_id) or "The agent", self
        )
        dialog.show()
        return dialog

    def _take_back_current_tab(self):
        if self.tabs:
            tab = self.tabs[self.current_tab_index]
            self._take_back_tab(tab)
            tab.setFocus()

    def delegate_tabs(
        self, task_id, *, whole_profile=False, send_forms=True, tab=None, tabs=None
    ):
        """Hand tabs to a task: tabs (those you ticked), tab (else the one in
        front), or all the profile's website tabs."""
        if self.workspace_agents() == "never":
            raise ValueError("Agents are not allowed in this workspace.")
        service = self.profile_manager.registry.tasks
        # Handed over anew: "using this tab" until its next reply is done.
        self._agents_done.discard(task_id)
        if tabs is not None:
            tabs = list(tabs)
        elif whole_profile:
            from browser.agents.access.tab_control import website_tabs
            from browser.agents.tasks.task_policy import MAX_SHARED_TABS

            # Every one, the most recently used first, up to the safety cap.
            tabs = website_tabs(self)[:MAX_SHARED_TABS]
        elif tab is not None:
            tabs = [tab] if tab in self.tabs else []
        else:
            tabs = [self.tabs[self.current_tab_index]] if self.tabs else []
            if tabs and tabs[0].workspace_name:
                raise ValueError("Select a browsing tab before delegating it")
            if tabs and getattr(tabs[0], "agent_panel", False):
                source = tabs[0].agent_source
                if source not in self.tabs:
                    raise ValueError("Select a browsing tab before delegating it")
                tabs = [source]
        return service.live_tabs.request(task_id, tabs, send_forms=send_forms)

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

    def _set_find_bar_across(self, across):
        """View → Find Bar Across the Page, for every window."""
        self.config.set("find_bar", "bar" if across else "floating")
        for window in QApplication.topLevelWidgets():
            if isinstance(window, BrowserWindow) and not window._closing:
                window.find_bar_across_action.setChecked(across)
                window._arrange_find_bar()

    def _arrange_find_bar(self):
        """The find bar as chosen: by default a small box floating over the
        page's top right, as in Chrome (the page stays where it is); or a
        bar across the window above the page, as in Firefox."""
        bar, layout = self.find_bar, self.chrome_layout
        floating = self.config.get("find_bar", "floating") != "bar"
        shown = bar.isVisible()
        if floating and layout.indexOf(bar) >= 0:
            layout.removeWidget(bar)
            bar.setParent(self)
        elif not floating and layout.indexOf(bar) < 0:
            layout.insertWidget(layout.indexOf(self.loading_indicator) + 1, bar)
        bar.set_floating(floating)
        bar.setVisible(shown)
        self._place_find_box()

    def _place_find_box(self):
        """The floating find box: at the top right of the pages, above them."""
        bar = getattr(self, "find_bar", None)
        area = getattr(self, "tab_container", None)
        if bar is None or area is None or not bar.floating or bar.isHidden():
            return
        # About Chrome's size (it was 460 px and covered the top of the page).
        width = max(240, min(FIND_BOX_WIDTH, area.width() - 24))
        bar.resize(width, bar.sizeHint().height())
        x = 14 if self._find_box_left else max(0, area.width() - width - 14)
        bar.move(area.mapTo(self, QPoint(x, 10)))
        bar.raise_()

    def _place_live_bar(self):
        """The banner of the agent using this tab: a pill over the foot of
        the pages, in the middle, as wide as its words need up to
        LIVE_BAR_WIDTH (the page under it stays where it is)."""
        bar = getattr(self, "live_bar", None)
        area = getattr(self, "tab_container", None)
        if bar is None or area is None or bar.isHidden():
            return
        room = max(200, min(LIVE_BAR_WIDTH, area.width() - 24))
        layout = bar.layout()
        margins = layout.contentsMargins()
        button = self.take_back_button.sizeHint().width()
        access = getattr(self, "access_button", None)
        if access is not None:
            button += access.sizeHint().width() + layout.spacing()
        words = self.live_label.fontMetrics().horizontalAdvance(self.live_label.text())
        width = min(
            room,
            words + button + layout.spacing() + margins.left() + margins.right() + 4,
        )
        height = (
            layout.totalHeightForWidth(width)
            if layout.hasHeightForWidth()
            else bar.sizeHint().height()
        )
        height = max(height, bar.minimumSizeHint().height())
        bar.resize(width, height)
        bar.move(
            area.mapTo(
                self, QPoint((area.width() - width) // 2, area.height() - height - 12)
            )
        )
        bar.raise_()
        overlay = getattr(self, "status_overlay", None)
        if overlay is not None:
            overlay._place()  # Its notes go above the pill.

    def _keep_find_box_off_match(self, page, text, case, active, total):
        """As Chrome's find box does, move out of the way of the match you
        are on when it is under the box (to the left of the page), and back
        to the top right once it is not. The engine does not say where its
        match is: Steed finds the same words in the page's text, and moves
        only when it counts as many matches as the engine."""
        bar = self.find_bar
        if not bar.floating or bar.isHidden() or sip.isdeleted(page):
            return
        view = webengine.view_for(page)
        if view is None:
            return
        script = (
            "((query, sensitive, which) => {"
            " const fold = s => sensitive ? s : s.toLocaleLowerCase();"
            " const needle = fold(query), rects = [];"
            " const walker = document.createTreeWalker(document.body || document,"
            "  NodeFilter.SHOW_TEXT, {acceptNode: n => n.parentElement"
            "  && n.parentElement.closest('script, style, noscript, template')"
            "  ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});"
            " const range = document.createRange();"
            " for (let node; (node = walker.nextNode());) {"
            "  const text = fold(node.data);"
            "  for (let at = text.indexOf(needle); at >= 0 && needle;"
            "   at = text.indexOf(needle, at + needle.length)) {"
            "   range.setStart(node, at); range.setEnd(node, at + query.length);"
            "   const box = range.getBoundingClientRect();"
            "   if (box.width || box.height)"
            "    rects.push([box.left, box.top, box.right, box.bottom]); } }"
            " return JSON.stringify({count: rects.length, rect: rects[which - 1]"
            "  || null}); })"
            f"({json.dumps(text)}, {json.dumps(bool(case))}, {int(active)})"
        )

        def placed(raw):
            if self._closing or sip.isdeleted(view) or bar.isHidden():
                return
            try:
                found = json.loads(raw) if isinstance(raw, str) else {}
            except ValueError:
                return
            rect = found.get("rect")
            if found.get("count") != total or not isinstance(rect, list):
                return
            zoom = view.zoomFactor()
            left, top = (
                view.mapTo(self, QPoint(0, 0)).x(),
                view.mapTo(self, QPoint(0, 0)).y(),
            )
            match = QRect(
                QPoint(int(left + rect[0] * zoom), int(top + rect[1] * zoom)),
                QPoint(int(left + rect[2] * zoom), int(top + rect[3] * zoom)),
            ).adjusted(-6, -6, 6, 6)
            # Where the box would be at the top right.
            self._find_box_left = False
            self._place_find_box()
            if bar.geometry().intersects(match):
                self._find_box_left = True
                self._place_find_box()

        webengine.run_script(page, script, placed, world=webengine.STEED_WORLD)

    def _open_find(self):
        if not self._closing and self.tabs:
            self._find_box_left = False
            self.find_bar.set_page(
                self._visible_page(self.tabs[self.current_tab_index])
            )
            self.find_bar.open_find()

    def event(self, event):
        if event.type() in DESKTOP_LOOK_EVENTS and hasattr(self, "_desktop_contrast"):
            # Settings → View → Contrast: Follow the desktop (its high
            # contrast turned on or off while Steed runs; looked at again
            # when you come back to the window too).
            QTimer.singleShot(0, self._desktop_contrast_changed)
        if event.type() == QEvent.Type.WindowActivate and hasattr(
            self, "profile_manager"
        ):
            manager = self.profile_manager
            if not manager._closed:
                manager.registry.last_active_owner = manager
                manager.active_at = monotonic()
        if event.type() in (
            QEvent.Type.WindowActivate,
            QEvent.Type.WindowDeactivate,
            QEvent.Type.Move,
            QEvent.Type.Resize,
        ) and hasattr(self, "permission_bubbles"):
            # A website's bubble stays with its window: under the address bar,
            # and out of sight while you use another window.
            self.permission_bubbles.update()
        if event.type() in (
            QEvent.Type.Move,
            QEvent.Type.Resize,
            QEvent.Type.WindowStateChange,
        ):
            self._frame_changed()
        return super().event(event)

    def _dock_edge_mouse(self, event):
        """A press on the dock host itself, not on the pages or a panel, is
        on a panel's edge (the dock host's separator), held to drag it; let
        go, a dragged sidebar's width is remembered (_sidebar_dragged)."""
        if event.type() == QEvent.Type.MouseButtonPress:
            self._edge_held = (
                event.button() == Qt.MouseButton.LeftButton
                and self.dock_host.childAt(event.position().toPoint()) is None
            )
        elif getattr(self, "_edge_held", False):
            self._edge_held = False
            QTimer.singleShot(0, self._sidebar_dragged)

    def focus_leaving(self, view, next):
        """The keyboard leaves a page with Tab or Shift+Tab (webengine.View):
        Tab past the last control of the page in front, or Shift+Tab past the
        agent sidebar's first, lands on the sidebar's grip, between the two
        (the window's own order went from one straight to the other).
        Anywhere else the grip is not on the way. None when there is no grip
        to mind (the window's Tab order applies)."""
        sidebar = getattr(self, "agent_sidebar", None)
        grip = getattr(sidebar, "grip", None)
        if (
            self._closing
            or grip is None
            or sip.isdeleted(grip)
            or not grip.isVisible()
            or sip.isdeleted(view)
        ):
            return None
        if view is sidebar.surface.view and not next:
            grip.setFocus(Qt.FocusReason.BacktabFocusReason)
            return True
        if next and self.tab_container.isAncestorOf(view) and view.isVisible():
            grip.setFocus(Qt.FocusReason.TabFocusReason)
            return True
        # On past it otherwise: Tab past the sidebar's last control, Shift+
        # Tab past the page's first (the grip may follow either in Qt's own
        # order, and went back and forth with them).
        grip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        try:
            return view.default_focus_step(next)
        finally:
            grip.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def page_view_in_front(self):
        """The view of the page in front (a website, or Steed's page in its
        tab), for the keyboard; None without one."""
        if self._closing or not self.tabs:
            return None
        tab = self.tabs[self.current_tab_index]
        if tab.workspace_name:
            surface = getattr(tab.workspace_controller, "surface", None)
        else:
            panel = tab.native_panel or tab.reader_panel
            surface = getattr(panel, "surface", None)
        view = getattr(surface, "view", None)
        return view if view is not None and view.isVisible() else tab

    def _sidebar_dragged(self):
        """The agent sidebar's edge (or a chatbot website's beside it) was
        dragged: its width is remembered."""
        preferences = getattr(self, "layout_preferences", None)
        if self._closing or preferences is None:
            return
        for dock in (
            getattr(self, "agent_sidebar", None),
            getattr(self, "web_chat_dock", None),
        ):
            if (
                dock is not None
                and not sip.isdeleted(dock)
                and dock.isVisible()
                and not dock.isFloating()
                and self.dockWidgetArea(dock)
                in (
                    Qt.DockWidgetArea.LeftDockWidgetArea,
                    Qt.DockWidgetArea.RightDockWidgetArea,
                )
                and dock.width() != preferences.sidebar_width
            ):
                self.remember_sidebar_width(dock.width())
                return

    def remember_sidebar_width(self, width):
        """The width you gave the agent sidebar, kept in the layout (Style →
        Layout's sidebar width, 300 to 800 px): every window opens it so wide,
        now and after a restart, as Chrome keeps its side panel's. Saved
        without laying the windows out again; each takes it the next time it
        docks the sidebar."""
        from browser.look.layout_preferences import (
            clean_width,
            preferences_from_config,
            save_preferences,
        )

        width = clean_width(int(width))
        saved = preferences_from_config(self.config)
        if saved.sidebar_width != width:
            saved.set_sidebar(saved.sidebar_side, width)
            save_preferences(self.config, saved)
        for owner in self.profile_manager.registry.owners:
            window = owner.parent()
            preferences = getattr(window, "layout_preferences", None)
            if preferences is not None and preferences.sidebar_width != width:
                preferences.set_sidebar(preferences.sidebar_side, width)

    def _frame_changed(self):
        """Moved, resized or maximized: saved with its tabs (a moment later,
        once), so it comes back there even after a crash."""
        if (
            getattr(self, "_tab_save_pending", None) is not False
            or self.tab_manager is None
            or self._closing
        ):
            return
        frame = self._current_frame()
        if frame is not None and frame != self.tab_manager.frame():
            self._schedule_tab_save()

    def _show_agent_access(self, _on=None):
        """Local agent access's menu item says what choosing it does: Enable
        local agent access while it is off, Turn off local agent access while
        it is on (round 18, ai: it said Enable while on, and turned it off;
        the palette showed no tick)."""
        from browser.menus import commands

        on = self.profile_manager.registry.outside_agent_access
        self.agent_access_action.setText(
            tr("Turn off local agent access")
            if on
            else commands.text("enable_local_agent_access")
        )

    def _set_agent_access(self, enabled):
        try:
            self.profile_manager.registry.set_agent_access(enabled)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            from browser.agents.tasks.task_store import plain_failure

            self._show_agent_access()
            QMessageBox.warning(
                self,
                "Agent access",
                plain_failure(error, "Local agent access could not be started."),
            )
            return
        self.status_bar.showMessage(
            "Local agent access enabled; tasks still require approval."
            if enabled
            # The sidebar's chats are Steed's own: they keep going. Short
            # enough to be read whole in the note over the page (round 18
            # check: "…Chats in the agent sidebar keep g…").
            else "Local agent access off: outside agents stopped, sidebar chats go on.",
            8000,
        )

    def _open_tasks(self):
        return self._open_management("tasks")

    def _open_app_connections(self):
        return self._open_management("connections")

    def _focus_page(self):
        if not self._closing and self.tabs:
            self._focus_tab_content(self.tabs[self.current_tab_index])

    def _focus_clicked_tab(self, index):
        """A tab clicked with the mouse: the keyboard goes to its page, as in
        other browsers (choosing a tab from the keyboard keeps it in the
        strip). After the click has been handled, once the tab is shown."""
        if not 0 <= index < len(self.tabs):
            return
        tab = self.tabs[index]
        QTimer.singleShot(
            0,
            lambda: (
                not self._closing
                and tab in self.tabs
                and tab is self.tabs[self.current_tab_index]
                and self._focus_tab_content(tab)
            ),
        )

    def _focus_tab_content(self, tab, field=False):
        """Give the keyboard to what the tab shows: Steed's page (with field,
        on the field it opens on, such as History's search box), a reader or
        agents panel, or the website."""
        if self._closing or tab not in self.tabs:
            return
        if tab.workspace_name:
            surface = tab.workspace_controller.surface
        else:
            panel = tab.native_panel or tab.reader_panel
            surface = getattr(panel, "surface", None)
        if hasattr(surface, "focus_content"):
            surface.focus_content(field)
        else:
            tab.setFocus()

    def _zoom(self, direction=0):
        from browser.tabs.tab_map import focus_in

        if direction < 0 and not self._closing and focus_in(self.tab_bar):
            # Ctrl+− on the tab strip zooms out to the tab map.
            self.show_tab_map()
            return
        if not self._closing and self.tabs:
            tab = self.tabs[self.current_tab_index]
            tab.zoom_offer = None  # Your own zoom answers the offer.
            factor = self.navigation.zoom(self._visible_page(tab), direction)
            host = site_key(tab.url())
            if host and not tab.workspace_name:
                if direction == 0 and getattr(tab, "auto_zoomed", None):
                    # Resetting an automatic zoom turns it off for the site.
                    self._site_settings().set(host, "auto_zoom", "block")
                tab.auto_zoomed = None
                # Remembered for the site, as other browsers do.
                self._site_settings().set(host, "zoom", factor)
            self._update_zoom()

    def _site_settings(self):
        return self.profile_manager.registry.site_settings(
            self.profile_manager.current_profile_name,
            self.profile_manager.current_profile,
        )

    def _apply_site_settings(self, page, url):
        """JavaScript, autoplay and pop-ups for the site a page is going to."""
        if self._closing or sip.isdeleted(page):
            return
        host = site_key(url)
        values = self._site_settings().get(host)
        webengine.set_options(
            page.settings(),
            javascript=values["javascript"] == "allow",
            media_needs_gesture=values["autoplay"] == "block",
            # Off, Chromium's pop-up blocker stops windows opened without a click.
            scripts_open_windows=values["popups"] == "allow",
        )
        page.site_host = host

    def _apply_site_zoom(self, tab):
        """Each site keeps its zoom; a tab moving to another site takes that one."""
        host = site_key(tab.url())
        if host is None or tab.workspace_name or getattr(tab, "zoom_host", "") == host:
            return
        tab.zoom_host = host
        tab.auto_zoomed = tab.zoom_offer = None
        tab.setZoomFactor(self._site_settings().get(host)["zoom"])
        if self.tabs and tab is self.tabs[self.current_tab_index]:
            self._update_zoom()

    def _check_readable(self, tab):
        """Whether the page reads as an article (Reader View's button shows
        in the address bar), as Firefox decides it."""
        from browser.reading.reader_view import READERABLE

        if (
            self._closing
            or sip.isdeleted(tab)
            or tab not in self.tabs
            or tab.workspace_name
            or tab.url().scheme() not in ("http", "https")
        ):
            return
        url = tab.url()

        def found(result):
            if self._closing or sip.isdeleted(tab) or tab not in self.tabs:
                return
            if tab.url() != url:
                return
            tab.readable, tab.readable_url = result is True, url
            if tab is self._current_browser_tab():
                self._update_reader_button()

        webengine.run_script(tab.page(), READERABLE, found, world=webengine.STEED_WORLD)

    def _update_reader_button(self):
        """Reader View's button for the current tab: shown on a readable page,
        lit while the page is open in Reader View."""
        tab = self._current_browser_tab()
        if self._closing or tab is None:
            return
        steed = tab.workspace_name or getattr(tab, "agent_panel", False)
        self.address_bar.set_reader(
            not steed and getattr(tab, "readable", False),
            not steed and tab.reader_panel is not None,
        )

    def _toggle_reader(self):
        """Show the current page's article in reader view, or leave it (F9)."""
        from browser.reading.reader_engines import extract_script
        from browser.reading.reader_view import ReaderPanel, article

        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        if tab.reader_panel is not None:
            tab.reader_panel.close_reader()
            return
        url = tab.url()
        if tab.workspace_name or url.scheme() not in ("http", "https", "file"):
            self.status_bar.showMessage("Reader view works on web pages.", 4000)
            return

        def extracted(raw):
            if (
                self._closing
                or sip.isdeleted(tab)
                or tab not in self.tabs
                or tab.url() != url
                or tab.reader_panel is not None
            ):
                return
            content = article(raw)
            if content is None:
                self.status_bar.showMessage(
                    "Reader view found no article on this page.", 5000
                )
                return
            panel = ReaderPanel(self, tab, content, url)
            tab.reader_panel = panel
            self._update_reader_button()
            # A link left focused (Find's Escape does that) loses its focus:
            # the page gets the keyboard back when reader view closes, and a
            # site's preview of a focused link (Wikipedia's) opened then and
            # stayed (power review, round 9).
            webengine.run_script(
                tab.page(),
                "(a => a && a.matches && a.matches('a, area, [role=link]')"
                " && a.blur())(document.activeElement)",
                world=webengine.STEED_WORLD,
            )

            def closed():
                if not sip.isdeleted(tab):
                    tab.reader_panel = None
                    if tab in self.tabs and tab is self.tabs[self.current_tab_index]:
                        tab.setFocus()
                    self._update_reader_button()

            panel.closed.connect(closed)
            panel.surface.setFocus()

        webengine.run_script(
            tab.page(),
            extract_script(self.config),
            extracted,
            world=webengine.STEED_WORLD,
        )

    def _local_download_actions(self, menu, page, request):
        """Save Link/Image/Media As on a local page, started by Steed instead.

        The engine refuses downloads that a local (steed: or file:) page starts.
        """
        for name, target in (
            ("download_link", request.linkUrl()),
            ("download_image", request.mediaUrl()),
            ("download_media", request.mediaUrl()),
        ):
            action = webengine.menu_action(page, name)
            if action not in menu.actions():
                continue
            replacement = QAction(action.text(), menu)
            url = QUrl(target)
            replacement.triggered.connect(
                lambda _=False, url=url: self._download_url(url)
            )
            menu.insertAction(action, replacement)
            menu.removeAction(action)

    def _download_url(self, url):
        """Download a web address in this window's profile; asks where to save."""
        if self._closing or url.scheme() not in ("http", "https", "data"):
            return False
        self._blank_download_page().download(url)
        return True

    def _show_tab_preview(self, index, point):
        """The hover card: title, site and state, with a snapshot of background
        tabs when previews are on."""
        if self._closing or not 0 <= index < len(self.tabs):
            return
        from browser.tabs.tab_preview import TabPreview

        tab = self.tabs[index]
        notes = []
        state = tab.lifecycle() if tab.page() is not None else None
        # Which setting did it, and how to keep a tab running.
        if state == webengine.FROZEN:
            notes.append(
                "Frozen by Memory & performance; resumes when selected. "
                "Right-click: Keep this tab loaded"
            )
        elif state == webengine.UNLOADED:
            notes.append(
                "Unloaded by Memory & performance; reloads when selected. "
                "Right-click: Keep this tab loaded"
            )
        if getattr(tab, "keep_loaded", False):
            notes.append("Kept loaded")
        if getattr(tab, "pinned", False):
            notes.append("Pinned")
        from browser.profiles import container_tabs

        found = container_tabs.container_of(self, tab)
        if found is not None:
            notes.insert(0, f"In the {found['name']} container")
        snapshot = self.config.get("tab_previews", True) and not tab.workspace_name
        live = None
        if snapshot and index == self.current_tab_index:
            from browser.tabs.tab_preview import snapshot as take

            live = take(tab)  # The tab you are on, as it is now.
        if getattr(self, "tab_preview", None) is None:
            self.tab_preview = TabPreview(self)
        self.tab_preview.apply_style(self.address_bar.colors)
        self.tab_preview.show_for(
            tab,
            point,
            notes=notes,
            snapshot=snapshot,
            fixed_width=self.config.get("tab_card_fixed_width", True),
            live=live,
        )

    def _refresh_preview(self, tab):
        if not self._closing and tab in self.tabs and tab.isVisible():
            from browser.tabs.tab_preview import snapshot

            tab.preview = snapshot(tab) or getattr(tab, "preview", None)

    def _hide_tab_preview(self):
        preview = getattr(self, "tab_preview", None)
        if preview is not None and not sip.isdeleted(preview):
            preview.hide()

    def _reading_list(self):
        from browser.bookmarks.reading_list import ReadingList

        return ReadingList(self.tab_manager.profile_dir if self.tab_manager else Path())

    def save_to_reading_list(self, tab=None):
        """Keep a page to read later, with its article text when there is one."""
        from browser.reading.reader_engines import extract_script
        from browser.reading.reader_view import article

        tab = tab or (self.tabs[self.current_tab_index] if self.tabs else None)
        if (
            tab is None
            or tab.workspace_name
            or tab.url().scheme() not in ("http", "https")
        ):
            self.status_bar.showMessage("Only web pages can be saved for later.", 4000)
            return
        store = self._reading_list()
        if store.private:
            self.status_bar.showMessage(
                f"{self._private_windows()} keep no reading list.", 4000
            )
            return
        url, title = tab.url().toString(), tab.title()

        def extracted(raw):
            content = article(raw)
            try:
                store.add(url, title, content)
            except ValueError as error:
                self.status_bar.showMessage(str(error), 5000)
                return
            note = " (readable offline)" if content else ""
            self.status_bar.showMessage(f"Saved to reading list{note}", 5000)

        webengine.run_script(
            tab.page(),
            extract_script(self.config),
            extracted,
            world=webengine.STEED_WORLD,
        )

    def _open_reading_list(self):
        from browser.bookmarks.reading_list_dialog import ReadingListDialog

        if self._reading_list().private:
            QMessageBox.information(
                self, "Reading list", f"{self._private_windows()} keep no reading list."
            )
            return None
        dialog = ReadingListDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def read_offline(self, entry):
        """Show a saved article in reader view, without loading the page."""
        from browser.reading.reader_view import ReaderPanel

        tab = self._new_tab(url="about:blank", title=entry["title"], return_tab=True)
        if tab is None:
            return None
        panel = ReaderPanel(
            self, tab, entry["article"], QUrl("about:blank"), notes_url=entry["url"]
        )
        tab.reader_panel = panel

        def closed():
            if not sip.isdeleted(tab):
                tab.reader_panel = None

        panel.closed.connect(closed)
        return panel

    def translate_page(self):
        """Translate the current page, or show it in its own language again."""
        from browser.reading import page_translation

        if self._closing or not self.tabs:
            return None
        tab = self.tabs[self.current_tab_index]
        if tab.workspace_name or tab.url().scheme() not in ("http", "https", "file"):
            self.status_bar.showMessage("Translation works on web pages.", 4000)
            return None
        if getattr(tab, "translated", False):
            page_translation.restore(tab.page())
            tab.translated = False
            self.status_bar.showMessage("Showing the original text.", 4000)
            return None
        language = page_translation.target_language(self.config)
        service = str(self.config.get("translate_service", "") or "").strip()
        if not service:
            if tab.url().scheme() == "file":
                self.status_bar.showMessage(
                    "Set a translation service in Settings to translate local files.",
                    6000,
                )
                return None
            reply = QMessageBox.question(
                self,
                "Translate page",
                "No translation service is set (Settings → Translation). Open this "
                "page in Google Translate instead? That sends Google the page's "
                "address; Google loads the page itself, without your sign-ins.",
            )
            if reply == QMessageBox.StandardButton.Yes:
                url = page_translation.google_proxy_url(tab.url(), language)
                return self._new_tab(url=url.toString(), return_tab=True)
            return None
        job = page_translation.PageTranslation(tab.page(), service, language, self)
        url = tab.url()

        def progress(done, total):
            if tab in self.tabs and tab.url() == url:
                tab.translated = True
                self.status_bar.showMessage(
                    f"Translating… {round(done * 100 / total)}%"
                )

        job.progress.connect(progress)
        job.finished.connect(
            lambda: self.status_bar.showMessage(
                "Translated. View → Translate page shows the original.", 6000
            )
        )
        job.failed.connect(lambda text: self.status_bar.showMessage(text, 6000))
        job.finished.connect(job.deleteLater)
        job.failed.connect(lambda _: job.deleteLater())
        self.status_bar.showMessage("Translating…")
        job.start()
        self.translation_job = job
        return job

    def take_screenshot(self, whole_page=False, copy=False, path=None):
        """Save the current tab as PNG, or copy it; the whole page or what shows."""
        from browser.page_tools import page_screenshot

        if self._closing or not self.tabs:
            return None
        tab = self.tabs[self.current_tab_index]

        def deliver(image, cut=False):
            if image.isNull():
                self.status_bar.showMessage("Nothing to capture.", 4000)
                return
            note = " (cut at 16,384 pixels)" if cut else ""
            if copy == "edit":
                from browser.page_tools.screenshot_editor import ScreenshotEditor

                editor = ScreenshotEditor(image, self)
                editor.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
                editor.copied.connect(
                    lambda edited: (
                        QApplication.clipboard().setImage(edited),
                        self.status_bar.showMessage("Screenshot copied", 5000),
                    )
                )
                editor.saved.connect(lambda edited: save(edited, note))
                self.screenshot_editor = editor
                editor.show()
                return
            if copy:
                QApplication.clipboard().setImage(image)
                self.status_bar.showMessage(f"Screenshot copied{note}", 5000)
                return
            save(image, note)

        def save(image, note=""):
            target = path or self._screenshot_path(tab)
            if target and image.save(str(target), "PNG"):
                self.status_bar.showMessage(f"Saved {Path(target).name}{note}", 6000)
            elif target:
                QMessageBox.warning(self, "Screenshot", "The file could not be saved.")

        if (
            not whole_page
            or tab.workspace_name
            or tab.url().scheme()
            not in (
                "http",
                "https",
                "file",
            )
        ):
            deliver(page_screenshot.visible_area(tab))
            return None
        capture = page_screenshot.FullPageCapture(tab.page(), self)
        capture.finished.connect(lambda image, cut: deliver(image, cut))
        capture.failed.connect(lambda text: self.status_bar.showMessage(text, 6000))
        capture.finished.connect(lambda *_: capture.deleteLater())
        capture.failed.connect(lambda *_: capture.deleteLater())
        self.status_bar.showMessage("Capturing the page…")
        capture.start()
        self.screenshot_capture = capture
        return capture

    def _screenshot_path(self, tab):
        import re
        from datetime import datetime

        from PyQt6.QtCore import QStandardPaths
        from PyQt6.QtWidgets import QFileDialog

        folder = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.PicturesLocation
        ) or str(Path.home())
        title = re.sub(r"[^\w .-]+", "", tab.title() or "Page").strip()[:60] or "Page"
        name = f"{title} {datetime.now():%Y-%m-%d %H.%M.%S}.png"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save screenshot", str(Path(folder) / name), "PNG images (*.png)"
        )
        return path

    def _media_changed(self):
        """The toolbar's media button follows the controlled tab."""
        media = media_controls.controller()
        if self._closing:
            return
        if media.window is not self or not media.alive():
            self.address_bar.hide_media()
            return
        name = media.title or media.tab.title() or "Media"
        # Paused a while (or in a tab behind this one): only its play icon,
        # as Chrome's media button; a "Paused" pill stayed for a video
        # stopped long before (everyday review, round 12).
        quiet = False
        if not media.playing:
            from time import monotonic

            current = self.tabs[self.current_tab_index] if self.tabs else None
            paused = monotonic() - (media.paused_since or monotonic())
            quiet = media.tab is not current or paused >= MEDIA_PAUSED_QUIET
            timer = getattr(self, "_media_quiet_timer", None)
            if not quiet and timer is not None:
                timer.start(max(1, round((MEDIA_PAUSED_QUIET - paused) * 1000)))
        # Where it plays too: "Paused: Lofi hip hop radio · youtube.com".
        site = media.tab.url().host().removeprefix("www.")
        self.address_bar.show_media(
            name,
            f"{'Playing' if media.playing else 'Paused'}: {name}"
            + (f" · {site}" if site else "")
            + "\nClick for media controls (play, mute, mini player)",
            media.playing,
            quiet=quiet,
        )

    def _show_media_menu(self):
        from PyQt6.QtWidgets import QMenu

        media = media_controls.controller()
        if not media.alive() or media.window is not self:
            return
        tab = media.tab
        menu = QMenu(self)
        menu.addAction("Pause" if media.playing else "Play", media.toggle)
        muted = tab.page().isAudioMuted()
        menu.addAction(
            "Unmute tab" if muted else "Mute tab",
            lambda: self._toggle_tab_mute(self.tabs.index(tab)),
        )
        menu.addAction("Go to tab", media.show)
        mini = getattr(tab, "mini_player", None)
        if mini is None:
            menu.addAction("Open mini player", lambda: self.open_mini_player(tab))
        else:
            menu.addAction("Close mini player", mini.close)
        self.media_menu = menu
        button = self.address_bar.media_btn
        # Steed's menu, as every other (a Qt menu here was a second style).
        self._show_html_menu(
            menu,
            button.mapToGlobal(button.rect().bottomLeft()),
            context=True,
            trigger=button,
        )

    def open_mini_player(self, tab=None):
        """Float a tab's video in a small window that stays on top."""
        media = media_controls.controller()
        tab = tab or (media.tab if media.alive() else None)
        if tab is None or tab not in self.tabs or tab.workspace_name:
            self.status_bar.showMessage("Play a video first.", 4000)
            return None
        if getattr(tab, "mini_player", None) is not None:
            return tab.mini_player
        # The tab you are on stays so (its place says the video plays in the
        # Mini Player); the player opens once it knows where the video is.
        player = media_controls.MiniPlayer(self, tab)
        player.start()
        return player

    def _open_import(self):
        from browser.bookmarks.import_dialog import ImportDialog

        if self.profile_manager.is_private():
            QMessageBox.information(
                self, "Import", "Switch to a regular profile to import into it."
            )
            return None
        dialog = ImportDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def import_bookmarks_file(self, path=None):
        """Bookmarks from a file (a browser's HTML export, a Chrome-family
        "Bookmarks" file or Firefox's places.sqlite) into this profile, chosen
        with the file chooser unless given; returns a summary, or None."""
        from browser.bookmarks import browser_import
        from browser.bookmarks.bookmark_format import MAX_BOOKMARK_HTML_BYTES

        if self.profile_manager.is_private():
            QMessageBox.information(
                self, "Import", "Switch to a regular profile to import into it."
            )
            return None
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, "Import a bookmarks file", "", browser_import.BOOKMARK_FILES
            )
            if not path:
                return None
        pages = self.profile_manager.registry.start_pages
        profile = self.profile_manager.current_profile_name
        try:
            entries = browser_import.bookmark_file(Path(path))
            if entries is None:
                with Path(path).open("rb") as source:
                    content = source.read(MAX_BOOKMARK_HTML_BYTES + 1)
                result = pages.import_bookmarks(profile, content)
            else:
                result = pages.import_entries(profile, entries)
        except (OSError, ValueError) as error:
            summary = f"Nothing was imported. {str(error).rstrip('.')}."
        else:
            self.bookmarks_imported(result["added"])
            summary = (
                f"Imported {result['added']} bookmarks"
                + (
                    f"; {result['duplicates']} were already here"
                    if result["duplicates"]
                    else ""
                )
                + (f"; skipped {result['skipped']}" if result["skipped"] else "")
                + "."
            )
        self.status_bar.showMessage(summary, 8000)
        return summary

    def import_from_browser(self, source, *, bookmarks=True, history=True, tabs=True):
        """Bring another browser's data into this profile; returns a summary."""
        from uuid import uuid4

        from browser.bookmarks import browser_import
        from browser.tabs.tab_manager import TabGroup

        data = browser_import.read_source(
            source, bookmarks=bookmarks, history=history, tabs=tabs
        )
        profile = self.profile_manager.current_profile_name
        parts = []
        if bookmarks:
            try:
                result = self.profile_manager.registry.start_pages.import_entries(
                    profile, data["bookmarks"]
                )
                self.bookmarks_imported(result["added"])
                parts.append(
                    f"{result['added']} bookmarks added"
                    + (
                        f", {result['duplicates']} already there"
                        if result["duplicates"]
                        else ""
                    )
                )
            except ValueError as error:
                parts.append(str(error))
        if history and self.history is not None:
            # Oldest first, so the newest pages end up most recent here too.
            for entry in reversed(data["history"]):
                self.history.record(entry["url"], entry["title"])
            parts.append(f"{len(data['history'])} history pages")
        if tabs and data["tabs"]:
            name = f"Open tabs from {source['browser']}"
            try:
                self.tab_manager.save_closed_group(
                    TabGroup(uuid4().hex, name), data["tabs"]
                )
                parts.append(
                    f"{len(data['tabs'])} open tabs saved as “{name}” (Tabs → Saved groups)"
                )
            except ValueError as error:
                parts.append(str(error))
        summary = (
            "Imported: " + "; ".join(parts) + "." if parts else "Nothing was chosen."
        )
        self.status_bar.showMessage(summary, 8000)
        return summary

    def _fill_extensions_menu(self, menu=None):
        """Switched-on extensions (popups open), then managing and finding more."""
        from browser.extensions.extensions import STORE, icon_from

        menu = menu or self.extensions_menu
        menu.clear()
        # Steed's menus show each extension's own icon beside its name.
        menu.setProperty("steed_images", True)
        name = self.profile_manager.current_profile_name
        extensions = self.profile_manager.registry.extensions
        if not extensions.available(name):
            placeholder(
                menu,
                tr("No extensions in the private profile")
                if name == PRIVATE_NAME
                else tr("Incognito windows have no extensions"),
            )
            if name == PRIVATE_NAME:
                menu.addAction(
                    tr("Bring in extensions from your profiles…")
                ).triggered.connect(self.open_private_extensions)
            return
        from browser.newtab.start_pages import profile_title

        for entry in extensions.listed(name):
            if not entry["enabled"]:
                continue
            action = yours(menu.addAction(entry["name"]))
            if entry.get("from"):
                # Brought in from another profile: a small note says whose.
                said = fill(tr("from {profile}"), profile=profile_title(entry["from"]))
                action.setProperty("steed_detail", said)
                action.setStatusTip(said)
            details = extensions.details(entry)
            if details is not None:
                action.setIcon(icon_from(details["icon"]))
            if entry["popup"] or entry["action"]:
                # After the menu has closed, or closing it closes the popup too.
                action.triggered.connect(
                    lambda _=False, e=entry: QTimer.singleShot(
                        0, lambda: self.open_extension_popup(e)
                    )
                )
            else:
                action.setEnabled(False)  # It works in pages; no toolbar action.
        clickable = extensions.clickable(name)
        if clickable:
            # Each one's button on the toolbar, or not (as Chrome's pins).
            pins = menu.addMenu(tr("Pin to toolbar"))
            for entry in clickable:
                action = yours(pins.addAction(entry["name"]))
                action.setCheckable(True)
                action.setChecked(entry["pinned"])
                action.toggled.connect(
                    lambda on, e=entry: extensions.set_pinned(name, e["id"], on)
                )
        if not extensions.listed(name):
            # Each profile has its own (one added in Work was missing here).
            empty = placeholder(
                menu,
                fill(
                    tr("No extensions in {profile}: each profile has its own"),
                    profile=profile_title(name),
                ),
            )
            if name == "global":
                # Which profile Global is (it puzzled people: round 11).
                from browser.newtab.start_pages import GLOBAL_EXPLAINED

                empty.setStatusTip(tr(GLOBAL_EXPLAINED))
                empty.setToolTip(empty.statusTip())
            from browser.extensions import extensions_from

            # Your other profiles' extensions, when they have some (it said
            # only "No extensions in Work": round 20's walk).
            if extensions_from.anything_to_bring(self.profile_manager.registry, name):
                menu.addAction(
                    tr("Bring in extensions from your profiles…")
                ).triggered.connect(
                    lambda: QTimer.singleShot(
                        0, lambda: self.open_extensions_from(name)
                    )
                )
        if menu.actions():
            menu.addSeparator()
        if name == PRIVATE_NAME:
            # Nothing is installed here: only what you bring in.
            menu.addAction(
                tr("Bring in extensions from your profiles…")
            ).triggered.connect(self.open_private_extensions)
            menu.addAction(tr("Manage extensions…")).triggered.connect(
                self._open_extensions
            )
            return
        menu.addAction(tr("Manage extensions…")).triggered.connect(
            self._open_extensions
        )
        menu.addAction(tr("Browse Chrome Web Store")).triggered.connect(
            lambda: self._new_tab(url=STORE)
        )
        menu.addAction(tr("Add from Chrome Web Store link…")).triggered.connect(
            self._add_extension_link
        )

    def _show_extensions_menu(self):
        """The puzzle button's menu, in Steed's own menu look as ☰ and the site
        menu are (a plain system menu looked unstyled beside them: power,
        round 11), under the button."""
        from PyQt6.QtWidgets import QMenu

        from browser.surfaces.html_menu import WIDTH

        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.setTitle(tr("Extensions"))
        menu.setProperty("steed_plain", True)  # No "Open in Settings".
        self._fill_extensions_menu(menu)
        self.extensions_popup_menu = menu
        button = self.address_bar.extensions_btn
        corner = button.rect().bottomLeft()
        from browser.surfaces.interface_mode import native

        if (
            not native()
            and button.mapTo(self, button.rect().center()).x() > self.width() // 2
        ):
            # At the toolbar's right end: the menu's right edge on the button's.
            corner = button.rect().bottomRight() - QPoint(WIDTH - 1, 0)
        popup = self._show_html_menu(menu, button.mapToGlobal(corner), trigger=button)
        if popup is not None and popup is not menu:
            # Made for this showing: it goes when the menu closes (unless it
            # went first: closed, it deletes itself).
            popup.finished.connect(lambda _: sip.isdeleted(menu) or menu.deleteLater())

    def _add_extension_link(self):
        from browser.surfaces.prompts import InputDialog

        text, accepted = InputDialog.getText(
            self,
            "Add from Chrome Web Store",
            "Address of the extension's Chrome Web Store page:",
        )
        if accepted and text.strip():
            self.extension_installer.add_store(text)

    def _extensions_changed(self, profile):
        if not self._closing and profile == self.profile_manager.current_profile_name:
            # The private profile's button, once something is brought in.
            self.address_bar.show_extensions(self._extensions_here())
            self._refresh_extension_pins()
            self._refresh_extension_shortcuts()

    def open_private_extensions(self):
        """Bring in extensions from your profiles… for the private profile (Settings → Privacy &
        security → Private windows): your profiles' extensions, a switch
        each. Incognito windows never run any."""
        return self.open_extensions_from(PRIVATE_NAME)

    def open_extensions_from(self, name):
        """Profile name's switches for the extensions of your other
        profiles (browser/extensions/extensions_from.py)."""
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        dialog = ExtensionsFromDialog(self, name)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()
        return dialog

    def _current_browser_tab(self):
        if self.tabs and 0 <= self.current_tab_index < len(self.tabs):
            return self.tabs[self.current_tab_index]
        return None

    def _current_tab_do(self, action):
        """Run a tab menu action (Duplicate, Pin…) on the current tab."""
        tab = self._current_browser_tab()
        if tab is not None and not self._closing:
            action(tab)
        self._sync_tab_commands()

    def _move_tab_to_new_window(self, tab):
        if len(self.tabs) <= 1:
            self.status_bar.showMessage("This is the window's only tab.", 4000)
            return
        self._move_tab(tab)

    def _sync_tab_commands(self):
        """Pin Tab and Mute Tab are ticked when the current tab is."""
        tab = self._current_browser_tab()
        if self._closing or not hasattr(self, "pin_tab_action"):
            return
        self.pin_tab_action.setChecked(bool(tab is not None and tab.pinned))
        self.mute_tab_action.setChecked(
            bool(tab is not None and tab.page().isAudioMuted())
        )

    def _refresh_extension_shortcuts(self):
        """Alt+Shift+1–9 for pinned extensions; extensions' own shortcuts."""
        from PyQt6.QtGui import QShortcut

        for shortcut in getattr(self, "_extension_shortcuts", []):
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._extension_shortcuts = []
        name = self.profile_manager.current_profile_name
        extensions = self.profile_manager.registry.extensions
        if not extensions.available(name):
            return
        taken = {
            action.shortcut().toString()
            for action in self.findChildren(QAction)
            if not action.shortcut().isEmpty()
        }

        def bind(keys, run):
            sequence = QKeySequence(keys)
            if sequence.isEmpty() or sequence.toString() in taken:
                return
            taken.add(sequence.toString())
            shortcut = QShortcut(sequence, self)
            shortcut.activated.connect(run)
            self._extension_shortcuts.append(shortcut)

        for index, entry in enumerate(extensions.pinned(name)[:9], start=1):
            bind(f"Alt+Shift+{index}", lambda e=entry: self._open_pinned(e))
        for entry in extensions.listed(name):
            if not entry["enabled"]:
                continue
            for command, spec in entry["commands"].items():
                keys = spec.get("suggested_key") if isinstance(spec, dict) else None
                if isinstance(keys, dict):
                    keys = keys.get("linux") or keys.get("default")
                if not isinstance(keys, str):
                    continue
                keys = keys.replace("MacCtrl", "Meta").replace("Command", "Ctrl")
                bind(
                    keys,
                    lambda e=entry, c=command: self._extension_command(e, c),
                )

    def _extension_command(self, entry, command):
        if command == "_execute_action":
            self.open_extension_popup(entry)
            return
        self.profile_manager.registry.extensions.bridges.command(
            self.profile_manager.current_profile_name,
            entry["id"],
            command,
            self._current_browser_tab(),
        )

    def _add_extension_menu_items(self, menu, tab, request):
        """Extensions' context menu items for what was right-clicked."""
        from browser.extensions.extension_bridge import matches
        from browser.extensions.extensions import icon_from

        name = self.profile_manager.current_profile_name
        extensions = self.profile_manager.registry.extensions
        if not extensions.available(name) or request is None:
            return
        page_url = tab.url().toString()
        link = request.linkUrl().toString()
        source = request.mediaUrl().toString()
        selection = request.selectedText()
        media = {
            request.MediaType.MediaTypeImage: "image",
            request.MediaType.MediaTypeVideo: "video",
            request.MediaType.MediaTypeAudio: "audio",
        }.get(request.mediaType(), "")
        kinds = {"all"}
        if selection:
            kinds.add("selection")
        if link:
            kinds.add("link")
        if media:
            kinds.add(media)
        if request.isContentEditable():
            kinds.add("editable")
        if kinds == {"all"}:
            kinds.add("page")
        context = {
            "pageUrl": page_url,
            "frameUrl": page_url,
            "editable": request.isContentEditable(),
        }
        if link:
            context["linkUrl"] = link
        if source:
            context["srcUrl"] = source
            context["mediaType"] = media
        if selection:
            context["selectionText"] = selection
        bridges = extensions.bridges

        def shown(item):
            if item.get("visible") is False:
                return False
            contexts = item.get("contexts") or ["page"]
            if not kinds & set(contexts):
                return False
            pages = item.get("documentUrlPatterns")
            if pages and not matches(pages, page_url):
                return False
            targets = item.get("targetUrlPatterns")
            return not (targets and (link or source)) or matches(
                targets, link or source
            )

        added = False
        for entry in extensions.listed(name):
            if not entry["enabled"]:
                continue
            items = [i for i in bridges.menus(name, entry["id"]) if shown(i)]
            if not items:
                continue
            if not added:
                menu.addSeparator()
                added = True
            top = [i for i in items if i.get("parentId") is None]
            target = menu
            if len(top) > 1:
                target = menu.addMenu(entry["name"])
                details = extensions.details(entry)
                if details is not None:
                    target.setIcon(icon_from(details["icon"]))
            self._extension_menu_level(
                target, items, None, entry, context, tab, selection
            )

    def _extension_menu_level(
        self, menu, items, parent, entry, context, tab, selection
    ):
        name = self.profile_manager.current_profile_name
        bridges = self.profile_manager.registry.extensions.bridges
        for item in [i for i in items if i.get("parentId") == parent]:
            if item.get("type") == "separator":
                menu.addSeparator()
                continue
            title = str(item.get("title") or entry["name"]).replace("%s", selection)
            children = [i for i in items if i.get("parentId") == item["id"]]
            if children:
                self._extension_menu_level(
                    menu.addMenu(title),
                    items,
                    item["id"],
                    entry,
                    context,
                    tab,
                    selection,
                )
                continue
            action = menu.addAction(title)
            action.setEnabled(item.get("enabled") is not False)
            if item.get("type") in ("checkbox", "radio"):
                action.setCheckable(True)
                action.setChecked(bool(item.get("checked")))
            action.triggered.connect(
                lambda _=False, i=item: bridges.click(
                    name, entry["id"], i, context, tab
                )
            )

    def _refresh_extension_pins(self):
        from browser.extensions.extension_popup import badged
        from browser.extensions.extensions import icon_from

        extensions = self.profile_manager.registry.extensions
        name = self.profile_manager.current_profile_name
        tab = self._current_browser_tab()
        pins = []
        for index, entry in enumerate(extensions.pinned(name), start=1):
            details = extensions.details(entry) or {}
            badge = extensions.bridges.badge(name, entry["id"], tab)
            title = badge.get("title") or entry["name"]
            if index <= 9:
                title += f" ({shown_keys(f'Alt+Shift+{index}')})"
            pins.append(
                (
                    badged(icon_from(details.get("icon")), badge),
                    title,
                    lambda _=False, e=entry: self._open_pinned(e),
                )
            )
        self.address_bar.set_extension_pins(pins)

    def _open_pinned(self, entry):
        index = [
            e["id"]
            for e in self.profile_manager.registry.extensions.pinned(
                self.profile_manager.current_profile_name
            )
        ].index(entry["id"])
        return self.open_extension_popup(
            entry, anchor=self.address_bar.extension_pins[index]
        )

    def open_extension_popup(self, entry, anchor=None):
        """The extension's popup, or (without one) a click on its button."""
        from browser.extensions.extension_popup import ExtensionPopup

        bridges = self.profile_manager.registry.extensions.bridges
        profile = self.profile_manager.current_profile_name
        bridges.show_tab(profile, entry["id"], self._current_browser_tab())
        if not entry["popup"]:
            bridges.command(
                profile, entry["id"], "_execute_action", self._current_browser_tab()
            )
            return None

        from browser.extensions import container_extensions

        # From a tab in a container that runs its own copy: that copy's popup
        # (its settings and sign-ins), as the container's pages use it.
        engine = container_extensions.engine_for(
            self.profile_manager.registry,
            profile,
            getattr(self._current_browser_tab(), "container", ""),
            entry["id"],
        )
        popup = ExtensionPopup(
            engine or self.profile_manager.current_profile,
            entry["popup"],
            entry["name"],
            self,
        )
        button = anchor or self.address_bar.extensions_btn
        if button.isVisible():
            corner = button.mapToGlobal(button.rect().bottomRight())
        else:
            corner = self.mapToGlobal(self.rect().topRight())
            corner.setY(corner.y() + 60)
        popup.move(corner.x() - popup.width(), corner.y())
        popup.show()
        return popup

    def _open_extensions(self):
        from browser.extensions.extensions_dialog import ExtensionsDialog

        dialog = ExtensionsDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def _fill_synced_tabs_menu(self):
        from browser.settings.synced_tabs import fill_menu

        return fill_menu(self, self.synced_tabs_menu)

    def export_settings(self):
        """Tools → Import and sync → Export settings…"""
        from browser.settings.settings_transfer_dialog import ExportSettingsDialog

        if self.profile_manager.is_private():
            QMessageBox.information(
                self, "Export settings", "Switch to a regular profile to export it."
            )
            return None
        return self._present_dialog(ExportSettingsDialog(self), modal=False)

    def import_settings(self, path=None):
        """Tools → Import and sync → Import settings…: a file's changes to tick."""
        from browser.settings.settings_transfer_dialog import FILTER, open_file

        if self.profile_manager.is_private():
            QMessageBox.information(
                self,
                "Import settings",
                "Switch to a regular profile to import into it.",
            )
            return None
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Import settings", "", FILTER)
            if not path:
                return None
        review = open_file(self, path)
        if isinstance(review, str):
            QMessageBox.warning(self, "Import settings", review)
            return None
        self._present_dialog(review, modal=False)
        return review

    def _open_sync(self):
        from browser.settings.sync_dialog import SyncDialog

        dialog = SyncDialog(self.profile_manager.registry.sync, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def _open_search_keywords(self):
        from browser.navigation.search_keywords_dialog import SearchKeywordsDialog

        dialog = SearchKeywordsDialog(
            self.config,
            self,
            # Settings lists them too, and the address bar uses them.
            on_change=self.profile_manager.registry.settings_changed.emit,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def _download_page(self, profile):
        """A page of an open window in that profile, to start a download from."""
        windows = [self, *self._same_profile_windows()]
        windows += [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow) and w not in windows and not w._closing
        ]
        for window in windows:
            if window.profile_manager.current_profile_name != profile:
                continue
            # A Steed page (New Tab, Welcome) cannot start a second download.
            for tab in window.tabs:
                if tab.url().scheme() in ("http", "https") and not tab.workspace_name:
                    return tab.page()
        for window in windows:
            if window.profile_manager.current_profile_name == profile:
                return window._blank_download_page()
        return None

    def _blank_download_page(self):
        """A hidden blank page of this window's profile, for starting downloads."""
        page = getattr(self, "_retry_page", None)
        profile = self.profile_manager.current_profile
        if page is None or sip.isdeleted(page) or page.profile() is not profile:
            if page is not None and not sip.isdeleted(page):
                sip.delete(page)
            page = webengine.Page(profile, self)
            self._retry_page = page
        return page

    def _downloads_changed(self):
        """Toolbar progress: shown while downloading and briefly afterwards."""
        if self._closing:
            return
        count, fraction = self.download_manager.progress()
        if count:
            self._downloads_recent.stop()
            self._downloads_settle.stop()
            done = f", {round(fraction * 100)}% done" if fraction is not None else ""
            self.address_bar.show_downloads(
                with_keys(
                    f"{count} download{'s' if count > 1 else ''} in progress{done}",
                    self.shortcut_keys.get("downloads", ""),
                ),
                progress=fraction if fraction is not None else -1,
            )
        elif not self._downloads_recent.isActive():
            self.address_bar.hide_downloads()

    def _download_finished(self, key):
        record = self.download_manager.records.get(key)
        if record is None or self._closing:
            return
        self.status_bar.showMessage(f"Downloaded {record.name}", 8000)
        if not self.download_manager.active():
            self.address_bar.show_downloads(
                with_keys(
                    f"Downloaded {record.name} — open Downloads",
                    self.shortcut_keys.get("downloads", ""),
                ),
                done=True,
            )
            self._downloads_recent.start()
            self._downloads_settle.start()

    def _downloads_settled(self):
        """Its tick has been seen: the downloads icon stays on its own."""
        if not self._closing and self._downloads_recent.isActive():
            self.address_bar.show_downloads(self.address_bar.downloads_btn.toolTip())

    def _show_downloads_menu(self):
        """The toolbar's ↓: the latest downloads in a small popover under it,
        as Chrome's (it opened the whole Downloads page: ai review, round
        13), each with how far it has got, a click to open it and Show in
        folder; All Downloads opens the page."""
        from PyQt6.QtWidgets import QMenu

        from browser.surfaces.html_menu import WIDTH
        from browser.surfaces.interface_mode import native

        if self._closing:
            return
        menu = QMenu(self)
        menu.setTitle("Downloads")
        menu.setProperty("steed_titled", True)
        menu.setProperty("steed_plain", True)
        menu.steed_rows = {}
        self.downloads_menu = menu
        self._fill_downloads_menu(menu)

        def refresh():
            if not sip.isdeleted(menu):
                self._fill_downloads_menu(menu)

        self.download_manager.changed.connect(refresh)

        def gone(*_):
            try:
                self.download_manager.changed.disconnect(refresh)
            except TypeError:
                pass
            if not sip.isdeleted(menu):
                menu.deleteLater()

        button = self.address_bar.downloads_btn
        corner = button.rect().bottomLeft()
        if (
            not native()
            and button.mapTo(self, button.rect().center()).x() > self.width() // 2
        ):
            # At the toolbar's right end: the popover's right edge on the button's.
            corner = button.rect().bottomRight() - QPoint(WIDTH - 1, 0)
        popup = self._show_html_menu(menu, button.mapToGlobal(corner), trigger=button)
        if popup is None:
            gone()
        elif popup is menu:
            menu.aboutToHide.connect(gone, Qt.ConnectionType.QueuedConnection)
        else:
            popup.finished.connect(gone)

    # The downloads popover lists this many, newest first.
    DOWNLOADS_SHOWN = 5

    def _fill_downloads_menu(self, menu):
        """The popover's rows, updated in place as downloads go on (the open
        popover shows each change)."""
        from pathlib import Path

        from PyQt6.QtGui import QAction, QDesktopServices

        from browser.downloads.download_dialog import reveal_file, size

        manager = self.download_manager
        engine = self.profile_manager.current_profile
        records = [
            (key, record)
            for key, record in reversed(list(manager.records.items()))
            # An incognito window's downloads are its own to list.
            if manager.shown_in(key, engine)
        ][: self.DOWNLOADS_SHOWN]
        rows = menu.steed_rows
        wanted = [key for key, _ in records] or ["empty"]
        if list(rows) != wanted:
            menu.clear()
            rows.clear()
            for key in wanted:
                rows[key] = QAction(menu)
                menu.addAction(rows[key])
            menu.addSeparator()
            every = QAction("All downloads", menu)
            every.setProperty("steed_icon", "download")
            keys = self._keyed_actions["downloads"].shortcut()
            every.setShortcut(keys)
            every.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            every.triggered.connect(lambda: self._open_management("downloads"))
            menu.addAction(every)
        if not records:
            empty = rows["empty"]
            empty.setText("No downloads yet")
            empty.setProperty("steed_header", True)
            empty.setProperty("steed_icon", "download")
            from browser.downloads.download_manager import download_folder

            empty.setProperty("steed_detail", f"Files go to {download_folder()}")
            empty.setEnabled(False)
            return
        for key, record in records:
            action = rows[key]
            share = None
            state = record.state
            running = key in manager.active()
            done = state == "DownloadCompleted"
            there = done and Path(record.path).exists()
            amount = (
                f"{size(record.received)} of {size(record.total)}"
                if record.total > 0
                else f"{size(record.received)} (size unknown)"
            )
            if running:
                share = record.received / record.total if record.total > 0 else -1
                detail = ("Paused · " if record.paused else "") + (
                    f"{round(share * 100)}% · {amount}" if share >= 0 else amount
                )
            elif done:
                detail = size(record.total or record.received) + (
                    "" if there else " · moved or deleted"
                )
            elif state == "DownloadCancelled":
                detail = "Cancelled"
            else:
                detail = "Failed" + (f": {record.error}" if record.error else "")
            action.setText(record.name)
            action.setProperty("steed_icon", "file")
            action.setProperty("steed_detail", detail)
            action.setProperty("steed_progress", share)
            action.setStatusTip(record.path if done else "")

            def reveal(path=record.path):
                reveal_file(path)

            def control(what, key=key):
                return lambda: manager.control(key, what)

            buttons = []
            if running:
                buttons.append(
                    ("play", "Resume", control("resume"), True)
                    if record.paused
                    else ("pause", "Pause", control("pause"), True)
                )
                buttons.append(("close", "Cancel", control("cancel"), True))
            elif there:
                buttons.append(("folder", "Show in folder", reveal, False))
            action.setProperty("steed_buttons", buttons)
            # A click opens the file once it is there; until then, the page.
            try:
                action.triggered.disconnect()
            except TypeError:
                pass
            if there:
                url = manager.file_url(record)
                action.triggered.connect(
                    lambda _=False, url=url: QDesktopServices.openUrl(url)
                )
            else:
                action.triggered.connect(lambda: self._open_management("downloads"))

    def _show_site_menu(self):
        """The site icon's menu: this site's zoom, JavaScript, autoplay, pop-ups."""
        from PyQt6.QtWidgets import QMenu

        from browser.profiles import site_settings

        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        host = site_key(tab.url())
        if host is None or tab.workspace_name:
            return
        store = self._site_settings()
        values = store.get(host)
        menu = QMenu(self)
        secure = tab.url().scheme() == "https"
        name = tab.url().host() or host
        menu.setTitle(name)
        menu.setProperty("steed_plain", True)
        # First: whether anyone can listen in, then how this page is
        # protected (as Firefox's shield says it): a header block of status
        # lines with their icons, at full strength (as greyed-out rows they
        # read as disabled: design review), then the switches.
        heading = menu.addAction(
            "Connection is secure" if secure else "Connection is not secure"
        )
        heading.setEnabled(False)
        heading.setProperty("steed_header", True)
        heading.setProperty("steed_icon", "lock" if secure else "unlocked")
        heading.setProperty("steed_tone", "good" if secure else "warn")
        blocker = self.adblock
        for line in self._protection_lines(tab):
            status = menu.addAction(line)
            status.setEnabled(False)
            status.setProperty("steed_header", True)
            status.setProperty("steed_icon", "shield")
            if line[:1].isdigit() or line.startswith("Fingerprinting"):
                status.setProperty("steed_tone", "good")
        menu.addSeparator()
        if secure:
            menu.addAction("Certificate…").triggered.connect(
                lambda: self._show_certificate(name, tab.url().port(443))
            )
        # The protection's switch: ad blocking on this site, on or off (the
        # page loads again).
        if blocker.applies_now():
            here = menu.addAction("Block ads and trackers here")
            here.setCheckable(True)
            here.setChecked(not blocker.host_excluded(tab.url().host().lower()))
            here.setStatusTip(
                "Off: nothing is blocked on this site's pages, for a site that "
                "doesn't work with blocking. The page loads again."
            )
            here.toggled.connect(lambda on: self._set_site_adblock(tab, on))
        menu.addSeparator()
        for key, label in site_settings.LABELS.items():
            text = (
                label
                if label.startswith("JavaScript")
                else label[:1].lower() + label[1:]
            )
            action = menu.addAction(f"Allow {text}")
            action.setCheckable(True)
            action.setChecked(values[key] == "allow")
            action.toggled.connect(
                lambda allowed, key=key: self._set_site_setting(
                    tab, host, key, "allow" if allowed else "block"
                )
            )
        # Embedded sign-ins, videos and comments that need their cookies.
        cookies = menu.addAction("Allow third-party cookies")
        cookies.setCheckable(True)
        if self.config.get("block_third_party_cookies", False):
            cookies.setChecked(values["third_party_cookies"] == "allow")
            cookies.setStatusTip(
                "Let other sites' content in this site's pages, such as a "
                "sign-in or video, keep its cookies"
            )
            cookies.toggled.connect(
                lambda allowed: self._set_site_setting(
                    tab, host, "third_party_cookies", "allow" if allowed else "block"
                )
            )
        else:
            cookies.setChecked(True)
            cookies.setEnabled(False)
            cookies.setStatusTip(
                "Allowed on every site: Block third-party cookies is off in "
                "Settings → Privacy & security"
            )
        if (
            self.config.get("block_third_party_cookies", False)
            and (values["storage_access"])
        ):
            # Sites you let use their cookies here when they asked (Storage
            # Access): one item each, by its name alone (a long one fits), to
            # take it back.
            frames = menu.addMenu(tr("Frames allowed their cookies"))
            for embedded in values["storage_access"]:
                granted = frames.addAction(embedded)
                granted.setProperty("steed_user_text", True)
                granted.setCheckable(True)
                granted.setChecked(True)
                granted.setStatusTip(
                    fill(
                        tr(
                            "{site}'s frames may use its cookies here: you allowed "
                            "it when it asked. Uncheck to take it back"
                        ),
                        site=embedded,
                    )
                )
                granted.toggled.connect(
                    lambda on, embedded=embedded: self._set_storage_access(
                        tab, host, embedded, on
                    )
                )
        zoom = round(values["zoom"] * 100)
        reset = menu.addAction(f"Reset zoom ({zoom}%)")
        reset.setEnabled(zoom != 100)
        reset.triggered.connect(lambda: store.set(host, "zoom", 1.0))
        menu.addSeparator()
        rules = menu.addMenu("Always open in profile")
        chosen = self.site_profile(host)
        for name_ in [None, *[p for p in self.profile_manager.list_profiles()]]:
            action = rules.addAction(name_ or "No rule")
            action.setCheckable(True)
            action.setChecked(chosen == name_)
            action.triggered.connect(
                lambda _=False, name_=name_: self.set_site_profile(host, name_)
            )
        from browser.profiles import container_tabs

        container_tabs.add_site_rules(self, menu, host)
        if not self.profile_manager.is_private():
            self._add_agent_site_menu(menu, tab.url().host() or host)
        # Short enough for the menu's width (the longer name was cut off).
        forget = menu.addAction("Forget site when tabs close")
        forget.setStatusTip(
            "Delete this site's cookies and site data when its last tab closes"
        )
        forget.setCheckable(True)
        forget.setChecked(values["forget"] == "forget")
        forget.toggled.connect(
            lambda on: store.set(host, "forget", "forget" if on else "keep")
        )
        menu.addAction("Clear data for this site…").triggered.connect(
            lambda: self.clear_site_data(host)
        )
        clear = menu.addAction("Reset settings for this site")
        clear.setEnabled(bool(store.changed_keys(host)))
        clear.triggered.connect(lambda: self._clear_site_settings(tab, host))
        menu.addAction("Website permissions…").triggered.connect(
            lambda: self._open_management("permissions")
        )
        self.site_menu = menu
        field = self.address_bar.address_input
        self._show_html_menu(menu, field.mapToGlobal(field.rect().bottomLeft()))

    def _set_site_adblock(self, tab, on):
        """The site menu's switch: blocking on this site's pages, or the site
        on the list of sites to leave alone (Settings → Ad blocking shows
        it); the page loads again with it."""
        from browser.privacy.privacy import site_of

        host = tab.url().host().lower()
        if not host:
            return
        sites = [
            site
            for site in self.config.get("adblock_exceptions", []) or []
            if isinstance(site, str) and site.strip()
        ]
        if on:
            # Whatever entry covered it (the site, or a parent domain).
            sites = [site for site in sites if not self._covers(site, host)]
        elif not any(self._covers(site, host) for site in sites):
            sites.append(site_of(host))
        self.config.set("adblock_exceptions", sorted(set(sites)))
        self.adblock.refresh_settings()
        if not sip.isdeleted(tab) and tab in self.tabs:
            tab.reload()

    @staticmethod
    def _covers(site, host):
        site = site.strip().lower().lstrip(".")
        return host == site or host.endswith("." + site)

    def _protection_lines(self, tab):
        """The site menu's protection lines: ads and trackers blocked on the
        page (or why none are), and fingerprinting protection when it is on."""
        blocker = self.adblock
        if not blocker.applies_now():
            lines = ["Ad blocking is off"]
        elif blocker.host_excluded(tab.url().host().lower()):
            lines = ["Ad blocking is off for this site"]
        else:
            count = blocker.blocked_on(tab.url()) or 0
            lines = [
                "Nothing blocked on this page"
                if not count
                else "1 ad or tracker blocked"
                if count == 1
                else f"{count:,} ads and trackers blocked"
            ]
        if self.config.get("resist_fingerprinting", False):
            lines.append("Fingerprinting protection on")
        return lines

    def _add_agent_site_menu(self, menu, host):
        """The site icon's Agents on This Site: Follow the mode, Ask every
        time, Don't ask or Never (a site rule over your mode, as Agent
        permissions lists them)."""
        from browser.agents.access import access_levels

        try:
            site = access_levels.clean_site(host)
        except ValueError:
            return
        entry = access_levels.site_entry(self.config, site)
        chosen = entry["rule"] if entry is not None else "mode"
        mode = access_levels.MODES[access_levels.agent_mode(self.config)][0]
        agents = menu.addMenu("Agents on this site")
        for rule, label in access_levels.SITE_RULES.items():
            text = f"{label} ({mode})" if rule == "mode" else label
            if rule == chosen and entry is not None and entry["site"] != site:
                text += " · from your list"
            action = agents.addAction(text)
            action.setCheckable(True)
            action.setChecked(rule == chosen)
            action.triggered.connect(
                lambda _=False, rule=rule: self._set_agent_site_rule(site, rule)
            )

    def _set_agent_site_rule(self, site, rule):
        from browser.agents.access import access_levels

        if rule == "mode":
            access_levels.remove_site(self.config, site)
            if access_levels.site_entry(self.config, site) is not None:
                # A word on the list (*bank*) still speaks for it: this site
                # gets its own rule, to follow the mode.
                access_levels.set_site_rule(self.config, site, "mode")
        else:
            access_levels.set_site_rule(self.config, site, rule)
        self.profile_manager.registry.settings_changed.emit()

    def _show_certificate(self, host, port=443):
        """The site's certificate: who it was issued to and by, and when it
        expires (Steed asks the server for it again, as the page did)."""
        from PyQt6.QtCore import QCryptographicHash
        from PyQt6.QtNetwork import QSslCertificate, QSslSocket

        socket = QSslSocket(self)
        self._certificate_socket = socket
        info = QSslCertificate.SubjectInfo
        answered = []

        def who(certificate, issuer=False):
            read = certificate.issuerInfo if issuer else certificate.subjectInfo
            name = ", ".join(read(info.CommonName)) or "(no name)"
            group = ", ".join(read(info.Organization))
            return f"{name} ({group})" if group else name

        def shown():
            answered.append(True)
            chain = socket.peerCertificateChain()
            problems = [e.errorString() for e in socket.sslHandshakeErrors()]
            socket.abort()
            if not chain:
                QMessageBox.information(
                    self, f"Certificate for {host}", "The site sent no certificate."
                )
                return
            first = chain[0]
            fingerprint = (
                bytes(first.digest(QCryptographicHash.Algorithm.Sha256).toHex(b":"))
                .decode()
                .upper()
            )
            lines = [
                f"Issued to: {who(first)}",
                f"Issued by: {who(first, issuer=True)}",
                "Valid from "
                + first.effectiveDate().toString("d MMM yyyy")
                + " to "
                + first.expiryDate().toString("d MMM yyyy"),
                f"Certificates in the chain: {len(chain)}",
                f"SHA-256 fingerprint: {fingerprint}",
            ]
            if problems:
                lines.append("Problems: " + "; ".join(problems))
            else:
                lines.append("Verified: the certificate is valid for this site.")
            QMessageBox.information(self, f"Certificate for {host}", "\n".join(lines))

        def failed(*_):
            if answered:
                return  # Closed after it answered: nothing went wrong.
            answered.append(False)
            QMessageBox.information(
                self,
                f"Certificate for {host}",
                f"The certificate could not be fetched: {socket.errorString()}",
            )

        socket.encrypted.connect(shown)
        socket.errorOccurred.connect(failed)
        socket.ignoreSslErrors()  # Shown below as problems, not refused.
        socket.connectToHostEncrypted(host, port)

    def _set_site_setting(self, tab, host, key, value):
        self._site_settings().set(host, key, value)
        # The page loaded with the old setting; reload so it takes effect.
        if tab in self.tabs and site_key(tab.url()) == host:
            tab.reload()

    def _clear_site_settings(self, tab, host):
        reload = any(key != "zoom" for key in self._site_settings().changed_keys(host))
        self._site_settings().clear(host)
        if reload and tab in self.tabs and site_key(tab.url()) == host:
            tab.reload()

    # Typical text smaller than this is enlarged toward READABLE_TEXT_PX.
    SMALL_TEXT_PX = 13
    READABLE_TEXT_PX = 15
    MAX_AUTO_ZOOM = 1.5
    TEXT_SIZE = """(() => {
      const sizes = [];
      for (const node of document.querySelectorAll('p, li, td, dd, blockquote, article, main')) {
        const text = (node.innerText || '').trim();
        if (text.length < 40 || !node.getClientRects().length) continue;
        sizes.push(parseFloat(getComputedStyle(node).fontSize));
        if (sizes.length >= 200) break;
      }
      if (sizes.length < 3) return 0;
      sizes.sort((a, b) => a - b);
      return sizes[Math.floor(sizes.length / 2)];
    })()"""

    def _auto_zoom_small_text(self, tab):
        """Offer to enlarge a page whose typical text is tiny, unless the site
        has a zoom: the toolbar's zoom button offers it, and nothing moves
        until you take it."""
        from browser.navigation.navigation_service import ZOOM_LEVELS

        url = tab.url()
        host = site_key(url)
        had_offer = getattr(tab, "zoom_offer", None)
        tab.zoom_offer = None  # Each page is measured for itself.
        if had_offer and tab is self.tabs[self.current_tab_index]:
            self._update_zoom()
        if (
            host is None
            or tab.workspace_name
            or not self.config.get("auto_zoom_small_text", True)
        ):
            return
        values = self._site_settings().get(host)
        if values["auto_zoom"] == "block" or values["zoom"] != 1.0:
            return

        def measured(size):
            if (
                self._closing
                or sip.isdeleted(tab)
                or tab.url() != url
                or not isinstance(size, (int, float))
                or not 0 < size < self.SMALL_TEXT_PX
            ):
                return
            wanted = min(self.MAX_AUTO_ZOOM, self.READABLE_TEXT_PX / size)
            zoom = next((z for z in ZOOM_LEVELS if z >= wanted - 0.001), wanted)
            zoom = min(zoom, self.MAX_AUTO_ZOOM)
            if zoom <= tab.zoomFactor() + 0.001:
                return
            tab.zoom_offer = zoom
            if tab is self.tabs[self.current_tab_index]:
                self._update_zoom()

        webengine.run_script(
            tab.page(), self.TEXT_SIZE, measured, world=webengine.STEED_WORLD
        )

    def _site_settings_changed(self, host):
        """Another window or the site menu changed a site: update its tabs."""
        for tab in self.tabs:
            if site_key(tab.url()) == host and not tab.workspace_name:
                tab.zoom_host = ""
                self._apply_site_zoom(tab)
                self._apply_site_settings(tab.page(), tab.url())

    def _accept_zoom_offer(self):
        """The toolbar's offer taken: the page zooms in, and the site keeps
        the zoom (Ctrl+0 then stops the offers for the site)."""
        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        zoom, tab.zoom_offer = getattr(tab, "zoom_offer", None), None
        host = site_key(tab.url())
        if zoom and host and not tab.workspace_name:
            self._site_settings().set(host, "zoom", zoom)  # Its tabs follow.
            tab.setZoomFactor(zoom)
            tab.auto_zoomed = zoom
        self._update_zoom()

    def _update_zoom(self):
        if not self._closing and self.tabs:
            tab = self.tabs[self.current_tab_index]
            percent = round(self._visible_page(tab).zoomFactor() * 100)
            offer = getattr(tab, "zoom_offer", None)
            self.address_bar.show_zoom(percent, round(offer * 100) if offer else 0)
            self.zoom_reset_action.setText(
                fill(tr("Reset zoom ({percent}%)"), percent=percent)
            )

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

    def _storage_access_asked(self, tab, message):
        """A frame from another site asked for its cookies (the Storage
        Access API) after a click in it, and Block third-party cookies kept
        them from it: offer to let that site's frames use them on the page's
        site, and no other's, as Chrome asks "Allow ... to use cookies on
        ...?" and grants the pair. Clicking the note allows it and loads the
        page again; the site menu lists it, to take it back."""
        from browser.desktop.notifications import dismiss_toasts, show_toast
        from browser.privacy.privacy import storage_access_asked

        site = storage_access_asked(message)
        if self._closing or site is None or sip.isdeleted(tab) or tab not in self.tabs:
            return
        host = site_key(tab.url())
        if host is None or site == host:
            return
        # Only a site with a frame in the page, whatever the message says.
        frames = webengine.frames(tab.page())[1:]
        if not any(frame.url().host().lower() == site for frame in frames):
            return
        values = self._site_settings().get(host)
        if (
            not self.config.get("block_third_party_cookies", False)
            or values["third_party_cookies"] == "allow"
            or site in values["storage_access"]
        ):
            return
        dismiss_toasts(self, "storage-access")
        show_toast(
            self,
            fill(tr("{site} asks to use its cookies here"), site=site),
            fill(
                tr(
                    "It may need them to sign you in on {host}. Click to let it "
                    "use them here: only {site}, only on {host}. The site menu "
                    "takes it back."
                ),
                site=site,
                host=host,
            ),
            on_click=lambda: self._set_storage_access(tab, host, site, True),
            about="storage-access",
        )

    def _set_storage_access(self, tab, host, site, allowed):
        """Let site's frames use their cookies on host's pages (allowed), or
        no longer; the page loads again."""
        sites = set(self._site_settings().get(host)["storage_access"])
        sites = sites | {site} if allowed else sites - {site}
        self._set_site_setting(tab, host, "storage_access", sorted(sites))

    def _page_closed_itself(self, tab):
        """window.close() from a page the engine lets close: one a script
        opened, such as a "Sign in with…" pop-up that has answered the page
        that opened it. Its tab closes, as in Chrome (the tab beside it, the
        one that opened it, is in front again). It isn't kept in Recently
        closed: you didn't close it. A moment later, out of the engine's
        call."""
        QTimer.singleShot(0, lambda: self._close_closed_page(tab))

    def _close_closed_page(self, tab):
        if not self._closing and not sip.isdeleted(tab) and tab in self.tabs:
            self._close_tab(self.tabs.index(tab), remember=False)

    def _security_key(self, request):
        """A site asks to use a security key (WebAuthn)."""
        if self._closing:
            request.cancel()
            return
        if getattr(self, "web_auth", None) is None:
            from browser.passwords.web_auth import WebAuthPrompts

            self.web_auth = WebAuthPrompts(self)
        self.passkey_bar.key_answered()  # Its own steps from here.
        self.web_auth.handle(request)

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

    # -- clearing browsing data

    CLEAR_KINDS = {
        "history": "Browsing history",
        "downloads": "Download list (not the files)",
        "cookies": "Cookies and site data",
        "cache": "Cached images and files",
        "closed": "Recently closed tabs",
        "crashes": "Crash log",
    }

    def clear_browsing_data(self, since, kinds, done=None):
        """Clear kinds of this profile's data from since on (0: all of it).

        Cookies and site data for a time range are those of the sites visited
        in it; for all time, of every site in history or with cookies. The
        cache can only be cleared whole. done(summary) is called at the end."""
        from browser.navigation import crash_log
        from browser.profiles import site_data

        name = self.profile_manager.current_profile_name
        profile = self.profile_manager.current_profile
        done = done or (lambda summary: self.status_bar.showMessage(summary, 8000))
        if is_private(name):
            done(self._nothing_to_clear())
            return None
        from browser.profiles import container_tabs

        # The profile's containers too (browser/profiles/containers.py).
        done = container_tabs.clearing_containers(self, since, kinds, done)
        cleared = []
        entries = self.history.entries() if self.history is not None else []
        recent = {QUrl(e.url).host() for e in entries if since <= 0 or e.time >= since}
        if "history" in kinds and self.history is not None:
            gone = self.history.remove_since(since)
            cleared.append(f"{len(gone)} page(s) of history")
        if "downloads" in kinds:
            count = self.download_manager.forget_since(since, name)
            cleared.append(f"{count} download(s) from the list")
        if "closed" in kinds:
            self.closed_tabs.clear(name)
            self._closed_tabs_changed()
            cleared.append("recently closed tabs")
        if "crashes" in kinds:
            crash_log.clear(self.config.config_dir)
            cleared.append("the crash log")
        if "cache" in kinds:
            profile.clearHttpCache()
            cleared.append("the cache")
        if "cookies" not in kinds:
            done(
                "Cleared " + ", ".join(cleared) + "."
                if cleared
                else "Nothing to clear."
            )
            return None
        hosts = set(recent)
        if self.cookie_manager is None and since <= 0:
            webengine.cookie_store(profile).deleteAllCookies()
        if self.cookie_manager is not None:
            if since <= 0:
                hosts |= {
                    c.domain.lstrip(".") for c in self.cookie_manager.get_all_cookies()
                }
                self.cookie_manager.clear_all_cookies()
            else:
                for host in recent:
                    self.cookie_manager.delete_cookies_for_domain(host)
        origins = site_data.origins_for(hosts) + self._origins_seen(
            lambda host: host in hosts
        )
        from browser.privacy import privacy

        # A range: the cookies the visited sites keep for their whole domain
        # too (clearing an origin leaves them), from the store itself.
        job = site_data.SiteDataJob(
            profile,
            origins,
            clear=True,
            cookie_sites={privacy.site_of(host) for host in recent}
            if since > 0
            else (),
            parent=self,
        )
        sites = len(hosts)

        def finished(_usage, errors):
            cleared.append(f"cookies and data of {sites} site(s)")
            done(
                "Cleared "
                + ", ".join(cleared)
                + "."
                + (f" {len(errors)} site(s) could not be cleared." if errors else "")
            )
            job.deleteLater()

        job.finished.connect(finished)
        job.failed.connect(lambda text: (done(text), job.deleteLater()))
        job.start()
        return job

    def _origins_seen(self, wanted):
        """Exact origins (with ports) of history and open tabs on hosts
        wanted(host) accepts, besides the plain http/https ones of a host."""
        urls = [QUrl(e.url) for e in (self.history.entries() if self.history else [])]
        for window in [self, *self._same_profile_windows()]:
            urls += [tab.url() for tab in window.tabs]
        origins = []
        for url in urls:
            if url.scheme() in ("http", "https") and wanted(url.host()):
                origin = f"{url.scheme()}://{url.host()}" + (
                    f":{url.port()}" if url.port() != -1 else ""
                )
                if origin not in origins:
                    origins.append(origin)
        return origins

    def _open_clear_data(self):
        from browser.profiles.clear_data_dialog import ClearDataDialog

        if self.profile_manager.is_private():
            self.status_bar.showMessage(self._nothing_to_clear(), 5000)
            return None
        dialog = ClearDataDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def clear_site_data(self, host, ask=True):
        """Everything one site stores (asking first, with how much), in the
        profile's containers too, as Firefox clears a site in every
        container (browser/profiles/container_tabs.clear_site)."""
        from browser.i18n import number
        from browser.privacy import privacy
        from browser.profiles import container_tabs, site_data

        site = privacy.site_of(host)
        profile = self.profile_manager.current_profile
        origins = site_data.origins_for([site]) + self._origins_seen(
            lambda other: privacy.site_of(other) == site
        )
        measure = site_data.SiteDataJob(profile, origins, parent=self)

        def measured(usage, _errors):
            measure.deleteLater()
            here = sum(usage.values())
            size = site_data.human_size(here)
            if ask:
                question = (
                    tr(
                        "{site} stores {size} here, besides its cookies. Clear "
                        "its cookies and stored data, in your containers too? "
                        "You will be signed out of it."
                    )
                    if container_tabs.keys_with_data(self)
                    else tr(
                        "{site} stores {size} here, besides its cookies. Clear "
                        "its cookies and stored data? You will be signed out of it."
                    )
                )
                reply = QMessageBox.question(
                    self, tr("Clear site data"), fill(question, site=site, size=size)
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return
            if self.cookie_manager is not None:
                self.cookie_manager.delete_cookies_for_domain(site)
            # Its cookies by the store too: the cookie list reads the store a
            # moment after it changes (later still in Memory saver), and
            # clearing an origin leaves cookies set for the whole domain.
            clear = site_data.SiteDataJob(
                profile, origins, clear=True, cookie_sites=[site], parent=self
            )

            def said(count, stored):
                text = (
                    trn(
                        "Cleared {site} ({size}), in {n} container too.",
                        "Cleared {site} ({size}), in {n} containers too.",
                        count,
                    )
                    if count
                    else tr("Cleared {site} ({size}).")
                )
                self.status_bar.showMessage(
                    fill(
                        text,
                        site=site,
                        size=site_data.human_size(here + stored),
                        n=number(count),
                    ),
                    6000,
                )

            def cleared(*_):
                clear.deleteLater()
                container_tabs.clear_site(self, site, origins, said)

            clear.finished.connect(cleared)
            clear.failed.connect(cleared)
            clear.start()

        measure.finished.connect(measured)
        measure.failed.connect(lambda text: self.status_bar.showMessage(text, 6000))
        measure.start()
        return measure

    def _clear_on_exit(self):
        """Settings chose kinds to clear when Steed closes: clear them now,
        waiting briefly for site data (the profile goes next)."""
        from PyQt6.QtCore import QEventLoop

        chosen = self.config.get("clear_on_exit", []) or []
        kinds = [k for k in chosen if k in self.CLEAR_KINDS]
        if not kinds or self.profile_manager.is_private():
            return
        others = [
            owner
            for owner in self.profile_manager.registry.owners
            if owner is not self.profile_manager
            and owner.current_profile_name == self.profile_manager.current_profile_name
        ]
        if others:
            return  # Another window of this profile is still open.
        loop = QEventLoop()
        finished = []
        job = self.clear_browsing_data(
            0, kinds, lambda summary: (finished.append(summary), loop.quit())
        )
        if job is not None and not finished:
            QTimer.singleShot(5000, loop.quit)
            loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            if not finished:
                job.dispose()

    def _site_left(self, host, closing=False, container=""):
        """A site set to be forgotten has no tabs left in the profile's own
        tabs, or in container: delete its cookies and data there (each
        container keeps its own while the site has tabs in it)."""
        from browser.privacy import privacy
        from browser.profiles.site_settings import site_key

        key = site_key(QUrl(f"https://{host}/")) if host else None
        if key is None or self.cookie_manager is None:
            return
        if self._site_settings().get(key).get("forget") != "forget":
            return
        site = privacy.site_of(key)
        for window in [self, *self._same_profile_windows()]:
            # A closing window's tabs no longer count.
            if (window is self and closing) or (
                window is not self and getattr(window, "_closing", False)
            ):
                continue
            for other in window.tabs:
                if (
                    privacy.site_of(other.url().host()) == site
                    and getattr(other, "container", "") == container
                ):
                    return
        if container:
            from browser.profiles import container_tabs

            container_tabs.forget_site(self, site, container, closing)
            return
        self.cookie_manager.delete_cookies_for_domain(site)
        if closing:
            return  # The window is going: cookies only, at once.
        from browser.profiles import site_data

        job = site_data.SiteDataJob(
            self.profile_manager.current_profile,
            site_data.origins_for([site])
            + self._origins_seen(lambda other: privacy.site_of(other) == site),
            clear=True,
            cookie_sites=[site],  # As in clear_site_data.
            parent=self,
        )
        job.finished.connect(lambda *_: job.deleteLater())
        job.failed.connect(lambda *_: job.deleteLater())
        job.start()
        self.status_bar.showMessage(
            f"Forgot {site}: its cookies and data are cleared.", 5000
        )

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

    def _schedule_tab_save(self):
        """Coalesce the per-navigation save into one write per burst.

        Every finished page load used to fsync tabs.json; a redirect chain or a
        SPA's initial load chain would write several times for no benefit.
        """
        if self._tab_save_pending or self._closing:
            return
        self._tab_save_pending = True
        QTimer.singleShot(TAB_SAVE_DEBOUNCE_MS, self._flush_tab_save)

    def _flush_tab_save(self):
        self._tab_save_pending = False
        self._save_current_tabs()

    def _save_current_tabs(self):
        # A site app's window is not part of the profile's session.
        if self._restoring_tabs or self.app_url or self.profile_manager.is_private():
            return
        states = []
        if self._normalize_groups():
            self.tab_manager.save_groups()
        for index, tab in enumerate(self.tabs):
            if getattr(tab, "agent_page", None) is not None:
                continue  # An agent's page (browser/agents/chat/agent_pages): never restored.
            group = tab.group
            url = tab.url().toString() or tab.page().requestedUrl().toString()
            if getattr(tab, "agent_panel", False):
                url = "steed:agents"
            elif tab.workspace_name:
                url = "steed:" + tab.workspace_name
            if not url:
                url = self.config.get("new_tab_page", NEW_TAB) or NEW_TAB
            # A Steed page's title is its name ("Tab groups"): BrowserTab.title.
            title = tab.title() or "New tab"
            if getattr(tab, "agent_panel", False):
                title = "Agents"
            if not title or title == "about:blank":
                title = "New tab"

            states.append(
                TabState(
                    url=url,
                    title=title,
                    group=group,
                    tab_id=tab.tab_id,
                    group_id=tab.group_id,
                    pinned=tab.pinned,
                    keep_loaded=getattr(tab, "keep_loaded", False),
                    scroll=self._tab_scroll(tab),
                    active=index == self.current_tab_index,
                    icon=self._saved_icon(tab),
                    container=tab.container,
                )
            )

        self.tab_manager.set_frame(self._current_frame())
        self.tab_manager.save_tabs(states)

    def _current_frame(self):
        """Where this window is and its size, to come back there after a
        restart (its size before maximizing, and that it was maximized);
        None while hidden, minimized or full screen (the last one stays)."""
        if not self.isVisible() or self.isMinimized() or self.isFullScreen():
            return None
        maximized = self.isMaximized()
        rect = self.normalGeometry() if maximized else self.geometry()
        if rect.width() < 100 or rect.height() < 100:
            rect = self.geometry()
        return {
            "x": rect.x(),
            "y": rect.y(),
            "width": rect.width(),
            "height": rect.height(),
            "maximized": maximized,
        }

    def _apply_frame(self, frame):
        """Put a window about to be shown where a saved one was, at its size
        and maximized if it was, as far as the screens there now and the
        platform allow (Wayland lets the compositor choose where)."""
        if not frame or self.isVisible():
            return
        from PyQt6.QtGui import QGuiApplication

        rect = QRect(frame["x"], frame["y"], frame["width"], frame["height"])

        def shown(screen):
            part = screen.availableGeometry().intersected(rect)
            return part.width() * part.height()

        screens = QGuiApplication.screens()
        screen = max(screens, key=shown, default=None)
        if screen is None:
            return
        if not shown(screen):
            # Its screen is gone: its size, where the window manager puts it.
            screen = QGuiApplication.primaryScreen() or screen
            self.resize(rect.size().boundedTo(screen.availableGeometry().size()))
        else:
            available = screen.availableGeometry()
            self.setGeometry(
                QRect(rect.topLeft(), rect.size().boundedTo(available.size()))
            )
        if frame.get("maximized"):
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
        self._framed = True

    def _last_open_profiles(self):
        """The profiles that had a window open when Steed last ran, that are
        still there (not renamed or deleted since)."""
        from browser.profiles.profile_storage import ProfileStorage
        from browser.tabs.tab_manager import last_open_profiles
        from browser.utils import get_profile_path, sanitize_profile_name

        try:
            storage = ProfileStorage(self.config)
            names = last_open_profiles(self.config.config_dir)
        except (OSError, ValueError):
            return []
        return [
            name
            for name in names
            if name == "global"
            or (
                sanitize_profile_name(name) == name
                and storage.active(
                    name, get_profile_path(self.config.profiles_dir, name)
                )
            )
        ]

    def _record_open_profiles(self, closing=False):
        """Keep which profiles have a window open (never incognito, nor site
        apps), as it changes: the next start reopens their windows, after
        quitting and after a crash or the system stopping Steed alike. A window
        closing (closing) leaves it, unless it is the last one."""
        registry = self.profile_manager.registry
        if getattr(registry, "reopening", False):
            return  # The first window records them once all are open.
        names = []
        for window in QApplication.topLevelWidgets():
            if (
                not isinstance(window, BrowserWindow)
                or sip.isdeleted(window)
                or window.app_url
                or getattr(window, "_closing", True)
                or (closing and window is self)
            ):
                continue
            manager = getattr(window, "profile_manager", None)
            if manager is None or manager.registry is not registry:
                continue
            if manager.current_profile_name is not None and not manager.is_private():
                names.append(manager.current_profile_name)
        if closing and not names:
            return  # The last window: what it showed comes back.
        from browser.tabs.tab_manager import record_open_profiles

        try:
            record_open_profiles(self.config.config_dir, names)
        except OSError:
            logger.exception("Could not record the open profiles")

    @staticmethod
    def _saved_icon(tab):
        """The tab's site icon as a small PNG to save with the session, so the
        tab shows it when restored without loading; "" when it has none."""
        if tab.pending_url is not None:
            return getattr(tab, "pending_icon", "")
        icon = tab.icon()
        if icon.isNull():
            return ""
        cached = getattr(tab, "_saved_icon_data", None)
        if cached is None or cached[0] != icon.cacheKey():
            from browser.tabs.tab_manager import MAX_SAVED_ICON
            from browser.tabs.tab_strip import icon_data

            data = icon_data(icon)
            cached = (icon.cacheKey(), data if len(data) <= MAX_SAVED_ICON else "")
            tab._saved_icon_data = cached
        return cached[1]

    @staticmethod
    def _tab_scroll(tab):
        if tab.pending_url is not None:
            return tab.pending_scroll
        if tab.workspace_name or webengine.tab_state(tab.page()) == webengine.UNLOADED:
            return getattr(tab, "pending_scroll", None)
        position = tab.page().scrollPosition()
        if position.x() <= 0 and position.y() <= 0:
            return None
        return [round(position.x()), round(position.y())]

    def _restore_scroll(self, tab, url, scroll):
        """Scroll a restored tab back once its saved page has loaded."""
        tab.pending_scroll = scroll

        def loaded(ok):
            tab.loadFinished.disconnect(loaded)
            if not ok or sip.isdeleted(tab) or tab.url() != url:
                tab.pending_scroll = None
                return
            # Pages that build their content late get a second try.
            source = f"window.scrollTo({float(scroll[0])}, {float(scroll[1])})"
            for delay in (0, 500):
                QTimer.singleShot(
                    delay,
                    lambda: (
                        sip.isdeleted(tab)
                        or webengine.run_script(
                            tab.page(), source, world=webengine.STEED_WORLD
                        )
                    ),
                )
            tab.pending_scroll = None

        tab.loadFinished.connect(loaded)

    def _restore_tabs(self, reopen_windows=False):
        if self.profile_manager.is_private():
            self._new_tab()
            return
        parked = self.tab_manager.take_parked()
        if parked:
            # This window's own tabs, kept when it switched away.
            self._restore_states(parked)
            return
        if self.tab_manager.others_open():
            # Another window already shows this profile's session; a second
            # window starts fresh instead of duplicating every saved tab.
            self._new_tab()
            self._save_current_tabs()
            return "beside"
        windows = self.tab_manager.claim_saved()
        self._restore_states(windows[0] if windows else None)
        if reopen_windows:
            # A new window (not one switching profile): where it was.
            self._apply_frame(self.tab_manager.frame())
            profile = self.profile_manager.current_profile_name
            for index, states in enumerate(windows[1:], 1):
                frame = self.tab_manager.frame(f"saved:{index}")
                self.tab_manager.drop_saved(index)
                self._open_window(profile, states, frame=frame)

    def _restore_states(self, saved):
        from browser.engine import memory_modes

        lazy = memory_modes.values(self.config)["restore_tabs_lazily"]
        self._restoring_tabs = True
        selected = None
        try:
            if saved:
                for state in saved:
                    self._new_tab(
                        url=state.url,
                        title=state.title,
                        index=len(self.tabs),
                        defer=lazy,
                        scroll=state.scroll,
                        container=state.container,
                    )
                    self.tabs[-1].group = state.group
                    self.tabs[-1].tab_id = state.tab_id
                    self.tabs[-1].group_id = state.group_id
                    if state.pinned:
                        self.tabs[-1].pinned = True
                        self.tab_bar.set_tab_state(len(self.tabs) - 1, pinned=True)
                    if state.keep_loaded:
                        self._set_keep_loaded(self.tabs[-1], True)
                    if state.active:
                        selected = self.tabs[-1]
                    if state.icon and self.tabs[-1].pending_url is not None:
                        # Not loaded yet: the site's icon from last time, not
                        # a blank globe.
                        from browser.tabs.tab_strip import icon_from_data

                        self.tabs[-1].pending_icon = state.icon
                        self.tab_bar.set_tab_icon(
                            len(self.tabs) - 1, icon_from_data(state.icon)
                        )
            else:
                self._new_tab(url=self._startup_page(), index=len(self.tabs))
        finally:
            self._restoring_tabs = False
        # The tab you were on, not the first one.
        self._switch_tab(self.tabs.index(selected) if selected in self.tabs else 0)
        self._sync_tab_group_labels()
        # Register this window's entry in the session right away.
        self._save_current_tabs()

    # ---------- Permission & Download ----------
    def _connect_page_signals(self, page):
        PermissionService.connect_page(
            page,
            lambda permission: self._on_permission_requested(permission, page),
            self._on_feature_permission_requested,
            self._on_desktop_media_requested,
            modern_available=webengine.MODERN_PERMISSIONS,
        )
        page.fullScreenRequested.connect(
            lambda request: self._on_fullscreen_requested(request, page)
        )

    # The engine waits inside these callbacks and cannot load any page until
    # they return, including Steed's own HTML dialogs. A question asked here
    # would never appear (the window hung on "Opening settings interface…"),
    # so each answer is worked out a moment later; requests stay valid until
    # answered.
    def _on_permission_requested(self, permission, page=None):
        # The signal's object is only valid during the call; keep a copy.
        permission = webengine.keep_permission(permission)
        QTimer.singleShot(0, lambda: self._resolve_permission(permission, page))

    def _resolve_permission(self, permission, page=None):
        PermissionService.respond(
            permission,
            lambda origin, feature, answer: self._ask_permission(
                origin, feature, page, answer
            ),
            lambda: self._closing,
        )

    def _on_feature_permission_requested(self, page, origin, feature):
        QTimer.singleShot(
            0, lambda: self._resolve_feature_permission(page, origin, feature)
        )

    def _resolve_feature_permission(self, page, origin, feature):
        PermissionService.respond_legacy(
            page,
            origin,
            feature,
            lambda origin, feature, answer: self._ask_permission(
                origin, feature, page, answer
            ),
            lambda: self._closing,
        )

    def _extension_name(self, origin):
        """ "Name (extension)" for an extension's pages, else None."""
        if origin.scheme() != "chrome-extension":
            return None
        try:
            installed = self.profile_manager.registry.extensions.listed(
                self.profile_manager.current_profile_name
            )
        except (AttributeError, ValueError, OSError):
            return None
        name = next(
            (e.get("name") for e in installed if e.get("id") == origin.host()), None
        )
        return f"{name} (extension)" if name else None

    def _ask_permission(self, origin, feature, page=None, answer=None):
        """Whether a site may use something (a QWebEnginePermission or page
        feature). True or False when that is settled at once: a choice you
        saved, a closing window. Otherwise the site is asked in a bubble under
        the address bar that never blocks the window or takes the keyboard:
        None is returned, and answer(allowed) is called once you choose (or
        the question goes, refused this time: its tab moved on or closed)."""
        feature = feature.name
        if (
            self._closing
            or feature not in FEATURES
            or (page is not None and sip.isdeleted(page))
        ):
            return False
        registry = self.profile_manager.registry
        profile = (
            page.profile() if page is not None else self.profile_manager.current_profile
        )
        try:
            context = registry.site_permission_context(profile)
            store = registry.site_permissions
            saved = {"key": context["key"], "private": context["private"]}
            if store.blocked(origin.toString(), feature, **saved):
                return False  # You blocked it: the site is not asked again.
            if store.allowed(origin.toString(), feature, **saved):
                return True
        except (OSError, ValueError):
            self._permission_unsafe()
            return False
        if answer is None:
            return False  # Nobody to tell later: refused.
        self.permission_bubbles.ask(
            origin, feature, page, answer, profile=profile, context=context
        )
        return None

    def _permission_chosen(self, question, choice):
        """You answered a site's bubble ("block", "once" or "always"), or it
        went unanswered (None): save what is to be kept, then answer the site.
        Nothing is saved or allowed once the window, the page or its profile
        has gone, or the profile's identity changed meanwhile."""
        registry = self.profile_manager.registry
        profile, page, context = question.profile, question.page, question.context
        current = (
            choice is not None
            and not self._closing
            and not sip.isdeleted(profile)
            and (page is None or not sip.isdeleted(page))
        )
        allowed = False
        try:
            if current and registry.site_permission_context(profile) == context:
                if choice in ("block", "always"):
                    registry.site_permissions.remember(
                        question.origin.toString(),
                        question.feature,
                        "profile",
                        decision="block" if choice == "block" else "allow",
                        **context,
                    )
                allowed = choice in ("once", "always")
        except (OSError, ValueError):
            self._permission_unsafe()
            allowed = False
        for answer in question.answers:
            answer(allowed)

    def _permission_unsafe(self):
        if not self._closing:
            QMessageBox.warning(
                self,
                "Website permission",
                "Could not safely read or save this permission. Access was denied.",
            )

    def _present_bubble(self, dialog):
        """A small window over this one that never takes the keyboard or
        the window from you (a website's question)."""
        from browser.surfaces.html_dialog import HtmlDialog
        from browser.surfaces.interface_mode import native

        if native():
            dialog.setWindowFlags(
                Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
            )
            if dialog.popup_anchor is not None:
                dialog.move(dialog.popup_anchor)
            QDialog.show(dialog)
            return dialog
        host = dialog.presentation_host()
        if host is None:
            host = HtmlDialog(dialog, self, anchor=dialog.popup_anchor)
            dialog._html_host = host
            host.finished.connect(host.deleteLater)
        host.show()
        return host

    # ---------- Tab Group UI ----------
    def _asked_address(self, tab, url) -> str:
        """The address the page showing url was asked for, before its site
        redirected; "" while url is still on its way (not yet the page shown)."""
        item = tab.history().currentItem()
        return item.originalUrl().toString() if item.url() == url else ""

    def _tab_url(self, tab):
        if getattr(tab, "agent_panel", False):
            return "steed:agents"
        if tab.workspace_name:
            return "steed:" + tab.workspace_name
        return tab.url().toString() or tab.page().requestedUrl().toString()

    def _open_palette(self, mode=""):

        if self._closing:
            return

        self._ensure_palette()
        self._palette.present(mode)

    def show_tab_map(self):
        """The tab map: every tab of this window as a card, clustered by
        topic, over the window; again, it closes. The plain interface
        (no web pages for Steed's own parts) searches tabs instead."""
        from browser.surfaces.interface_mode import native

        if self._closing or not self.tabs:
            return
        if self._tab_map is not None and self._tab_map.isVisible():
            self._tab_map.dismiss()
            return
        if native():
            self._open_palette("%")
            return
        if self._tab_map is None:
            from browser.tabs.tab_map import TabMap

            self._tab_map = TabMap(self)
            self._tab_map.released.connect(self._release_tab_map)
        self._tab_map.keep_ms = self._memory["palette_keep_seconds"] * 1000
        self._tab_map.present()

    def _release_tab_map(self):
        """Free an idle tab map's page; the next open builds a new one."""
        tab_map, self._tab_map = self._tab_map, None
        if tab_map is not None:
            tab_map.dispose()
            tab_map.deleteLater()

    def _ensure_palette(self):
        from browser.menus.command_palette import CommandPalette
        from browser.surfaces.interface_mode import native

        if self._palette is None:
            if native():
                from browser.menus.command_palette import NativeCommandPalette

                self._palette = NativeCommandPalette(self)
            else:
                self._palette = CommandPalette(self)
            self._palette.released.connect(self._release_palette)
        self._palette.keep_ms = self._memory["palette_keep_seconds"] * 1000
        return self._palette

    def _apply_memory_policies(self):
        """Window parts of the memory mode: palette and background tabs."""
        if self._closing:
            return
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

    def _release_palette(self):
        """Free an idle palette's renderer; the next open builds a new one."""
        palette, self._palette = self._palette, None
        if palette is not None:
            palette.dispose()
            palette.deleteLater()

    def _visible_tab_indexes(self):
        return [i for i in range(len(self.tabs)) if self.tab_bar.is_tab_visible(i)]

    def _cycle_tab(self, step):
        indexes = self._visible_tab_indexes()
        if len(indexes) < 2:
            return
        position = (
            indexes.index(self.current_tab_index)
            if self.current_tab_index in indexes
            else 0
        )
        self._switch_tab(indexes[(position + step) % len(indexes)])

    def _jump_to_tab(self, number):
        indexes = self._visible_tab_indexes()
        if not indexes:
            return
        if number == 9:
            self._switch_tab(indexes[-1])
        elif number <= len(indexes):
            self._switch_tab(indexes[number - 1])

    def _steed_page_took_over(self, tab):
        """One of Steed's own pages took over tab: DevTools open there close
        (they showed only the empty page under it), saying why."""
        devtools = getattr(self, "devtools", None)
        if devtools is not None and devtools.steed_page_shown(tab):
            from browser.page_tools.devtools import NOT_INSPECTED

            self.status_bar.showMessage(tr(NOT_INSPECTED), 6000)

    def _devtools_tab(self):
        if not self.tabs or not 0 <= self.current_tab_index < len(self.tabs):
            return None
        return self.tabs[self.current_tab_index]

    def _devtools_call(self, method, tab=None):
        tab = tab or self._devtools_tab()
        if tab is None:
            return
        try:
            method(tab)
        except DevToolsUnavailable as error:
            self.status_bar.showMessage(str(error), 6000)

    def _toggle_devtools(self):
        self._devtools_call(self.devtools.toggle)

    def _devtools_console(self):
        self._devtools_call(self.devtools.console)

    def _devtools_pick(self):
        self._devtools_call(self.devtools.pick_element)

    def _inspect_page_element(self, tab):
        self._devtools_call(self.devtools.inspect_element, tab)

    def send_to_phone(self, tab):
        """Show the page's address as a QR code to scan with a phone."""
        if tab.url().scheme() not in ("http", "https"):
            self.status_bar.showMessage(
                "Only web pages can be opened on your phone.", 4000
            )
            return
        from browser.page_tools.send_to_phone import SendToPhoneDialog
        from browser.privacy.link_cleaning import clean_link

        # A clean address: tracking parameters don't need to travel along.
        url = clean_link(tab.url().toString(), self.config)
        self._present_dialog(SendToPhoneDialog(url, tab.title(), self), modal=False)

    def _show_tab_menu(self, index, position):
        """Right-click actions for one tab, in Chrome's familiar order."""
        if not 0 <= index < len(self.tabs):
            return
        tab = self.tabs[index]
        # Where it was right-clicked: a box about the tab opens there.
        self._tab_menu_point = (tab, QPoint(position))
        web = tab.url().scheme() in ("http", "https")
        menu = QMenu(self)
        # Side tabs run downwards: "below", as in Edge's vertical tabs.
        after = "below" if self.tab_bar.vertical else "to the right"
        menu.addAction(f"New tab {after}", lambda: self._new_tab(index=index + 1))
        from browser.profiles import container_tabs

        container_tabs.add_tab_menu(self, menu, tab, index)
        menu.addSeparator()
        menu.addAction("Reload", lambda: self._reload_tab(tab))
        menu.addAction("Duplicate", lambda: self._duplicate_tab(tab))
        menu.addAction(
            "Unpin tab" if tab.pinned else "Pin tab",
            lambda: self._set_pinned(tab, not tab.pinned),
        )
        muted = tab.page().isAudioMuted()
        menu.addAction(
            "Unmute tab" if muted else "Mute tab",
            lambda: tab in self.tabs and self._toggle_tab_mute(self.tabs.index(tab)),
        )

        def keep_loaded(target):
            keep = target.addAction(
                "Keep this tab loaded",
                lambda checked=False: self._set_keep_loaded(tab, checked),
            )
            keep.setCheckable(True)
            keep.setChecked(getattr(tab, "keep_loaded", False))

        # Memory saver freezes background tabs within minutes: keeping one
        # running is then an everyday choice, beside Mute, not under More.
        from browser.engine import memory_modes

        keep_here = memory_modes.tabs_go_soon(self._memory)
        if keep_here:
            keep_loaded(menu)
        copy = menu.addAction(
            "Copy link address",
            lambda: QApplication.clipboard().setText(tab.url().toString()),
        )
        copy.setEnabled(not tab.url().isEmpty())
        menu.addSeparator()
        # As in Chrome: a new group straight from the tab, named and coloured
        # in one box; the groups there are, in a sub-menu once there are any.
        fresh = menu.addAction(
            "Add tab to new group…",
            lambda: self._handle_group_rename_request(index, new=True),
        )
        fresh.setEnabled(not tab.pinned)
        names = sorted(group.name for group in self.tab_manager.groups.values())
        groups = menu.addMenu("Add tab to group")
        groups.setEnabled(not tab.pinned)
        groups.menuAction().setVisible(bool(names))
        for name in names:
            action = groups.addAction(
                name, lambda n=name: self._set_tab_group_existing(index, n)
            )
            action.setCheckable(True)
            action.setChecked(tab.group == name)
        if tab.group:
            menu.addAction("Remove from group", lambda: self._clear_tab_group(index))
            menu.addAction(
                "Collapse / expand group",
                lambda: self._toggle_named_group(tab.group),
            )
        movable = len(self.tabs) > 1
        move = menu.addMenu("Move tab to window")
        move.setEnabled(movable)
        move.addAction("New window", lambda: self._move_tab(tab))
        others = self._same_profile_windows()
        if others:
            move.addSeparator()
        for other in others:
            current = other.tabs[other.current_tab_index] if other.tabs else None
            label = (current.title() if current else "") or "Window"
            count = len(other.tabs)
            move.addAction(
                fill(
                    trn("{name} ({n} tab)", "{name} ({n} tabs)", count),
                    name=label[:40],
                    n=count,
                ),
                lambda other=other: self._move_tab(tab, other),
            )
        if self.split_pair and tab in self.split_pair:
            menu.addAction("Close split view", self.close_split_view)
        menu.addSeparator()
        single = len(self.tabs) <= 1
        menu.addAction(
            "Close window" if single else "Close tab",
            lambda: self._close_tab_object(tab),
        )
        menu.addAction(
            "Close other tabs", lambda: self._close_tabs_except(tab)
        ).setEnabled(not single)
        menu.addAction(
            f"Close tabs {after}", lambda: self._close_tabs_after(tab)
        ).setEnabled(index < len(self.tabs) - 1)
        menu.addSeparator()
        # Less everyday: one level down, so Close stays in view.
        more = menu.addMenu("More")
        if not keep_here:
            keep_loaded(more)
        more.addAction(
            "Save to reading list", lambda: self.save_to_reading_list(tab)
        ).setEnabled(web)
        more.addAction(
            "Duplicate with history", lambda: self.duplicate_with_history(tab)
        ).setEnabled(not tab.workspace_name)
        more.addAction("Copy clean link", lambda: self.copy_clean_link(tab)).setEnabled(
            web
        )
        more.addAction(
            "Send to your phone…", lambda: self.send_to_phone(tab)
        ).setEnabled(web)
        destinations = [
            name
            for name in self.profile_manager.list_profiles()
            if name != self.profile_manager.current_profile_name
        ]
        # Incognito, the private profile or both, as Settings offers them.
        destinations += [
            kind
            for kind in offered_kinds(self.config)
            if kind != self.profile_manager.current_profile_name
        ]
        send = more.addMenu("Send tab to profile")
        send.setEnabled(bool(destinations) and not tab.workspace_name and web)
        for name in destinations:
            send.addAction(
                "Incognito window"
                if name == SEARCH_NAME
                else "Private profile window"
                if name == PRIVATE_NAME
                else name,
                lambda name=name: self.send_tab_to_profile(tab, name),
            )
        sessions = not self.tab_manager.private
        more.addAction(
            "Save window as session…", lambda: self._save_window_as_session()
        ).setEnabled(sessions)
        more.addAction("Sessions…", lambda: self.open_sessions()).setEnabled(sessions)
        beside = more.addAction(
            "Show beside current tab", lambda: self.show_beside(tab)
        )
        beside.setEnabled(
            tab is not self.tabs[self.current_tab_index] and not tab.workspace_name
        )
        reopen = menu.addAction("Reopen closed tab", self._restore_closed_tab)
        reopen.setEnabled(self.restore_tab_action.isEnabled())
        self._show_html_menu(menu, position, context=True)

    def _show_group_menu(self, name, position):
        group = self.tab_manager.ensure_group(name)
        members = [tab for tab in self.tabs if tab.group_id == group.group_id]
        menu = QMenu(self)
        menu.addAction("Rename group…", lambda: self._rename_group_prompt(group))
        menu.addAction(
            "Expand group" if group.collapsed else "Collapse group",
            lambda: self.toggle_group(group.group_id),
        )
        menu.addAction(
            "New tab in group",
            lambda: self._new_tab_in_group(group, members),
        )
        from browser.profiles.container_tabs import dot

        # Each colour with its dot (a ring for Automatic), then your own.
        colors = menu.addMenu("Colour")
        colors.setProperty("steed_images", True)
        automatic = colors.addAction("Automatic")
        automatic.setProperty("steed_icon", "ring")
        automatic.setCheckable(True)
        automatic.setChecked(not group.color)
        automatic.triggered.connect(lambda: self.set_group_color(group.group_id, ""))
        for key, value in GROUP_COLORS.items():
            action = colors.addAction(key.title())
            action.setIcon(dot(value))
            action.setCheckable(True)
            action.setChecked(group.color == key)
            action.triggered.connect(
                lambda _=False, key=key: self.set_group_color(group.group_id, key)
            )
        own = colors.addAction(tr("Your own colour…"))
        if group.color.startswith("#"):
            own.setIcon(dot(group.color))
            own.setCheckable(True)
            own.setChecked(True)
        else:
            own.setProperty("steed_icon", "brush")
        own.triggered.connect(lambda: self._ask_group_color(group.group_id))
        menu.addSeparator()
        save = menu.addAction(
            "Save and close group", lambda: self.save_and_close_group(group.group_id)
        )
        save.setEnabled(not self.tab_manager.private)
        menu.addAction("Ungroup", lambda: self.delete_group(group.group_id))
        close = menu.addAction(
            "Close group", lambda: [self._close_tab_object(t) for t in members]
        )
        close.setEnabled(len(members) < len(self.tabs))
        menu.addSeparator()
        menu.addAction("Manage tab groups…", self._manage_tab_groups)
        self._show_html_menu(menu, position, context=True)

    def _rename_group_prompt(self, group):
        name, ok = QInputDialog.getText(
            self, "Tab group", "Group name:", text=group.name
        )
        if ok and name.strip():
            self.rename_group(group.group_id, name.strip())

    def _new_tab_in_group(self, group, members):
        index = (
            self.tabs.index(members[-1]) + 1
            if members and members[-1] in self.tabs
            else None
        )
        tab = self._new_tab(index=index, return_tab=True)
        if tab is not None and tab in self.tabs:
            self._set_tab_group_existing(self.tabs.index(tab), group.name)

    def _offer_side_tabs(self):
        """So many tabs along the top that their titles are cut to a word
        ("Sir Michael…"): once, a tip offers them down the side, where
        titles fit, or groups (everyday review, r11: nothing offered either
        at ten tabs). Not now, or a choice, and it never comes back."""
        from browser.window import tips

        bar = self.tab_bar
        if self._closing or bar.vertical or not bar.isVisible():
            return None
        count = sum(1 for tab in self.tabs if not getattr(tab, "pinned", False))
        if count < 6 or bar.width() / count >= NARROW_TABS:
            return None
        return tips.offer(
            self,
            "side_tabs",
            bar,
            action=("Put tabs on the side", lambda: self.set_side_tabs(True)),
            bar=True,
        )

    def set_side_tabs(self, side):
        """View → Tabs on the Side: tabs in a list on the left (with their
        groups, which collapse), or back along the top. Every window."""
        saved = preferences_from_config(self.config)
        edited = saved.copy()
        edited.set_tabs({"position": "left" if side else "top"})
        try:
            self.profile_manager.registry.commit_layout(edited, base=saved)
        except LayoutConflict:
            self.apply_layout(preferences_from_config(self.config))

    def _commit_tab_width(self, width):
        """Save a dragged side-tab width for every window."""
        saved = preferences_from_config(self.config)
        edited = saved.copy()
        edited.set_tabs({"vertical_width": width})
        try:
            self.profile_manager.registry.commit_layout(edited, base=saved)
        except LayoutConflict:
            self.apply_layout(preferences_from_config(self.config))

    # Signals one window owns on each of its tabs; moved tabs are rewired.
    TAB_SIGNALS = (
        "urlChanged",
        "titleChanged",
        "loadProgress",
        "loadStarted",
        "loadFinished",
        "iconChanged",
    )
    PAGE_SIGNALS = (
        "loadingChanged",
        "webAuthUxRequested",
        "windowCloseRequested",
        "lifecycleStateChanged",
        "recentlyAudibleChanged",
        "audioMutedChanged",
        "zoomFactorChanged",
        "permissionRequested",
        "featurePermissionRequested",
        "desktopMediaRequested",
        "fullScreenRequested",
    )

    def _connect_tab(self, tab):
        self._connect_page_signals(tab.page())
        tab.urlChanged.connect(lambda u: self._on_tab_url_changed(tab, u))
        tab.titleChanged.connect(lambda t: self._on_tab_title_changed(tab, t))
        # A new document names itself (its address, until its title) as it
        # commits: the moment a page entered in the address bar takes over.
        tab.titleChanged.connect(
            lambda _: tab.is_loading and self._focus_committed(tab)
        )
        tab.loadProgress.connect(lambda p: self._on_load_progress(tab, p))
        tab.loadStarted.connect(lambda: self._on_load_started(tab))
        tab.loadFinished.connect(lambda ok: self._on_load_finished(tab, ok))
        tab.iconChanged.connect(lambda icon: self._on_tab_icon(tab, icon))
        tab.page().recentlyAudibleChanged.connect(lambda _: self._on_tab_audio(tab))
        tab.page().lifecycleStateChanged.connect(lambda _: self._on_tab_lifecycle(tab))
        tab.page().webAuthUxRequested.connect(self._security_key)
        tab.page().windowCloseRequested.connect(lambda: self._page_closed_itself(tab))
        tab.page().renderProcessTerminated.connect(
            lambda status, code: self._tab_crashed(tab, status, code)
        )
        webengine.on_load_failed(
            tab.page(), lambda *failed: self._load_failed(tab, *failed)
        )
        self._cover_errors(tab)
        tab.page().audioMutedChanged.connect(lambda _: self._on_tab_audio(tab))
        if hasattr(tab.page(), "zoomFactorChanged"):
            tab.page().zoomFactorChanged.connect(lambda _: self._update_zoom())

    def _disconnect_tab(self, tab):
        for owner, names in ((tab, self.TAB_SIGNALS), (tab.page(), self.PAGE_SIGNALS)):
            for name in names:
                signal = getattr(owner, name, None)
                if signal is None:
                    continue
                try:
                    signal.disconnect()
                except TypeError:
                    pass

    def _live_movable(self, tab):
        """Whether the page itself, with its history and state, can move."""
        delegated = self._live_tasks is not None and (
            tab.agent_tab_id in self._live_tasks.live_tabs.offers
        )
        return (
            not tab.workspace_name
            and not getattr(tab, "agent_panel", False)
            and tab.native_panel is None
            and webengine.devtools_of(tab.page()) is None
            and not delegated
            and not (self.web_chat_dock and self.web_chat_dock.view is tab)
        )

    def _release_tab(self, tab):
        """Take a tab out of this window without destroying its page."""
        index = self.tabs.index(tab)
        active = self.tabs[self.current_tab_index]
        self._disconnect_tab(tab)
        self.tabs.pop(index)
        self.tab_bar.remove_tab(index)
        self.tab_layout.removeWidget(tab)
        split_ended = bool(self.split_pair and tab in self.split_pair)
        if split_ended:
            self.split_pair = None
        if active is tab:
            self.current_tab_index = min(index, len(self.tabs) - 1)
            self._switch_tab(self.current_tab_index)
        else:
            self.current_tab_index = self.tabs.index(active)
            if split_ended:  # The side left behind shows alone.
                self._switch_tab(self.current_tab_index)
            else:
                self.tab_bar.set_current_tab(self.current_tab_index)
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def _adopt_tab(self, tab, state, index=None):
        """Show a live tab released by another window of this profile."""
        tab.setParent(self.tab_container)
        tab.browser_window = self
        self.tab_layout.addWidget(tab)
        self._connect_tab(tab)
        if index is None:
            index = len(self.tabs)
        index = max(self._pinned_count(), min(index, len(self.tabs)))
        self.tabs.insert(index, tab)
        self.tab_bar.insert_tab(index, tab.title() or state.title)
        self.tab_bar.set_tab_icon(index, tab.icon())
        self.tab_bar.set_tab_state(index, url=self._tab_url(tab))
        from browser.profiles import container_tabs

        container_tabs.mark(self, tab)
        tab.group = tab.group_id = None
        tab.pinned = False
        if state.pinned:
            self._set_pinned(tab, True)
        if state.keep_loaded:
            self._set_keep_loaded(tab, True)
        elif state.group:
            self._set_tab_group_existing(self.tabs.index(tab), state.group)
        self._switch_tab(self.tabs.index(tab))
        tab.show()
        self._save_current_tabs()

    def _same_profile_windows(self):
        return [
            widget
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, BrowserWindow)
            and widget is not self
            and not sip.isdeleted(widget)
            and not widget._closing
            and widget.isVisible()
            and widget.profile_manager.same_profile(self.profile_manager)
        ]

    def _tab_state(self, tab):
        return TabState(
            self._tab_url(tab),
            tab.title() or "New tab",
            tab.group,
            tab.tab_id,
            tab.group_id,
            tab.pinned,
            getattr(tab, "keep_loaded", False),
            container=tab.container,
        )

    def _move_tab(self, tab, target=None, index=None):
        """Reopen a tab in another window of this profile, then remove it here."""
        if tab not in self.tabs or len(self.tabs) <= 1:
            return None
        if target is not None and (
            target is self
            or not target.profile_manager.same_profile(self.profile_manager)
        ):
            return None
        if getattr(tab, "agent_page", None) is not None:
            return None  # An agent's page stays where its chat showed it.
        state = self._tab_state(tab)
        if self._live_movable(tab):
            # Move the page itself, keeping its history, scroll and form state.
            self._release_tab(tab)
            if target is None:
                target = self._open_window(
                    self.profile_manager.current_profile_name, []
                )
                placeholder = target.tabs[0] if target.tabs else None
                target._adopt_tab(tab, state)
                if placeholder is not None and placeholder is not tab:
                    target._close_tab(target.tabs.index(placeholder), remember=False)
            else:
                target._adopt_tab(tab, state, index)
        else:
            if target is None:
                target = self._open_window(
                    self.profile_manager.current_profile_name, [state]
                )
            else:
                target._receive_tab(state, index)
            # A move is not a close: it never enters Reopen Closed Tab.
            self._close_tab(self.tabs.index(tab), remember=False)
        target.raise_()
        target.activateWindow()
        return target

    def _receive_tab(self, state, index=None):
        if index is None:
            index = len(self.tabs)
        tab = self._new_tab(
            url=state.url,
            title=state.title,
            index=index,
            return_tab=True,
            container=state.container,
        )
        if tab is None or tab not in self.tabs:
            return
        tab.tab_id = state.tab_id
        if state.keep_loaded:
            self._set_keep_loaded(tab, True)
        if state.pinned:
            self._set_pinned(tab, True)
        elif state.group:
            self._set_tab_group_existing(self.tabs.index(tab), state.group)
        self._save_current_tabs()

    def _tab_drag_started(self, token, index):
        if 0 <= index < len(self.tabs):
            while len(_TAB_DRAGS) >= 8:
                _TAB_DRAGS.pop(next(iter(_TAB_DRAGS)))
            _TAB_DRAGS[token] = (self, self.tabs[index])

    def _tab_dropped_here(self, token, index):
        source, tab = _TAB_DRAGS.pop(token, (None, None))
        if source is None or sip.isdeleted(source) or source is self:
            return
        source._move_tab(tab, self, index)

    def _tear_off_tab(self, index):
        from PyQt6.QtGui import QCursor

        point = QCursor.pos()
        # Released over this window (or a cancelled drag): nothing to do.
        if self.frameGeometry().contains(point):
            return
        if 0 <= index < len(self.tabs):
            window = self._move_tab(self.tabs[index])
            if window is not None and not (
                window.isMaximized() or window.isFullScreen()
            ):
                window.move(self._torn_off_place(window, point))

    def _torn_off_place(self, window, point):
        """Where a window torn off at point goes, as in Chrome and Firefox:
        its tab under the pointer, and the whole window on the screen there.
        Put with its corner at the pointer, a tab let go near the screen's
        edge opened a window mostly off the screen."""
        from PyQt6.QtGui import QGuiApplication

        strip = self.tab_bar  # Laid out as the new window's will be.
        grab = strip.mapTo(self, QPoint(0, 0)) + QPoint(
            min(60, strip.width() // 2), min(18, strip.height() // 2)
        )
        grab += self.geometry().topLeft() - self.frameGeometry().topLeft()
        place = point - grab
        screen = QGuiApplication.screenAt(point) or self.screen()
        if screen is None:
            return place
        area = screen.availableGeometry()
        size = window.frameGeometry().size()
        return QPoint(
            max(area.left(), min(place.x(), area.right() + 1 - size.width())),
            max(area.top(), min(place.y(), area.bottom() + 1 - size.height())),
        )

    def _pinned_count(self):
        return sum(1 for tab in self.tabs if tab.pinned)

    def _set_pinned(self, tab, pinned):
        """Pinned tabs stay together at the start and never belong to a group."""
        if tab not in self.tabs or tab.pinned == pinned:
            return
        index = self.tabs.index(tab)
        target = self._pinned_count() - (0 if pinned else 1)
        tab.pinned = pinned
        if pinned:
            tab.group = tab.group_id = None
        self.tab_bar.set_tab_state(index, pinned=pinned)
        if target != index:
            self.tab_bar.move_tab(index, target)
        else:
            self._sync_tab_group_labels()
            self._save_current_tabs()

    def _reload_tab(self, tab):
        if tab in self.tabs:
            if tab is self.tabs[self.current_tab_index]:
                self._reload()
            elif not tab.workspace_name:
                tab.reload()

    def copy_clean_link(self, tab):
        from browser.privacy.link_cleaning import clean_link

        link = clean_link(tab.url().toString(), self.config)
        QApplication.clipboard().setText(link)
        self.status_bar.showMessage(f"Copied {link}", 4000)
        return link

    @staticmethod
    def _saved_history(tab) -> bytes:
        """The tab's Back and Forward pages, for _load_history."""
        from PyQt6.QtCore import QByteArray, QDataStream, QIODevice

        data = QByteArray()
        QDataStream(data, QIODevice.OpenModeFlag.WriteOnly) << tab.history()
        return bytes(data)

    @staticmethod
    def _load_history(tab, pages: bytes) -> None:
        """Give the tab saved Back and Forward pages; it shows the current one."""
        from PyQt6.QtCore import QByteArray, QDataStream, QIODevice

        data = QByteArray(pages)
        QDataStream(data, QIODevice.OpenModeFlag.ReadOnly) >> tab.history()

    def duplicate_with_history(self, tab):
        """A copy of the tab whose Back and Forward lead where the original's do."""
        if tab not in self.tabs or tab.workspace_name:
            return None
        pages = self._saved_history(tab)
        copy = self._new_tab(
            url="about:blank",
            title=tab.title(),
            index=self.tabs.index(tab) + 1,
            return_tab=True,
            container=tab.container,
        )
        if copy is None:
            return None
        self._load_history(copy, pages)
        copy.steed_places = dict(tab.steed_places)
        if tab.group and copy in self.tabs:
            self._set_tab_group_existing(self.tabs.index(copy), tab.group)
        return copy

    # -- split view

    def split_with_next(self):
        """Split view from the menu: the next tab beside this one."""
        web = [t for t in self.tabs if not getattr(t, "agent_panel", False)]
        if len(web) < 2:
            self.status_bar.showMessage(
                "Open another tab to show it beside this one.", 5000
            )
            return
        index = self.current_tab_index
        other = self.tabs[(index + 1) % len(self.tabs)]
        if other is self.tabs[index]:
            other = self.tabs[index - 1]
        self.show_beside(other)

    def show_beside(self, tab):
        """Split view: this tab beside the current one. The two stay paired:
        selecting either shows both, selecting another tab shows it alone."""
        current = self.tabs[self.current_tab_index] if self.tabs else None
        if tab not in self.tabs or tab is current:
            return
        self.split_pair = [current, tab]
        self.split_share = 0.5  # A new split starts even.
        self._switch_tab(self.current_tab_index)

    def _arrange_split(self, beside):
        """The pair side by side, as paired, with the divider between them.
        They share the width as chosen (evenly at first), never by the width
        each page last had: that once squashed a side, or hid it."""
        divider = self.split_divider
        if beside is None or any(
            # A side playing in the Mini Player or docked beside the agent
            # chat stays there.
            tab.parentWidget() is not self.tab_container
            for tab in self.split_pair
        ):
            if divider is not None:
                divider.hide()
            return
        if divider is None:
            from browser.tabs.split_view import SplitDivider

            divider = self.split_divider = SplitDivider(self)
        layout = self.tab_layout
        for position, widget in enumerate(
            (self.split_pair[0], divider, self.split_pair[1])
        ):
            if layout.indexOf(widget) != position:
                layout.removeWidget(widget)
                layout.insertWidget(position, widget)
            policy = widget.sizePolicy()
            if widget is not divider and policy.horizontalPolicy() != (
                QSizePolicy.Policy.Ignored
            ):
                policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
                widget.setSizePolicy(policy)
        divider.apply_style(getattr(self, "_shown_colors", None) or {})
        # As wide as the space around the page card (Style → Lumen), so each
        # side is a card of its own, and never too thin to grab.
        divider.setFixedWidth(max(8, getattr(self, "_card_margin", 0)))
        divider.show()
        self._apply_split_share()

    def _mark_split_tabs(self):
        """The tab strip marks the two tabs of a split, shown or not."""
        pair = self.split_pair or (None, None)
        for index, tab in enumerate(self.tabs):
            side = "left" if tab is pair[0] else "right" if tab is pair[1] else ""
            self.tab_bar.set_tab_state(index, split=side)

    def set_split_share(self, share):
        """The left side's share of the width (0.5: even)."""
        self.split_share = max(0.0, min(1.0, float(share)))
        self._apply_split_share()

    def _apply_split_share(self):
        if self.split_pair:
            left = round(1000 * self.split_share)
            self.tab_layout.setStretchFactor(self.split_pair[0], left)
            self.tab_layout.setStretchFactor(self.split_pair[1], 1000 - left)

    @property
    def split_tab(self):
        """The tab shown beside the current one, or None when the current tab
        is not in the split (it shows alone)."""
        pair = getattr(self, "split_pair", None)
        tabs = getattr(self, "tabs", None)
        if not pair or not tabs or not 0 <= self.current_tab_index < len(tabs):
            return None
        current = tabs[self.current_tab_index]
        if current not in pair:
            return None
        other = pair[1] if current is pair[0] else pair[0]
        return other if other in tabs else None

    def close_split_view(self):
        if self.split_pair:
            self.split_pair = None
            self._switch_tab(self.current_tab_index)

    def _focus_changed(self, old, new):
        """Clicking into the other side makes it the current tab."""
        # Connected while the window is still being built.
        if sip.isdeleted(self) or getattr(self, "_closing", True) or new is None:
            return
        if new is self.address_bar.address_input:
            from browser.window import tips

            tips.offer(self, "address", self.address_bar)
        split = getattr(self, "split_tab", None)
        if (
            split is not None
            and split in self.tabs
            and split.parentWidget() is self.tab_container  # Not the Mini Player.
            and split.isAncestorOf(new)
        ):
            self._switch_tab(self.tabs.index(split))

    # -- profiles for sites

    def site_profile(self, host):
        """The profile a site always opens in, if it has a rule."""
        from browser.privacy import privacy

        rules = self.config.get("site_profiles", {}) or {}
        site = privacy.site_of(host)
        while site:
            if site in rules:
                return rules[site]
            site = site.partition(".")[2] if "." in site else ""
        return None

    def set_site_profile(self, host, profile):
        from browser.privacy import privacy

        rules = dict(self.config.get("site_profiles", {}) or {})
        site = privacy.site_of(host)
        if profile:
            rules[site] = profile
        else:
            rules.pop(site, None)
        self.config.set("site_profiles", rules)

    def follow_site_rule(self, tab, url):
        """Open url in its site's profile; True when it went there."""
        profile = self.site_profile(url.host())
        current = self.profile_manager.current_profile_name
        if (
            not profile
            or profile == current
            or is_private(current)
            or profile not in self.profile_manager.list_profiles()
        ):
            return False
        window = self._window_for_profile(profile)
        window._new_tab(url=url.toString())
        window.raise_()
        window.activateWindow()
        self.status_bar.showMessage(f"Opened in the {profile} profile.", 5000)
        # A new or blank tab, opened only for this page, has nothing left to show.
        shown = tab.url().scheme() if tab in self.tabs else ""
        if shown not in ("http", "https", "file") and len(self.tabs) > 1:
            QTimer.singleShot(0, lambda: self._close_tab_object(tab))
        return True

    def _window_for_profile(self, profile):
        if is_private(profile):
            # Incognito (or the private profile): its window you used last,
            # else a new one.
            return self._incognito_window(profile) or self._open_window(
                profile, fresh=True
            )
        target = next(
            (
                w
                for w in QApplication.topLevelWidgets()
                if isinstance(w, BrowserWindow)
                and w is not self
                and not w._closing
                and w.profile_manager.current_profile_name == profile
            ),
            None,
        )
        return target or self._open_window(profile)

    def send_tab_to_profile(self, tab, profile):
        """Open the page in another profile (its own sign-ins), and close it here."""
        if tab not in self.tabs or profile == self.profile_manager.current_profile_name:
            return None
        url, title = tab.url().toString(), tab.title()
        target = self._window_for_profile(profile)
        opened = target._new_tab(url=url, title=title, return_tab=True)
        target.raise_()
        target.activateWindow()
        if len(self.tabs) > 1:
            self._close_tab_object(tab)
        return opened

    def _duplicate_tab(self, tab):
        if tab not in self.tabs:
            return
        index = self.tabs.index(tab)
        copy = self._new_tab(
            url=self._tab_url(tab),
            title=tab.title(),
            index=index + 1,
            return_tab=True,
            container=tab.container,
        )
        if copy is not None and tab.group and copy in self.tabs:
            self._set_tab_group_existing(self.tabs.index(copy), tab.group)

    def _close_tab_object(self, tab):
        if tab in self.tabs:
            self._close_tab(self.tabs.index(tab))

    def _close_tabs_except(self, keep):
        for tab in list(self.tabs):
            if tab is not keep:
                self._close_tab_object(tab)

    def _close_tabs_after(self, anchor):
        if anchor in self.tabs:
            for tab in list(self.tabs[self.tabs.index(anchor) + 1 :]):
                self._close_tab_object(tab)

    def _beside_tab(self, tab, width=420):
        """Where a small box about a tab (width wide) opens, as Chrome's group
        editor does: under the tab strip at the tab (beside side tabs), not
        wherever the menu that asked for it was, and inside the page area,
        never over a panel docked beside it (the agent sidebar)."""
        strip = self.tab_bar
        clicked = getattr(self, "_tab_menu_point", None)
        point = clicked[1] if clicked is not None and clicked[0] is tab else None
        corner = strip.mapToGlobal(QPoint(0, 0))
        if getattr(strip, "vertical", False):
            return QPoint(
                corner.x() + strip.width() + 6,
                (point.y() if point is not None else corner.y() + 40) - 16,
            )
        area = self.tab_container
        right = area.mapToGlobal(QPoint(area.width(), 0)).x() - 8
        left = area.mapToGlobal(QPoint(0, 0)).x() + 8
        x = point.x() - 40 if point is not None else corner.x() + strip.width() // 2
        if point is None:
            x -= width // 2
        return QPoint(
            max(left, min(x, right - width)),
            corner.y() + strip.height() + 4,
        )

    def _handle_group_rename_request(self, tab_index: int, new: bool = False):
        """A tab's group, named and coloured in one small box at the tab: a
        new name makes a group, another group's name joins it. new (Add Tab
        to New Group…): a group of its own even if left unnamed."""
        if not 0 <= tab_index < len(self.tabs):
            return
        tab = self.tabs[tab_index]
        current = None if new else self.tab_manager.groups.get(tab.group_id)
        answer = self._ask_group(tab, current)
        if answer is None or tab not in self.tabs:
            return
        name, color = answer
        tab_index = self.tabs.index(tab)
        if not name and not new:
            self._clear_tab_group(tab_index)
            return
        taken = {group.name for group in self.tab_manager.groups.values()}
        if not name:
            name = next(
                f"Group {n}" if n > 1 else "Group"
                for n in range(1, len(taken) + 2)
                if (f"Group {n}" if n > 1 else "Group") not in taken
            )
        joining = name in taken and (current is None or current.name != name)
        self._set_tab_group_existing(tab_index, name)
        group = self.tab_manager.ensure_group(name)
        if not joining and group.color != color:
            # A group of its own (or this one) takes the colour chosen;
            # joining another keeps that group's.
            self.set_group_color(group.group_id, color)

    def _ask_group(self, tab, current):
        """The group box at tab, filled in from current (a group, or None):
        (name, colour key) as answered, or None when cancelled."""
        from browser.tabs.group_dialog import GroupNameDialog

        box = GroupNameDialog(
            self,
            GROUP_COLORS,
            current.name if current else "",
            current.color if current else "",
        )
        box.popup_anchor, box.popup_size = self._beside_tab(tab), (420, 340)
        try:
            if box.exec() != QDialog.DialogCode.Accepted:
                return None
            return box.name.text().strip(), box.chosen_color()
        finally:
            box.deleteLater()

    def _ask_group_color(self, group_id):
        """The group menu's Your own colour…: any colour, as #rrggbb (as a
        container takes one); the tab strip keeps it readable."""
        from browser.surfaces.prompts import InputDialog

        group = self.tab_manager.groups.get(group_id)
        if group is None:
            return
        text, ok = InputDialog.getText(
            self,
            tr("Group colour"),
            tr("Your own colour, as #rrggbb:"),
            text=group.color if group.color.startswith("#") else "",
        )
        if not ok or group_id not in self.tab_manager.groups:
            return
        color = group_color_value(text)
        if not color.startswith("#"):
            self.status_bar.showMessage(tr("Choose a colour like #336699."), 5000)
            return
        self.set_group_color(group_id, color)

    def _set_tab_group_existing(self, tab_index: int, group_name: str):
        if 0 <= tab_index < len(self.tabs) and self.tabs[tab_index].pinned:
            self.status_bar.showMessage("Unpin the tab before adding it to a group.")
            return
        if 0 <= tab_index < len(self.tabs):
            group = self.tab_manager.ensure_group(group_name)
            group.collapsed = False
            tab = self.tabs[tab_index]
            tab.group = group.name
            tab.group_id = group.group_id
            self.tab_manager.save_groups()
            self._join_group(tab)
            self._sync_tab_group_labels()
            self._save_current_tabs()

    def _join_group(self, tab):
        """A tab put in a group goes beside the group's other tabs, as in other
        browsers, so the group stays one run of tabs under one name."""
        members = [
            i
            for i, other in enumerate(self.tabs)
            if other.group_id == tab.group_id and other is not tab
        ]
        index = self.tabs.index(tab)
        if not members or index - 1 in members or index + 1 in members:
            return
        last = members[-1]
        self.tab_bar.move_tab(index, last if index < last else last + 1)

    def _clear_tab_group(self, tab_index: int):
        if not 0 <= tab_index < len(self.tabs):
            return
        self.tabs[tab_index].group = None
        self.tabs[tab_index].group_id = None
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def _sync_tab_group_labels(self):
        dirty = self._normalize_groups()
        self.tab_bar.available_groups = [
            group.name for group in self.tab_manager.groups.values()
        ]
        visible_indices = []
        for i, tab in enumerate(self.tabs):
            self.tab_bar.set_tab_group(i, tab.group)
            group = self.tab_manager.groups.get(tab.group_id)
            # A folded group shows only its chip, as in Chrome (it kept its
            # first tab, so folding a group of one changed nothing but the
            # chip: everyday review, round 12).
            visible = not (group and group.collapsed)
            self.tab_bar.set_tab_visible(i, visible)
            if visible:
                visible_indices.append(i)
        self.tab_bar.set_collapsed_groups(
            group.name for group in self.tab_manager.groups.values() if group.collapsed
        )
        self.tab_bar.set_group_colors(
            {
                group.name: group_color_hex(group.color)
                for group in self.tab_manager.groups.values()
                if group_color_hex(group.color)
            }
        )
        if (
            self.tabs
            and visible_indices
            and self.current_tab_index not in visible_indices
        ):
            # The nearest tab shown, after it first.
            self._switch_tab(
                min(
                    visible_indices,
                    key=lambda i: (
                        i < self.current_tab_index,
                        abs(i - self.current_tab_index),
                    ),
                )
            )
        if dirty:
            # Only write when something actually changed: this runs on every
            # label refresh, and an fsync per navigation is needless I/O.
            self.tab_manager.save_groups()

    def _normalize_groups(self):
        """Reconcile tab labels with stored groups; report whether it changed.

        This runs on a read path, so it must not write to disk unless a group
        was actually created, renamed, or dropped.
        """
        changed = False
        for tab in self.tabs:
            if tab.group_id in self.tab_manager.groups:
                name = self.tab_manager.groups[tab.group_id].name
                if tab.group != name:
                    tab.group = name
                    changed = True
            elif tab.group_id is not None:
                tab.group = None
                tab.group_id = None
                changed = True
            elif tab.group:
                tab.group_id = self.tab_manager.ensure_group(tab.group).group_id
                changed = True
        return changed

    def rename_group(self, group_id, name):
        if any(
            group.name == name and group.group_id != group_id
            for group in self.tab_manager.groups.values()
        ):
            QMessageBox.warning(
                self, "Tab group", "Another group already has that name."
            )
            return False
        self.tab_manager.groups[group_id].name = name
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()
        self._save_current_tabs()
        return True

    def delete_group(self, group_id):
        self.tab_manager.groups.pop(group_id, None)
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def set_group_color(self, group_id, color):
        # One of the nine by name, or your own as #rrggbb.
        if group_id not in self.tab_manager.groups or (
            color and not group_color_value(color)
        ):
            return
        self.tab_manager.groups[group_id].color = group_color_value(color)
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()

    def save_and_close_group(self, group_id):
        """Keep a group's pages to reopen later, then close its tabs."""
        group = self.tab_manager.groups.get(group_id)
        if group is None or self.tab_manager.private:
            return None
        members = [tab for tab in self.tabs if tab.group_id == group_id]
        pages = [
            {"url": tab.url().toString(), "title": tab.title()}
            | ({"container": tab.container} if tab.container else {})
            for tab in members
            if tab.url().scheme() in ("http", "https", "file")
        ]
        try:
            saved = self.tab_manager.save_closed_group(group, pages)
        except ValueError as error:
            QMessageBox.warning(self, "Save group", str(error))
            return None
        if len(members) == len(self.tabs):
            # The window keeps a tab of its own.
            self._new_tab()
        for tab in members:
            self._close_tab_object(tab)
        self.tab_manager.groups.pop(group_id, None)
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()
        self._save_current_tabs()
        self.status_bar.showMessage(
            f"Saved “{group.name}” — reopen it from Tabs → Saved groups", 6000
        )
        return saved

    def _session_history(self):
        from browser.tabs.session_history import SessionHistory

        if self.tab_manager is None:
            return None
        return SessionHistory(self.tab_manager.profile_dir)

    def _record_session(self, kind):
        """Snapshot every window of this profile, or this window as closed."""
        if self.app_url and kind == "closed":
            return None
        history = self._session_history()
        if history is None or history.private:
            return None
        from dataclasses import asdict

        if kind == "closed_window":
            windows = [self.tab_manager.tab_states]
        else:
            windows = [w for w in self.tab_manager._windows().values() if w]
        groups = [asdict(g) for g in self.tab_manager.groups.values()]
        try:
            return history.record(kind, windows, groups)
        except OSError:
            logger.exception("Could not record the session")
            return None

    def restore_session_entry(self, entry_id):
        """Open an entry's windows (tabs load when selected); a closed window
        leaves the list once reopened."""
        history = self._session_history()
        entry = next((e for e in history.entries() if e["id"] == entry_id), None)
        if entry is None:
            return []
        # Groups the entry's tabs belong to come back too.
        from browser.tabs.tab_manager import TabGroup

        groups = self.tab_manager.groups
        for group in entry["groups"]:
            if group["group_id"] not in groups:
                taken = {g.name for g in groups.values()}
                name, number = group["name"], 2
                while name in taken:
                    name, number = f"{group['name']} {number}", number + 1
                groups[group["group_id"]] = TabGroup(
                    group["group_id"], name, group["collapsed"], group["color"]
                )
        self.tab_manager.save_groups()
        if entry["kind"] == "closed_window":
            history.remove(entry_id)
        profile = self.profile_manager.current_profile_name
        return [self._open_window(profile, states) for states in entry["windows"]]

    def reopen_closed_window(self):
        entry = self._window_to_reopen()
        if entry is None:
            self.status_bar.showMessage("No closed windows to reopen.", 4000)
            return []
        return self.reopen_window_entry(entry["id"])

    def closed_windows(self):
        """This profile's windows shown nowhere, newest first (Tabs → Recently
        Closed Windows): closed while another stayed open, switched to another
        profile (their tabs kept in this profile's session), or from the last
        session and not reopened yet. Each is {id, why, when, tabs}."""
        if self.tab_manager is None or self.tab_manager.private or self.app_url:
            return []
        from datetime import datetime

        found = []
        history = self._session_history()
        for entry in history.entries() if history is not None else []:
            if entry["kind"] != "closed_window":
                continue
            try:
                when = datetime.fromisoformat(entry["saved_at"]).timestamp()
            except ValueError:
                when = 0.0
            found.append(
                {
                    "id": "closed:" + entry["id"],
                    "why": "closed",
                    "when": when,
                    "tabs": [s for w in entry["windows"] for s in w],
                }
            )
        for key, states, when in self.tab_manager.kept_windows():
            why = "away" if key.startswith("away:") else "saved"
            found.append({"id": key, "why": why, "when": when, "tabs": states})
        found.sort(key=lambda entry: entry["when"], reverse=True)
        return found

    def _window_to_reopen(self):
        """The window Ctrl+Shift+T and Reopen Closed Window bring back: the
        last closed, or switched to another profile (not the last session's,
        which Recently Closed Windows lists)."""
        return next((e for e in self.closed_windows() if e["why"] != "saved"), None)

    def reopen_window_entry(self, entry_id):
        """Open a window of Recently Closed Windows; it leaves the list."""
        if entry_id.startswith("closed:"):
            opened = self.restore_session_entry(entry_id.removeprefix("closed:"))
        else:
            # The last session's windows come back where they were (a window
            # switched away is still open there itself).
            frame = (
                self.tab_manager.frame(entry_id)
                if self.tab_manager and entry_id.startswith("saved:")
                else None
            )
            states = self.tab_manager.take_kept(entry_id) if self.tab_manager else None
            profile = self.profile_manager.current_profile_name
            opened = [self._open_window(profile, states, frame=frame)] if states else []
        self._closed_tabs_changed()
        return opened

    def _window_with_id(self, window_id):
        return next(
            (
                w
                for w in QApplication.topLevelWidgets()
                if isinstance(w, BrowserWindow)
                and not sip.isdeleted(w)
                and not w._closing
                and w.browser_window_id == window_id
            ),
            None,
        )

    def _closed_window_label(self, entry):
        """ "Horse - Wikipedia and 9 more · switched to Work"."""
        tabs = entry["tabs"]
        shown = next((s for s in tabs if s.active), tabs[0])
        title = " ".join((shown.title or tr("New tab")).split())
        title = title if len(title) <= 40 else title[:39] + "…"
        if len(tabs) > 1:
            more = len(tabs) - 1
            title = fill(
                trn("{title} and {n} more", "{title} and {n} more", more),
                title=title,
                n=more,
            )
        if entry["why"] == "away":
            window = self._window_with_id(entry["id"].removeprefix("away:"))
            why = (
                fill(
                    tr("switched to {profile}"),
                    profile=profile_title(window.profile_manager.current_profile_name),
                )
                if window is not None
                else tr("its window switched profile")
            )
        elif entry["why"] == "saved":
            why = tr("from your last session")
        else:
            from datetime import datetime

            when = datetime.fromtimestamp(entry["when"])
            today = when.date() == datetime.now().date()
            why = fill(
                tr("closed {time}"),
                time=when.strftime("%H:%M" if today else "%b %d %H:%M"),
            )
        return f"{title} · {why}"

    def _fill_closed_windows_menu(self):
        menu = self.closed_windows_menu
        menu.clear()
        entries = self.closed_windows()[:20]
        for entry in entries:
            action = yours(menu.addAction(self._closed_window_label(entry)))
            action.setToolTip("\n".join(s.title or s.url for s in entry["tabs"][:15]))
            action.triggered.connect(
                lambda _=False, key=entry["id"]: self.reopen_window_entry(key)
            )
        if not entries:
            menu.addAction(tr("No closed windows")).setEnabled(False)

    def _open_session_history(self):
        from browser.tabs.session_history_dialog import SessionHistoryDialog

        if self.tab_manager is None or self.tab_manager.private:
            QMessageBox.information(
                self,
                "Session history",
                f"{self._private_windows()} keep no session history.",
            )
            return None
        dialog = SessionHistoryDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def _save_window_as_session(self, name=None):
        from browser.tabs.named_sessions_dialog import save_window

        return save_window(self, name)

    def open_sessions(self, save=False):
        """Tabs → More tab tools → Sessions…: this profile's named sessions;
        save opens it ready to name a new one (Save session…)."""
        from browser.tabs.named_sessions_dialog import NamedSessionsDialog

        if self.tab_manager is None or self.tab_manager.private:
            QMessageBox.information(
                self, "Sessions", f"{self._private_windows()} keep no sessions."
            )
            return None
        dialog = NamedSessionsDialog(self, save=save)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def save_all_tabs_as_group(self, name=None):
        """Keep this window's web pages as a saved group; the tabs stay open."""
        from datetime import datetime
        from uuid import uuid4

        from browser.tabs.tab_manager import TabGroup

        if self.tab_manager is None or self.tab_manager.private:
            self.status_bar.showMessage(
                f"{self._private_windows()} do not save groups.", 5000
            )
            return None
        if name is None:
            default = "Tabs " + datetime.now().strftime("%b %d %H:%M")
            name, accepted = QInputDialog.getText(
                self, "Save all tabs", "Name the saved group:", text=default
            )
            if not accepted:
                return None
        name = " ".join(str(name).split())[:100] or "Saved tabs"
        pages = [
            {"url": tab.url().toString(), "title": tab.title()}
            | ({"container": tab.container} if tab.container else {})
            for tab in self.tabs
            if tab.url().scheme() in ("http", "https", "file")
            and not tab.workspace_name
        ]
        try:
            saved = self.tab_manager.save_closed_group(
                TabGroup(uuid4().hex, name), pages
            )
        except ValueError as error:
            QMessageBox.warning(self, "Save all tabs", str(error))
            return None
        self.status_bar.showMessage(
            f"Saved {len(saved['tabs'])} tabs as “{name}” (Tabs → Saved groups)", 6000
        )
        return saved

    def open_saved_group(self, group_id):
        """Reopen a saved group; its tabs load when first selected."""
        saved = self.tab_manager.take_saved_group(group_id)
        if saved is None:
            return None
        names = {g.name for g in self.tab_manager.groups.values()}
        name, number = saved["name"], 2
        while name in names:
            name, number = f"{saved['name']} {number}", number + 1
        group = self.tab_manager.ensure_group(name)
        group.color = group_color_value(saved["color"])
        self.tab_manager.save_groups()
        opened = []
        self._restoring_tabs = True
        try:
            for page in saved["tabs"]:
                tab = self._new_tab(
                    url=page["url"],
                    title=page["title"] or page["url"],
                    index=len(self.tabs),
                    return_tab=True,
                    defer=True,
                    container=page.get("container", ""),
                )
                if tab is not None:
                    tab.group, tab.group_id = group.name, group.group_id
                    opened.append(tab)
        finally:
            self._restoring_tabs = False
        self._sync_tab_group_labels()
        if opened:
            self._switch_tab(self.tabs.index(opened[0]))
        self._save_current_tabs()
        return group

    def _workspaces(self):
        from browser.tabs.workspaces import Workspaces

        if self.tab_manager is None or self.tab_manager.private:
            return None
        folder = self.tab_manager.tabs_file.parent
        cached = getattr(self, "_workspace_store", None)
        if cached is None or cached.path.parent != folder:
            cached = self._workspace_store = Workspaces(folder)
            # The open tabs belong to the workspace last switched to.
            self.workspace = cached.current
        return cached

    def _fill_workspaces_menu(self):
        menu = self.workspaces_menu
        menu.clear()
        store = self._workspaces()
        if store is None:
            placeholder(
                menu,
                tr("Not in the private profile")
                if self.profile_manager.current_profile_name == PRIVATE_NAME
                else tr("Not in incognito"),
            )
            return
        for name in store.names():
            action = yours(menu.addAction(name))
            action.setCheckable(True)
            action.setChecked(name == self.workspace)
            action.triggered.connect(lambda _=False, n=name: self.switch_workspace(n))
        menu.addSeparator()
        menu.addAction(tr("New workspace…")).triggered.connect(self.new_workspace)
        menu.addAction(self.switch_workspace_action)
        current = menu.addAction(tr("Rename this workspace…"))
        current.setEnabled(self.workspace != "Main")
        current.triggered.connect(self.rename_workspace)
        agents = menu.addMenu(tr("Agents in this workspace"))
        rule = store.agents(self.workspace)
        for value, label in (
            ("allowed", tr("As my settings say")),
            ("ask", tr("Ask me about everything")),
            ("never", tr("Not allowed")),
        ):
            choice = agents.addAction(label)
            choice.setCheckable(True)
            choice.setChecked(rule == value)
            choice.triggered.connect(
                lambda _=False, v=value: self.set_workspace_agents(v)
            )
        keep = menu.addAction(tr("Keep this tab in every workspace"))
        keep.setCheckable(True)
        current_url = (
            self.tabs[self.current_tab_index].url().toString() if self.tabs else ""
        )
        keep.setChecked(current_url in store.everywhere)
        keep.setEnabled(current_url.startswith("http"))
        keep.triggered.connect(lambda: store.toggle_everywhere(current_url))
        remove = menu.addAction(tr("Delete this workspace…"))
        remove.setEnabled(self.workspace != "Main")
        remove.triggered.connect(self.delete_workspace)

    def choose_workspace(self):
        """Type to find a workspace among many, or a new name to make one."""
        store = self._workspaces()
        if store is None:
            return
        names = store.names()
        name, ok = QInputDialog.getItem(
            self,
            "Switch workspace",
            "Workspace (type a new name to make one):",
            names,
            names.index(self.workspace) if self.workspace in names else 0,
            True,
        )
        if not ok or not name.strip():
            return
        if name.strip() not in names:
            try:
                name = store.create(name)
            except ValueError as error:
                QMessageBox.information(self, "Workspaces", str(error))
                return
        self.switch_workspace(name.strip())

    def new_workspace(self):
        store = self._workspaces()
        if store is None:
            return
        name, ok = QInputDialog.getText(self, "New workspace", "Name it:")
        if not ok:
            return
        try:
            name = store.create(name)
        except ValueError as error:
            QMessageBox.information(self, "Workspaces", str(error))
            return
        self.switch_workspace(name)
        self._show_workspace()

    def switch_workspace(self, name):
        """Put this window's web tabs away under the current workspace and
        open the other workspace's tabs (each loads when you look at it)."""
        store = self._workspaces()
        if store is None or name == self.workspace or name not in store.spaces:
            return
        leaving = [
            tab
            for tab in self.tabs
            if tab.url().scheme() in ("http", "https", "file")
            and not tab.workspace_name
            and tab.url().toString() not in store.everywhere
        ]
        store.put_away(
            self.workspace,
            [
                {"url": t.url().toString(), "title": t.title()}
                | ({"container": t.container} if t.container else {})
                for t in leaving
            ],
        )
        opening = store.take(name)
        self.workspace = store.current = name
        store.put_away(name, [])
        self._restoring_tabs = True
        try:
            first = None
            for page in opening:
                tab = self._new_tab(
                    url=page["url"],
                    title=page["title"] or page["url"],
                    index=len(self.tabs),
                    return_tab=True,
                    defer=True,
                    container=page.get("container", ""),
                )
                first = first or tab
            if first is None:
                first = self._new_tab(return_tab=True)
        finally:
            self._restoring_tabs = False
        for tab in leaving:
            if tab in self.tabs:
                self._close_tab(self.tabs.index(tab), remember=False)
        if first in self.tabs:
            self._switch_tab(self.tabs.index(first))
        self._save_current_tabs()
        self._update_window_title()
        self.status_bar.showMessage(f"Workspace: {name}", 3000)
        self._show_workspace()

    def _show_workspace(self):
        """The switcher beside the address: shown once there are two or more."""
        store = self._workspaces()
        if not hasattr(self, "address_bar"):
            return
        many = store is not None and len(store.spaces) > 1
        self.address_bar.show_workspace(self.workspace if many else None)

    def workspace_agents(self):
        """What agents may do in this window's workspace."""
        store = self._workspaces()
        return store.agents(self.workspace) if store is not None else "allowed"

    def set_workspace_agents(self, rule):
        store = self._workspaces()
        if store is not None:
            store.set_agents(self.workspace, rule)
            if self.agent_sidebar is not None:
                self.agent_sidebar.refresh()

    def rename_workspace(self):
        store = self._workspaces()
        if store is None or self.workspace == "Main":
            return
        name, ok = QInputDialog.getText(
            self, "Rename workspace", "New name:", text=self.workspace
        )
        if not ok:
            return
        try:
            self.workspace = store.current = store.rename(self.workspace, name)
            store.put_away(self.workspace, store.spaces[self.workspace]["tabs"])
        except ValueError as error:
            QMessageBox.information(self, "Workspaces", str(error))
            return
        self._update_window_title()

    def delete_workspace(self):
        """Delete this workspace: its open tabs move to Main."""
        store = self._workspaces()
        if store is None or self.workspace == "Main":
            return
        gone = self.workspace
        self.workspace = store.current = "Main"
        main = store.take("Main")
        self._restoring_tabs = True
        try:
            for page in main:
                self._new_tab(
                    url=page["url"],
                    title=page["title"] or page["url"],
                    index=len(self.tabs),
                    defer=True,
                )
        finally:
            self._restoring_tabs = False
        store.delete(gone)
        self._show_workspace()
        self._save_current_tabs()
        self._update_window_title()

    def _fill_saved_groups_menu(self):
        menu = self.saved_groups_menu
        menu.clear()
        saved = self.tab_manager.saved_groups() if self.tab_manager else []
        if not saved:
            placeholder(
                menu, tr("No saved groups (right-click a group → Save and close group)")
            )
            return
        for group in saved:
            count = len(group["tabs"])
            entry = menu.addMenu(
                fill(
                    trn("{name} ({n} tab)", "{name} ({n} tabs)", count),
                    name=group["name"],
                    n=count,
                )
            )
            yours(entry.menuAction())
            entry.addAction(
                tr("Open"), lambda gid=group["group_id"]: self.open_saved_group(gid)
            )
            entry.addAction(
                tr("Delete"),
                lambda gid=group["group_id"]: self.tab_manager.delete_saved_group(gid),
            )

    def toggle_group(self, group_id):
        """Fold a group away (all its tabs, as in Chrome) or open it again.
        Folding the group of the tab in front shows the nearest tab outside
        it first, the next one after the group, else the one before; with
        no other tab, a new one."""
        group = self.tab_manager.groups[group_id]
        if not group.collapsed and 0 <= self.current_tab_index < len(self.tabs):
            if self.tabs[self.current_tab_index].group_id == group_id:
                outside = self._nearest_tab_outside(group_id)
                if outside is None:
                    self._new_tab(index=len(self.tabs))
                else:
                    self._switch_tab(outside)
        group.collapsed = not group.collapsed
        self.tab_manager.save_groups()
        self._sync_tab_group_labels()

    def _nearest_tab_outside(self, group_id):
        """The index of the tab nearest the current one that is shown and
        not in group_id, after it first; None if there is none."""
        current = self.current_tab_index

        def shown(i):
            tab = self.tabs[i]
            group = self.tab_manager.groups.get(tab.group_id)
            return tab.group_id != group_id and not (group and group.collapsed)

        after = [i for i in range(current + 1, len(self.tabs)) if shown(i)]
        before = [i for i in range(current - 1, -1, -1) if shown(i)]
        return (after or before or [None])[0]

    def _toggle_current_tab_group(self):
        if 0 <= self.current_tab_index < len(self.tabs):
            group_id = self.tabs[self.current_tab_index].group_id
            if group_id in self.tab_manager.groups:
                self.toggle_group(group_id)

    def _toggle_named_group(self, name):
        group = self.tab_manager.ensure_group(name)
        self.toggle_group(group.group_id)

    def move_group(self, group_id, position=0):
        members = [tab.tab_id for tab in self.tabs if tab.group_id == group_id]
        for offset, tab_id in enumerate(members):
            index = next(i for i, tab in enumerate(self.tabs) if tab.tab_id == tab_id)
            self.tab_bar.move_tab(index, min(position + offset, len(self.tabs) - 1))
        self._sync_tab_group_labels()
        self._save_current_tabs()

    def organize_tabs(self):
        """Your agent proposes groups and spots duplicates; you apply it."""
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return
        from browser.tabs.tab_organizer import OrganizeDialog

        tabs = [t for t in self.tabs if t.url().scheme() in ("http", "https")]
        if len(tabs) < 2:
            self.status_bar.showMessage("Open a few web pages to organize.", 5000)
            return
        from browser.agents.providers.assistant_choice import ensure

        # Quick jobs use your sidebar agent (Settings → Agents → Quick jobs).
        ensure(
            self,
            lambda _command: (
                not self._closing
                and self._present_dialog(OrganizeDialog(self, tabs), modal=False)
            ),
        )

    def start_errand(self, name):
        """New Tab's errands: the tabs to summarise, or a few questions in
        order (which page, then the rest) before your assistant starts."""
        if name == "tabs":
            self.compare_tabs(summarise=True)
            return None
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return None
        from browser.newtab.errands import ErrandDialog

        dialog = ErrandDialog(self, name, FILL_FORM)
        self._present_dialog(dialog, modal=False)
        return dialog

    def compare_tabs(self, summarise=False):
        """The text of the tabs you pick, in a message to your agent."""
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return
        from browser.tabs.compare_tabs import CompareDialog

        pages = sum(t.url().scheme() in ("http", "https") for t in self.tabs)
        if pages < (1 if summarise else 2):
            self.status_bar.showMessage(
                "Open a web page first."
                if summarise
                else "Open two or more web pages to compare.",
                5000,
            )
            return
        self._present_dialog(
            CompareDialog(self, summarise=summarise is True), modal=False
        )

    def _manage_tab_groups(self):
        return self._open_management("tab-groups")

    def _view_cookies(self):
        return self._open_management("cookies")

    def _clear_all_cookies(self):
        if not self.cookie_manager:
            return
        reply = QMessageBox.question(
            self,
            "Clear cookies",
            "Delete all cookies for this profile?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.profile_manager.protect_cookie_deletion()
            self.cookie_manager.clear_all_cookies()

    # ---------- Tab Bar group display updates ----------
    def _refresh_all_tab_bar_groups(self):
        # Live tabs are the source of truth for labels; saved state can lag
        # behind the window that most recently wrote it.
        self._sync_tab_group_labels()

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

    # ---------- Close handling ----------
    def closeEvent(self, event):
        if self._closing:
            event.accept()
            return
        from browser.engine import memory_trim

        memory_trim.schedule()
        # Downloads are shared by every window on this registry, so the decision is
        # "will closing this window cancel live downloads?" That is true exactly
        # when every owner is being closed; otherwise the remaining window keeps
        # them running and there is nothing to confirm.
        # Closing a window closes only that window (windows it opened stay).
        closing_owners = {self.profile_manager}
        if (
            self.profile_manager.registry.owners <= closing_owners
            and self.download_manager.active()
        ):
            reply = QMessageBox.question(
                self,
                "Active downloads",
                "Closing will cancel active downloads. Close anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # An extension just installed or switched on may still be starting its
        # background; Qt WebEngine crashes if the profile goes before then.
        # Wait for it (a second close goes ahead anyway).
        extensions = getattr(self.profile_manager.registry, "extensions", None)
        if (
            extensions is not None
            and self.profile_manager.registry.owners <= closing_owners
            and not getattr(self, "_waited_for_extensions", False)
        ):
            starting = extensions.unsettled()
            if starting:
                self._waited_for_extensions = True
                event.ignore()
                self.status_bar.showMessage(
                    f"Finishing setting up {', '.join(starting)}… Steed closes "
                    "when it is ready (close again to quit now).",
                    0,
                )
                extensions.settled.connect(
                    lambda: (
                        None
                        if sip.isdeleted(self) or self._closing
                        else QTimer.singleShot(0, self.close)
                    ),
                    Qt.ConnectionType.SingleShotConnection,
                )
                return
        # Let sites save state before their pages are destroyed below.
        from browser.engine.page_unload import run_unload_handlers_now

        run_unload_handlers_now([tab.page() for tab in self.tabs])
        if self._closing or sip.isdeleted(self):
            event.accept()
            return
        self._closing = True
        if self.__dict__.get("_margin_notes") is not None:
            self._margin_notes.close()  # Their questions stop.
        if self._dictation is not None:
            self._dictation.cancel()
        if self._web_speech is not None:
            self._web_speech.abort()
        if self._html_menu is not None:
            self._html_menu.close()
        for host in list(self._html_dialogs):
            host.reject()
        self.permission_bubbles.close_all()
        if self.settings_dialog is not None:
            self.settings_dialog.reject()
        if self.data_panels_dock is not None:
            self.data_panels_dock.refresh()
            self.data_panels_dock.dispose()
        if self.app_panel is not None:
            self.app_panel.dispose()
        if self.web_chat_dock is not None:
            self.web_chat_dock.dispose()
        if self.file_library_dialog is not None:
            self.file_library_dialog.reject()
        if self.agent_sidebar is not None:
            self.agent_sidebar.detach()
        self.find_bar.close_find(clear_query=True)
        self.find_bar.set_page(None)
        self.tab_bar.dispose()
        self.devtools.dispose()
        if self._palette is not None:
            self._palette.dispose()
        if self._tab_map is not None:
            self._tab_map.dispose()
        if self.history is not None:
            self.history.changed.disconnect(self._refresh_address_history)

        self._save_current_tabs()
        # Quitting, or the desktop session ending (logging out closes each
        # window in turn): every window stays in the session to restore.
        app = QApplication.instance()
        if app is not None and app.isSavingSession():
            self._keep_session = True
        if not self._keep_session:
            # The profiles still open: a window closed now does not come back.
            self._record_open_profiles(closing=True)
        # Before leaving the session: a window closed while others stay open
        # can be reopened; quitting records the whole session once more.
        others_open = self.tab_manager is not None and self.tab_manager.others_open()
        self._record_session(
            "closed_window" if others_open and not self._keep_session else "snapshot"
        )
        self.config.update(
            {"window_width": self.width(), "window_height": self.height()}
        )

        # Windows this one opened carry on by themselves.
        for win in list(self._child_windows):
            if not sip.isdeleted(win) and win._opener is self:
                win._opener = None
        self._child_windows = []
        if self.tab_manager is not None and not self.profile_manager.is_private():
            # Kept for next start when quitting, or when it is the profile's
            # last window; otherwise it is a closed window (Reopen Closed Window).
            self.tab_manager.release(keep=self._keep_session or not others_open)
            if others_open and not self._keep_session:
                self._profile_windows_changed(self.profile_manager.current_profile_name)

        from browser.agents.approvals.task_watch import TaskWatchDialog

        for watcher in self.findChildren(TaskWatchDialog):
            watcher.close()

        for host, kept_in in {
            (tab.url().host(), getattr(tab, "container", "")) for tab in self.tabs
        }:
            self._site_left(host, closing=True, container=kept_in)
        self._clear_on_exit()
        if self.cookie_manager is not None:
            self.cookie_manager.close()
            self.cookie_manager = None
        # On a real screen each page gives back its graphics surface as it is
        # destroyed (tens of milliseconds a tab); go away first, then clean up.
        self.hide()
        for tab in list(self.tabs):
            # Their unload handlers already ran above.
            self._dispose_tab(tab, unload=False)

        self.tabs.clear()
        self.current_tab_index = 0
        # Qt requires pages to be destroyed before their profiles. Profile
        # destruction also flushes the engine's persistent cookies and storage.
        # Include tabs already awaiting deferred deletion after a profile switch.
        # Explicit destruction here also works while a nested dialog is closing.
        for tab in self.tab_container.findChildren(BrowserTab):
            sip.delete(tab)
        page = getattr(self, "_retry_page", None)
        if page is not None and not sip.isdeleted(page):
            sip.delete(page)
        # Extension popups, open or awaiting deferred deletion, likewise.
        from browser.extensions.extension_popup import ExtensionPopup, PopupPage

        for popup in self.findChildren(ExtensionPopup):
            popup.close()
        for page in self.findChildren(PopupPage):
            sip.delete(page)
        # Clearing jobs still running (or awaiting deletion) likewise.
        from browser.profiles.site_data import SiteDataJob

        for job in self.findChildren(SiteDataJob):
            job.dispose()
            for page in job.findChildren(webengine.Page):
                sip.delete(page)
        self.profile_manager.close()

        event.accept()

    def _on_fullscreen_requested(self, request, page=None):
        # toggleOn describes the requested state, not whether to invert ours.
        entering = request.toggleOn()
        request.accept()
        if entering:
            self._enter_fullscreen(page)
        else:
            self._exit_fullscreen()

    def _fullscreen_view(self, page=None):
        """The view of the page asking for full screen (the current tab when
        it is not known)."""
        view = webengine.view_for(page) if page is not None else None
        if view is None and 0 <= self.current_tab_index < len(self.tabs):
            view = self.tabs[self.current_tab_index]
        return view

    def _beside_fullscreen(self, view):
        """Everything shown around a page: the tab strip, toolbar, bookmarks
        bar and other bars, docked panels (the agent chat…), DevTools, the
        other side of a split view, and the menu and status bars."""
        # The find box too, floating over the page outside the layouts.
        widgets = [self.menuBar(), self.statusBar(), self.tab_bar, self.find_bar]
        for layout, page in (
            (self.chrome_layout, self._page_block()),
            (self.tab_layout, view),
        ):
            for index in range(layout.count()):
                widget = layout.itemAt(index).widget()
                if widget is not page:
                    widgets.append(widget)
        widgets.extend(
            self.content_area.widget(index)
            for index in range(self.content_area.count())
            if self.content_area.widget(index) is not self.tab_container
        )
        widgets.extend(
            dock
            for host in (self, self._docks())
            if host is not None
            for dock in host.findChildren(
                QDockWidget, options=Qt.FindChildOption.FindDirectChildrenOnly
            )
            if not dock.isFloating()
        )
        return [widget for widget in dict.fromkeys(widgets) if widget is not None]

    def _enter_fullscreen(self, page=None):
        if self._was_fullscreen:
            return
        self._was_fullscreen = True
        view = self._fullscreen_view(page)
        self._fullscreen_page = view.page() if view is not None else page

        self._saved_window_state = self.windowState()
        self._saved_geometry = self.geometry()
        # Only the page shows, over the whole screen; what is hidden here
        # comes back on leaving. The keyboard goes to the page first, so it
        # never lands in what hides (the other side of a split would take
        # over as the current tab).
        if view is not None:
            view.setFocus()
        self._fullscreen_hidden = [
            widget for widget in self._beside_fullscreen(view) if widget.isVisible()
        ]
        for widget in self._fullscreen_hidden:
            widget.hide()
        compact = getattr(self, "compact", None)
        if compact is not None:
            compact.overlay.hide()
        self._card_shown(False)  # The video fills the screen, edge to edge.

        self.showFullScreen()
        # Shown over the page while the status bar is hidden.
        self.status_bar.showMessage("Press Esc to exit full screen", 4000)

    def _leave_fullscreen(self):
        """Esc, F11 or another tab: the page leaves full screen too."""
        page = getattr(self, "_fullscreen_page", None)
        if page is not None and not sip.isdeleted(page):
            webengine.trigger(page, "exit_fullscreen")
        self._exit_fullscreen()

    def _exit_fullscreen(self):
        if not self._was_fullscreen:
            return
        self._was_fullscreen = False
        self._fullscreen_page = None

        self.showNormal()
        self._card_shown(getattr(self, "_lumen", False))

        if self._saved_window_state is not None:
            self.setWindowState(self._saved_window_state)
        if self._saved_geometry is not None:
            self.setGeometry(self._saved_geometry)

        hidden, self._fullscreen_hidden = self._fullscreen_hidden, []
        for widget in hidden:
            if not sip.isdeleted(widget):
                widget.show()
        self.find_bar.page_loaded()
        self.status_bar.clearMessage()
        self._apply_page_style()

    def keyPressEvent(self, event):
        if self._was_fullscreen and event.key() == Qt.Key.Key_Escape:
            self._leave_fullscreen()
            event.accept()
            return
        super().keyPressEvent(event)

    def _open_settings(self, section="general", *, intent="", _dialog_only=False):
        """Settings in its tab, from every menu (New Tab's ☰ and right-click
        menus too: one way everywhere, everyday review, round 10)."""
        if self._closing:
            return
        if not _dialog_only:
            self._new_tab(url="steed:settings")
            if self.settings_dialog is not None:
                self.settings_dialog.open_section(
                    section if isinstance(section, str) else "general", intent=intent
                )
            return self.settings_dialog
        if self.settings_dialog is None:
            try:
                dialog = SettingsDialog(
                    self.config,
                    self,
                    self.profile_manager.current_profile.httpUserAgent(),
                )
            except (OSError, ValueError, RuntimeError):
                QMessageBox.warning(
                    self, "Settings", "The settings workspace could not be opened."
                )
                return
            self.settings_dialog = dialog
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.applied.connect(self._settings_applied)
            dialog.finished.connect(lambda: setattr(self, "settings_dialog", None))
            dialog.finished.connect(lambda: self._workspace_finished(dialog))
        self.settings_dialog.open_section(
            section if isinstance(section, str) else "general", intent=intent
        )
        if _dialog_only:
            return self.settings_dialog

    def _open_page_style(self, section=None):
        """Style, in its tab from every menu; section: a part of it to open
        at ("layout")."""
        tab = self._new_tab(url="steed:style", return_tab=True)
        self._show_section(tab, section)
        return tab

    def _show_section(self, tab, section):
        """Show a part of Steed's page in tab (Style's Layout, Settings →
        Everything)."""
        if not section or tab is None:
            return
        if tab.workspace_name == "settings" and self.settings_dialog is not None:
            self.settings_dialog.open_section(section)
        elif tab.workspace_name == "style" and hasattr(
            tab.workspace_controller, "show_section"
        ):
            tab.workspace_controller.show_section(section)

    def _missing_steed_page(self, url):
        """url shows Steed's page for a steed:name that isn't one."""
        name = your_page_name(url)
        return (
            name is not None
            and self.profile_manager.registry.start_pages.your_page(
                self.profile_manager.current_profile_name, name
            )
            is None
        )

    def _show_browser_menu(self):
        """The toolbar's ☰: Steed's menu under the button, as tall as its
        rows and scrolling within the screen; a plain Qt menu in the plain
        interface. Another click on ☰ closes it."""
        from browser.surfaces.interface_mode import native

        if self._closing:
            return None
        button = self.address_bar.menu_btn
        if native():
            # Qt's own button menu from now on: it opens below (or above)
            # the button, scrolls past the screen, and ☰ closes it.
            button.setMenu(self.browser_menu)
            button.showMenu()
            return self.browser_menu
        from browser.surfaces.html_menu import WIDTH

        corner = button.rect().bottomLeft()
        if button.mapTo(self, button.rect().center()).x() > self.width() // 2:
            # A ☰ moved to the right: the menu's right edge on the button's.
            corner = button.rect().bottomRight() - QPoint(WIDTH - 1, 0)
        popup = self._show_html_menu(
            self.browser_menu, button.mapToGlobal(corner), trigger=button
        )
        return popup

    def _show_html_menu(
        self, menu, anchor, *, context=False, beside=None, trigger=None
    ):
        from browser.surfaces.html_menu import HtmlMenu

        if self._closing:
            return
        if self._html_menu is not None:
            self._html_menu.close()
        from browser.surfaces.interface_mode import native

        if native():
            # Plain Qt menu; a one-off right-click menu is freed once it closes.
            if context:
                menu.aboutToHide.connect(
                    menu.deleteLater, Qt.ConnectionType.QueuedConnection
                )
            self._keys_through_menus(menu)
            menu.popup(anchor)
            return menu
        popup = HtmlMenu(
            menu, self, anchor, context=context, beside=beside, trigger=trigger
        )
        if context:
            # One-off right-click menus live only as long as their popup.
            popup.finished.connect(lambda _: menu.deleteLater())
        self._html_menu = popup
        popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        popup.finished.connect(
            lambda _: (
                setattr(self, "_html_menu", None) if self._html_menu is popup else None
            )
        )
        popup.show()
        return popup

    def _present_dialog(self, dialog, *, modal=True, force_html=False):
        from browser.surfaces.html_dialog import HtmlDialog, HtmlPresentation

        if modal and webengine.answering():
            # Inside a page script's answer the engine runs nothing else, so
            # a modal dialog's own page would never load: it shows natively
            # (webengine.answering), and can always be answered.
            if isinstance(dialog, HtmlPresentation):
                return super(HtmlPresentation, dialog).exec()
            return dialog.exec()
        host = getattr(dialog, "_html_host", None)
        aside = []
        if host is None or sip.isdeleted(host) or host.closed:
            host = HtmlDialog(dialog, self, anchor=self._menu_anchor)
            dialog._html_host = host
            aside = self._step_aside(host)
            self._html_dialogs.append(host)
            host.finished.connect(
                lambda _: (
                    self._html_dialogs.remove(host)
                    if host in self._html_dialogs
                    else None
                )
            )
            host.finished.connect(host.deleteLater)
        if modal:
            try:
                return host.exec()
            finally:
                self._step_back(aside)
        if aside:
            host.finished.connect(lambda _: self._step_back(aside))
        host.hold_window()
        host.show()
        host.raise_()
        host.activateWindow()
        return host

    def _step_aside(self, host):
        """Dialogs that step aside for one opened over them (Manage
        extensions: steps_aside) hide until it closes: a shorter one opened
        at the same top left their lower half showing beneath, with a second
        set of buttons that did nothing (round 20 and 21's walks)."""
        found = [
            other
            for other in self._html_dialogs
            if other is not host
            and not sip.isdeleted(other)
            and not other.closed
            and other.isWindow()
            and other.isVisible()
            and getattr(other.source, "steps_aside", False)
        ]
        for other in found:
            other.hide()
        return found

    def _step_back(self, hosts):
        """Those that stepped aside come back once the one over them closed."""
        if self._closing or sip.isdeleted(self):
            return
        for other in hosts:
            if not sip.isdeleted(other) and not other.closed:
                other.show()
                other.raise_()
                other.activateWindow()

    def _open_management(self, name):
        """One of Steed's pages (Downloads, History…) in its tab, as Ctrl+J
        opens Downloads, from every menu: from New Tab's ☰ Downloads was a
        popup over the page and from the toolbar a tab (everyday review,
        round 10)."""
        from browser.surfaces.management_pages import PAGES

        if self._closing or name not in PAGES:
            return
        return self._new_tab(url="steed:" + name, return_tab=True)

    def _embed_workspace(self, tab, name):
        if name == "settings":
            # Back to Settings (from a page it opened in its tab, or a website
            # it was left for) finds it at the section you left; opened
            # afresh, _open_settings says where.
            section = (
                getattr(self.settings_dialog, "_section", None)
                or tab.steed_sections.get("settings")
                or "general"
            )
            controller = self._open_settings(section, _dialog_only=True)
            if controller is None:
                return
            controller.hide()
            panel = controller.surface
        elif name == "style":
            from browser.look.style_page import StylePage

            # At the part it was at (Layout), coming back to it.
            controller = panel = StylePage(self, tab.steed_sections.get("style"))
        elif name == "memory":
            from browser.engine.memory_page import MemoryPage

            controller = panel = MemoryPage(self)
        elif name == "userscripts":
            from browser.custom.user_scripts_page import UserScriptsPage

            controller = panel = UserScriptsPage(self)
        elif name == "features":
            from browser.engine.features_page import FeaturesPage

            controller = panel = FeaturesPage(self)
        elif name == "access":
            from browser.agents.access.access_page import AccessPage

            controller = panel = AccessPage(self)
        elif name == "passwords":
            from browser.passwords.passwords_page import PasswordsPage

            controller = panel = PasswordsPage(self)
        elif name == "apps":
            from browser.custom.apps_page import AppsPage

            controller = panel = AppsPage(self)
        elif name == "config":
            from browser.settings.config_page import ConfigPage

            controller = panel = ConfigPage(self)
        else:
            from browser.surfaces.html_dialog import HtmlDialog, HtmlSettingsDialog
            from browser.surfaces.management_pages import (
                controller as create_controller,
            )

            try:
                source = create_controller(self, name, tab.agent_source)
            except (ValueError, OSError, sqlite3.Error) as error:
                source = HtmlSettingsDialog(self)
                source.page_unavailable = True
                source.setWindowTitle("Page unavailable")
                label = QLabel(str(error))
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                QVBoxLayout(source).addWidget(label)
            source.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            controller = panel = HtmlDialog(source, self, workspace=name)
            source._html_host = controller
            controller.finished.connect(lambda _: self._workspace_finished(controller))
        tab.workspace_name = name
        tab.workspace_controller = controller
        tab.native_panel = panel
        self._steed_page_took_over(tab)
        from browser.surfaces.html_surface import HtmlSurface

        surface = getattr(controller, "surface", None)
        from browser.surfaces.management_pages import PLACES

        if (
            name != "settings"
            and isinstance(surface, HtmlSurface)
            # History, Downloads and Bookmarks are places of their own: the
            # link only where it leads back (shown in the Settings tab).
            and (name not in PLACES or getattr(tab, "workspace_back", None))
        ):
            # Every Steed page is in Settings: a plain way back into it.
            surface.settings_requested.connect(
                lambda tab=tab: self._settings_from_page(tab)
            )
            surface.show_settings_link()
        panel.setParent(tab)
        panel.setGeometry(tab.rect())
        panel.show()
        panel.raise_()
        from browser.surfaces.management_pages import page_title

        self.tab_bar.set_tab_title(self.tabs.index(tab), page_title(name))
        # Its icon is Steed's own for this page.
        self.tab_bar.set_tab_state(self.tabs.index(tab), url="steed:" + name)
        self.address_bar.set_url("steed:" + name)
        self._update_page_actions()
        self._update_zoom()
        self._update_loading_indicator()
        self._update_history_buttons()
        from browser.engine import page_sleep

        # The empty page under it goes once it has loaded (a web page that
        # Back returns to stays).
        page_sleep.release_under(self, tab)

    def _settings_from_page(self, tab):
        """A Steed page's Settings link: Settings at the section that lists
        the page, in the Settings tab if there is one, else here in place of
        the page (Back returns to it)."""
        from browser.surfaces.management_pages import SETTINGS_SECTIONS

        if self._closing or tab not in self.tabs or not tab.workspace_name:
            return
        section = SETTINGS_SECTIONS.get(tab.workspace_name, "everything")
        home = self._settings_tab() or tab
        if home is not tab:
            self._switch_tab(self.tabs.index(home))
        self._show_workspace_in(home, "settings")
        if self.settings_dialog is not None:
            self.settings_dialog.open_section(section)
        self._focus_tab_content(home, field=True)

    def _detach_workspace(self, tab, keep_page=True):
        """keep_page: the tab's own page is needed again (False when another
        of Steed's pages takes this one's place, or the tab closes)."""
        controller = tab.workspace_controller
        name = tab.workspace_name
        if name is None:
            return
        if keep_page:
            from browser.engine import page_sleep

            page_sleep.keep_under(tab)
        if self.find_bar._page is controller.surface.page:
            self.find_bar.set_page(None)
        section = self._steed_section(tab)
        if section:
            # Where it was, for Back (or Reopen Closed Tab) to show it there.
            tab.steed_sections[name] = section
        tab.workspace_name = tab.workspace_controller = tab.native_panel = None
        if tab in self.tabs:
            self.tab_bar.set_tab_state(self.tabs.index(tab), url=tab.url().toString())
        if name == "settings":
            controller.layout().addWidget(controller.surface)
            controller.hide()
        else:
            controller.dispose()
            controller.hide()
            controller.deleteLater()

    def _settings_maybe_unused(self):
        """A tab closed, or left Steed's pages for a web page: Settings is
        kept for Back from a page shown in its tab (and, with its draft,
        across a profile switch), but once no tab leads back to it, it goes
        (hidden, it kept a page process of its own for the rest of the
        session)."""
        if self.settings_dialog is not None:
            QTimer.singleShot(0, self._drop_unused_settings)

    def _drop_unused_settings(self):
        dialog = self.settings_dialog
        if (
            dialog is None
            or self._closing
            or dialog.isVisible()
            or self._settings_tab() is not None
        ):
            return
        dialog.reject()  # Deleted on close; settings_dialog goes back to None.

    def _workspace_finished(self, controller):
        # closeEvent still needs the workspace address for its session snapshot.
        # The normal tab disposal detaches it after saving that snapshot.
        if self._closing:
            return
        from browser.surfaces.management_pages import SAVE_STAYS

        for tab in self.tabs:
            if tab.workspace_controller is controller:
                name = tab.workspace_name
                # Settings' own controller is the dialog: it has no source.
                source = getattr(controller, "source", None)
                saved = (
                    source is not None
                    and source.result() == QDialog.DialogCode.Accepted
                )
                return_to = tab.agent_source if name == "passwords" and saved else None
                self._detach_workspace(tab)
                if return_to in self.tabs:
                    self._switch_tab(self.tabs.index(return_to))
                token = uuid4().hex
                tab.workspace_exit_token = token
                if saved and name != "passwords":
                    # Save, or an action that opened nothing here (running a
                    # skill…), keeps the page, showing it as it is now; only
                    # Cancel and Close leave it.
                    def stay(tab=tab, token=token, name=name):
                        if (
                            not self._closing
                            and tab in self.tabs
                            and getattr(tab, "workspace_exit_token", None) == token
                        ):
                            tab.workspace_exit_token = None
                            self._embed_workspace(tab, name)
                            if name in SAVE_STAYS:
                                self.status_bar.showMessage("Saved.", 4000)

                    QTimer.singleShot(0, stay)
                    return

                def leave(tab=tab, token=token):
                    if (
                        not self._closing
                        and tab in self.tabs
                        and getattr(tab, "workspace_exit_token", None) == token
                    ):
                        back = list(getattr(tab, "workspace_back", ()))
                        if back:
                            # Shown in place of another of Steed's pages (from
                            # Settings): Close goes back there.
                            tab.workspace_exit_token = None
                            tab.workspace_back, tab.workspace_forward = back[:-1], []
                            self._embed_workspace(tab, back[-1])
                            self._focus_tab_content(tab, field=True)
                            self._schedule_tab_save()
                            return
                        self._navigate_tab_to_url(tab, NEW_TAB)

                QTimer.singleShot(0, leave)

    def _set_bar(self, name, visible):
        styles = self.profile_manager.registry.page_style
        profile = self.profile_manager.current_profile_name
        value = styles.get(profile)
        value[name] = visible
        try:
            styles.save(profile, value)
        except (OSError, ValueError):
            QMessageBox.warning(self, "Appearance", "Appearance could not be saved.")
            self._apply_page_style()

    def _reset_page_style(self):
        from PyQt6.QtWidgets import QMessageBox as NativeMessageBox

        from browser.look.page_style import DEFAULTS

        previous = self.styleSheet()
        self.setStyleSheet("")
        try:
            decision = NativeMessageBox.question(
                self,
                "Reset page style?",
                "Reset the root CSS, theme, bar visibility and loading indicator for this profile? Custom page HTML and images are preserved.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
        finally:
            self.setStyleSheet(previous)
        if decision != QMessageBox.StandardButton.Yes:
            return
        try:
            self.profile_manager.registry.page_style.save(
                self.profile_manager.current_profile_name, DEFAULTS
            )
        except (OSError, ValueError):
            QMessageBox.warning(self, "Appearance", "Page style could not be reset.")

    def _apply_page_style(self):
        if self._closing:
            return
        value = self.profile_manager.registry.page_style.get(
            self.profile_manager.current_profile_name
        )
        self.menu_bar_action.setChecked(value["menu_bar"])
        self.status_bar_action.setChecked(value["status_bar"])
        self.glass_action.setChecked(value["glass"])
        self.compact_action.setChecked(value["compact"])
        if getattr(self, "compact", None) is None:
            from browser.window.compact_mode import CompactChrome

            self.compact = CompactChrome(self)
        if self.compact.active != value["compact"]:
            self.compact.enable(value["compact"])
            self._fit_bookmarks_bar()
            self._update_loading_indicator()
            # The page now starts higher or lower: redo the glass picture.
            QTimer.singleShot(0, self._resized)
        if not self.isFullScreen():
            self.menuBar().setVisible(value["menu_bar"])
            self.status_bar.setVisible(self._status_bar_wanted())
        indicator = self.loading_indicator
        indicator.setTextVisible(value["loading_percent"])
        indicator.setFormat("%p%")
        indicator.setFixedHeight(
            max(18 if value["loading_percent"] else 1, value["loading_height"])
        )
        indicator.setStyleSheet(
            "QProgressBar { border: 0; border-radius: 0; background: transparent; text-align: center; }"
            "QProgressBar::chunk { border-radius: 0; background: "
            + value["loading_color"]
            + "; }"
        )
        self._update_loading_indicator()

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

    def _appearance_changed(self):
        if self._closing:
            return
        self.apply_dark_mode()
        self._apply_page_style()
        if self.settings_dialog is not None:
            self.settings_dialog.refresh()
        for tab in self.tabs:
            if tab.workspace_name and tab.workspace_name != "settings":
                tab.workspace_controller.publish()
        self._start_page_changed(self.profile_manager.current_profile_name)

    def _show_safety_warning(self, tab, url, danger):
        from browser.privacy.safe_browsing import warning_page

        if self._closing or tab not in self.tabs:
            return
        token = secrets.token_hex(16)
        tab.safety = (token, url)
        tab.setHtml(warning_page(url, danger, token), QUrl("steed://safety/warning"))

    def _safety_action(self, tab, url):
        if self._closing or tab not in self.tabs:
            return
        query = dict(parse_qsl(url.query(QUrl.ComponentFormattingOption.FullyEncoded)))
        if url.path() == "/back":
            if tab.history().canGoBack():
                tab.back()
            else:
                tab.setUrl(QUrl(self.config.get("new_tab_page", NEW_TAB) or NEW_TAB))
        elif url.path() == "/proceed":
            token, target = getattr(tab, "safety", (None, None))
            # Only the warning shown in this tab can let its own site through.
            if token is None or query.get("token") != token:
                return
            tab.safety = (None, None)
            self.profile_manager.registry.safe_browsing.allow(target)
            tab.setUrl(target)

    def _updates_known(self):
        notice = self.profile_manager.registry.updates.notice()
        if notice and not self._closing and self.isActiveWindow():
            told = getattr(self.profile_manager.registry, "_updates_told", "")
            if told != notice:
                self.profile_manager.registry._updates_told = notice
                self.status_bar.showMessage(notice, 15000)

    def _download_blocked(self, name, danger):
        from browser.privacy.safe_browsing import REASONS

        if not self._closing and self.isActiveWindow():
            QMessageBox.warning(
                self,
                "Download stopped",
                f"Steed did not download “{name}”: the site is listed as "
                f"{REASONS.get(danger, 'dangerous')}.",
            )

    def _spellcheck_failed(self, why):
        if not self._closing and self.isActiveWindow():
            self.status_bar.showMessage(f"Spell check: {why}", 8000)

    def _spellcheck_ready(self, language):
        from browser.engine.spellcheck import LANGUAGES

        if not self._closing and self.isActiveWindow():
            self.status_bar.showMessage(
                f"Spell check is on ({LANGUAGES.get(language, language)}).", 5000
            )

    def _settings_applied(self):
        try:
            self.profile_manager.refresh_settings()
        except (OSError, RuntimeError, ValueError):
            QMessageBox.warning(
                self,
                "Settings saved",
                "Preferences were saved, but some engine settings could not be applied. Restart Steed to retry them.",
            )
        self.profile_manager.registry.settings_changed.emit()

    def _settings_changed(self):
        if not self._closing:
            from browser.engine import memory_modes
            from browser.surfaces.interface_mode import native

            self._memory = memory_modes.apply_process_policies(self.config)
            from browser.engine import page_unload

            page_unload.ENABLED = bool(self.config.get("save_before_closing", True))
            if self._palette is not None and self._palette.native != native():
                self._palette.dispose()
                self._palette.deleteLater()
                self._palette = None
            self._apply_memory_policies()
            self._refresh_address_sources()
            side = self.config.get("devtools_side", "right")
            if side != self.devtools.side:
                self.devtools.set_side(side)
            self.apply_dark_mode()
            registry = self.profile_manager.registry
            if self.config.get("spellcheck_language") or (
                getattr(registry, "_spellcheck", None) is not None
            ):
                spell = registry.spellcheck
                if not getattr(self, "_spell_hooked", False):
                    self._spell_hooked = True
                    spell.failed.connect(self._spellcheck_failed)
                    spell.ready.connect(self._spellcheck_ready)
                registry.apply_spellcheck()
            dark_pages = bool(self.config.get("dark_pages", False))
            for tab in self.tabs:
                webengine.set_options(tab.settings(), dark_pages=dark_pages)
            self._apply_agent_features()
            if incognito_mode(self.config) != getattr(self, "_incognito_mode", None):
                self._apply_incognito_mode()
            self._start_page_changed(self.profile_manager.current_profile_name)

    def agent_features_turned(self, on, also=None):
        """Settings → Agents → Agent features, switched: off pauses the
        watches and automations that use an agent, and offers to pause the
        others too (also: already answered, in Settings' own question); on
        resumes what it paused."""
        from browser.agents.providers import agent_switch

        registry = self.profile_manager.registry
        if on:
            count = agent_switch.resume(registry)
            if count:
                self.status_bar.showMessage(
                    f"Resumed {count} watch{'es' if count != 1 else ''} and "
                    "automations paused with agent features.",
                    6000,
                )
            return
        agent, others = agent_switch.running(registry)
        agent_switch.pause(registry, agent)
        if others and (
            also if also is not None else self._ask_also_pause(len(agent), others)
        ):
            agent_switch.pause(registry, others)

    def _ask_also_pause(self, paused, others):
        """Some watches or automations keep running without an agent: pause
        them too? True for Also pause these."""
        names = ", ".join(f"“{name[:60]}”" for _, _, name in others[:5]) + (
            f" and {len(others) - 5} more" if len(others) > 5 else ""
        )
        box = QMessageBox(self)
        box.setWindowTitle("Agent features are off")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            (
                f"{paused} watch or automation that uses an agent is paused until "
                "you turn agent features back on. "
                if paused == 1
                else f"{paused} watches and automations that use an agent are "
                "paused until you turn agent features back on. "
                if paused
                else ""
            )
            + f"{len(others)} don't use an agent and keep running: {names}."
        )
        also = box.addButton(
            f"Also pause these ({len(others)})", QMessageBox.ButtonRole.AcceptRole
        )
        keep = box.addButton("Keep them running", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        return clicked is also

    def _apply_agent_features(self):
        """Settings → Agents → Agent features. Off, Steed is a plain browser:
        no Agents menu, no Organize or Compare Tabs with Agent, no Ask Agent
        in the page menu, no New Tab errands or "@" questions, and no agent
        sidebar (Ctrl+Shift+A). Chats, watches and automations are kept."""
        from browser.config import agent_features

        shown = agent_features(self.config)
        menu = getattr(self, "_layout_menus", {}).get("agents")
        if menu is not None:
            menu.menuAction().setVisible(shown)
        for action in (*self._agent_tab_actions, self.agent_sidebar_action):
            action.setVisible(shown)
        sidebar = getattr(self, "agent_sidebar", None)
        if not shown and sidebar is not None and sidebar.isVisible():
            self._toggle_agent_sidebar(False)
        self.address_bar.ask_agents = shown

    def _startup_page(self):
        home = self.config.get("home_page", NEW_TAB) or NEW_TAB
        if (
            not self.profile_manager.is_private()
            and home in (NEW_TAB, "steed::newtab", "steed://newtab/")
            and not self.config.get("welcome_completed", False)
        ):
            return WELCOME
        return home

    def _closed_tabs_shown(self, profile):
        """Whether a Steed page lists recently closed tabs (the classic New
        Tab's Recent section): only then does closing a tab change a page."""
        try:
            settings = self.profile_manager.registry.start_pages.state(profile)[
                "settings"
            ]
        except (OSError, ValueError):
            return False
        return settings.get("layout") != "simple" and "recent" in settings.get(
            "modules", []
        )

    def _start_page_changed(self, profile):
        if self._closing:
            return
        if profile != self.profile_manager.current_profile_name:
            if profile == self._bookmarks_profile():
                # Incognito shows and saves to its bookmarks: the bar and star.
                self._refresh_bookmarks_bar()
                self._refresh_address_sources()
            return
        self._refresh_address_sources()
        self._refresh_bookmarks_bar()
        self.apply_dark_mode()
        # A burst of changes (a photo, its colours, a style) reloads Steed's
        # pages once; pages that start loading after it are already current.

        self._steed_changed_at = monotonic()
        timer = getattr(self, "_steed_pages_timer", None)
        if timer is None:
            timer = self._steed_pages_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(120)
            timer.timeout.connect(self._reload_steed_pages)
        timer.start()

    def _reload_steed_pages(self):
        if self._closing:
            return
        for tab in self.tabs:
            # Welcome on one of its #steps is still Welcome.
            if action_page(tab.url()) is None:
                continue
            if tab.isHidden():
                # Not shown: it shows the change when you go to it, instead
                # of every open New Tab reloading at once.
                tab.steed_page_stale = True
            else:
                self._reload_steed_page(tab, "start page changed")

    def _show_stale_steed_page(self, tab):
        """A New Tab or Welcome changed while out of sight: shown again now."""
        if tab is not None and getattr(tab, "steed_page_stale", False):
            tab.steed_page_stale = False
            if action_page(tab.url()) is not None:
                self._reload_steed_page(tab, "start page changed")

    def _newtab_photo_changed(self, first):
        """A new photo arrived: open New Tabs cross-fade to it in place, and
        the browser's colours follow it."""
        if self._closing:
            return
        self.apply_dark_mode()
        pages = self.profile_manager.registry.start_pages
        wanted = self.profile_manager.current_profile_name in pages.photo_wanted
        pages.photo_wanted.discard(self.profile_manager.current_profile_name)
        # In place on every open New Tab: nothing typed or open is lost.
        self._refresh_newtabs(force=wanted or first)

    def _show_site_icon(self, profile, site, data):
        """A top site's icon became known: open New Tabs show it on its tile
        in place (a letter until then)."""
        if self._closing or profile != self.profile_manager.current_profile_name:
            return
        script = (
            "(() => { const tiles = document.querySelectorAll("
            f"'.top-sites a.site[data-site=\"' + CSS.escape({json.dumps(site)})"
            " + '\"] .letter');"
            " for (const face of tiles) { const image = document.createElement('img');"
            f" image.src = {json.dumps(data)}; image.alt = '';"
            " face.classList.remove('initial'); face.replaceChildren(image); }"
            " return tiles.length; })()"
        )
        for tab in self.tabs:
            if page_name(tab.url()) == "newtab":
                webengine.run_script(tab.page(), script, world=webengine.STEED_WORLD)

    def _newtab_photo_failed(self, message):
        """New photo now could not reach the photo service."""
        if not self._closing and self.isVisible():
            self.status_bar.showMessage(message, 8000)

    def _refresh_newtabs(self, force=False):
        """A new picture (or its colours) on open New Tabs: changed in place,
        cross-fading, never reloaded, so what is typed or open stays.
        force: also when the tab is not the builtin page (it reloads)."""
        pages = self.profile_manager.registry.start_pages
        profile = self.profile_manager.current_profile_name
        try:
            css, credit, scrim = pages.live_parts(profile)
        except (OSError, ValueError):
            return
        script = (
            "(() => { const s = document.getElementById('steed-live');"
            " const c = document.getElementById('steed-credit');"
            " if (!s || !c) return false;"
            f" s.textContent = {json.dumps(css)}; c.innerHTML = {json.dumps(credit)};"
            f" document.body.classList.toggle('scrim', {json.dumps(bool(scrim))});"
            " return true; })()"
        )
        for tab in self.tabs:
            if page_name(tab.url()) != "newtab":
                continue
            webengine.run_script(
                tab.page(),
                script,
                lambda done, tab=tab: (
                    done is True or not force or self._show_new_photo(tab)
                ),
                world=webengine.STEED_WORLD,
            )

    def _show_new_photo(self, tab):
        if not self._closing and tab in self.tabs and page_name(tab.url()) == "newtab":
            self._reload_steed_page(tab, "photo")

    # Steed reloads its own pages (a layout or setting changed) at most this
    # often per tab without you doing anything in between; more is a loop,
    # which is stopped and logged.
    STEED_RELOADS = (4, 10.0)  # reloads, seconds

    def _reload_steed_page(self, tab, reason):
        """Show a Steed page again from scratch. A tab still loading waits
        for that load to end (reloading mid-load is what used to make New
        Tabs reload over and over), and a runaway is stopped."""
        from collections import deque

        if self._closing or sip.isdeleted(tab) or tab not in self.tabs:
            return
        changed = getattr(self, "_steed_changed_at", 0.0)
        if (
            reason == "start page changed"
            and getattr(tab, "load_started_at", -1.0) >= changed
        ):
            return  # It began loading after the change: it shows it already.
        if getattr(tab, "is_loading", False):
            tab.reload_when_loaded = reason
            return
        recent = getattr(tab, "steed_reloads", None)
        if recent is None:
            recent = tab.steed_reloads = deque(maxlen=self.STEED_RELOADS[0])
        if recent and BrowserWindow.input_at > recent[-1]:
            # You did something since (Welcome's answers, a setting): these
            # reloads follow you, they are not a loop.
            recent.clear()
        now = monotonic()
        if len(recent) == recent.maxlen and now - recent[0] < self.STEED_RELOADS[1]:
            self._log_reload_loop(tab, reason)
            return
        recent.append(now)
        if tab.url().hasFragment():
            # The same address with a #place (Welcome's steps) only moves
            # within the page; it is not loading, so reload it.
            tab.reload()
            return
        # Not reload(): a reload during the tab's first load cancels it and
        # leaves nothing to reload. The same address replaces it.
        self.navigation.navigate(tab, tab.url())

    def _log_reload_loop(self, tab, reason):
        """Say once what kept reloading a Steed page, for fixing it."""
        if getattr(tab, "reload_loop_logged", False):
            return
        tab.reload_loop_logged = True
        import time
        import traceback

        self.status_bar.showMessage(
            "Steed stopped reloading this page repeatedly.", 6000
        )
        try:
            with open(self.config.config_dir / "reload_loops.log", "a") as log:
                log.write(
                    f"{time.strftime('%Y-%m-%d %H:%M:%S')} {page_name(tab.url())}"
                    f" ({reason})\n" + "".join(traceback.format_stack(limit=12)) + "\n"
                )
        except OSError:
            pass

    def _newtab_photo_action(self, profile, action):
        """Your own photos, a folder, favourites and skipping online ones."""
        pages = self.profile_manager.registry.start_pages
        photos = pages.photos
        settings = pages.state(profile)["settings"]
        changes = None
        if action in ("newtab-add-photos", "newtab-folder"):
            pages.keep_more.add(profile)  # Chosen under More options.
        if action == "newtab-add-photos":
            paths, _ = QFileDialog.getOpenFileNames(
                self,
                "Add photos",
                "",
                "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp)",
            )
            if not paths:
                return
            added = photos.add_photos(paths)
            self.status_bar.showMessage(f"Added {added} photo(s).", 5000)
            if added:
                changes = {"photo_source": "mine"}
        elif action == "newtab-folder":
            folder = QFileDialog.getExistingDirectory(
                self, "Folder of photos", settings["photo_folder"]
            )
            if not folder:
                return
            if not photos.local_photos(folder):
                self.status_bar.showMessage("That folder has no photos.", 6000)
                return
            changes = {"photo_source": "folder", "photo_folder": folder}
        elif action == "newtab-favourite":
            if photos.save_favourite() is not None:
                self.status_bar.showMessage("Saved to Favourites.", 4000)
                pages.keep_open.add(profile)
                self._refresh_newtabs(force=True)
            return
        elif action == "newtab-block":
            if photos.block_current():
                self.status_bar.showMessage("That photo won't show again.", 4000)
            pages.photo_wanted.add(profile)
            pages.keep_open.add(profile)
            pages.refresh_photo(settings, now=True)
            return
        if changes:
            try:
                pages.keep_open.add(profile)
                pages.photo_wanted.add(profile)
                settings = {**settings, **changes}
                pages.configure(profile, settings)
                pages.refresh_photo(settings, now=True)
            except (ValueError, OSError) as error:
                self.status_bar.showMessage(str(error), 6000)

    def _choose_newtab_image(self, profile):
        from browser.newtab.start_pages import image_data

        path, _ = QFileDialog.getOpenFileName(
            self, "Background image", "", "Images (*.png *.jpg *.jpeg *.webp *.gif)"
        )
        if not path:
            return
        pages = self.profile_manager.registry.start_pages
        try:
            settings = pages.state(profile)["settings"]
            pages.keep_open.add(profile)
            pages.configure(
                profile, {**settings, "image": image_data(path), "background": "image"}
            )
        except (ValueError, OSError) as error:
            self.status_bar.showMessage(str(error), 6000)

    def _customize_new_tab(self):
        """☰ → Tools → Customize New Tab…: on Steed's own New Tab its
        Customize panel opens in place (its button shown or not); elsewhere,
        All New Tab settings."""
        tab = self._current_browser_tab() if self.tabs else None
        if (
            tab is not None
            and page_name(tab.url()) == "newtab"
            and not self.profile_manager.registry.start_pages.state(
                self.profile_manager.current_profile_name
            )["html"]
        ):
            webengine.run_script(
                tab.page(),
                "(() => { const panel = document.querySelector('details.customize');"
                " if (panel) panel.open = true; return !!panel; })()",
                world=webengine.STEED_WORLD,
            )
            return None
        return self._open_management("newtab-settings")

    def _start_news_changed(self, profile):
        if self._closing or profile != self.profile_manager.current_profile_name:
            return
        pages = self.profile_manager.registry.start_pages
        if pages.state(profile)["html"]:
            return
        body = json.dumps(pages.news_section(profile))
        for tab in self.tabs:
            if page_name(tab.url()) == "newtab":
                webengine.run_in(
                    tab.page(),
                    "{const card = document.getElementById('news'); if (card) card.outerHTML = "
                    + body
                    + ";}",
                )

    def _bookmark_current(self):
        if not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        saved = self._saved_bookmark(tab)
        added = False
        if saved is None:
            # Saved at once, as Chrome's and Firefox's star does: the star
            # fills (and pops), and its popover names it, files it or
            # removes it. Escape keeps it.
            profile = self._bookmarks_profile()
            if profile is None:
                return
            try:
                self.profile_manager.registry.start_pages.add_bookmark(
                    profile, tab.url().toString(), tab.title()
                )
                saved = self._saved_bookmark(tab)
            except (OSError, ValueError):
                saved = None
            if saved is None:
                # An address that can't be kept as it is (a page of Steed's
                # own): the full editor, where it can be changed first.
                from browser.bookmarks.bookmarks_dialog import BookmarkDialog

                self._edit_bookmark(
                    tab.url().toString(),
                    tab.title(),
                    anchor=self._star_anchor(BookmarkDialog.popup_size[0]),
                )
                return
            added = True
            if self.profile_manager.is_private():
                # Incognito keeps none: where it went is worth a word.
                self.status_bar.showMessage(
                    f"Saved to {profile_title(profile)}'s bookmarks.", 3000
                )
        # Already bookmarked (the star is filled): that bookmark, its name and
        # folder as they are, rather than saved again as new.
        self._edit_bookmark(
            saved["url"],
            saved["title"],
            identity=saved["id"],
            folder=saved.get("folder", ""),
            anchor=self._star_anchor(),
            bubble=True,
            added=added,
        )

    def _star_anchor(self, width=None):
        """Where the bookmark bubble opens: under the address bar's star, its
        right edge with the star's, as Chrome's does; None with the address
        bar hidden (full screen, compact mode), so it opens over the page."""
        from browser.bookmarks.bookmarks_dialog import BUBBLE_SIZE

        field = getattr(self.address_bar, "address_input", None)
        if field is None or not field.isVisible():
            return None
        corner = field.mapToGlobal(QPoint(field.width(), field.height()))
        return QPoint(corner.x() - (width or BUBBLE_SIZE[0]), corner.y() + 6)

    def _saved_bookmark(self, tab):
        """The bookmark the star shows for a tab (its address, or the one it
        was asked for before the site redirected), or None."""
        from browser.navigation.address_bar import bookmarked_address

        source = self._bookmarks_profile()
        try:
            bookmarks = (
                self.profile_manager.registry.start_pages.state(source)["bookmarks"]
                if source
                else []
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None
        address = bookmarked_address(
            [bookmark["url"] for bookmark in bookmarks],
            tab.url().toString(),
            self._asked_address(tab, tab.url()),
        )
        return next((b for b in bookmarks if address and b["url"] == address), None)

    def _edit_bookmark(
        self,
        url="",
        title="",
        *,
        identity=None,
        folder="",
        anchor=None,
        bubble=False,
        added=False,
    ):
        from browser.bookmarks.bookmarks_dialog import BookmarkDialog

        # In incognito, to the profile it came from (its bookmarks bar shows
        # them): incognito's own are never kept. Firefox keeps bookmarks made
        # in private windows too.
        profile = self._bookmarks_profile()
        if profile is None:
            return
        dialog = BookmarkDialog(
            self.profile_manager.registry.start_pages,
            profile,
            self,
            url,
            title,
            identity=identity,
            folder=folder,
            bubble=bubble,
            added=added,
        )
        dialog.popup_anchor = anchor
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.bubble:
            return  # The star says it (it fills, or empties on Remove).
        if accepted and not self._closing:
            # Saved: the star fills (bookmarks changed) and this says so.
            where = (
                f"{profile_title(profile)}'s bookmarks"
                if self.profile_manager.is_private()
                else "your bookmarks"
            )
            # Brief (it stayed too long: AI review, round 9); a click
            # anywhere takes it away sooner.
            self.status_bar.showMessage(f"Saved to {where}.", 2000)

    def _manage_bookmarks(self):
        return self._open_management("bookmarks")

    def _welcome_answer(self, question, answer):
        """Welcome's quick questions: the answer's settings, at once."""
        from browser.look.layout_preferences import (
            LayoutConflict,
            preferences_from_config,
        )
        from browser.newtab import welcome_questions

        try:
            errands, agents_first, _ = welcome_questions.apply(
                self.config, question, answer
            )
        except ValueError:
            return
        registry = self.profile_manager.registry
        profile = self.profile_manager.current_profile_name
        if errands is not None:
            # The answer chooses the errands; top sites stay on either way
            # (rarely or never turns them back on if you had hidden them).
            try:
                registry.start_pages.set_from_page(
                    profile,
                    [("errands", "1" if errands else "0")]
                    + ([] if errands else [("top_sites", "1")]),
                )
            except (ValueError, OSError):
                pass  # Already so.
        if agents_first is not None:
            saved = preferences_from_config(self.config)
            order = welcome_questions.menu_order(saved.menu_order, agents_first)
            if order != saved.menu_order:
                edited = saved.copy()
                edited.set_menu_order(order)
                try:
                    registry.commit_layout(edited, base=saved)
                except LayoutConflict:
                    pass
        if question == "ads":
            self.adblock.refresh_settings()
            if (question, answer) == welcome_questions.DOWNLOAD_LISTS:
                self.adblock.update()  # EasyList and EasyPrivacy, now.
        self._settings_applied()
        registry.start_pages.changed.emit(profile)  # The page shows the answer.

    def _welcome_agent(self, tab, agent):
        """Welcome's Connect: the agent for new chats, a chat with it in the
        sidebar that opens on a handshake and a first question, and Welcome
        done (New Tab in its place). Not set up after all: its setup."""
        self._show_agent_panel()
        sidebar = self.agent_sidebar
        if sidebar is None:
            return
        if agent not in dict(sidebar._agent_choices()):
            sidebar._assistant_chosen("coding", None)
            return
        sidebar.set_agent(agent)
        task = sidebar.start_chat(agent)
        if task is None:
            return
        sidebar.greet(task)
        if not self.profile_manager.is_private():
            self.config.set("welcome_completed", True)
        self._navigate_tab_to_url(tab, NEW_TAB)

    def _welcome_look(self, name):
        """Welcome's look: Steed's own or one of Style's four personalities,
        at once (the page, and Steed's other pages and bars, take it on)."""
        from browser.look import personality

        axes = personality.MIDDLE if name == "own" else personality.PRESETS.get(name)
        if axes is None:
            return
        registry = self.profile_manager.registry
        try:
            personality.apply(
                registry,
                self.config,
                self.profile_manager.current_profile_name,
                *axes,
            )
        except ValueError as error:
            self.status_bar.showMessage(str(error), 5000)

    def _start_page_action(self, tab, url):
        if self._closing or tab not in self.tabs or action_page(tab.url()) is None:
            return
        tip = getattr(self, "_tip", None)
        if tip is not None and not sip.isdeleted(tip) and tip.key == "customize":
            tip.dismiss()  # You found Customize.
        pages = self.profile_manager.registry.start_pages
        profile = self.profile_manager.current_profile_name
        if pages.state(profile)[
            "html" if action_page(tab.url()) == "newtab" else "welcome_html"
        ]:
            return
        if url.userInfo() or url.port() != -1 or url.hasFragment():
            return
        action = url.path().removeprefix("/")
        params = parse_qsl(
            url.query(QUrl.ComponentFormattingOption.FullyEncoded),
            keep_blank_values=True,
        )
        if action == "search" and len(params) == 1 and params[0][0] == "q":
            text = params[0][1].strip()
            if text and len(text) <= 4096:
                self._navigate_tab_to_url(tab, text)
        elif (
            action == "assistant"
            and len(params) == 1
            and params[0][0] == "kind"
            and params[0][1] in ("local", "key", "coding", "website", "cloud")
        ):
            # Welcome → Bring an assistant: straight into that setup.
            self._show_agent_panel()
            if self.agent_sidebar is not None:
                self.agent_sidebar._assistant_chosen(params[0][1], None)
        elif (
            action == "errand"
            and len(params) == 1
            and params[0][0] == "name"
            and params[0][1] in ERRANDS
        ):
            self.start_errand(params[0][1])
        elif action == "reopen" and len(params) == 1 and params[0][0] == "id":
            self._restore_closed_tab(params[0][1])
        elif action == "topsite-remove" and len(params) == 1 and params[0][0] == "site":
            try:
                pages.hide_site(profile, params[0][1])
            except (ValueError, OSError):
                return
            self.status_bar.showMessage(
                f"Removed {params[0][1]} from top sites. Your history keeps it.", 5000
            )
        elif action == "topsites-offer" and params in (
            [("show", "1")],
            [("show", "0")],
        ):
            # New Tab's one-time offer (profiles that saved its settings
            # while top sites were off by default).
            show = params[0][1] == "1"
            try:
                pages.answer_top_sites_offer(profile, show)
            except (ValueError, OSError) as error:
                self.status_bar.showMessage(str(error), 5000)
                return
            if not show:
                self.status_bar.showMessage(
                    tr("Top sites stay off. Customize on New Tab turns them on."),
                    5000,
                )
        elif action in ("topsite-pin", "topsite-unpin") and params:
            # A tile's Pin keeps it on New Tab, first; Unpin lets it go back
            # to its place by your visits.
            values = dict(params)
            wanted = {"site", "address"} if action == "topsite-pin" else {"site"}
            if len(values) != len(params) or set(values) != wanted:
                return
            try:
                if action == "topsite-pin":
                    pages.pin_site(profile, values["site"], values["address"])
                else:
                    pages.unpin_site(profile, values["site"])
            except (ValueError, OSError) as error:
                self.status_bar.showMessage(str(error), 5000)
                return
            self.status_bar.showMessage(
                f"Pinned {values['site']} to New Tab."
                if action == "topsite-pin"
                else f"Unpinned {values['site']}: its place follows your visits.",
                5000,
            )
        elif (
            action == "welcome-answer"
            and action_page(tab.url()) == "welcome"
            and [key for key, _ in params] == ["q", "a"]
        ):
            self._welcome_answer(params[0][1], params[1][1])
        elif (
            action == "welcome-agent"
            and action_page(tab.url()) == "welcome"
            and len(params) == 1
            and params[0][0] == "name"
            and params[0][1] in ("codex", "claude")
        ):
            self._welcome_agent(tab, params[0][1])
        elif (
            action == "welcome-look"
            and action_page(tab.url()) == "welcome"
            and len(params) == 1
            and params[0][0] == "personality"
        ):
            self._welcome_look(params[0][1])
        elif action == "newtab-set" and params:
            if params in ([("glass", "1")], [("glass", "0")]):
                pages.keep_open.add(profile)
                self._set_bar("glass", params[0][1] == "1")
                return
            try:
                pages.set_from_page(profile, params)
            except (ValueError, OSError) as error:
                self.status_bar.showMessage(str(error), 5000)
        elif not params:
            if action == "customize":  # The panel's All New Tab settings…
                self._open_management("newtab-settings")
            elif action == "bookmark":
                self._edit_bookmark()
            elif action == "bookmarks":
                self._manage_bookmarks()
            elif action == "agents":
                self._show_agent_panel()
            elif action == "library":
                self._open_file_library()
            elif action == "import":
                self._open_import()
            elif action == "import-file":
                summary = self.import_bookmarks_file()
                if summary:
                    # Welcome has no line of its own for it: say it here.
                    from browser.desktop.notifications import show_toast

                    show_toast(
                        self,
                        "Bookmarks imported"
                        if summary.startswith("Imported")
                        else "Nothing was imported",
                        summary.removeprefix("Nothing was imported. "),
                    )
            elif action == "start":
                if not self.profile_manager.is_private():
                    self.config.set("welcome_completed", True)
                self._navigate_tab_to_url(tab, NEW_TAB)
            elif action == "newtab-photo":
                pages.photo_wanted.add(profile)
                pages.keep_open.add(profile)
                pages.refresh_photo(pages.state(profile)["settings"], now=True)
                self.status_bar.showMessage("Getting a new photo…", 4000)
            elif action in (
                "newtab-add-photos",
                "newtab-folder",
                "newtab-favourite",
                "newtab-block",
            ):
                self._newtab_photo_action(profile, action)
            elif action == "newtab-image":
                self._choose_newtab_image(profile)
            elif action == "refresh-news":
                pages.news.forget(profile)
                self._start_news_changed(profile)

    def _use_global_cookies(self):
        if not self.tabs or self.profile_manager.current_profile_name in (
            "global",
            "search",
        ):
            return
        domain = self.tabs[self.current_tab_index].url().host()
        if not domain:
            return
        reply = QMessageBox.question(
            self,
            "Use global cookies",
            f"Use your Global profile's cookies for {domain} in this profile? "
            "They replace this profile's own for the site, so you may be signed "
            "in to a different account there. Reload the page afterwards.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.profile_manager.use_global_cookies(domain)

    def _on_desktop_media_requested(self, request):
        # One picker can be open at a time. A second request while it is up must
        # be declined explicitly, or it would silently overwrite the slot and
        # hang until Chromium timed it out.
        if self._pending_desktop_request is not None:
            logger.warning("Declining overlapping desktop media request")
            request.cancel()
            return
        self._pending_desktop_request = request
        # As with permissions, the picker must open outside this callback.
        QTimer.singleShot(0, lambda: self._show_desktop_picker(request))

    def _show_desktop_picker(self, request):
        try:
            self._pick_desktop_media(request)
        except Exception:
            # Never let an error escape into the event loop.
            logger.exception("Screen share picker failed")

    def _pick_desktop_media(self, request):
        self._pending_desktop_request = request
        dialog = None
        try:
            dialog = DesktopMediaDialog(request, self)
            dialog.exec()
        finally:
            # Resolve escaping, closing, constructor errors, and execution errors.
            if dialog is not None:
                dialog.cancel_pending()
                dialog.deleteLater()
            else:
                request.cancel()
            self._pending_desktop_request = None
