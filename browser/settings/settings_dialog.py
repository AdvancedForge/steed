"""Maintained HTML preferences and profile workspace; Python owns all writes."""

import re
import sqlite3
from secrets import token_hex

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QDialog, QVBoxLayout

from browser.agents.chat.website_chats import WEB_CHATS
from browser.agents.providers.agent_activity import (
    COST_MOST,
    OTHER_AMOUNT,
    long_chat_choices,
    set_long_chat_note,
    set_spending,
    spending,
)
from browser.config import DEFAULT_SEARCH_ENGINE, Config
from browser.i18n import N_, fill, number, tr, trn
from browser.incognito import PRIVATE_NAME, SEARCH_NAME, is_private, offered
from browser.look.page_style import ACCENTS, BROWSER_COLOURS
from browser.look.tab_appearance import TAB_POSITIONS, VALUE_LABELS
from browser.navigation import search_keywords
from browser.newtab.start_pages import SCOPE_EVERY, SCOPE_THIS
from browser.surfaces.html_surface import HtmlSurface
from browser.utils import sanitize_profile_name
from browser.webengine import user_agent_mismatch

DEFAULTS = {
    "home_page": "steed:newtab",
    "new_tab_page": "steed:newtab",
    "search_engine": DEFAULT_SEARCH_ENGINE,
    "restore_tabs_on_startup": True,
    "dark_mode": False,
    "dark_pages": False,
    "spellcheck_language": "",
    # Steed's own language (browser/i18n.py): your desktop's, or one chosen.
    "language": "system",
    "safe_browsing": True,
    "check_updates": True,
    "open_again": "front",
    "notifications_where": "desktop",
    "notifications_often": "every",
    "agent_features": True,
    "keep_agent_chats": True,
    "agent_replay": False,
    "remember_pages": False,
    "remember_pages_except": "",
    "user_agent_override": "",
    "google_login_compatibility": True,
    "incognito_mode": "fresh",
    "global_cookie_sharing_mode": "on_switch",
    "global_cookie_sharing_apply_on_startup": True,
    "block_third_party_cookies": False,
    "default_profile": "global",
    "devtools_side": "right",
    "native_interface": False,
    "save_before_closing": True,
    "search_suggestions": True,
    "address_autocomplete": True,
    "ask_download_location": False,
    "tab_previews": True,
    "visual_effects": "full",
    "contrast": "auto",
    "text_size": "auto",
    "tab_card_fixed_width": True,
    "auto_zoom_small_text": True,
    "strip_tracking": True,
    "reader_engine": "defuddle",
    "agent_page_text": "article",
    "link_rules": "steed",
    "link_rules_file": "",
    "link_rules_extra": "",
    "cookie_banners": "reject",
    "cookie_banners_agents": "same",
    "cookie_banner_skip": "",
    "cookie_banner_rules_file": "",
    "https_first": True,
    "mouse_gestures": False,
    "secure_dns": "off",
    "secure_dns_server": "https://cloudflare-dns.com/dns-query",
    "resist_fingerprinting": False,
    "translate_service": "",
    "translate_language": "",
    "selection_answers": "margin",
    "agent_approvals": "sidebar",
}
SECTIONS = (
    "general",
    "profile",
    "tabs",
    "view",
    "privacy",
    "agents",
    "everything",
    # Agents → Website chats: a page of Agents' own (it was a menu that
    # floated over the cards: design reviews, 2026-12-02).
    "web_chats",
)
# Its cards beside each chatbot's website: what they run.
WEB_CHAT_TOOLS = {
    "dock": "_dock_web_chat",
    "share": "_choose_web_chat",
    "relay": "_open_chatbot_relay",
}
# Sections by their earlier names: Cookies is now part of Privacy & security.
RENAMED = {"cookies": "privacy"}
# Settings → Everything: the pages it opens (each in a new tab), and
# Dictation and Read Aloud, which are dialogs.
DIRECTORY = frozenset(
    (
        "history", "bookmarks", "downloads", "tab-groups", "library", "passwords",
        "cookies", "permissions", "adblock", "access", "style", "layout",
        "newtab-settings", "welcome", "agents", "agent-setup", "tasks", "activity",
        "connections", "services", "panels", "apps", "userscripts", "memory",
        "features", "dictation", "read-aloud", "watches", "automations",
        "skills", "pages", "packs", "config",
    )
)  # fmt: skip
# Settings → All pages: what it shows first until you have opened some (then
# the ones you open most from Settings); its other cards (Import, Sync,
# Export and Import settings, Sessions, Session history, Keyboard shortcuts)
# open dialogs, as their menu entries do (Settings search found none of them:
# power, round 18).
MOST_USED = ("history", "bookmarks", "downloads", "passwords", "style", "adblock")
DIALOGS = {
    "import": "_open_import",
    "sync": "_open_sync",
    "export_settings": "export_settings",
    "import_settings": "import_settings",
    "sessions": "open_sessions",
    "session_history": "_open_session_history",
    "shortcuts": "edit_shortcuts",
}
ALL_PAGES = DIRECTORY | set(DIALOGS)


class SettingsDialog(QDialog):
    """A nonmodal workspace that saves each change as you make it (a typed
    address or name when you leave its field), as other browsers' settings
    do; with versioned drafts and reviews for profile changes."""

    applied = pyqtSignal()

    def __init__(self, config: Config, parent=None, effective_ua: str = ""):
        super().__init__(parent)
        self.config = config
        self.browser = parent
        self.manager = getattr(parent, "profile_manager", None)
        self.effective_ua = effective_ua
        self.setWindowTitle("Steed · Settings & profiles")
        self.setMinimumSize(560, 420)
        available = self.screen().availableGeometry()
        self.resize(
            min(940, max(560, available.width() - 48)),
            min(730, max(420, available.height() - 48)),
        )
        self._base = self._read_preferences()
        self._draft = dict(self._base)
        self._version = 0
        self._context = 0
        self._section = "general"
        self._intent = ""
        self._intent_revision = 0
        self._last_sequence = 0
        self._ack = 0
        self._identities = {}
        self._targets = {}
        self._review = None
        self._error = ""
        self._notice = ""
        # How much agents ask first: the mode chosen while YOLO's confirmation
        # is open (the menu shows it until you answer, then what is set).
        self._asking_mode = ""
        # Looking for models on this computer, for Agents → Quick jobs.
        self._finder = None
        try:
            from browser.desktop import default_browser

            self._default_browser = default_browser.is_default()
        except OSError:
            self._default_browser = False
        self._closed = False
        self._profiles = []
        self._default_pin = None
        try:
            self._refresh_profiles()
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            self._error = tr(
                "Profiles could not be loaded. Close and reopen settings to try again."
            )
        self._pin_default()
        self.surface = HtmlSurface("settings", self, label="settings")
        self.surface.command.connect(self._on_command)
        self.surface.reloading.connect(self._reload)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.surface)
        if self.manager is not None:
            self.manager.profiles_updated.connect(self.refresh)
            self.manager.profile_changed.connect(self._profile_changed)
            self.manager.registry.settings_changed.connect(self.refresh)
            self.manager.registry.profile_usage_changed.connect(self.refresh)
            self.manager.registry.layout_changed.connect(self._layout_changed)
            # View → Colours changed elsewhere (Style, the New Tab's panel).
            self.manager.registry.start_pages.changed.connect(self._pages_changed)
            # View → Accent colour changed elsewhere (Style).
            self.manager.registry.page_style.changed.connect(self._pages_changed)
            # New profile's "Add this window's extensions too" lists them.
            self.manager.registry.extensions.changed.connect(self._pages_changed)
        self.refresh()
        # Agents → Quick jobs offers the models on this computer it finds.
        from PyQt6.QtCore import QTimer

        QTimer.singleShot(0, self._look_for_models)

    def _read_preferences(self):
        return {
            key: value
            if type(value := self.config.get(key, fallback)) is type(fallback)
            else fallback
            for key, fallback in DEFAULTS.items()
        }

    def _keys(self):
        """The shortcuts the page mentions, as they are now."""
        if self.browser is None or not hasattr(self.browser, "_layout_menus"):
            return {}
        from browser.menus.shortcuts import keys_by_label

        return keys_by_label(
            self.browser,
            (
                "New window",
                "Search what you've read…",
                "Toggle developer tools",
                "Command palette…",
                "New incognito window",
                "New private profile window",
            ),
        )

    @property
    def state(self):
        return {
            "context": self._context,
            "draft_version": self._version,
            "ack": self._ack,
            "section": self._section,
            "intent": self._intent,
            "intent_revision": self._intent_revision,
            "preferences": dict(self._draft),
            "dirty": self._draft != self._base,
            "external_changes": self._read_preferences() != self._base,
            "dark": self._draft["dark_mode"],
            "error": self._error,
            "notice": self._notice,
            "effective_ua": self.manager.current_profile.httpUserAgent()
            if self.manager
            else self.effective_ua,
            "ua_warning": user_agent_mismatch(self._draft["user_agent_override"]),
            "keys": self._keys(),
            # Each setting's badge: which profiles it applies to.
            "scopes": {"this": tr(SCOPE_THIS), "every": tr(SCOPE_EVERY)},
            "tab_position": self._tab_position(),
            # Its choices and Browser colours', in Style's words too.
            "tab_positions": [
                [value, tr(VALUE_LABELS[value])] for value in TAB_POSITIONS
            ],
            "browser_colours_choices": [
                [value, tr(label)] for value, label in BROWSER_COLOURS
            ],
            "density": self._density(),
            "browser_colours": self._browser_colours(),
            "accent": self._accent(),
            "bookmarks_bar": self._bookmarks_bar(),
            "profiles": list(self._profiles),
            "profiles_available": self.manager is not None,
            "current_profile": self.manager.current_profile_name
            if self.manager
            else "",
            "private": self.manager.is_private() if self.manager else False,
            # Privacy → Incognito windows: Forget private profile now.
            "private_offered": PRIVATE_NAME in offered(self.config),
            "private_made": self.manager is not None
            and self.manager.registry.private_profile is not None,
            # Bring in extensions from your profiles… for it, when they have
            # some (it offered none: round 21's second walk).
            "private_bring_in": self.manager is not None and self._private_bring_in(),
            # Settings → Profile → New profile offers to add these to it.
            "extensions": self._extension_names(),
            "review": dict(self._review) if self._review else None,
            "window_links": self.manager is not None,
            "default_browser": self._default_browser,
            # Agents → Spending: ask before a chat passes an amount, and a
            # day's alert (the same two as on Agent activity).
            # And the note in a chat that passes a size (long_chat_choices).
            "spending": {
                **_shown_amounts(spending(self.config)),
                "note": long_chat_choices(self.config)["value"],
                "note_choices": _amount_choices(
                    long_chat_choices(self.config)["choices"]
                ),
            },
            # General → Search keywords: [[keyword, name, yours]].
            "search_keywords": [
                [keyword, name, yours]
                for keyword, name, _, yours in search_keywords.listed(self.config)
            ],
            # Agents → Notes for agents: {topic: note}, each topic's name.
            "agent_notes": self._agent_notes(),
            # Agents → Quick jobs: your sidebar agent ("") or another.
            "quick_jobs": self._quick_jobs(),
            # And how hard they think (the agent's own setting by default).
            "quick_effort": self._quick_effort(),
            # Agents → Chats: how hard new chats think, how long they answer.
            **self._chat_choices(),
            # Agents → New chats: what a new chat starts with (round 14: out of
            # the agent sidebar's Settings and tools).
            "new_chats": self._new_chats(),
            # Agents → How much agents ask first: [[mode, label, what it means]].
            "agent_mode": self._agent_mode(),
            # All pages: the six you open most from here, first.
            "most_used": self._most_used(),
            # Agents → Agent features: what turning it off pauses.
            "agent_off": self._agent_off(),
            # Agents → Website chats: [[name, address]].
            "web_chats": [[name, url] for name, url in WEB_CHATS.items()],
            # General → Language: [[code, name]], your desktop's first.
            "languages": self._languages(),
            "text_sizes": self._text_sizes(),
        }

    def _language_notice(self):
        """What saving the Language says: when it takes effect (Steed's words
        are put in place as it starts), unless it is the one shown now."""
        from browser import i18n

        folder = i18n.user_folder(self.config)
        chosen = i18n.choose(self._draft["language"], folder)
        if chosen == i18n.language():
            return tr("Saved.")
        name = dict(i18n.available(folder)).get(chosen, chosen)
        return fill(
            tr("Saved. Steed is shown in {name} the next time it starts."), name=name
        )

    def _languages(self):
        """The Language list: your desktop's (saying which that is now),
        then every language Steed can be shown in (yours too). The made-up
        ones for testing Steed are chosen in steed:config, as Chrome keeps
        its own out of its settings; one chosen there shows here."""
        from browser import i18n

        folder = i18n.user_folder(self.config)
        desktop = dict(i18n.available(folder)).get(i18n.choose(i18n.SYSTEM, folder))
        return [
            [i18n.SYSTEM, fill(tr("Your desktop's language ({name})"), name=desktop)],
            *(
                [code, name]
                for code, name in i18n.available(folder)
                if code not in i18n.PSEUDO or code == self._draft["language"]
            ),
        ]

    def _text_sizes(self):
        """The Text size list: the desktop's (saying how large that is now),
        then Steed's own sizes, as Chrome's Font size lists its own."""
        from browser.look.lumen import TEXT_SIZES, desktop_text_scale

        desktop = round(desktop_text_scale() * 100)
        return [
            ["auto", fill(tr("Follow the desktop ({size}%)"), size=desktop)],
            *(
                [size, fill(tr("{size}%"), size=size)]
                if size != "100"
                else [size, tr("100% (Steed's standard)")]
                for size in TEXT_SIZES[1:]
            ),
        ]

    def _agent_off(self):
        """What turning agent features off would pause: how many watches and
        automations use an agent, and the names of those that don't (its
        question offers to pause them too)."""
        if self.manager is None or not self._draft["agent_features"]:
            return {"paused": 0, "others": []}
        from browser.agents.providers import agent_switch

        try:
            agent, others = agent_switch.running(self.manager.registry)
        except (OSError, ValueError, RuntimeError):
            return {"paused": 0, "others": []}
        return {
            "paused": len(agent),
            "others": [str(name)[:60] for _, _, name in others],
        }

    def _most_used(self):
        """The six pages opened most from Settings (Steed's six until then)."""
        counts = self.config.get("settings_pages_opened", {})
        if not isinstance(counts, dict):
            counts = {}
        ranked = sorted(
            ALL_PAGES,
            key=lambda page: (
                -counts.get(page, 0) if type(counts.get(page, 0)) is int else 0,
                MOST_USED.index(page) if page in MOST_USED else len(MOST_USED),
                page,
            ),
        )
        return ranked[: len(MOST_USED)]

    def _opened(self, page):
        """Count a page opened from Settings, for All pages' Most used (not
        in incognito windows)."""
        if page not in ALL_PAGES or (
            self.manager is not None and self.manager.is_private()
        ):
            return
        counts = self.config.get("settings_pages_opened", {})
        counts = {
            k: v
            for k, v in (counts if isinstance(counts, dict) else {}).items()
            if k in ALL_PAGES and type(v) is int
        }
        counts[page] = min(counts.get(page, 0) + 1, 10**6)
        self.config.set("settings_pages_opened", counts)

    def _private_bring_in(self):
        from browser.extensions import extensions_from

        return extensions_from.anything_to_bring(self.manager.registry, PRIVATE_NAME)

    def _extension_names(self):
        """The extensions of this window's profile (a new one can get them)."""
        if self.manager is None or self.manager.is_private():
            return []
        extensions = self.manager.registry.extensions
        name = self.manager.current_profile_name
        if not extensions.available(name):
            return []
        return [entry["name"] for entry in extensions.installed(name)]

    def _agent_mode(self):
        from browser.agents.access import access_levels

        return {
            "value": access_levels.agent_mode(self.config),
            "asking": self._asking_mode,
            "choices": [
                [key, tr(label), tr(text)]
                for key, (label, text) in access_levels.MODES.items()
            ],
        }

    def _set_agent_mode(self, mode):
        """After the command returns: YOLO asks you first, in its own popup."""
        if self._closed or self.browser is None:
            self._asking_mode = ""
            return
        try:
            if self.browser.set_agent_mode(mode):
                self._notice = tr("Saved.")
        finally:
            # Cancelled or not, the menu shows what is set now.
            self._asking_mode = ""
        self.refresh()

    def _chat_choices(self):
        from browser.agents.providers import agent_provider

        return {
            "chat_effort": {
                "value": agent_provider.chat_effort(self.config),
                "choices": [[v, tr(label)] for v, label in agent_provider.EFFORTS],
            },
            "chat_replies": {
                "value": "short" if agent_provider.short_replies(self.config) else "",
                "choices": [[v, tr(label)] for v, label in agent_provider.REPLIES],
            },
        }

    def _providers(self):
        registry = getattr(self.manager, "registry", None) if self.manager else None
        return getattr(registry, "agent_providers", None)

    def _new_chats(self):
        from browser.agents.chat import new_chat_settings

        try:
            return new_chat_settings.state(self.config, self._providers())
        except (OSError, RuntimeError, ValueError):
            return None

    def _set_new_chats(self, key, value):
        """One of Agents → New chats; the agent sidebars show it at once."""
        from PyQt6.QtWidgets import QApplication

        from browser.agents.chat import new_chat_settings

        new_chat_settings.choose(
            self.config, self._providers(), key, value, parent=self.browser
        )
        for widget in QApplication.topLevelWidgets():
            sidebar = getattr(widget, "agent_sidebar", None)
            publish = getattr(sidebar, "_publish", None)
            if publish is not None:
                publish()

    def _quick_effort(self):
        from browser.agents.providers import agent_once

        return {
            "value": agent_once.quick_effort(self.config),
            "choices": [[v, tr(label)] for v, label in agent_once.EFFORTS],
        }

    def _quick_jobs(self):
        from browser.agents.providers import agent_once, local_models

        choices = agent_once.quick_job_choices(self.config)
        choices.append((local_models.OWN, tr("Your own endpoint…")))
        chosen = agent_once.helper_chosen(self.config) or ""
        return {
            "value": chosen,
            "choices": [[value, _quick_job_words(label)] for value, label in choices],
            "local": self._quick_local(chosen),
        }

    def _look_for_models(self):
        """Look for models on this computer (Ollama, LM Studio, llama.cpp's
        server, vLLM on their default ports) for Quick jobs to offer."""
        from browser.agents.providers import local_models

        if self._closed or (self._finder is not None and not self._finder.finished):
            return
        self._finder = local_models.Finder(self)
        self._finder.done.connect(self._publish)
        self._finder.look()
        self._publish()

    def _quick_local(self, chosen):
        """Agents → Quick jobs, for a model of yours: where its answers come
        from (and whether anything leaves this computer), what happens when
        one doesn't fit, and what Steed found when it looked."""
        from urllib.parse import urlsplit

        from browser.agents.providers import agent_once, local_models

        picked = local_models.parse_key(chosen)
        sidebar = agent_once.sidebar_command(self.config)
        name = agent_once.agent_name(sidebar) if sidebar else tr("Your sidebar agent")
        name = tr("Your agent") if name == "your agent" else name[:1].upper() + name[1:]
        fallback = local_models.fallback(self.config)
        last = self.config.get("quick_job_local")
        last = last if isinstance(last, dict) else {}
        looking = self._finder is not None and not self._finder.finished
        found = local_models.found()
        more = ""
        if looking:
            note = tr("Looking for a model on this computer…")
        elif picked is not None:
            host = urlsplit(picked[0]).hostname
            instead = fallback == "agent" and sidebar
            # Whole sentences, so a language can order them its own way.
            note = {
                ("computer", True): N_(
                    "Answered on this computer: nothing leaves it unless {name} "
                    "answers instead."
                ),
                ("computer", False): N_(
                    "Answered on this computer: nothing leaves it."
                ),
                ("network", True): N_(
                    "Answered by your server at {host}, or {name} when it can't."
                ),
                ("network", False): N_(
                    "Answered by your server at {host}: nothing goes beyond your "
                    "network."
                ),
                ("remote", True): N_("Answered at {host}, or {name} when it can't."),
                ("remote", False): N_("Answered at {host}."),
            }[(local_models.where(picked[0]), bool(instead))]
            note = fill(tr(note), name=name, host=host)
            if instead:
                more = fill(
                    tr(
                        "{name} answers when its answer isn't the shape the job "
                        "asked for, or it doesn't answer: then the question goes "
                        "to it."
                    ),
                    name=name,
                )
            if local_models.looked() and not local_models.running(*picked):
                note, more = (
                    tr("It isn't answering now: start it, then Look again."),
                    note + (" " + more if more else ""),
                )
        elif found:
            count = sum(len(s["models"]) for s in found)
            note = fill(
                trn(
                    "{n} model found on this computer; with one, nothing leaves it.",
                    "{n} models found on this computer; with one, nothing leaves it.",
                    count,
                ),
                n=count,
            )
            servers = ", ".join(
                fill(
                    trn(
                        "{server} ({n} model)",
                        "{server} ({n} models)",
                        len(s["models"]),
                    ),
                    server=s["server"],
                    n=len(s["models"]),
                )
                for s in found
            )
            more = fill(
                tr(
                    "Found: {servers}. Start another server, then Look again to add its models."
                ),
                servers=servers,
            )
        else:
            note = tr("No model found on this computer.")
            more = tr(
                "Start Ollama, LM Studio, llama.cpp's server or vLLM with a model "
                "you have, then Look again. Steed never downloads one."
            )
        return {
            "chosen": picked is not None,
            "looking": looking,
            "note": note,
            "more": more,
            "address": picked[0] if picked else last.get("base_url", ""),
            "model": picked[1] if picked else last.get("model", ""),
            "fallback": {
                "value": fallback,
                "choices": [
                    ["agent", fill(tr("{name} answers instead"), name=name)],
                    ["off", tr("Say so, and ask no one else")],
                ],
            },
        }

    def _publish(self):
        if not self._closed:
            self.surface.publish(self.state)

    def _tab_position(self):
        """Where the tabs go (Style → Tabs & toolbar, View → Tabs on the
        Side): the appearance choice people look for first, here too."""
        from browser.look.layout_preferences import preferences_from_config

        return preferences_from_config(self.config).tabs["position"]

    def _density(self):
        """Compact, Comfortable or Airy (Style → Tabs & toolbar too): the
        rows and spacing of the toolbar, tabs, menus and Steed's pages."""
        from browser.look.layout_preferences import preferences_from_config

        return preferences_from_config(self.config).density

    def _set_density(self, density):
        from browser.look.layout_preferences import (
            DENSITIES,
            LayoutConflict,
            preferences_from_config,
        )

        if density not in DENSITIES or self.manager is None:
            raise ValueError(tr("Choose Compact, Comfortable or Airy."))
        saved = preferences_from_config(self.config)
        edited = saved.copy()
        edited.set_density(density)
        try:
            self.manager.registry.commit_layout(edited, base=saved)
        except LayoutConflict:
            raise ValueError(
                tr("The layout changed in another window. Choose again.")
            ) from None

    def _set_tab_position(self, position):
        from browser.look.layout_preferences import (
            LayoutConflict,
            preferences_from_config,
        )

        if position not in TAB_POSITIONS or self.manager is None:
            raise ValueError(tr("Choose where the tabs go."))
        saved = preferences_from_config(self.config)
        edited = saved.copy()
        edited.set_tabs({"position": position})
        try:
            self.manager.registry.commit_layout(edited, base=saved)
        except LayoutConflict:
            raise ValueError(
                tr("The layout changed in another window. Choose again.")
            ) from None

    def _browser_colours(self):
        """View → Colours: the New Tab photo's, or neutral greys (Style shows
        the same choice; the New Tab's Browser colours is it too)."""
        if self.manager is None or self.manager.is_private():
            return "neutral"
        pages = self.manager.registry.start_pages
        try:
            settings = pages.state(self.manager.current_profile_name)["settings"]
        except (KeyError, ValueError, OSError):
            return "photo"
        return "photo" if settings["match_theme"] else "neutral"

    def _bookmarks_bar(self):
        """View → Bookmarks bar: "always", "newtab" (on New Tab only, also
        when not chosen yet) or "never"; config bookmarks_bar is true,
        "newtab" or false (View → Bookmarks Bar is the same choice)."""
        chosen = self.config.get("bookmarks_bar", None)
        return {True: "always", False: "never"}.get(chosen, "newtab")

    def _set_bookmarks_bar(self, mode):
        if mode not in ("always", "newtab", "never"):
            raise ValueError(tr("Choose when the bookmarks bar shows."))
        setter = getattr(self.browser, "set_bookmarks_bar_mode", None)
        if callable(setter):
            setter(mode)  # Every window's bar and its View menu follow.
            return
        if mode != "newtab" and callable(
            getattr(self.browser, "show_bookmarks_bar", None)
        ):
            self.browser.show_bookmarks_bar(mode == "always")
            return
        self.config.set(
            "bookmarks_bar", {"always": True, "never": False}.get(mode, "newtab")
        )

    def _accent(self):
        """View → Accent colour: the one you chose for this profile ("" for
        automatic), the one in use, and Steed's choices."""
        chosen, private = "", True
        if self.manager is not None:
            private = self.manager.is_private()
            profile = self.manager.current_profile_name
            chosen = self.manager.registry.page_style.get(profile)["chrome"].get(
                "accent", ""
            )
        shown = (getattr(self.browser, "_shown_colors", None) or {}).get("accent", "")
        return {
            "chosen": chosen,
            "shown": chosen or shown,
            "private": private,
            "choices": [[hex, tr(name)] for hex, name in ACCENTS],
        }

    def _set_accent(self, value):
        """This profile's accent, at once ("" goes back to automatic)."""
        if not isinstance(value, str) or (
            value and not re.fullmatch(r"#[0-9a-fA-F]{6}", value)
        ):
            raise ValueError(tr("Choose an accent colour."))
        if self.manager is None:
            raise ValueError(tr("Choose an accent colour."))
        if self.manager.is_private():
            raise ValueError(self._own_colours())
        styles = self.manager.registry.page_style
        profile = self.manager.current_profile_name
        style = styles.get(profile)
        chrome = {k: v for k, v in style["chrome"].items() if k != "accent"}
        if value:
            chrome["accent"] = value.lower()
        styles.save(profile, {**style, "chrome": chrome})

    def _set_browser_colours(self, value):
        if value not in ("photo", "neutral") or self.manager is None:
            raise ValueError(tr("Choose the photo's colours or neutral greys."))
        if self.manager.is_private():
            raise ValueError(self._own_colours())
        self.manager.registry.start_pages.set_from_page(
            self.manager.current_profile_name,
            [("match_theme", "1" if value == "photo" else "0")],
        )

    def _set_spending(self, kind, value):
        """One of the two amounts, from its list or typed (Other amount…), or
        the size a chat passes before its note ("note")."""
        if kind == "note":
            if value == OTHER_AMOUNT:
                from browser.surfaces.prompts import InputDialog

                value, ok = InputDialog.getText(
                    self.browser,
                    tr("Your own size"),
                    tr("A number of tokens, such as 300k or 2M:"),
                )
                if not ok:
                    return
            if not set_long_chat_note(self.config, value):
                raise ValueError(tr("Choose a number of tokens, such as 300k or 2M."))
            return
        if value == OTHER_AMOUNT:
            from browser.surfaces.prompts import InputDialog

            typed, ok = InputDialog.getText(
                self.browser,
                tr("Your own amount"),
                fill(
                    tr("An amount in US dollars, as agents report it (up to {most}):"),
                    most=_dollars(COST_MOST),
                ),
            )
            if not ok:
                return
            value = typed
        if not set_spending(self.config, kind, value):
            raise ValueError(
                fill(
                    tr("Choose an amount above $0 and up to {most}, such as 1.50."),
                    most=_dollars(COST_MOST),
                )
            )

    def _agent_notes(self):
        from browser.agents.guide import guide_notes

        return {
            "choices": [
                [topic, tr(label)] for topic, label in guide_notes.LABELS.items()
            ],
            "notes": guide_notes.notes(self.config),
            "most": guide_notes.MOST,
        }

    def _set_agent_note(self, topic, value):
        """One topic's note for agents, as you left its box; "" removes it."""
        from browser.agents.guide import guide_notes

        if topic not in guide_notes.NOTE_TOPICS:
            raise ValueError(tr("Choose a topic for the note."))
        if not isinstance(value, str):
            raise ValueError(tr("Write the note as plain text."))
        try:
            guide_notes.save(self.config, {topic: value})
        except ValueError:
            if len(value.strip()) <= guide_notes.MOST:
                raise ValueError(tr("Write the note as plain text.")) from None
            raise ValueError(
                fill(
                    tr("A note holds at most {most} characters."),
                    most=number(guide_notes.MOST),
                )
            ) from None

    def _layout_changed(self, _preferences):
        self.refresh()

    def _pages_changed(self, *_):
        if not self._closed:
            self.refresh()

    def open_section(self, section="general", *, intent=""):
        section = RENAMED.get(section, section)
        if section in SECTIONS:
            # "Saved." belongs to the section it was said in: kept on
            # another, it read as that section saving on its own.
            self._notice = ""
            self._section = section
            self._intent = intent
            self._intent_revision += 1
            self._publish()

    def _own_colours(self):
        """Why the colours can't change in this window."""
        if self.manager.is_search_profile():
            return tr("Incognito windows keep their own colours.")
        return tr("The private profile keeps its own colours.")

    def _signature(self, name):
        if name == SEARCH_NAME:
            return ("private", id(self.manager.search_profile))
        if name == PRIVATE_NAME:
            return ("private", id(self.manager.registry.private_profile))
        path = self.manager.get_profile_path(name)
        info = path.stat()
        return (info.st_dev, info.st_ino)

    def _block_reason(self, name, kind="archive"):
        """Why name can't be renamed (kind "rename") or deleted ("archive"),
        or "". A rename carries the startup profile to the new name (and the
        sites that open in it), so only deleting it waits for another."""
        if name == "global":
            return tr("The profile Steed comes with: it can't be renamed or deleted.")
        if name == SEARCH_NAME:
            return tr(
                "Nothing is kept once its windows close; it can't be renamed or deleted."
            )
        if name == PRIVATE_NAME:
            return tr("Kept until Steed quits; it can't be renamed or deleted.")
        owners = sum(
            o.current_profile_name == name for o in self.manager.registry.owners
        )
        if owners:
            return fill(
                trn(
                    "Open in {n} window. Switch it away first.",
                    "Open in {n} windows. Switch those windows away first.",
                    owners,
                ),
                n=owners,
            )
        if name in self.manager.registry.task_profiles:
            return tr("An agent task is using this profile. End its access first.")
        if self.manager.registry.passwords.busy(name):
            return tr("A password operation is using this profile. Finish it first.")
        if kind != "rename" and name == self.config.default_profile:
            return tr(
                "Steed starts with this profile. To delete it, choose another "
                "startup profile first."
            )
        return ""

    def _refresh_profiles(self):
        if self.manager is None:
            return
        identities, targets, rows = {}, {}, []
        # Incognito and the private profile, as Settings → Privacy offers them
        # (and this window's, whichever it is).
        names = [*self.manager.list_profiles(), *offered(self.config)]
        if self.manager.current_profile_name not in names:
            names.append(self.manager.current_profile_name)
        for name in names:
            signature = self._signature(name)
            previous = self._identities.get(name)
            token = (
                previous[1] if previous and previous[0] == signature else token_hex(16)
            )
            identities[name] = (signature, token)
            targets[token] = (name, signature)
            # What stops deleting it (it says why); renaming stops for less.
            reason = self._block_reason(name)
            rows.append(
                {
                    "id": token,
                    "name": name,
                    "label": "Global"
                    if name == "global"
                    else tr("Incognito")
                    if name == SEARCH_NAME
                    else tr("Private profile")
                    if name == PRIVATE_NAME
                    else name,
                    "current": name == self.manager.current_profile_name,
                    "default": name == self.config.default_profile,
                    "private": is_private(name),
                    "reason": reason,
                    "can_rename": not self._block_reason(name, "rename"),
                    "can_delete": not reason,
                }
            )
        self._identities, self._targets, self._profiles = identities, targets, rows

    def _pin_default(self):
        entry = self._identities.get(self._draft["default_profile"])
        self._default_pin = entry[1] if entry else None

    def refresh(self):
        if self._closed:
            return
        # What another window (or the Style page's Theme) saved shows here
        # too, unless you are typing in that field here.
        adopted = False
        for key, saved in self._read_preferences().items():
            if saved != self._base[key] and self._draft[key] == self._base[key]:
                self._base[key] = self._draft[key] = saved
                adopted = True
        if adopted:
            # No new draft version: the page, in step, shows the draft as
            # it is; one you are typing ahead in keeps your typing.
            self._pin_default()
        try:
            self._refresh_profiles()
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            self._profiles, self._targets = [], {}
            self._error = tr(
                "Profiles could not be loaded. Close and reopen settings to try again."
            )
        self._publish()

    def _profile_changed(self, _name):
        self.surface.conceal()
        self._context += 1
        self._review = None
        self.refresh()

    def _reload(self):
        self._context += 1
        self._last_sequence = self._ack = 0
        self._review = None
        self.refresh()

    @staticmethod
    def _validate_values(values):
        if not isinstance(values, dict) or set(values) != set(DEFAULTS):
            raise ValueError(tr("Use the supported preference fields."))
        for key, fallback in DEFAULTS.items():
            value = values[key]
            if type(value) is not type(fallback):
                raise ValueError(tr("Use the expected preference value types."))
            if isinstance(value, str) and (
                len(value) > 4096 or any(ord(c) < 32 for c in value)
            ):
                raise ValueError(
                    tr(
                        "Preference text must be at most 4,096 characters without control characters."
                    )
                )
        if values["global_cookie_sharing_mode"] not in (
            "off",
            "on_switch",
            "all_profiles",
        ):
            raise ValueError(
                tr("Choose when your Global profile's sign-ins are shared.")
            )
        if values["devtools_side"] not in ("right", "bottom", "window"):
            raise ValueError(tr("Choose where Developer tools open."))
        if values["visual_effects"] not in ("full", "balanced", "minimal"):
            raise ValueError(tr("Choose how much animation Steed shows."))
        if values["contrast"] not in ("auto", "more", "standard"):
            raise ValueError(tr("Choose how much contrast Steed's pages have."))
        from browser.look.lumen import TEXT_SIZES

        if values["text_size"] not in TEXT_SIZES:
            raise ValueError(tr("Choose a text size from the list."))
        from browser import i18n

        if values["language"] != i18n.SYSTEM and not i18n.CODE.fullmatch(
            values["language"]
        ):
            raise ValueError(tr("Choose a language from the list."))
        from browser.reading.reader_engines import AGENT_PAGE_TEXT, READER_ENGINES

        if values["reader_engine"] not in READER_ENGINES:
            raise ValueError(tr("Choose how Steed finds a page's article."))
        if values["agent_page_text"] not in AGENT_PAGE_TEXT:
            raise ValueError(tr("Choose what agents get when they read a page."))
        from browser.privacy.link_cleaning import RULE_SETS

        if values["link_rules"] not in RULE_SETS:
            raise ValueError(tr("Choose which rules remove tracking from addresses."))
        if values["link_rules"] == "file" and not values["link_rules_file"].strip():
            raise ValueError(tr("Choose your rules file, or another set of rules."))
        from browser.reading.margin_notes import WHERE as ANSWERS

        if values["selection_answers"] not in dict(ANSWERS):
            raise ValueError(tr("Choose where answers about words you select appear."))
        from browser.agents.approvals.task_approval import WHERE as APPROVALS

        if values["agent_approvals"] not in dict(APPROVALS):
            raise ValueError(tr("Choose where agents' questions wait for you."))
        from browser.desktop.notifications import OFTEN, WHERE

        if values["notifications_where"] not in WHERE:
            raise ValueError(tr("Choose where notifications appear."))
        if values["notifications_often"] not in OFTEN:
            raise ValueError(tr("Choose how often notifications come."))
        from browser import incognito
        from browser.privacy import cookie_banners

        if values["incognito_mode"] not in incognito.MODES:
            raise ValueError(tr("Choose how incognito windows start."))
        if values["cookie_banners"] not in cookie_banners.MODES:
            raise ValueError(tr("Choose what Steed does with cookie banners."))
        if values["cookie_banners_agents"] not in cookie_banners.AGENT_MODES:
            raise ValueError(tr("Choose what agents' pages do with cookie banners."))
        if values["cookie_banner_rules_file"].strip():
            cookie_banners.check_rules_file(values["cookie_banner_rules_file"].strip())
        from browser.privacy.secure_dns import check

        check(values["secure_dns"], values["secure_dns_server"].strip())
        from browser.reading.page_translation import check_settings

        check_settings(
            values["translate_service"].strip(), values["translate_language"].strip()
        )

    def set_preference(self, key, value, *, version=None):
        if not isinstance(key, str) or key not in DEFAULTS:
            raise ValueError(tr("Unknown preference."))
        candidate = {**self._draft, key: value}
        self._validate_values(candidate)
        version = self._version + 1 if version is None else version
        if type(version) is not int or not self._version < version <= 2**53 - 1:
            raise ValueError(tr("The settings draft changed. Try the edit again."))
        if key == "default_profile" and self.manager is not None:
            self._refresh_profiles()
            if is_private(value) or value not in self._identities:
                raise ValueError(tr("Choose an existing regular startup profile."))
        self._draft = candidate
        self._version = version
        if key == "default_profile":
            self._pin_default()
        self._error = ""
        self._notice = ""
        self._publish()

    def apply(self, keys=None):
        """Atomically merge edited keys; refuse conflicting edits from another
        window. keys: save just these, as you set them now (your latest choice
        wins, as in other browsers' settings); the rest of the draft waits."""
        self._validate_values(self._draft)
        values = {
            key: value.strip() if isinstance(value, str) else value
            for key, value in self._draft.items()
        }
        for key in ("home_page", "new_tab_page", "search_engine"):
            values[key] = values[key] or DEFAULTS[key]
        changed = {
            k: v
            for k, v in values.items()
            if v != self._base[k] and (keys is None or k in keys)
        }
        current = self._read_preferences()
        if keys is None and any(
            current[k] != self._base[k] and current[k] != v for k, v in changed.items()
        ):
            raise ValueError(
                tr(
                    "These settings changed in another window. Reload saved values before saving."
                )
            )
        if "default_profile" in changed and self.manager is not None:
            self._refresh_profiles()
            entry = self._identities.get(values["default_profile"])
            if (
                not entry
                or entry[1] != self._default_pin
                or is_private(values["default_profile"])
            ):
                raise ValueError(
                    tr("The startup profile changed. Choose it again before saving.")
                )
        styles = self.manager.registry.page_style if self.manager else None
        if "dark_mode" in changed and styles is not None:
            # One setting with Style's Theme: no profile keeps its own.
            cleared = styles.themes_cleared()
            if cleared is not None:
                changed["page_style"] = cleared
        if changed:
            self.config.update(changed)
        if "dark_mode" in changed and styles is not None:
            styles.changed.emit()  # The Style page shows it too.
        saved = self._read_preferences()
        if keys is None:
            self._base, self._draft = saved, dict(saved)
        else:
            for key in keys:
                self._base[key] = self._draft[key] = saved[key]
        self._pin_default()
        self.applied.emit()

    def _target(self, token, *, mutation=""):
        """The profile token names, still the same one; mutation ("rename" or
        "archive") refuses one that can't be changed so now."""
        if not isinstance(token, str):
            raise ValueError(tr("Choose a profile from this workspace."))
        before = self._targets.get(token)
        self._refresh_profiles()
        if not before or self._targets.get(token) != before:
            raise ValueError(
                tr("That profile changed or was removed. Choose it again.")
            )
        name = before[0]
        if mutation and (reason := self._block_reason(name, mutation)):
            raise ValueError(reason)
        return name

    @staticmethod
    def _name(value):
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 80
            or any(ord(c) < 32 for c in value)
            or sanitize_profile_name(value) != value.strip()
            or value.strip() == "global"
            or is_private(value.strip())
        ):
            raise ValueError(
                tr(
                    "Use a non-reserved profile name of 1–80 characters without path separators or control characters."
                )
            )
        return value.strip()

    def _prepare(self, kind, token, name=""):
        source = self._target(token, mutation=kind)
        target = self._name(name) if kind == "rename" else ""
        if target and target in self.manager.list_profiles():
            raise ValueError(tr("That profile name already exists."))
        self._review = {
            "id": token_hex(16),
            "kind": kind,
            "profile": token,
            "source": source,
            "name": target,
        }

    def _confirm(self, token):
        review = self._review
        self._review = None  # One attempt; failures need a fresh visible review.
        if not review or token != review["id"]:
            raise ValueError(tr("Open a fresh profile review before confirming."))
        name = self._target(review["profile"], mutation=review["kind"])
        if review["kind"] == "rename":
            ok = self.manager.rename_profile(name, review["name"])
            success = fill(tr("Renamed {old} to {new}."), old=name, new=review["name"])
        else:
            ok = self.manager.delete_profile(name)
            success = fill(
                tr(
                    "Deleted {name}. Its data is kept in deleted_profiles in Steed's "
                    "data folder, so it can be recovered."
                ),
                name=name,
            )
        if not ok:
            raise ValueError(
                tr(
                    "The profile is still in use, its name is unavailable, or its files could not be changed. Switch other windows and agent views away, then try again."
                )
            )
        self._notice = success

    def _on_command(self, command):
        action = command.get("action")
        fields = {
            "navigate": {"section"},
            "edit": {"key", "value", "version"},
            "set": {"key", "value", "version"},
            "tab_position": {"position"},
            "density": {"value"},
            "browser_colours": {"value"},
            "accent": {"value"},
            "bookmarks_bar": {"value"},
            "save": {"values", "version"},
            "cancel": set(),
            "reset": set(),
            "create": {"name", "look", "extensions", "where"},
            "switch": {"profile"},
            "open_window": {"profile"},
            "rename": {"profile", "name"},
            "archive": {"profile"},
            "confirm": {"review"},
            "cancel_review": set(),
            "open": {"destination", "x", "y"},
            "open_page": {"page"},
            "open_page_tab": {"page"},
            "make_default": set(),
            "spending": {"kind", "value"},
            "agent_note": {"topic", "value"},
            "quick_jobs": {"value"},
            "quick_local": {"value", "address", "model"},
            "quick_fallback": {"value"},
            "quick_effort": {"value"},
            "chat_effort": {"value"},
            "chat_replies": {"value"},
            "agent_mode": {"value"},
            "new_chats": {"key", "value"},
            "web_chat": {"url"},
            "web_chat_tool": {"tool"},
            "agent_features_off": {"also"},
            "forget_private": set(),
            "private_extensions": set(),
        }
        if (
            self._closed
            or not isinstance(action, str)
            or action not in fields
            or type(command.get("context")) is not int
            or command["context"] != self._context
            or type(command.get("sequence")) is not int
            or not self._last_sequence < command["sequence"] <= 2**53 - 1
            or set(command) != {"action", "context", "sequence"} | fields[action]
        ):
            return
        self._last_sequence = sequence = command["sequence"]
        self._error = ""
        # Each answer says its own note, or none: a note kept from an earlier
        # one showed again with the next (round 21's second walk: "Created
        # Work…" minutes later, over Delete "Home"?).
        self._notice = ""
        try:
            if action == "forget_private":
                # Said here, where its button is (it showed twice, here and
                # in the window: the walk after round 21).
                if self.browser is not None and self.browser.forget_private_profile(
                    say=False
                ):
                    self._notice = self.browser.private_forgotten_note()
            elif action == "private_extensions":
                if self.browser is not None:
                    self.browser.open_private_extensions()
            elif action == "navigate":
                self.open_section(command["section"])
            elif action == "edit":
                self.set_preference(
                    command["key"], command["value"], version=command["version"]
                )
            elif action == "set":
                # A switch or a choice, or a field you left: saved now.
                self.set_preference(
                    command["key"], command["value"], version=command["version"]
                )
                self.apply(keys=(command["key"],))
                self._notice = tr("Saved.")
                if command["key"] == "language":
                    self._notice = self._language_notice()
                if command["key"] == "agent_features" and self.browser is not None:
                    from PyQt6.QtCore import QTimer

                    # After the command returns: off may ask about the
                    # watches and automations that keep running.
                    on = command["value"] is True
                    turned = getattr(self.browser, "agent_features_turned", None)
                    if turned is not None:
                        QTimer.singleShot(0, lambda: turned(on))
            elif action == "tab_position":
                self._set_tab_position(command["position"])
                self._notice = tr("Saved.")
            elif action == "density":
                self._set_density(command["value"])
                self._notice = tr("Saved.")
            elif action == "browser_colours":
                self._set_browser_colours(command["value"])
                self._notice = tr("Saved.")
            elif action == "accent":
                self._set_accent(command["value"])
                self._notice = tr("Saved.")
            elif action == "bookmarks_bar":
                self._set_bookmarks_bar(command["value"])
                self._notice = tr("Saved.")
            elif action == "save":
                self._validate_values(command["values"])
                version = command["version"]
                if type(version) is not int or not self._version < version <= 2**53 - 1:
                    raise ValueError(tr("The settings draft changed. Try Save again."))
                if (
                    command["values"]["default_profile"]
                    != self._draft["default_profile"]
                ):
                    raise ValueError(tr("Choose the startup profile before saving."))
                self._draft = dict(command["values"])
                self._version = version
                self.apply()
                if getattr(self.browser, "settings_dialog", None) is self:
                    # The Settings tab stays where you were.
                    self._notice = tr("Saved.")
                else:
                    self.accept()
            elif action == "cancel":
                self.reject()
            elif action == "reset":
                self._base = self._read_preferences()
                self._draft = dict(self._base)
                self._version += 1
                self._review = None
                self._pin_default()
                self._notice = tr(
                    "Loaded saved preferences. Unsaved preference edits were discarded."
                )
            elif action == "create":
                name = self._name(command["name"])
                if type(command["look"]) is not bool:
                    raise ValueError(tr("Choose whether it starts with this look."))
                if type(command["extensions"]) is not bool:
                    raise ValueError(tr("Choose whether it gets these extensions."))
                if command["where"] not in ("window", "here"):
                    raise ValueError(tr("Choose a new window or this window."))
                if not self.manager or not self.manager.create_profile(name):
                    raise ValueError(
                        tr("That profile name already exists or is unavailable.")
                    )
                # It starts as this window looks, unless you chose Steed's.
                here = self.manager.current_profile_name
                from browser.newtab.start_pages import profile_title

                source = profile_title(here)
                looks = self.manager.start_like(name, here, look=command["look"])
                # It brings in this window's extensions, if chosen (as New
                # profile in a new window does): no installed copies.
                from browser.extensions import extensions_from

                added = (
                    extensions_from.bring_in_all(self.manager.registry, name, here)
                    if command["extensions"] and not is_private(here)
                    else []
                )
                # A new profile opens in a window of its own, as other
                # browsers' profiles do: this window keeps its tabs. Or this
                # window switches to it, its tabs kept for switching back.
                here = command["where"] == "here"
                kept = 0
                if here:
                    leaving = self.manager.current_profile_name
                    kept = self.browser._switch_to_profile(name)
                else:
                    opened = self.browser._pop_out_profile_named(name)
                    self.browser._opened_new_profile(opened, name)
                self._notice = _created(name, here, looks, len(added), source)
                if kept:
                    # Not incognito's, nor a window of New Tabs alone.
                    from browser.newtab.start_pages import profile_title

                    self._notice += " " + fill(
                        tr("{name}'s tabs are kept for when you switch back."),
                        name=profile_title(leaving),
                    )
            elif action in ("switch", "open_window"):
                name = self._target(command["profile"])
                if action == "switch":
                    if name != self.manager.current_profile_name:
                        self.browser._switch_to_profile(name)
                else:
                    self.browser._pop_out_profile_named(name)
            elif action in ("rename", "archive"):
                self._prepare(action, command["profile"], command.get("name", ""))
            elif action == "confirm":
                self._confirm(command["review"])
            elif action == "cancel_review":
                self._review = None
            elif action == "spending":
                self._set_spending(command["kind"], command["value"])
                self._notice = tr("Saved.")
            elif action == "agent_note":
                self._set_agent_note(command["topic"], command["value"])
                self._notice = tr("Saved.")
            elif action in ("chat_effort", "chat_replies"):
                from browser.agents.providers import agent_provider

                effort = action == "chat_effort"
                offered = agent_provider.EFFORTS if effort else agent_provider.REPLIES
                if command["value"] not in dict(offered):
                    raise ValueError(tr("Choose one of the offered answers."))
                if effort:
                    self.config.set("chat_effort", command["value"])
                else:
                    self.config.set("chat_replies", command["value"])
                self._notice = tr("Saved. New chats start with it.")
            elif action == "new_chats":
                if not isinstance(command["key"], str):
                    raise ValueError(tr("Choose a setting for new chats."))
                self._set_new_chats(command["key"], command["value"])
                self._notice = tr("Saved. New chats start with it.")
            elif action == "quick_effort":
                from browser.agents.providers import agent_once

                if command["value"] not in dict(agent_once.EFFORTS):
                    raise ValueError(tr("Choose how hard quick jobs think."))
                self.config.set("quick_job_effort", command["value"])
                self._notice = tr("Saved.")
            elif action == "quick_jobs":
                from browser.agents.providers import agent_once

                if not isinstance(command["value"], str):
                    raise ValueError(tr("Choose an assistant."))
                agent_once.choose_quick_jobs(self.config, command["value"])
                self._notice = tr("Saved.")
            elif action == "quick_local":
                from browser.agents.providers import local_models

                if command["value"] == "look":
                    self._look_for_models()
                elif command["value"] == "use":
                    address = local_models.clean_endpoint(command["address"])
                    model = local_models.clean_name(command["model"])
                    local_models.choose(self.config, local_models.key(address, model))
                    self._notice = tr("Saved. Quick jobs use it.")
                else:
                    raise ValueError(tr("Choose a model of yours."))
            elif action == "quick_fallback":
                from browser.agents.providers import local_models

                if command["value"] not in dict(local_models.FALLBACKS):
                    raise ValueError(
                        tr("Choose what happens when an answer doesn't fit.")
                    )
                self.config.set("quick_job_fallback", command["value"])
                self._notice = tr("Saved.")
            elif action == "agent_mode":
                from PyQt6.QtCore import QTimer

                from browser.agents.access import access_levels

                if command["value"] not in access_levels.MODES:
                    raise ValueError(tr("Choose one of the four modes."))
                mode = command["value"]
                self._asking_mode = mode
                QTimer.singleShot(0, lambda: self._set_agent_mode(mode))
            elif action == "make_default":
                from browser.desktop import default_browser

                try:
                    self._notice = default_browser.make_default()
                except OSError as error:
                    raise ValueError(str(error)) from None
                self._default_browser = default_browser.is_default()
            elif action in ("open_page", "open_page_tab"):
                page = command["page"]
                if page not in DIRECTORY or self.browser is None:
                    raise ValueError(tr("That is not a Steed page."))
                self._opened(page)
                if page == "dictation":
                    self.browser.open_dictation_settings()
                elif page == "read-aloud":
                    self.browser.open_read_aloud_settings()
                elif action == "open_page_tab":
                    # Middle-click or Ctrl+click: a new tab, Settings staying
                    # in front, as links in Chrome's settings; a page already
                    # in a tab of its own is shown there.
                    window = self.browser
                    tabs, current = list(window.tabs), window._current_browser_tab()
                    opened = window._new_tab(url="steed:" + page, return_tab=True)
                    if opened not in tabs and current in window.tabs:
                        window._switch_tab(window.tabs.index(current))
                else:
                    # From Settings, in its tab (Back returns here).
                    self.browser._open_from(
                        self, lambda: self.browser._new_tab(url="steed:" + page)
                    )
            elif action == "agent_features_off":
                # Asked first, in the page: what stops, and whether watches
                # and automations that don't use an agent pause too.
                if type(command["also"]) is not bool:
                    raise ValueError(tr("Choose whether the others pause too."))
                version = self._version + 1
                self.set_preference("agent_features", False, version=version)
                self.apply(keys=("agent_features",))
                self._notice = tr("Saved.")
                turned = getattr(self.browser, "agent_features_turned", None)
                if turned is not None:
                    from PyQt6.QtCore import QTimer

                    also = command["also"]
                    QTimer.singleShot(0, lambda: turned(False, also=also))
            elif action == "web_chat":
                if command["url"] not in WEB_CHATS.values() or self.browser is None:
                    raise ValueError(tr("Choose one of the chat websites."))
                self.browser._open_website_assistant(command["url"])
            elif action == "web_chat_tool":
                method = WEB_CHAT_TOOLS.get(command["tool"])
                if not isinstance(command["tool"], str) or method is None:
                    raise ValueError(tr("Choose one of the chat tools."))
                if self.browser is not None:
                    getattr(self.browser, method)()
            elif action == "open":
                method = (
                    {
                        "layout": "_open_layout_settings",
                        "newtab": "_customize_new_tab",
                        "setup": "_open_agent_setup",
                        "agents": "_open_agent_tab",
                        "add_assistant": "_add_assistant",
                        "style": "_open_page_style",
                        "clear_data": "_open_clear_data",
                        "search_keywords": "_open_search_keywords",
                        **DIALOGS,
                    }.get(command["destination"])
                    if isinstance(command["destination"], str)
                    else None
                )
                if method and self.browser is not None:
                    self._opened(command["destination"])
                    if command["destination"] == "newtab" and self.manager.is_private():
                        raise ValueError(
                            tr(
                                "Switch to a regular profile to customize its New Tab page."
                            )
                        )
                    if command["destination"] == "import" and self.manager.is_private():
                        raise ValueError(
                            tr("Switch to a regular profile to import into it.")
                        )
                    host = getattr(self, "_html_host", None)
                    previous = self.browser._menu_anchor
                    if host is not None and not host.closed:
                        self.browser._menu_anchor = host.pos()
                    try:
                        self.browser._open_from(self, getattr(self.browser, method))
                    finally:
                        self.browser._menu_anchor = previous
        except ValueError as error:
            self._error = str(error)
        except (OSError, RuntimeError, sqlite3.Error):
            self._error = tr(
                "The change could not be completed. Saved preferences are preserved; check profile use and try again."
            )
        finally:
            self._ack = sequence
            if not self._closed:
                self.refresh()

    def done(self, result):
        if self._closed:
            return
        self._closed = True
        if self.manager is not None:
            self.manager.profiles_updated.disconnect(self.refresh)
            self.manager.profile_changed.disconnect(self._profile_changed)
            self.manager.registry.settings_changed.disconnect(self.refresh)
            self.manager.registry.profile_usage_changed.disconnect(self.refresh)
            self.manager.registry.layout_changed.disconnect(self._layout_changed)
            self.manager.registry.start_pages.changed.disconnect(self._pages_changed)
            self.manager.registry.page_style.changed.disconnect(self._pages_changed)
        self.surface.dispose()
        super().done(result)

    def accept(self):
        self.done(QDialog.DialogCode.Accepted)

    def reject(self):
        self.done(QDialog.DialogCode.Rejected)


def _created(name, here, look, extensions, source=""):
    """What creating a profile did, in one whole sentence (with this window's
    look, the extensions it brings in from source counted, both or neither).
    Whose extensions, by name: "its" read as the new profile's (round 21's
    second walk)."""
    n = extensions
    if not n:
        sentence = {
            (True, False): tr("Created {name} and switched this window to it."),
            (True, True): tr(
                "Created {name} and switched this window to it, with this window's "
                "look."
            ),
            (False, False): tr("Created {name} and opened it in a new window."),
            (False, True): tr(
                "Created {name} and opened it in a new window, with this window's look."
            ),
        }[(bool(here), bool(look))]
    elif here and look:
        sentence = trn(
            "Created {name} and switched this window to it, with this window's look, "
            "bringing in {source}'s extension.",
            "Created {name} and switched this window to it, with this window's look, "
            "bringing in {source}'s {n} extensions.",
            n,
        )
    elif here:
        sentence = trn(
            "Created {name} and switched this window to it, bringing in {source}'s "
            "extension.",
            "Created {name} and switched this window to it, bringing in {source}'s "
            "{n} extensions.",
            n,
        )
    elif look:
        sentence = trn(
            "Created {name} and opened it in a new window, with this window's look, "
            "bringing in {source}'s extension.",
            "Created {name} and opened it in a new window, with this window's look, "
            "bringing in {source}'s {n} extensions.",
            n,
        )
    else:
        sentence = trn(
            "Created {name} and opened it in a new window, bringing in {source}'s "
            "extension.",
            "Created {name} and opened it in a new window, bringing in {source}'s "
            "{n} extensions.",
            n,
        )
    return fill(sentence, name=name, n=n, source=source)


# Amounts' words as Agent activity's lists give them (browser/agents/providers/agent_activity:
# "Never", "$2.50 (yours)", "250k tokens"), in the language Steed is shown in.
NEVER, OTHER = N_("Never"), N_("Other amount…")
YOURS = re.compile(r"(?P<amount>.+) \(yours\)")
TOKENS = re.compile(r"(?P<amount>[0-9.,]+[kM]?) tokens?")
DOLLARS = re.compile(r"\$(?P<amount>[0-9]+(?:\.[0-9]{2})?)")


def _amount_words(label):
    if label in (NEVER, OTHER):
        return tr(label)
    dollars = DOLLARS.fullmatch(label)
    if dollars:
        return _dollars(float(dollars["amount"]))
    yours = YOURS.fullmatch(label)
    if yours:
        return fill(tr("{amount} (yours)"), amount=_amount_words(yours["amount"]))
    tokens = TOKENS.fullmatch(label)
    if tokens:
        return fill(tr("{amount} tokens"), amount=tokens["amount"])
    return label


def _dollars(value):
    """An amount in US dollars as the language writes it: "$7.50" in
    English, "7,50 $" in Canadian French."""
    from browser.i18n import number

    shown = number(int(value)) if float(value).is_integer() else number(value, 2)
    return fill(tr("${amount}"), amount=shown)


def _amount_choices(choices):
    return [[value, _amount_words(label)] for value, label in choices]


def _shown_amounts(state):
    """Settings → Agents → Spending's lists (spending()) in Steed's language."""
    return {
        key: _amount_choices(value) if key.endswith("_choices") else value
        for key, value in state.items()
    }


SIDEBAR_AGENT = re.compile(r"Your sidebar agent(?: \((?P<name>.+)\))?")


def _quick_job_words(label):
    """Quick jobs' first choice (agent_once.quick_job_choices), in Steed's
    language; the others are assistants' names."""
    found = SIDEBAR_AGENT.fullmatch(label)
    if found is None:
        return label
    if found["name"]:
        return fill(tr("Your sidebar agent ({name})"), name=found["name"])
    return tr("Your sidebar agent")
