"""Quick palette: run a menu command, jump to a tab, open Settings at one of
its settings, or reopen history/bookmarks.

Prefixes narrow the search: > commands (and settings), % tabs (Firefox's
token for open tabs), # history, * bookmarks and saved tab groups. "@" asks
your agent, as in the address bar.
"""

import re
from functools import cache
from html.parser import HTMLParser
from secrets import token_hex

from PyQt6 import sip
from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from browser import paths, webengine
from browser.i18n import ENGLISH, fill, language, tr, trn
from browser.incognito import is_private
from browser.menus.shortcuts import shown
from browser.surfaces.html_dialog import place_popup
from browser.surfaces.html_surface import HtmlSurface

MAX_ITEMS = 400
# History and bookmarks are searched too, so their rows are allowed beyond that.
MAX_PLACES = 1200
# A hidden palette keeps its renderer this long for a quick reopen, then frees it.
RELEASE_MS = 60000
# Words people look for a command by, beyond its name (VS Code's ">theme",
# Chrome's task manager): matched like its menu path.
# Keyed by command id (browser/menus/commands.py).
KEYWORDS = {
    "page_style": "theme dark light colours colors accent css fonts appearance look",
    "tabs_on_the_side": "vertical tabs side bar sidebar layout",
    "layout_settings": "toolbar buttons menu order appearance customize",
    "compact_mode": "hide toolbar zen focus distraction",
    "liquid_glass": "transparent translucent theme appearance",
    "memory_and_performance": "task manager ram processes sleep unload tabs saver",
    "settings": "preferences options configuration",
    "every_setting": "about:config advanced preferences prefs",
    "keyboard_shortcuts": "keys hotkeys keybindings keymap",
    "reader_view": "reading mode article",
    "user_scripts_and_styles": "userchrome usercontent css greasemonkey",
    "ad_blocking": "adblock ublock trackers ads",
    "agent_dashboards": "data panels",  # Their old name.
    "pin_tab": "unpin",
    "mute_tab": "unmute sound audio silence",
    "move_tab_to_new_window": "detach pop out tear off",
    "duplicate_tab": "copy clone",
    "restore_closed_tab": "restore undo",  # Its old name: Restore closed tab.
    "give_tab_control": "agent use my tab hand over share delegate",
    "take_back_tab": "stop agent return tab",
    "tab_map": "constellation overview all tabs zoom out expose clusters topics groups",
    # Either word finds whichever Settings offers ("private" found nothing
    # with incognito alone, "incognito" nothing with the private profile).
    "new_incognito_window": "private window private browsing secret",
    "new_private_window": "incognito private window private browsing",
    "switch_to_incognito": "private window private browsing leave",
    "switch_to_private": "incognito private window private browsing leave",
    "forget_private_profile": "incognito private browsing clear",
}
# What narrows the search when typed first (and "@", which asks your agent).
SCOPES = ">%#*@"


def written(address):
    """An address as the address bar writes it: Steed's pages as steed:name
    (the palette listed New Tab and Welcome as steed://newtab/ beside the
    address bar's steed:memory: round 18's walk)."""
    if not isinstance(address, str) or not address.startswith("steed://"):
        return address
    from PyQt6.QtCore import QUrl

    from browser.newtab.start_pages import display_url

    return display_url(QUrl(address))


def scope_end(text):
    """Where the query after a scope prefix ("% ", ">") starts; 0 without one."""
    found = re.match(r"[>%#*@]\s*", text or "")
    return found.end() if found else 0


def menu_commands(menus):
    """(path, text, action) for every enabled, named action, following submenus."""
    found, seen = [], set()

    def walk(menu, path):
        if sip.isdeleted(menu) or id(menu) in seen:
            return
        seen.add(id(menu))
        for action in menu.actions():
            if action.isSeparator():
                continue
            # A hidden sub-menu marked for the palette (Agents → Agent
            # Settings: listed in Settings, kept out of the menu) still counts.
            if not action.isVisible() and not action.property("steed_palette"):
                continue
            text = plain(action.text())
            if not text:
                continue
            if action.menu() is not None:
                walk(action.menu(), path + [text])
            elif action.isEnabled():
                found.append((" › ".join(path), text, action))

    for name, menu in menus.items():
        if menu.menuAction().isVisible():  # Agents, with agent features off.
            walk(menu, [plain(menu.title()) or name.title()])
    return found


def plain(label):
    """A menu label as shown: "&&" is an ampersand, a single "&" marks the
    access key ("Memory && Performance…" is "Memory & Performance…")."""
    return label.replace("&&", "\0").replace("&", "").replace("\0", "&").strip()


def keywords(command):
    """The words a command is also found by (see KEYWORDS): command is an
    action, a command id, or a label (in any case)."""
    from browser.menus.commands import by_label, id_of

    if not isinstance(command, str):
        return KEYWORDS.get(id_of(command), "")
    return KEYWORDS.get(command) or KEYWORDS.get(by_label(command), "")


SETTINGS_PAGE = paths.WEB / "settings.html"


class _SettingsIndex(HTMLParser):
    """Each named setting on the Settings page: a switch's bold name, or the
    label of a list or field, with its section and the words it is found by
    (its own data-keywords and its card's)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = []
        self.section = self.heading = None
        self.in_heading = False
        self.card = ""
        self.label = None
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        classes = (values.get("class") or "").split()
        if tag == "section" and values.get("data-panel"):
            self.section, self.heading = values["data-panel"], None
        elif tag == "h2" and self.section and self.heading is None:
            self.heading, self.in_heading = "", True
        if "settings-card" in classes:
            self.card = values.get("data-keywords") or ""
        if tag == "label" and values.get("for") and self.section:
            self.label = {
                "for": values["for"],
                "keywords": values.get("data-keywords") or "",
                "text": "",
                "strong": None,
                "in_strong": False,
            }
        elif self.label is not None:
            if tag == "strong":
                self.label["strong"], self.label["in_strong"] = "", True
            elif tag == "small" or "more" in classes:
                self.skipping += 1  # A switch's help, not its name.

    def handle_endtag(self, tag):
        if tag == "h2":
            self.in_heading = False
        if self.label is None:
            return
        if tag == "strong":
            self.label["in_strong"] = False
        elif tag in ("small", "span") and self.skipping:
            self.skipping -= 1
        elif tag == "label":
            label, self.label, self.skipping = self.label, None, 0
            name = label["strong"] if label["strong"] is not None else label["text"]
            name = " ".join(name.split())
            # Settings, not the fields of a form (a new profile's name).
            if name and re.fullmatch(r"[a-z_]+", label["for"]):
                words = f"{label['keywords']} {self.card}".strip()
                self.found.append(
                    (self.section, self.heading or "", label["for"], name, words)
                )

    def handle_data(self, data):
        if self.in_heading:
            self.heading += data
        if self.label is not None and not self.skipping:
            key = "strong" if self.label["in_strong"] else "text"
            self.label[key] += data


@cache
def settings_index():
    """Settings' own settings, for the palette: [(section, heading, element
    id, name, keywords)], read from the Settings page once. A power user
    looked for "theme" and "dark" and never found Dark appearance (r11)."""
    try:
        source = SETTINGS_PAGE.read_text(encoding="utf-8")
    except OSError:
        return ()
    parser = _SettingsIndex()
    parser.feed(source)
    return tuple(parser.found)


SEPARATORS = re.compile(r"[\s›·/.\-_:,;()…&?=]+")


def tier(query, text):
    """How well query matches text, as the palette page ranks it (palette.js):
    6 the whole of it, 5 its start, 4 the start of its words (each word
    typed), 3 inside it, 2 each word inside it, 1 initials, each letter
    starting one of its words ("nt": New Tab); 0 not at all. Letters
    scattered through words ("pin" in "Print", or "P" and "in" in "New
    Profile in New Window") don't count."""
    if not query:
        return 1
    haystack = (text or "").lower()
    if not haystack:
        return 0
    if query in (haystack, haystack.removesuffix("…")):
        return 6
    if haystack.startswith(query):
        return 5
    terms, words = query.split(), [w for w in SEPARATORS.split(haystack) if w]
    if all(any(word.startswith(term) for word in words) for term in terms):
        return 4
    if query in haystack:
        return 3
    if all(term in haystack for term in terms):
        return 2
    return 1 if _initials("".join(terms), haystack) else 0


# Little words are no initials ("pin" is not Profile In New Window).
LITTLE = frozenset(
    {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or"}
    | {"the", "to", "with"}
)


def _initials(query, haystack):
    if len(query) < 2:
        return False
    starts = "".join(
        word[0] for word in SEPARATORS.split(haystack) if word and word not in LITTLE
    )
    position = -1
    for char in query:
        position = starts.find(char, position + 1)
        if position < 0:
            return False
    return True


def score(query, row):
    """A row's score (None: no match): the title counts most, then the words a
    command is known by, then its menu path or address."""
    title = tier(query, row["title"])
    known = min(tier(query, row.get("keywords", "")), 4)
    detail = min(tier(query, row.get("detail", "")), 4)
    best = max(
        title and title * 10 + 2, known and known * 10 + 1, detail and detail * 10 - 5
    )
    return best if best > 0 else None


class CommandPalette(QDialog):
    """One reusable popup per window; filtering happens in the page."""

    released = pyqtSignal()
    native = False

    def __init__(self, window):
        super().__init__(
            window, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
        )
        self.browser = window
        self.context = token_hex(16)
        self.items = {}
        self.mode = ""
        self.idle = QTimer(self)
        self.idle.setSingleShot(True)
        self.idle.setInterval(RELEASE_MS)
        self.idle.timeout.connect(self.released.emit)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        self._build(layout)

    def _build(self, layout):
        self.surface = HtmlSurface("palette", self, label="command palette")
        self.surface.command.connect(self.command)
        layout.addWidget(self.surface)
        # Glass in the menus' rounded panel (palette.css on the tokens): it
        # was a dark rectangle with no blur and corners of its own (design
        # review). Its page draws the tint over the frosted window behind.
        self.backdrop = self.frosted = None
        self.setStyleSheet("QDialog QWidget { background: transparent; }")
        self.surface.transparent = True
        layout.setContentsMargins(0, 0, 0, 0)

    def _frost(self):
        if getattr(self, "backdrop", False) is False or self.native:
            return
        from browser.surfaces.html_menu import behind

        colors = getattr(getattr(self.browser, "address_bar", None), "colors", {})
        self.backdrop, self.frosted = behind(
            self, self.browser, colors.get("menu") or colors.get("toolbar") or "#202020"
        )

    def paintEvent(self, event):
        if getattr(self, "backdrop", None) is None:
            return super().paintEvent(event)
        from browser.surfaces.html_menu import paint_rounded

        paint_rounded(self, self.backdrop, self.frosted)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.isVisible():
            self._frost()
            self.update()

    def showEvent(self, event):
        self.idle.stop()
        self._frost()
        super().showEvent(event)

    # Set by the window from the memory mode; negative keeps the palette loaded.
    keep_ms = RELEASE_MS

    def hideEvent(self, event):
        if self.keep_ms >= 0:
            self.idle.start(self.keep_ms)
        super().hideEvent(event)

    def _rows(self):
        """Fresh tokens for every open tab and enabled menu command."""
        self.context = token_hex(16)
        self.items = {}
        rows = []
        opened = set()  # The open tabs' addresses: not listed again as places.
        window = self.browser
        for owner in [window, *window._same_profile_windows()]:
            for tab in owner.tabs:
                if getattr(tab, "agent_panel", False):
                    continue
                token = token_hex(8)
                self.items[token] = ("tab", owner, tab)
                address = owner._tab_url(tab)
                opened.add(address)
                rows.append(
                    {
                        "id": token,
                        "kind": "tab",
                        "title": tab.title() or written(address),
                        "detail": written(address)
                        + (" · " + tr("other window") if owner is not window else ""),
                        "current": owner is window
                        and tab is window.tabs[window.current_tab_index],
                    }
                )
        open_urls = opened
        from browser.menus.commands import english

        for path, text, action in menu_commands(window._layout_menus):
            token = token_hex(8)
            self.items[token] = ("command", None, action)
            words = keywords(action)
            if language() != ENGLISH:  # Found by its English name too.
                words = f"{words} {english(action)}".strip()
            rows.append(
                {
                    "id": token,
                    "kind": "command",
                    "title": text,
                    "detail": path,
                    "keywords": words,
                    "shortcut": shown(action.shortcut()),
                }
            )
        return rows[:MAX_ITEMS] + self._settings() + self._places(open_urls)

    def _settings(self):
        """Each of Settings' settings: choosing one opens Settings at it."""
        if self.browser.profile_manager.is_private():
            return []  # Incognito has no Settings of its own to open.
        rows = []
        for section, heading, element, name, words in settings_index():
            token = token_hex(8)
            self.items[token] = ("setting", None, (section, element))
            row = {
                "id": token,
                "kind": "setting",
                "title": tr(name),
                "detail": fill(tr("Settings › {heading}"), heading=tr(heading)),
                # Found by its English name too, as commands are.
                "keywords": words if language() == ENGLISH else f"{words} {name}",
            }
            # One that is on or off shows which, and changes in place
            # (design review): Enter still opens Settings at it.
            on = self._switch_state(element)
            if on is not None:
                row.update(toggle=True, on=on)
            rows.append(row)
        return rows

    def _switch_state(self, key):
        """Whether a setting that is on or off is on; None for any other
        (or one about how Steed treats agents, changed only in Settings)."""
        from browser.settings import config_settings

        setting = config_settings.described(key)
        if (
            setting is None
            or setting.kind != "bool"
            or not setting.editable
            or setting.agents
            or key == "agent_features"
        ):
            return None
        window = self.browser
        if key == "dark_mode":
            return bool(
                window.profile_manager.registry.page_style.dark(
                    window.profile_manager.current_profile_name
                )
            )
        return config_settings.current(window.config, setting) is True

    def _toggle(self, token):
        """A setting's switch in the palette: turned as Settings turns it,
        the palette staying open with its row showing the change."""
        from browser.settings import config_settings

        item = self.items.get(token)
        if item is None or item[0] != "setting":
            return
        key = item[2][1]
        on = self._switch_state(key)
        if on is None:
            return
        window = self.browser
        try:
            changes = config_settings.validate(window.config, {key: not on})
        except ValueError as error:
            window.status_bar.showMessage(str(error), 5000)
            return
        config_settings.apply(window.profile_manager.registry, changes, window)
        for row in self.shown_rows:
            if row["id"] == token:
                row["on"] = self._switch_state(key)
        self._publish(self.shown_rows)

    def _search(self, text):
        """Nothing matched: the words go to your search engine, in a new tab."""
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            return
        window = self.browser
        url = window.address_bar.search_address(text.strip())
        if not url or window._closing:
            return
        self.hide()
        window._new_tab(url=url)

    def _places(self, open_urls):
        """Bookmarks, then history, newest first, for pages not already open."""
        window = self.browser
        profile = window.profile_manager.current_profile_name
        places, seen = [], set(open_urls)
        # Recently closed tabs, newest first: reopening keeps their place.
        for closed in window.closed_tabs.entries(profile):
            token = token_hex(8)
            self.items[token] = ("closed", None, closed.state.tab_id)
            places.append(
                {
                    "id": token,
                    "kind": "closed",
                    "title": closed.state.title or written(closed.state.url),
                    "detail": written(closed.state.url),
                }
            )
        bookmarks = []
        if not is_private(profile):
            try:
                state = window.profile_manager.registry.start_pages.state(profile)
                bookmarks = state["bookmarks"]
            except (KeyError, ValueError, OSError):
                bookmarks = []
        history = window.history.entries() if window.history is not None else []
        manager = window.tab_manager
        for group in manager.saved_groups() if manager is not None else []:
            token = token_hex(8)
            self.items[token] = ("group", None, group["group_id"])
            count = len(group["tabs"])
            places.append(
                {
                    "id": token,
                    "kind": "group",
                    "title": group["name"],
                    "detail": fill(
                        trn("Saved group · {n} tab", "Saved group · {n} tabs", count),
                        n=count,
                    ),
                }
            )
        for kind, entries in (
            ("bookmark", ((b["url"], b["title"]) for b in bookmarks)),
            ("history", ((e.url, e.title) for e in history)),
        ):
            for url, title in entries:
                if url in seen or len(places) >= MAX_PLACES:
                    continue
                seen.add(url)
                token = token_hex(8)
                self.items[token] = (kind, None, url)
                places.append(
                    {
                        "id": token,
                        "kind": kind,
                        "title": title or written(url),
                        "detail": written(url),
                    }
                )
        return places

    def _place(self):
        window = self.browser
        from browser.look.lumen import text_scale

        # Wider with larger text (Text size), so its hint still fits: at
        # 150% "…or @ to ask your agent" was cut at 640 px (round 19's walk).
        widest = round(640 * max(1.0, text_scale(window.config)))
        width = min(widest, max(420, window.width() - 120))
        anchor = window.mapToGlobal(
            QPoint((window.width() - width) // 2, max(40, window.height() // 9))
        )
        place_popup(self, window, anchor, (width, 440))
        # Its full height, for what it shows to fit in (_fit).
        self.full_height = self.height()

    def _fit(self, height):
        """As tall as what it shows (its page measures it), up to its full
        height, where the rest scroll: one result stood over 400 px of
        nothing down to its footer (round 18's walk)."""
        full = getattr(self, "full_height", None) or self.height()
        if type(height) is not int or not 60 <= height <= 4000:
            return
        target = min(height, full)
        if target != self.height():
            self.resize(self.width(), target)

    def _ask_off(self):
        """Why agents are off in this window, or None where "@" asks them."""
        window = self.browser
        if window.profile_manager.is_search_profile():
            return "incognito"
        if window.profile_manager.is_private():
            return "private"
        return None if window.address_bar.ask_agents else "settings"

    def _ask(self):
        """Who "@" asks: {"agents": [[token, name]]}, or None where agents are
        off (Settings, or an incognito window)."""
        window = self.browser
        if not window.address_bar.ask_agents:
            return None
        if window.profile_manager.is_private():
            return None
        from browser.navigation.address_bar import site_of
        from browser.reading.page_text import COMMON_WORDS, plain_words, site_names

        current = window.tabs[window.current_tab_index]
        pages = [t for t in window.tabs if window.asks_with_page(t)]

        def named_by(tab):
            title, url = tab.title(), tab.url().toString()
            names = site_names(title, url)
            return {
                "site": site_of(url),
                "names": names,
                "words": plain_words(f"{title} {' '.join(names)}"),
            }

        return {
            "agents": [list(agent) for agent in window._suggestion_agents()],
            # Whether the page in front goes with the question (a web page;
            # New Tab and Steed's own pages have none).
            "page": window.asks_with_page(current),
            # The web tabs a question can name instead ("Using my RTINGS
            # tab…"), matched as BrowserWindow.named_tabs does.
            "tabs": [named_by(t) for t in pages],
            "current": pages.index(current) if current in pages else None,
            "common": sorted(COMMON_WORDS),
        }

    def present(self, mode=""):
        """Show commands and tabs; mode "%" starts on tabs, ">" on commands."""
        self.mode = mode
        rows = self._rows()
        self._place()
        self._publish(rows)
        self.show()
        self.raise_()
        self.activateWindow()
        # The keyboard goes to the palette at once, even on its first opening
        # while its page still loads (the page focuses its field when it
        # renders); typing before then is not lost to the window behind.
        self.surface.view.setFocus()
        if self.surface.ready:
            webengine.run_in(
                self.surface.page, "window.steedPalette && steedPalette.focus()"
            )
        else:
            QTimer.singleShot(400, self._focus_when_shown)

    def _publish(self, rows):
        window = self.browser
        self.shown_rows = rows
        self.surface.publish(
            {
                "context": self.context,
                "rows": rows,
                "mode": self.mode,
                "ask": self._ask(),
                # Why "@" asks nobody here: "incognito", "private" (the
                # private profile) or "settings" (agent features off).
                "ask_off": self._ask_off(),
                "dark": window.profile_manager.registry.page_style.dark(
                    window.profile_manager.current_profile_name
                ),
            }
        )

    def _focus_when_shown(self):
        if self.isVisible():
            self.surface.view.setFocus()
            webengine.run_in(
                self.surface.page, "window.steedPalette && steedPalette.focus()"
            )

    def command(self, command):
        if command.get("context") != self.context:
            return
        if command.get("action") == "close":
            self.hide()
            return
        if command.get("action") == "fit":
            self._fit(command.get("height"))
            return
        if command.get("action") == "ask":
            self._ask_agent(command.get("text"))
            return
        if command.get("action") == "toggle":
            self._toggle(command.get("id"))
            return
        if command.get("action") == "search":
            self._search(command.get("text"))
            return
        if command.get("action") != "choose":
            return
        item = self.items.get(command.get("id"))
        if item is None:
            return
        kind, owner, target = item
        self.hide()
        if kind == "group":
            if not self.browser._closing:
                self.browser.open_saved_group(target)
            return
        if kind in ("history", "bookmark"):
            if not self.browser._closing:
                self.browser._new_tab(url=target)
            return
        if kind == "closed":
            if not self.browser._closing:
                self.browser._restore_closed_tab(target)
            return
        if kind == "setting":
            if not self.browser._closing:
                section, element = target
                self.browser._open_settings(section, intent="find:" + element)
            return
        if kind == "tab":
            if (
                sip.isdeleted(owner)
                or sip.isdeleted(target)
                or target not in owner.tabs
            ):
                return
            owner._switch_tab(owner.tabs.index(target))
            owner.raise_()
            owner.activateWindow()
            target.setFocus()
        elif not sip.isdeleted(target) and target.isEnabled():
            target.trigger()

    def _ask_agent(self, text):
        """An "@" question, asked as the address bar asks it (on this tab)."""
        if (
            not isinstance(text, str)
            or not text.startswith("@")
            or len(text) > 4000
            or self._ask() is None
        ):
            return
        self.hide()
        if not self.browser._closing and self.browser.tabs:
            window = self.browser
            window.ask_typed(window.tabs[window.current_tab_index], text)

    def dispose(self):
        self.idle.stop()
        if self.surface is not None:
            self.surface.dispose()


class NativeCommandPalette(CommandPalette):
    """The same commands and tabs in a plain Qt list, with no renderer."""

    native = True

    def _build(self, layout):
        self.surface = None
        self.query = QLineEdit(self)
        self.query.setPlaceholderText(
            tr(
                "Search everything: tabs, history, bookmarks, commands and settings"
                "  (> only commands and settings, % only tabs, # only history,"
                " * only bookmarks; @ asks your agent)"
            )
        )
        self.query.setAccessibleName(tr("Search tabs and commands"))
        self.query.textChanged.connect(self._filter)
        self.query.returnPressed.connect(self._choose_current)
        self.results = QListWidget(self)
        self.results.setAccessibleName(tr("Matching tabs and commands"))
        self.results.itemActivated.connect(self._choose)
        self.query.installEventFilter(self)
        layout.addWidget(self.query)
        layout.addWidget(self.results)

    def present(self, mode=""):
        self.mode = mode
        self.rows = self._rows()
        self.asking = self._ask()
        self._place()
        self.query.setText(mode)
        self._filter()
        self.show()
        self.raise_()
        self.activateWindow()
        self.query.setFocus()

    def eventFilter(self, source, event):
        from PyQt6.QtCore import QEvent

        if source is self.query and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                row = self.results.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
                if 0 <= row < self.results.count():
                    self.results.setCurrentRow(row)
                return True
            if key == Qt.Key.Key_Escape:
                self.hide()
                return True
            if self._rescope(event):
                return True
        return super().eventFilter(source, event)

    def _rescope(self, event):
        """As the page's palette: Backspace at the start of the query takes a
        whole scope prefix ("% ") away, and another prefix typed there
        replaces it (never "%>theme")."""
        text, at = self.query.text(), self.query.cursorPosition()
        end = scope_end(text)
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if (
            not end
            or self.query.hasSelectedText()
            or not 0 < at <= end
            or modifiers & ~Qt.KeyboardModifier.ShiftModifier
        ):
            return False
        if event.key() == Qt.Key.Key_Backspace:
            self.query.setText(text[end:])
            self.query.setCursorPosition(0)
        elif event.text() and event.text() in SCOPES:
            self.query.setText(event.text() + text[end:])
            self.query.setCursorPosition(1)
        else:
            return False
        return True

    def _ask_items(self, text):
        """ "@question": a row for each assistant that could answer it."""
        from browser.navigation.address_bar import ask_rows

        self.results.clear()
        if self.asking is None:
            item = QListWidgetItem(
                tr(
                    "Agents are off here (Settings → Agents, or an incognito window)."
                    " % searches your tabs."
                )
            )
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.results.addItem(item)
            return
        agents = [tuple(agent) for agent in self.asking["agents"]]
        page = self.asking.get("page")
        for token, name, question in ask_rows(text.strip(), agents):
            label = fill(
                tr("Ask {name}: “{question}”")
                if question
                else tr("Ask {name} about this page")
                if page
                else tr("Ask {name}"),
                name=name,
                question=question,
            )
            item = QListWidgetItem(tr("Ask") + " · " + label)
            ask = f"@{token} {question}".rstrip() if token else text.strip()
            item.setData(Qt.ItemDataRole.UserRole, "ask:" + ask)
            self.results.addItem(item)
        self.results.setCurrentRow(0)

    def _filter(self):
        text = self.query.text()
        if text.strip().startswith("@"):
            self._ask_items(text)
            return
        kind = None
        prefixes = {">": "command", "%": "tab", "#": "history", "*": "bookmark"}
        if text[:1] in prefixes:
            kind, text = prefixes[text[:1]], text[1:]
        phrase = " ".join(text.casefold().split())
        bonus = {"tab": 0.5, "group": 0.4, "bookmark": 0.3}
        ranked = []
        for row in self.rows:
            if not (
                not kind
                or row["kind"] == kind
                or (kind == "bookmark" and row["kind"] == "group")
                or (kind == "tab" and row["kind"] == "closed")
                or (kind == "command" and row["kind"] == "setting")
            ):
                continue
            # With nothing typed, show tabs rather than every page ever visited.
            if not (kind or phrase or row["kind"] == "tab"):
                continue
            found = score(phrase, row) if phrase else 0
            if found is not None:
                ranked.append((found + bonus.get(row["kind"], 0), row))
        self.results.clear()
        # Stable: rows that score the same keep their order (newest first).
        ranked.sort(key=lambda entry: -entry[0])
        for _, row in ranked:
            label = row["title"]
            if row.get("shortcut"):
                label += f"    {row['shortcut']}"
            badge = {
                "tab": tr("Tab"),
                "history": tr("History"),
                "bookmark": tr("Bookmark"),
                "group": tr("Group"),
                "closed": tr("Closed tab"),
                "setting": tr("Setting"),
            }
            kind = badge.get(row["kind"])
            item = QListWidgetItem(f"{kind} · {label}" if kind else label)
            item.setToolTip(row["detail"])
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.results.addItem(item)
        if self.results.count():
            self.results.setCurrentRow(0)

    def _choose_current(self):
        item = self.results.currentItem()
        if item is not None:
            self._choose(item)

    def _choose(self, item):
        chosen = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(chosen, str) and chosen.startswith("ask:"):
            self._ask_agent(chosen.removeprefix("ask:"))
            return
        self.command(
            {
                "context": self.context,
                "action": "choose",
                "id": item.data(Qt.ItemDataRole.UserRole),
            }
        )
