"""Maintained local HTML with a small command bridge and no website authority."""

import json
import re
from html import escape
from secrets import token_hex

from PyQt6 import sip
from PyQt6.QtCore import (
    QEvent,
    QFile,
    QIODevice,
    QObject,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from browser import paths, webengine
from browser.config import Config
from browser.surfaces.page_drafts import DRAFT_PLACES, DRAFT_RESTORE, TYPING_WATCH
from browser.surfaces.popups import show_context_menu

# A Steed page shown on its own, in a tab: its plain way back into Settings,
# which lists every Steed page (a link above its title; its click reaches
# Steed as a console line, as the page has no way to navigate).
SETTINGS_MESSAGE = "\x01steed-settings"
SETTINGS_LINK = """(() => {
  if (document.querySelector('.steed-settings-link')) return;
  const header = document.querySelector('.dialog-header > div')
    || document.querySelector('body > header') || document.querySelector('header');
  if (!header) return;
  const link = document.createElement('a');
  link.className = 'steed-settings-link'; link.href = '#settings';
  link.textContent = LABEL; link.title = TITLE;
  link.addEventListener('click', event => {
    event.preventDefault(); console.info('\\x01steed-settings');
  });
  header.prepend(link);
})()"""


def settings_link():
    """SETTINGS_LINK in the language Steed is shown in."""
    import json

    from browser.i18n import tr

    return SETTINGS_LINK.replace(
        "LABEL", json.dumps(tr("‹ Settings"), ensure_ascii=True)
    ).replace(
        "TITLE",
        json.dumps(tr("Settings: every Steed page, in one place"), ensure_ascii=True),
    )


# What people call each of Steed's surfaces (its label), in what it says
# when its page fails; one with a title (a dialog's) is called by that.
NAMES = {
    "agent": "The agents panel",
    "settings": "Settings",
    "tab strip": "The tab strip",
    "tab map": "The tab map",
    "command palette": "The command palette",
    "browser menu": "This menu",
    "memory": "Memory",
    "appearance": "Style",
    "passwords": "Passwords",
    "apps": "Apps",
    "access": "Agent access",
    "features": "Features",
    "reader": "Reader view",
    "userscripts": "User scripts",
    "config": "Every setting",
}
# Why a page failed, in words: what a failed page says after its name.
FAILURES = {
    "timeout": "its page took too long to load",
    "load": "its page didn't load",
    "render": "its page hit an error",
    "crashed": "its page crashed",
    "abnormal": "its page crashed",
    "killed": "its page was stopped, perhaps to free memory",
    "normal": "its page was closed",
}
# Steed's page colours (root.css --bg), light and dark, by "dark".
BASE = {False: "#f5f7fb", True: "#151b25"}
# How long a page that can be closed (a dialog's) loads before its Close
# button shows beside "Loading…".
SLOW_MS = 3000
# How long a page loads before its placeholder says "Loading…": a menu's
# rows come in a blink, and "Loading…" flashed before each of them.
LOADING_MS = 400
# Pages whose <select>s stay the engine's own; every other page gets Steed's
# choice controls (controls.js). None now: the agent panel's agent, model and
# spending lists are Steed's glass lists too (round 14).
NATIVE_SELECT_PAGES = frozenset()


def failure_text(name, reason, opened=False):
    """What a surface says when its page fails: "Settings couldn't open:
    its page didn't load." (opened: it had shown, so it "stopped")."""
    why = FAILURES.get(reason, FAILURES["load"])
    happened = "stopped" if opened else "couldn't open"
    return f"{name} {happened}: {why}."


class _LocalPage(webengine.Page):
    loading_document = False
    # Its Settings link was clicked (see SETTINGS_LINK).
    settings_requested = pyqtSignal()

    def navigation_allowed(self, url, kind, main_frame):
        if main_frame and self.loading_document and url.scheme() == "data":
            self.loading_document = False
            return True
        return False

    def console_message(self, level, message, line, source):
        if message == SETTINGS_MESSAGE:
            self.settings_requested.emit()
            return
        super().console_message(level, message, line, source)

    def new_window(self, kind):
        return None

    def choose_files(self, several, old_files, accepted_types):
        return []


class _Bridge(QObject):
    ready_received = pyqtSignal(str)
    command_received = pyqtSignal(str)

    @pyqtSlot(str)
    def ready(self, generation):
        self.ready_received.emit(generation)

    @pyqtSlot(str)
    def dispatch(self, command):
        self.command_received.emit(command)


class HtmlSurface(QWidget):
    """Only repository-owned assets may be loaded into this privileged surface."""

    command = pyqtSignal(dict)
    reloading = pyqtSignal()
    # Its page failed (FAILURES' reason): it shows what failed and Try again.
    failed = pyqtSignal(str)
    # Its Close button (closable) was pressed.
    close_requested = pyqtSignal()
    # Its Settings link (show_settings_link) was clicked.
    settings_requested = pyqtSignal()
    # The page has drawn in place of its "Loading…" placeholder.
    drawn = pyqtSignal()
    # A new page has started in it: its first, a Reload, or one Memory saver
    # brought back (wake). Its script counts its commands from 1 again, so a
    # controller that drops a command at or below the last one it took
    # counts afresh too; else the first clicks after a Reload or a wake did
    # nothing (power, round 18).
    restarted = pyqtSignal()

    def __init__(
        self,
        asset,
        parent=None,
        *,
        label="agent",
        command_limit=48000,
        edit_menu=False,
        title="",
    ):
        """edit_menu: right-click offers the page's own items (its
        steedUI.contextItems) and copying, pasting and selecting, rather than
        nothing; the page's other menu entries (Back, Reload, View source)
        never show. title: what the page is called before it has drawn its
        state (a dialog's title)."""
        super().__init__(parent)
        self.asset = asset
        self.label = label
        # What the page is called before it has drawn its state (a dialog's
        # title), so its first frame never shows another name.
        self.title = title
        self.command_limit = command_limit
        self.ready = False
        self.disposed = False
        # Why its page failed last (FAILURES), "" while it hasn't.
        self.failure = ""
        # It has shown its page since it last loaded (a failure then says
        # it "stopped" rather than "couldn't open").
        self.opened = False
        # A link back into Settings above its title (a page on its own).
        self.settings_link = False
        # Put to sleep while hidden (Memory saver): no page process until
        # shown again; see sleep().
        self.asleep = False
        # Made ahead (a menu's page, html_menu.ReadyMenu): it loads and waits,
        # drawing nothing, until its first state (publish).
        self.held = False
        # Its page's process ended while it was hidden: it loads again when
        # next shown (_renderer_ended).
        self.reload_when_shown = False
        self._scroll_back = None
        # What you had typed, kept while the page sleeps (sleep, _ready).
        self._drafts = None
        self._transparent = False
        # The page's own background once it has drawn, by look (dark or not).
        self._painted = {}
        self.generation = ""
        self._state = {}
        self._last_payload = None
        # Keyboard focus asked for before the page showed: "page" or "field".
        self._focus_pending = None
        self.stack = QStackedLayout(self)
        self.stack.setContentsMargins(0, 0, 0, 0)
        # The page stays shown under its "Loading…" placeholder, so it lays
        # out and draws at its real size before it is revealed. Kept hidden
        # until then, it first showed a patch of Qt's default 100×30 size
        # (the page squeezed into it, in fragments) on a blank page while
        # the engine caught up: seconds, on a slow computer.
        self.stack.setStackingMode(QStackedLayout.StackingMode.StackAll)
        self.fallback = QWidget(self)
        layout = QVBoxLayout(self.fallback)
        layout.addStretch()
        self.notice = QLabel("Loading…", self.fallback)
        self.notice.setWordWrap(True)
        self.notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.notice.setStyleSheet("color: #8a93a6; font-size: 13px;")
        layout.addWidget(self.notice)
        # Its placeholder says what is happening (Loading…, what failed);
        # False where there is no room for words (the tab strip's one row).
        self.notices = True
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.retry = QPushButton("Try again", self.fallback)
        self.retry.clicked.connect(self.reload)
        self.retry.hide()
        buttons.addWidget(self.retry)
        # A way out of a page that doesn't come (closable: a dialog's).
        self.closable = False
        self.close_button = QPushButton("Close", self.fallback)
        self.close_button.clicked.connect(self.close_requested)
        self.close_button.hide()
        buttons.addWidget(self.close_button)
        buttons.addStretch()
        layout.addLayout(buttons)
        layout.addStretch()
        self.stack.addWidget(self.fallback)
        self.view = webengine.View(self)
        self.context_menu = None  # The right-click menu shown last.
        if edit_menu:
            self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.view.customContextMenuRequested.connect(self._context_menu)
        else:
            self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.view.setAccessibleName(f"Steed {label} interface")
        self.stack.addWidget(self.view)
        self.stack.setCurrentWidget(self.fallback)
        self.fallback.raise_()
        # Whatever resizes the page behind the surface's back, it fills it.
        self.view.installEventFilter(self)
        # Every Steed page shares one private profile, kept until Steed quits
        # (no network but its own data: document, downloads cancelled); the
        # rest of its lock is its page's own, below.
        self.profile = webengine.interface_profile()
        self.page = _LocalPage(self.profile, self.view)
        self.view.setPage(self.page)
        # After the click's turn: what it leads to may close this page.
        self.page.settings_requested.connect(
            self.settings_requested, Qt.ConnectionType.QueuedConnection
        )
        settings = self.page.settings()
        webengine.set_options(
            settings,
            local_files_read_files=False,
            local_files_reach_web=False,
            scripts_open_windows=False,
            scripts_use_clipboard=False,
            scripts_paste=False,
            plugins=False,
            fullscreen=False,
            webgl=False,
            pdf_viewer=False,
        )
        webengine.on_permission(self.page, lambda permission: permission.deny())
        self.page.fileSystemAccessRequested.connect(lambda request: request.reject())
        self.page.setAudioMuted(True)
        self.channel = webengine.Channel(self.page)
        self.bridge = _Bridge(self.channel)
        self.channel.registerObject("interface", self.bridge)
        self.page.setWebChannel(self.channel)
        self.bridge.ready_received.connect(self._ready)
        # A command can close its view. Leave the bridge's own slot before a
        # controller is allowed to destroy the page/channel that owns it.
        self.bridge.command_received.connect(
            self._dispatch, Qt.ConnectionType.QueuedConnection
        )
        self.page.renderProcessTerminated.connect(
            lambda status, _code: self._renderer_ended(status)
        )
        self.page.loadFinished.connect(self._loaded)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(lambda: self._failed("timeout"))
        # Still loading after a while: a closable one shows its Close button.
        self.slow = QTimer(self)
        self.slow.setSingleShot(True)
        self.slow.timeout.connect(self._slow)
        # "Loading…" shows once the page has taken a moment (LOADING_MS).
        self.waiting = QTimer(self)
        self.waiting.setSingleShot(True)
        self.waiting.timeout.connect(self._still_loading)
        self.reload()

    @property
    def gone(self):
        """Disposed, or its widgets deleted with what held them (a window
        that went without disposing it): an engine answer arriving after
        that (its page, deleted with them, answers what it still owed) does
        nothing."""
        return self.disposed or sip.isdeleted(self) or sip.isdeleted(self.stack)

    @property
    def transparent(self):
        """A see-through page (glass), drawn over what is behind it."""
        return self._transparent

    @transparent.setter
    def transparent(self, value):
        self._transparent = bool(value)
        # A see-through page's placeholder shows alone when it fails or is
        # covered (conceal), its page hidden; while it loads, its page is
        # clear (base_colour), so the host's glass shows through.
        self.stack.setStackingMode(
            QStackedLayout.StackingMode.StackOne
            if self._transparent
            else QStackedLayout.StackingMode.StackAll
        )
        self.page.setBackgroundColor(self.base_colour(self._appearance(self._state)))

    def base_colour(self, look):
        """What the page shows where it has drawn nothing yet, from before it
        loads: clear for a see-through page (its host's glass shows), else
        the colour it painted last in this look, else its theme's --bg
        (root.css, or the one you chose in Style). The engine's own is
        white: a menu flashed a white box before its rows, in dark too (the
        user, round 2026-12-13)."""
        if self._transparent:
            return QColor(0, 0, 0, 0)
        dark = bool(look.get("dark", False))
        if dark in self._painted:
            return self._painted[dark]
        owner = self._owner()
        color = QColor()
        if owner is not None:
            manager = owner.profile_manager
            styles = manager.registry.page_style
            profile = manager.current_profile_name
            try:
                # As Steed's pages wear them: the New Tab photo's, then yours.
                colors = {
                    **styles.base_palette(profile, dark),
                    **styles.own_colors(profile),
                }
            except (OSError, ValueError, KeyError):
                colors = {}
            color = QColor(colors.get("bg", ""))
        return color if color.isValid() else QColor(BASE[dark])

    def _owner(self):
        """The browser window this page is in (its profiles and settings),
        or None."""
        owner = self.parentWidget()
        while owner is not None and not hasattr(owner, "profile_manager"):
            owner = owner.parentWidget()
        return owner

    def _appearance(self, state):
        """state with the window's effects, light or dark and colours."""
        state = dict(state)
        owner = self._owner()
        if owner is not None:
            manager = owner.profile_manager
            style = manager.registry.page_style
            profile = manager.current_profile_name
            from browser.look.lumen import contrast, level

            config = getattr(owner, "config", None) or Config()
            state["effects"] = level(config)
            state["contrast"] = contrast(config)
            # Compact, Comfortable or Airy (root.css's density tokens).
            preferences = getattr(owner, "layout_preferences", None)
            state["density"] = getattr(preferences, "density", "comfortable")
            # Settings may preview its unsaved global dark-mode preference.
            if style.get(profile)["theme"] != "system" or "dark" not in state:
                state["dark"] = style.dark(profile)
            # The page's colours follow the same theme as its text, so a
            # preview switches the whole page together.
            state["root_css"] = style.css(profile, dark=bool(state["dark"]))
        return state

    def reload(self):
        if self.disposed:
            return
        self.asleep = False
        self.reload_when_shown = False
        self.ready = False
        self.failure = ""
        self.opened = False
        self.generation = token_hex(16)
        self._last_payload = None
        self.reloading.emit()
        self.stack.setCurrentWidget(self.fallback)
        self._loading()
        self.retry.hide()
        self.close_button.hide()
        self.slow.start(SLOW_MS)
        assets = paths.WEB
        library = QFile(":/qtwebchannel/qwebchannel.js")
        if not library.open(QIODevice.OpenModeFlag.ReadOnly):
            self._failed()
            return
        channel_script = bytes(library.readAll()).decode("utf-8")
        library.close()
        nonce = token_hex(16)
        try:
            from browser import i18n

            # Its marked words in the language Steed is shown in, before
            # anything else goes in (browser/i18n.py).
            html = i18n.translate_html(
                (assets / f"{self.asset}.html").read_text(encoding="utf-8")
            )
            script = (assets / f"{self.asset}.js").read_text(encoding="utf-8")
            html = html.replace("{{TITLE}}", escape(self.title or ""))
            html = html.replace(
                "{{STYLE}}",
                (assets / "root.css").read_text(encoding="utf-8")
                + (assets / "theme.css").read_text(encoding="utf-8")
                + (assets / "controls.css").read_text(encoding="utf-8"),
            )
            extra_style = assets / f"{self.asset}.css"
            if extra_style.exists():
                # Separate maintained screens share tokens without sharing
                # screen-specific layouts. No file or URL is supplied by HTML.
                html = html.replace(
                    "{{EXTRA_STYLE}}", extra_style.read_text(encoding="utf-8")
                )
            html = html.replace("{{SCRIPT}}", script)
            # Lumen: how much motion and light (Settings → View) for CSS,
            # and the shared pointer light.
            from browser.look.lumen import contrast, level

            # The page draws in its light or dark and colours from its
            # first frame (it is shown, under "Loading…", from the start).
            look = self._appearance(self._state)
            theme = (
                f' data-theme="{"dark" if look["dark"] else "light"}"'
                if "dark" in look
                else ""
            )
            colours = look.get("root_css", "").replace("</", "<\\/")
            html = (
                html.replace(
                    '<html lang="en"',
                    f"<html {i18n.html_attributes()}"
                    f' data-effects="{level(Config())}"{theme}'
                    + f' data-contrast="{look.get("contrast") or contrast(Config())}"'
                    + (
                        f' data-density="{look["density"]}"'
                        if look.get("density") in ("compact", "comfortable", "airy")
                        else ""
                    )
                    + (
                        ' data-selects="native"'
                        if self.asset in NATIVE_SELECT_PAGES
                        else ""
                    ),
                    1,
                )
                .replace(
                    # After the page's own styles, so Lumen's rules win ties.
                    "</style>",
                    (assets / "lumen.css").read_text(encoding="utf-8") + "</style>",
                    1,
                )
                .replace(
                    "</head>",
                    '<style id="steed-root-overrides" nonce="{{NONCE}}">'
                    + colours
                    + "</style>"
                    # steedT() for the page's script, before it runs.
                    + i18n.page_script(script, "{{NONCE}}")
                    + "</head>",
                    1,
                )
                .replace(
                    "</body>",
                    '<script nonce="{{NONCE}}">'
                    + (assets / "controls.js").read_text(encoding="utf-8")
                    + "</script>"
                    + '<script nonce="{{NONCE}}">'
                    + (assets / "lumen.js").read_text(encoding="utf-8")
                    + "</script></body>",
                    1,
                )
            )
        except (OSError, UnicodeError):
            self._failed()
            return
        html = html.replace("{{CHANNEL}}", channel_script)
        html = html.replace("{{GENERATION}}", self.generation).replace(
            "{{NONCE}}", nonce
        )
        # Its look's colour from the engine's first frame, before the page
        # has drawn anything (see base_colour).
        self.page.setBackgroundColor(self.base_colour(look))
        self.page.loading_document = True
        self.timeout.start(15000)
        self.page.setHtml(html, QUrl("about:blank"))

    def _loaded(self, ok):
        if not ok:
            self._failed("load")

    def _loading(self):
        """Its placeholder will say "Loading…", once the page has taken a
        moment (LOADING_MS) rather than for the blink it usually takes."""
        self.notice.setText("Loading…")
        self.notice.hide()
        self.waiting.start(LOADING_MS)

    def _still_loading(self):
        if (
            not self.gone
            and self.notices
            and not self.held
            and self.stack.currentWidget() is not self.view
        ):
            self.notice.show()

    def _slow(self):
        """Still loading: a page that can be closed offers its Close button
        (Escape closes it too), rather than "Loading…" with no way out."""
        if (
            not self.disposed
            and self.closable
            and self.stack.currentWidget() is not self.view
        ):
            self.close_button.show()

    def _ready(self, generation):
        if self.gone or generation != self.generation:
            return
        self.ready = True
        self.timeout.stop()
        self.restarted.emit()
        if self.disposed:
            return
        webengine.run_in(self.page, TYPING_WATCH)
        if self.settings_link:
            webengine.run_in(self.page, settings_link())
        if not self.held:
            self.publish(self._state, force=True)
        # In order after the page has shown its state: where its fields are,
        # then, woken, what you had typed in them.
        webengine.run_in(self.page, DRAFT_PLACES)
        drafts, self._drafts = self._drafts, None
        if drafts:
            webengine.run_in(self.page, DRAFT_RESTORE + "(" + json.dumps(drafts) + ")")

    def show_settings_link(self):
        """Give the page its link back into Settings, now and after reloads."""
        self.settings_link = True
        if self.ready and not self.disposed:
            webengine.run_in(self.page, settings_link())

    def _dispatch(self, raw):
        if self.disposed or not self.ready or len(raw) > self.command_limit:
            return
        try:
            command = json.loads(raw)
        except (ValueError, TypeError, RecursionError):
            return
        if (
            not isinstance(command, dict)
            or command.pop("generation", None) != self.generation
        ):
            return
        self.command.emit(command)

    def publish(self, state, *, force=False):
        state = self._appearance(state)
        self._state = state
        if self.held:
            # Its first state: drawn now, "Loading…" counting from here.
            self.held = False
            self.waiting.start(LOADING_MS)
        if not self.ready or self.disposed:
            return
        payload = json.dumps(state, ensure_ascii=True)
        if not force and payload == self._last_payload:
            return
        self._last_payload = payload
        generation = self.generation

        webengine.run_in(
            self.page,
            "(() => { document.documentElement.dataset.effects = "
            + json.dumps(state.get("effects", "full"))
            + "; document.documentElement.dataset.density = "
            + json.dumps(state.get("density", "comfortable"))
            + "; document.documentElement.dataset.contrast = "
            + json.dumps(state.get("contrast", "standard"))
            + "; let s = document.getElementById('steed-root-overrides');"
            "if (!s) { s = document.createElement('style'); s.id = 'steed-root-overrides';"
            "s.nonce = document.querySelector('style[nonce]').nonce;"
            "document.head.append(s); } s.textContent = "
            + json.dumps(state.get("root_css", ""), ensure_ascii=True)
            + "; })()",
        )

        def rendered(ok):
            if (
                not self.gone
                and self.ready
                and generation == self.generation
                and payload == self._last_payload
            ):
                if ok:
                    first = self.stack.currentWidget() is not self.view
                    self.stack.setCurrentWidget(self.view)
                    self.fallback.hide()  # Not left under the page.
                    self.opened = True
                    self.slow.stop()
                    self.waiting.stop()
                    if first:
                        self.drawn.emit()
                    wanted, self._focus_pending = self._focus_pending, None
                    held = self.window().focusWidget()
                    # Still here (nobody clicked elsewhere meanwhile).
                    if wanted and (held is None or self.isAncestorOf(held)):
                        self._take_focus(wanted == "field")
                    if not self.transparent:
                        # Match the colour the page actually paints (styles
                        # set it, not only dark mode): a resize then never
                        # shows a light strip before the page catches up.
                        webengine.run_in(
                            self.page,
                            "getComputedStyle(document.body).backgroundColor",
                            lambda value: self._match_background(value, dark),
                        )
                else:
                    self._failed("render")

        dark = state.get("dark", False)
        # The placeholder wears the page's colour, never a grey flash; on see-
        # through glass it stays see-through (an opaque box flashed square
        # before the rounded glass appeared).
        self.fallback.setStyleSheet(
            "background: %s;"
            % ("transparent" if self.transparent else "#171717" if dark else "#f5f7fb")
        )
        # The host draws rounded, see-through glass for a transparent one.
        self.page.setBackgroundColor(self.base_colour(state))
        webengine.run_in(
            self.page, f"window.steedUI && window.steedUI.render({payload})", rendered
        )

    def _context_menu(self, point):
        """Right-click: what the page offers where you clicked (Copy Reply),
        then the engine's own editing entries for a field, or Copy and Select
        All elsewhere."""
        if self.disposed or not self.ready:
            return
        where = self.view.mapToGlobal(point)
        request = self.view.lastContextMenuRequest()
        editable = bool(request is not None and request.isContentEditable())

        def show(items):
            if self.gone or not self.ready:
                return
            menu = QMenu(self.view)
            items = items if isinstance(items, list) else []
            for index, label in enumerate(items[:4]):
                if isinstance(label, str) and label:
                    menu.addAction(label[:60]).triggered.connect(
                        lambda _=False, index=index: webengine.run_in(
                            self.page,
                            "window.steedUI && steedUI.contextAction && "
                            f"steedUI.contextAction({index})",
                        )
                    )
            if menu.actions():
                menu.addSeparator()
            names = (
                ("undo", "redo", None, "cut", "copy", "paste", None, "select_all")
                if editable
                else ("copy", None, "select_all")
            )
            for name in names:
                if name is None:
                    menu.addSeparator()
                else:
                    menu.addAction(webengine.menu_action(self.page, name))
            self.context_menu = menu
            if show_context_menu(menu, self, where) is menu:
                # A Qt menu (no browser window here), freed once it closes.
                menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        webengine.run_in(
            self.page,
            "window.steedUI && steedUI.contextItems ? steedUI.contextItems() : []",
            show,
        )

    def focus_content(self, field=False):
        """Give the page the keyboard, now or as soon as it shows. field: on
        the field the page opens on (its steedUI.focus), such as History's
        search box."""
        if self.disposed:
            return
        if self.ready and self.stack.currentWidget() is self.view:
            self._take_focus(field)
            return
        # Still loading: the keyboard waits here, not in what was left.
        if field or self._focus_pending is None:
            self._focus_pending = "field" if field else "page"
        self.setFocus()

    def _take_focus(self, field):
        self.view.setFocus()
        if field:
            webengine.run_in(
                self.page, "window.steedUI && steedUI.focus && steedUI.focus()"
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Moving the agents panel from the sidebar into a tab can leave the
        # layout believing it is current while the page keeps its docked
        # size, showing a strip of background; give it the whole area.
        self.fit()

    def fit(self):
        """Give the page (and its placeholder) the whole surface."""
        self.stack.setGeometry(self.rect())
        for index in range(self.stack.count()):
            widget = self.stack.widget(index)
            if widget is not None and widget.geometry() != self.rect():
                widget.setGeometry(self.rect())

    def eventFilter(self, watched, event):
        if (
            watched is self.view
            and event.type() == QEvent.Type.Resize
            and self.view.size() != self.size()
            and not self.disposed
        ):
            QTimer.singleShot(0, lambda: None if sip.isdeleted(self) else self.fit())
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        super().showEvent(event)
        self.wake()
        if self.reload_when_shown:
            self.reload()
        QTimer.singleShot(0, lambda: None if sip.isdeleted(self) else self.fit())

    def sleep(self, scroll=None, drafts=None):
        """Free the page and its process while hidden (Memory saver unloading
        Steed's own page in a background tab). Its controller and state stay:
        shown again, the page loads the same document, gets its last state,
        goes back to scroll and gets drafts (what you had typed: [place,
        text], see page_drafts.SLEEP_CHECK) back in its fields. False if it can't
        sleep."""
        if self.disposed or self.asleep or not self.ready or self.isVisible():
            return False
        self.asleep = True
        if webengine.tab_state(self.page) == webengine.ACTIVE:
            webengine.set_tab_state(self.page, webengine.FROZEN)
        webengine.set_tab_state(self.page, webengine.UNLOADED)
        if webengine.tab_state(self.page) != webengine.UNLOADED:
            # The engine kept it (it wants the page awake): it stays as it is.
            self.asleep = False
            if webengine.tab_state(self.page) != webengine.ACTIVE:
                webengine.wake(self.page)
            return False
        self.ready = False
        self.timeout.stop()
        self.slow.stop()
        self._scroll_back = scroll
        self._drafts = drafts or None
        self.stack.setCurrentWidget(self.fallback)
        self._loading()
        self.retry.hide()
        self.close_button.hide()
        # Shown again, the engine loads the document it had: this lets it.
        self.page.loading_document = True
        return True

    def wake(self):
        """Bring a sleeping page back (it is shown, or about to be)."""
        if not self.asleep or self.disposed:
            return
        self.asleep = False
        self.timeout.start(15000)
        self._loading()
        if self._scroll_back:
            self.drawn.connect(self._restore_scroll)
        webengine.wake(self.page)

    def _restore_scroll(self):
        self.drawn.disconnect(self._restore_scroll)
        scroll, self._scroll_back = self._scroll_back, None
        if scroll and not self.disposed:
            webengine.run_in(
                self.page,
                "(saved => { for (const [id, top] of saved) {"
                " const element = id === null ? (document.scrollingElement ||"
                " document.body) : document.getElementById(id);"
                " if (element) element.scrollTop = top; } })("
                + json.dumps(scroll)
                + ")",
            )

    def _match_background(self, value, dark=False):
        found = re.fullmatch(
            r"rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)", str(value or "")
        )
        if self.gone or found is None or found[4] not in (None, "1"):
            return
        painted = QColor(*(int(found[i]) for i in (1, 2, 3)))
        self._painted[bool(dark)] = painted
        self.page.setBackgroundColor(painted)

    def conceal(self):
        """Cover stale pixels synchronously before publishing a private state."""
        if not self.disposed:
            self.stack.setCurrentWidget(self.fallback)
            self.waiting.stop()
            self.notice.setText("Switching profile…")
            self.notice.setVisible(self.notices)
            self.retry.hide()

    @property
    def name(self):
        """What people call this page, in what it says when it fails."""
        if self.title:
            return f"“{self.title}”"
        return NAMES.get(self.label, f"This {self.label} page")

    def _renderer_ended(self, status):
        """Its page's process ended. Shown, it says what happened, with Try
        again (nothing reloads under your eyes). Hidden (most often taken down
        with another of Steed's pages: they share a profile, so the engine
        can put them in one process), it loads again by itself when next
        shown, rather than waiting there on a Try again you never saw."""
        if self.asleep or self.gone:
            return
        self._failed(webengine.crash_reason(status))
        if not self.disposed and not self.isVisible():
            self.reload_when_shown = True

    def _failed(self, reason="load"):
        """Its page failed (FAILURES' reason): say so in plain words, with
        Try again (and Close, for one that can be closed); nothing is sent
        again on its own."""
        if self.gone:
            return
        self.ready = False
        self.failure = reason if reason in FAILURES else "load"
        self.timeout.stop()
        self.slow.stop()
        self.waiting.stop()
        self.stack.setCurrentWidget(self.fallback)
        self.fallback.show()
        self.notice.setText(failure_text(self.name, self.failure, self.opened))
        self.notice.setVisible(self.notices)
        self.retry.show()
        self.close_button.setVisible(self.closable)
        self.failed.emit(self.failure)

    def dispose(self):
        """Destroy the page, on the Qt thread; the profile it shares with
        Steed's other pages stays (webengine.interface_profile)."""
        if self.disposed:
            return
        self.disposed = True
        self._state = {}
        self._last_payload = None
        self.ready = False
        self.timeout.stop()
        self.slow.stop()
        self.waiting.stop()
        self.page.setWebChannel(None)
        sip.delete(self.view)
