"""Main browser window."""

import logging
from uuid import uuid4

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QApplication,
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

from browser.config import Config
from browser.i18n import tr
from browser.look.layout_preferences import (
    preferences_from_config,
)
from browser.navigation.address_bar import AddressBar
from browser.navigation.find_bar import FindBar
from browser.page_tools.devtools import DevToolsHost
from browser.profiles.cookie_manager import CookieManager
from browser.profiles.profile_manager import ProfileManager, registry_open
from browser.profiles.site_permissions_ui import PermissionBubbles
from browser.tabs.tab_manager import (
    TabManager,
)
from browser.tabs.tab_strip import TabStrip
from browser.window.agent_chat_part import AgentChatPart
from browser.window.agent_tools_part import EXPLAIN_SELECTION as EXPLAIN_SELECTION
from browser.window.agent_tools_part import AgentToolsPart
from browser.window.bookmarks_part import BookmarksPart
from browser.window.clearing_part import ClearingPart
from browser.window.downloads_part import DownloadsPart
from browser.window.events_part import EventsPart
from browser.window.extensions_part import ExtensionsPart
from browser.window.layout_part import LIVE_BAR_WIDTH as LIVE_BAR_WIDTH
from browser.window.layout_part import LayoutPart
from browser.window.look_part import LookPart
from browser.window.memory_part import MemoryPart
from browser.window.menus_part import MenusPart
from browser.window.menus_part import reorder_menus as reorder_menus
from browser.window.navigation_part import NavigationPart
from browser.window.navigation_part import search_engine_name as search_engine_name
from browser.window.newtab_part import NewTabPart
from browser.window.page_events_part import COSMETIC_AGAIN_MS as COSMETIC_AGAIN_MS
from browser.window.page_events_part import DICTATION_TIP_AFTER as DICTATION_TIP_AFTER
from browser.window.page_events_part import PageEventsPart
from browser.window.page_tools_part import MEDIA_PAUSED_QUIET as MEDIA_PAUSED_QUIET
from browser.window.page_tools_part import PageToolsPart
from browser.window.profiles_part import ProfilesPart
from browser.window.sessions_part import SessionsPart
from browser.window.settings_part import SettingsPart
from browser.window.sites_part import SitesPart
from browser.window.tab import BrowserPage as BrowserPage
from browser.window.tab import BrowserTab
from browser.window.tab_menu_part import _TAB_DRAGS as _TAB_DRAGS
from browser.window.tab_menu_part import TabMenuPart
from browser.window.tabs_part import TabsPart

logger = logging.getLogger(__name__)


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


# How long "↓ Done" shows after a download, and the downloads icon after it.
DOWNLOAD_DONE_MS = 5000
DOWNLOADS_ICON_MS = 60 * 60 * 1000


class BrowserWindow(
    MemoryPart,
    DownloadsPart,
    ClearingPart,
    ExtensionsPart,
    LookPart,
    EventsPart,
    NewTabPart,
    SitesPart,
    BookmarksPart,
    PageToolsPart,
    PageEventsPart,
    LayoutPart,
    SessionsPart,
    ProfilesPart,
    NavigationPart,
    SettingsPart,
    AgentToolsPart,
    AgentChatPart,
    TabMenuPart,
    TabsPart,
    MenusPart,
    QMainWindow,
):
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
        from browser.look.tooltip_style import quick_tooltips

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
        # The next menu's page, made ahead (html_menu.ReadyMenu).
        self._ready_menu = None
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
        from browser.look.lumen import (
            desktop_contrast,
            desktop_text_scale,
            follow_desktop_font,
        )

        self._desktop_contrast = desktop_contrast()
        # And its font and text size (Settings → View → Text size: Follow the
        # desktop), changed in its settings while Steed runs.
        self._desktop_font = follow_desktop_font(QApplication.instance())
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

    # When you last pressed a key or a mouse button anywhere in Steed.
    input_at = 0.0
