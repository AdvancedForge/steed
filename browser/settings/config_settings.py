"""Every setting Steed keeps in config.json, described once.

steed:config (Steed's about:config) lists them by name, with their values,
defaults, types and a line on what each does; agents read and propose them
through settings.capabilities and settings.propose. Both use this module, so
the page and the agents never say different things.

Kinds: "bool" (on/off), "int" and "float" (a number in a range), "choice"
(one of a list), "text", "list" (of text, one item per line) and "object"
(structured, changed on its own page and shown here read-only). A setting
marked fixed is changed only where it lives (a profile must exist, YOLO asks
first); records are Steed's own bookkeeping (window size, tips seen…), shown
read-only and apart. Secrets are never in config.json (keys stay in the
desktop's keyring, passwords in each profile's vault); a key that looks like
one is left out all the same.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from browser.config import DEFAULT_SEARCH_ENGINE, NEW_INSTALL

KINDS = ("bool", "int", "float", "choice", "text", "list", "object")
# What a kind is called on the page and for agents.
KIND_NAMES = {
    "bool": "on/off",
    "int": "number",
    "float": "number",
    "choice": "choice",
    "text": "text",
    "list": "list",
    "object": "structured",
}
TEXT_MOST = 4096

# Names that would hold a secret: never shown, read or changed here.
SECRET = re.compile(
    r"(?:^|_)(?:tokens?|secrets?|passphrases?|password|api_?keys?|keys?|credentials?)$"
)


def secret(key):
    """Whether a config.json key looks like it holds a secret."""
    return isinstance(key, str) and SECRET.search(key.lower()) is not None


@dataclass(frozen=True)
class Setting:
    key: str
    kind: str
    default: Any
    about: str
    # choice: [(value, label)]; list: the items it may hold. A function
    # gives them from where the code keeps them.
    choices: Any = ()
    low: float | None = None
    high: float | None = None
    # Where else it is changed: a Steed page ("memory") or a window's
    # dialog ("shortcuts"); Settings' own switches are found by name.
    page: str = ""
    # When it takes effect only once Steed starts again (or in new windows),
    # what the row says about it.
    restart: str = ""
    # Steed's own bookkeeping: shown read-only, apart from the settings.
    record: bool = False
    # How Steed treats agents (what they may do, what they cost): the person
    # changes it; an agent never proposes it.
    agents: bool = False
    # Changed only where it lives (see the module's notes).
    fixed: bool = False
    # A further check of a value, raising ValueError with a plain reason.
    check: Callable | None = None
    most: int = TEXT_MOST
    label: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def editable(self):
        return not (self.record or self.fixed or self.kind == "object")


# ----- Checks ---------------------------------------------------------------


def _address(value):
    if not re.match(r"^https?://\S{1,2000}$", value):
        raise ValueError("Use an http(s) address.")


def _page_address(value):
    if not (
        re.match(r"^https?://\S{1,2000}$", value)
        or re.match(r"^steed:[a-z][a-z0-9-]{0,39}$", value)
    ):
        raise ValueError("Use an http(s) address or a Steed page such as steed:newtab.")


def _optional_address(value):
    if value:
        _address(value)


def _hosts(value):
    for host in (h.strip() for h in value.split(",")):
        if host and not re.match(r"^[a-z0-9*.-]{1,253}(:\d{1,5})?$", host.lower()):
            raise ValueError(f"“{host}” is not a site; write sites like example.com.")


def _host(item):
    if not re.match(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9-]{1,63})+$", item):
        raise ValueError(f"“{item}” is not a site; write sites like example.com.")


def _local_name(item):
    if not re.match(
        r"^(\*?\.)?[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9-]{1,63})*$", item
    ):
        raise ValueError(
            f"“{item}” is not a site name; write names like intranet.example.com "
            "or .corp.example."
        )


def _list_address(item):
    from browser.privacy.ad_blocker import list_address

    if not list_address(item):
        raise ValueError(f"“{item}” is not a plain https address of a filter list.")


def _rule(item):
    from browser.privacy.ad_blocker import MAX_RULE_LENGTH

    if len(item) > MAX_RULE_LENGTH:
        raise ValueError(f"Keep each rule under {MAX_RULE_LENGTH} characters.")


def _language(value):
    if value and not re.match(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$", value):
        raise ValueError("Use a language code such as en, de or pt-BR, or nothing.")


def _languages(value):
    for part in (p.strip() for p in value.split(",")):
        if part and not re.match(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$", part):
            raise ValueError(f"“{part}” is not a language code such as fr-CA or en.")


def _one_word(value):
    if value and not re.match(r"^[\w.:/-]{1,200}$", value):
        raise ValueError("Use a name without spaces, such as gpt-4o-mini-transcribe.")


# ----- Choices from where the code keeps them ------------------------------


def _memory(key):
    def choices():
        from browser.engine import memory_modes

        return list(memory_modes.OPTIMIZATIONS[key]["choices"])

    return choices


def _labelled(values, labels=None):
    labels = labels or {}
    return [(value, labels.get(value, str(value))) for value in values]


def _module_choices(module, name, labels=None):
    def choices():
        import importlib

        found = getattr(importlib.import_module(module), name)
        if isinstance(found, dict):
            return [
                (k, v if isinstance(v, str) else v.get("label", k))
                for k, v in found.items()
            ]
        found = list(found)
        if found and isinstance(found[0], tuple):
            return [tuple(choice) for choice in found]
        return _labelled(found, labels)

    return choices


def _spellcheck():
    from browser.engine.spellcheck import LANGUAGES

    return [("", "Off"), *LANGUAGES.items()]


def _ui_languages():
    from browser import i18n

    return [
        (i18n.SYSTEM, "Your desktop's language"),
        *i18n.available(i18n.user_folder()),
    ]


def _clear_kinds():
    from browser.window.browser_window import BrowserWindow

    return list(BrowserWindow.CLEAR_KINDS.items())


def _built_in_keywords():
    from browser.navigation.search_keywords import BUILT_IN

    return [(keyword, name) for keyword, (name, _) in BUILT_IN.items()]


def _rest_minutes():
    from browser.agents.providers.agent_providers import REST_CHOICES

    return [(m, f"{m} minutes" if m else "Until the chat ends") for m in REST_CHOICES]


OPEN_AGAIN = {
    "front": "Your window in front",
    "window": "A new window",
    "tab": "A new tab",
}
NOTIFY_WHERE = {"desktop": "On the desktop", "steed": "Inside Steed", "off": "Off"}
NOTIFY_OFTEN = {
    "every": "Every one",
    "15min": "At most every 15 minutes",
    "hourly": "At most hourly",
    "needs_me": "Only when something needs me",
}
SHARING = {
    "off": "Off",
    "on_switch": "When I show a profile",
    "all_profiles": "In every profile, always",
}
SIDES = {"right": "On the right", "bottom": "At the bottom", "window": "In a window"}
EFFECTS = {"full": "Full", "balanced": "Balanced", "minimal": "Minimal"}
CONTRAST = {"auto": "Follow the desktop", "more": "More", "standard": "Standard"}
TEXT_SIZES = {
    "auto": "The desktop's",
    **{size: f"{size}%" for size in ("90", "100", "115", "130", "150", "175", "200")},
}
READERS = {
    "defuddle": "Defuddle (Obsidian's web clipper)",
    "readability": "Readability (Firefox's reader mode)",
    "steed": "Steed's own",
}
PAGE_TEXT = {"article": "The article", "page": "Everything on the page"}
TAB_MAP = {
    "topics": "By topic: the words titles share, then site",
    "sites": "By site",
}
LINK_RULES = {"steed": "Steed's own", "clearurls": "ClearURLs", "file": "Your file"}
BANNERS = {"reject": "Reject", "accept": "Accept", "leave": "Leave them"}
INCOGNITO = {
    "fresh": "Incognito: start fresh every time",
    "private": "One private profile until Steed quits",
    "both": "Both: incognito and the private profile",
}
DNS = {
    "off": "Off: your computer's DNS",
    "automatic": "On, with your computer's DNS if it fails",
    "strict": "On only: never fall back",
}
AGENT_MODES = {
    "ask": "Always ask",
    "public": "Read public sites",
    "read": "Read everything",
    "yolo": "YOLO (nothing asks)",
}


def _choices(labels):
    return tuple(labels.items())


# ----- The settings ---------------------------------------------------------

# fmt: off
S = Setting
SETTINGS = (
    # Settings → General
    S("home_page", "text", "steed:newtab", "The page Home and new windows open.",
      check=_page_address),
    S("search_engine", "text", DEFAULT_SEARCH_ENGINE,
      "The address searches go to; what you type is added at its end.",
      check=_address),
    S("search_suggestions", "bool", True,
      "Suggest searches from your search engine as you type in the address bar."),
    S("address_autocomplete", "bool", True,
      "Complete an address you visited before as you type it."),
    S("ask_download_location", "bool", False,
      "Ask where to save each download, rather than using Downloads."),
    S("print_with", "choice", "pdf",
      "How a page goes to a printer: its PDF to the print system, as Chrome does.",
      choices=_module_choices("browser.page_tools.printing", "WAYS")),
    S("print_command", "text", "",
      "Your print command: {file}, {printer}, {copies} and {title} are filled in."),
    S("tab_previews", "bool", True, "Show a preview of a tab's page when you hover it."),
    S("tab_map_arrange", "choice", "topics",
      "How the tab map (Tab map) gathers tabs that are in no group.",
      choices=_choices(TAB_MAP)),
    S("tab_card_fixed_width", "bool", True,
      "Give a tab's hover card one width; off: as wide as its title."),
    S("auto_zoom_small_text", "bool", True,
      "Offer to enlarge a page whose text is very small."),
    S("mouse_gestures", "bool", False,
      "Go back, forward, reload or close by dragging with the right mouse button."),
    S("reader_engine", "choice", "defuddle",
      "How Reader view, Read aloud and agents find a page's article.",
      choices=_choices(READERS)),
    S("agent_page_text", "choice", "article",
      "What an agent gets when it reads a page: the article, or the whole page.",
      choices=_choices(PAGE_TEXT)),
    S("notifications_where", "choice", "desktop",
      "Where Steed's notifications appear.", choices=_choices(NOTIFY_WHERE)),
    S("notifications_often", "choice", "every",
      "How often Steed notifies you.", choices=_choices(NOTIFY_OFTEN)),
    S("open_again", "choice", "front",
      "What opening Steed while it runs does.", choices=_choices(OPEN_AGAIN)),
    S("language", "choice", "system",
      "The language of Steed's menus and pages; not websites' or spell check's.",
      choices=_ui_languages, restart="Takes effect the next time Steed starts."),
    S("spellcheck_language", "choice", "",
      "The language Steed checks your spelling in; empty: off.",
      choices=_spellcheck),
    S("remember_pages", "bool", False,
      "Keep the text of pages you read on this computer, to search it later."),
    S("remember_pages_except", "text", "",
      "Sites whose pages are never remembered, separated by commas.",
      check=_hosts),
    S("check_updates", "bool", True,
      "Check once a day whether Steed or its engine has an update."),
    S("translate_service", "text", "",
      "Your own translation service's address (LibreTranslate); empty: Google's page translation.",
      check=_optional_address),
    S("translate_language", "text", "",
      "The language Translate page translates into; empty: your desktop's.",
      check=_language),
    S("user_agent_override", "text", "",
      "The User-Agent sent to sites instead of the engine's own; empty: the engine's."),
    S("google_login_compatibility", "bool", True,
      "Help Google sign-in work in Steed (reload the sign-in page after changing it)."),
    S("default_profile", "text", "global",
      "The profile Steed starts with (Global is Steed's own).", fixed=True),
    # Settings → Tabs
    S("new_tab_page", "text", "steed:newtab", "The page a new tab opens.",
      check=_page_address),
    S("restore_tabs_on_startup", "bool", True,
      "Reopen the tabs you had open when Steed starts."),
    S("save_before_closing", "bool", True,
      "Let a site finish saving when its tab closes (up to 1.5 seconds)."),
    S("container_extensions", "bool", False,
      "Run extensions in container tabs too: each container in use gets its "
      "own copy, settings and sign-ins."),
    S("extensions_from", "object", {},
      "Extensions a profile uses from your other profiles, each its own copy "
      "with its own data.", page="extensions"),
    # Settings → View
    S("dark_mode", "bool", False,
      "Steed's own pages, menus and tabs in dark colours (Style's Theme too)."),
    S("dark_pages", "bool", False, "Show websites in dark colours, even light ones."),
    S("visual_effects", "choice", "full",
      "How much animation and light Steed's own pages and menus show.",
      choices=_choices(EFFECTS)),
    S("contrast", "choice", "auto",
      "How strongly Steed's pages, toolbar and tabs set text and lines apart "
      "(More: quiet text at full strength).",
      choices=_choices(CONTRAST)),
    S("text_size", "choice", "auto",
      "How large the words on Steed's pages, panels and menus are (the "
      "desktop's: as large as its text).",
      choices=_choices(TEXT_SIZES)),
    S("devtools_side", "choice", "right",
      "Where Developer tools open.", choices=_choices(SIDES)),
    S("native_interface", "bool", False,
      "Plain system-style tabs, menus and dialogs: lighter, without Steed's styling.",
      page="memory", restart="Tabs change in new windows and after Steed restarts."),
    # Settings → Privacy & security
    S("incognito_mode", "choice", "fresh",
      "Incognito windows start empty every time, or one private profile lasts "
      "until Steed quits, or both.",
      choices=_choices(INCOGNITO)),
    S("block_third_party_cookies", "bool", NEW_INSTALL["block_third_party_cookies"],
      "Ads and trackers inside a page can't keep cookies to follow you."),
    S("global_cookie_sharing_mode", "choice", NEW_INSTALL["global_cookie_sharing_mode"],
      "Whether your other profiles use your Global profile's sign-ins.",
      choices=_choices(SHARING)),
    S("global_cookie_sharing_apply_on_startup", "bool",
      NEW_INSTALL["global_cookie_sharing_apply_on_startup"],
      "Share your Global profile's sign-ins as Steed starts, too."),
    S("cookie_banners", "choice", "reject",
      "What Steed answers to \"accept cookies?\" banners.", choices=_choices(BANNERS)),
    S("cookie_banners_agents", "choice", "same",
      "The same for your agents' own pages; same: as for yours.",
      choices=(("same", "The same as mine"), *_choices(BANNERS))),
    S("cookie_banner_skip", "text", "",
      "Sites whose cookie banners Steed leaves alone, separated by commas.",
      check=_hosts),
    S("cookie_banner_rules_file", "text", "",
      "A rules file of your own for cookie banners (autoconsent's format)."),
    S("strip_tracking", "bool", True,
      "Remove tracking parameters (utm_source…) from addresses you open."),
    S("link_rules", "choice", "steed",
      "Which rules say what tracking to remove from addresses.",
      choices=_choices(LINK_RULES)),
    S("link_rules_file", "text", "", "Your rules file, when the rules are yours (ClearURLs format)."),
    S("link_rules_extra", "text", "",
      "More address parameters to remove, separated by commas."),
    S("resist_fingerprinting", "bool", False,
      "Give each site a slightly different picture of this computer, so it is harder to recognise."),
    S("https_first", "bool", True,
      "Load http:// pages over HTTPS when the site has it."),
    S("safe_browsing", "bool", True,
      "Stop pages and downloads from known phishing and malware sites."),
    S("secure_dns", "choice", "off",
      "Look up site addresses over an encrypted connection (DNS over HTTPS).",
      choices=_choices(DNS)),
    S("secure_dns_server", "text", "https://cloudflare-dns.com/dns-query",
      "The secure DNS server's https address."),
    # Settings → Agents
    S("agent_features", "bool", True,
      "Steed's agent features: the sidebar, agent menus and \"@\" questions."),
    S("agent_mode", "choice", "public",
      "How much agents ask first; YOLO asks you to confirm, in Settings.",
      choices=_choices(AGENT_MODES), agents=True, fixed=True),
    S("keep_agent_chats", "bool", True,
      "Keep agent chats so they can continue after Steed closes.", agents=True),
    S("agent_replay", "bool", False,
      "Keep a picture of each agent step, to replay what it did.", agents=True),
    S("agent_chat_cost_ask", "float", 0.0,
      "Ask before one chat's reported cost passes this many US dollars; 0: never.",
      low=0, high=1000, agents=True),
    S("agent_cost_alert", "float", 5.0,
      "Tell you when a day's reported agent cost passes this many US dollars; 0: never.",
      low=0, high=1000, agents=True),
    S("agent_long_chat_note", "int", 250_000,
      "Say once in a chat when it passes this many tokens (a quiet line with New chat); 0: never.",
      low=0, high=10_000_000, agents=True),
    S("chat_effort", "choice", "",
      "How hard new Claude Code and Codex chats think; empty: as each agent is set.",
      choices=_module_choices("browser.agents.providers.agent_provider", "EFFORTS"), agents=True),
    S("chat_replies", "choice", "",
      "How long new Claude Code and Codex chats answer; empty: as each agent writes them.",
      choices=_module_choices("browser.agents.providers.agent_provider", "REPLIES"), agents=True),
    S("watch_agent", "text", "",
      "The assistant quick jobs use; empty: your sidebar agent; local:<model>@<address>: a model of yours.",
      fixed=True),
    S("watch_background", "choice", "off",
      "Keep checking watches while Steed is closed: a timer Steed adds to your system, or your own scheduler.",
      choices=_module_choices("browser.watches.background_watches", "CHOICES"),
      page="watches", agents=True, fixed=True),
    S("quick_job_local", "object", {},
      "The model of yours quick jobs last used, still offered when it isn't running.",
      fixed=True),
    S("quick_job_fallback", "choice", "agent",
      "When a model of yours gives an answer that doesn't fit: your sidebar agent answers, or it says so.",
      choices=_module_choices("browser.agents.providers.local_models", "FALLBACKS"), agents=True),
    S("quick_job_effort", "choice", "",
      "How hard quick jobs think; empty: as each agent is set.",
      choices=_module_choices("browser.agents.providers.agent_once", "EFFORTS"), agents=True),
    S("selection_answers", "choice", "margin",
      "Where Explain, Define and Translate answer: beside the words on the page, or in the sidebar.",
      choices=_module_choices("browser.reading.margin_notes", "WHERE")),
    # Agent permissions (steed:access)
    S("agent_own_web_search", "choice", "on",
      "Whether Codex and Claude Code search the web with their own tools, outside Steed.",
      choices=(("on", "On: their own search"), ("off", "Off: through Steed")),
      page="access", agents=True),
    S("agent_access", "object", {},
      "What agents may do (Never, Ask or Always for each).", page="access", agents=True),
    S("page_access", "object", {},
      "What your own pages may do through Steed's page API.", page="access", agents=True),
    S("agent_sites", "object", None,
      "Each site's own rule for agents; until you change it, the starter list.",
      page="access", agents=True),
    S("agent_address_check", "choice", "refuse",
      "When a site name an agent's page goes to points at this computer or your network.",
      choices=(("refuse", "Refuse it, unless you allowed that address"),
               ("off", "Allow it: go by site names only")),
      agents=True),
    S("agent_local_names", "list", [],
      "Names agents' pages may reach on your network: intranet.example.com, or "
      ".corp.example for all under it.",
      agents=True, check=_local_name, most=200),
    # The agent sidebar's own choices
    S("agent_tab_buttons", "choice", "ask",
      "In a tab you hand an agent: you press buttons and send forms, or it may.",
      choices=(("ask", "You press buttons yourself"), ("send", "It may press buttons and send forms")),
      page="agents", agents=True),
    S("agent_page_offer", "choice", "offer",
      "How the page you're on comes to a message for your agent.",
      choices=_module_choices("browser.agents.chat.agent_sidebar", "PAGE_OFFERS"), page="agents"),
    S("agent_pages", "choice", "offer",
      "An agent's pages in its own windows: offered in the chat, shown as tabs as it works, or not.",
      choices=_module_choices("browser.agents.chat.agent_pages", "SHOW_CHOICES"), agents=True),
    S("agent_pages_most", "int", 3,
      "How many of a chat's pages show as tabs at once; the oldest makes room.",
      low=1, high=10, agents=True),
    S("agent_rest_minutes", "choice", 10,
      "How long an idle chat's agent keeps running before it rests.",
      choices=_rest_minutes, page="agents"),
    S("agent_keep_ready", "bool", False,
      "After a reply, keep one chat connected out of sight, so the next new chat starts at once.",
      page="agents"),
    S("agent_guide_notes", "object", {},
      "Notes agents read with Steed's guide, by topic (everywhere: with every topic)."),
    S("agent_notifications", "bool", True,
      "Notify you when an agent finishes or needs you while you're elsewhere."),
    S("agent_approvals", "choice", "sidebar",
      "Where an agent's question waits: in the agent sidebar, with a notification, or beside your page.",
      choices=_module_choices("browser.agents.approvals.task_approval", "WHERE"), agents=True),
    S("claude_code_tools", "object", "browsing",
      "The tools Claude Code brings to new chats: browsing, all, or your own list.",
      page="agents", agents=True),
    S("codex_extras", "choice", "browsing",
      "What Codex brings to new chats besides its tools; browsing leaves out skills, goals and image making.",
      choices=_module_choices("browser.agents.providers.codex_provider", "EXTRAS"), page="agents",
      agents=True),
    S("agent_models", "object", {}, "The model each agent uses.", page="agents"),
    S("acp_agents", "object", [], "Other agents (ACP) you added: name and command.",
      page="agents"),
    S("models", "object", [], "Models Steed runs itself as chat agents.", page="agents"),
    S("website_chats", "object", [], "Chatbot websites you added as agents.",
      page="agents"),
    S("find_page_with", "choice", "assistant",
      "Who finds a page you describe in History: your agent or your embeddings service.",
      choices=(("assistant", "Your agent"), ("embeddings", "Your embeddings service"))),
    S("embeddings_service", "text", "",
      "Your embeddings service's address (OpenAI-compatible); its key stays in your keyring.",
      check=_optional_address),
    S("embeddings_model", "text", "", "The embeddings model to ask for.",
      check=_one_word),
    # Memory & performance (steed:memory)
    S("tab_freeze_minutes", "choice", 0,
      "Freeze a background tab (scripts and timers stop) after this long.",
      choices=_memory("tab_freeze_minutes"), page="memory"),
    S("tab_discard_minutes", "choice", 240,
      "Unload a background tab (it reloads when you return) after this long.",
      choices=_memory("tab_discard_minutes"), page="memory"),
    S("restore_tabs_lazily", "choice", True,
      "Load restored tabs when you first select them, not all at startup.",
      choices=_memory("restore_tabs_lazily"), page="memory",
      restart="Takes effect the next time Steed starts."),
    S("palette_keep_seconds", "choice", 60,
      "How long the command palette stays loaded after you close it.",
      choices=_memory("palette_keep_seconds"), page="memory"),
    S("keep_menu_ready", "choice", True,
      "Keep one menu page ready in each window, so menus open at once.",
      choices=_memory("keep_menu_ready"), page="memory"),
    S("auto_saver", "choice", True,
      "Switch to Memory saver while the computer is low on memory.",
      choices=_memory("auto_saver"), page="memory"),
    S("trim_freed_memory", "choice", True,
      "Hand memory Steed no longer uses back to the system after tabs close.",
      choices=_memory("trim_freed_memory"), page="memory"),
    S("cookie_idle_seconds", "choice", 30,
      "Sign-in sharing rests after this long without changes.",
      choices=_memory("cookie_idle_seconds"), page="memory"),
    S("cookie_inspection", "choice", "always",
      "Whether sign-in sharing starts with Steed or only when needed.",
      choices=_memory("cookie_inspection"), page="memory",
      restart="Takes full effect after Steed restarts."),
    S("cookie_wake_interval_seconds", "choice", 0,
      "How often sign-in sharing catches up with sites' cookie changes.",
      choices=_memory("cookie_wake_interval_seconds"), page="memory"),
    # Passwords (steed:passwords)
    S("offer_save_passwords", "bool", True,
      "Offer to save passwords when you sign in.", page="passwords"),
    S("password_autofill", "bool", True,
      "Fill saved logins automatically when a page loads.", page="passwords"),
    S("steed_passkeys", "bool", True,
      "Keep passkeys in Steed (otherwise sites use security keys).", page="passwords"),
    S("form_autofill", "bool", True,
      "Offer to fill saved addresses and cards in forms.", page="passwords"),
    S("offer_save_autofill", "bool", True,
      "Offer to save addresses and cards you enter.", page="passwords"),
    # Ad blocking (steed:adblock)
    S("adblock_enabled", "bool", True, "Block ads and trackers.", page="adblock"),
    S("adblock_ublock", "bool", True,
      "Also block video ads such as YouTube's, with uBlock Origin's lists.",
      page="adblock"),
    S("adblock_annoyances", "bool", False,
      "Also hide sites' own pop-ups, newsletter boxes and social buttons (Fanboy's list).",
      page="adblock"),
    S("adblock_lists", "list", [],
      "Other filter lists of your own, by https address (up to 5).",
      page="adblock", check=_list_address, most=5),
    S("adblock_rules", "list", [],
      "Your own blocking rules (EasyList syntax), one per line.",
      page="adblock", check=_rule, most=1000),
    S("adblock_exceptions", "list", [],
      "Sites where ads aren't blocked.", page="adblock", check=_host, most=1000),
    S("adblock_update_days", "choice", 4, "How often the filter lists are updated.",
      choices=_module_choices("browser.privacy.ad_blocker", "UPDATE_CHOICES"), page="adblock"),
    # Reader View
    S("reader_theme", "choice", "photo", "Reader view's colours.",
      choices=_module_choices(
          "browser.reading.reader_view", "THEMES",
          {"photo": "New Tab's photo", "light": "Light", "sepia": "Sepia", "dark": "Dark"},
      )),
    S("reader_font_size", "int", 19, "Reader view's text size, in pixels.",
      low=14, high=30),
    S("reader_font", "choice", "serif", "Reader view's typeface.",
      choices=_module_choices(
          "browser.reading.reader_view", "FONTS", {"serif": "Serif", "sans": "Sans"},
      )),
    S("reader_width", "int", 68,
      "Reader view's line length, in characters (the bar offers 60, 68 and 80).",
      low=45, high=100),
    S("reader_images", "bool", True,
      "Show an article's pictures in Reader view (fetched without cookies)."),
    # Read Aloud
    S("read_aloud_voice_from", "choice", "system",
      "Who reads pages to you: the desktop's voices or your speech service.",
      choices=_module_choices("browser.reading.read_aloud_dialog", "FROM_LABELS"), page="read-aloud"),
    S("read_aloud_system_voice", "text", "",
      "The desktop voice that reads; empty: the default voice.", page="read-aloud"),
    S("read_aloud_rate", "float", 0.0,
      "How fast Read aloud reads, from -1 (slower) to 1 (faster).",
      low=-1, high=1, page="read-aloud"),
    S("speech_service", "text", "",
      "Your speech service's address (OpenAI-compatible); its key stays in your keyring.",
      check=_optional_address, page="read-aloud"),
    S("speech_model", "text", "", "The speech model to ask for.", page="read-aloud"),
    S("speech_voice", "text", "", "The voice to ask your speech service for.",
      page="read-aloud"),
    # Dictation
    S("dictation_engine", "choice", "local",
      "Dictation on this computer, through an online service, or off.",
      choices=(("local", "On this computer"), ("online", "An online service"), ("off", "Off")),
      page="dictation"),
    S("dictation_model", "choice", "moonshine-base", "The model dictation uses on this computer.",
      choices=_module_choices("browser.dictation.dictation", "MODELS"), page="dictation"),
    S("dictation_url", "text", "https://api.openai.com/v1/audio/transcriptions",
      "The online dictation service's address; its key stays in your keyring.",
      check=_address, page="dictation"),
    S("dictation_online_model", "text", "gpt-4o-mini-transcribe",
      "The model the online dictation service uses.", check=_one_word, page="dictation"),
    S("dictation_language", "text", "",
      "The language you dictate in; empty: detected.", check=_language, most=8,
      page="dictation"),
    S("dictation_live", "bool", True, "Show words as you speak, before you stop.",
      page="dictation"),
    # The window
    S("bookmarks_bar", "choice", None, "When the bookmarks bar shows.",
      choices=((None, "On New Tab only"), (True, "Always"), (False, "Never"))),
    S("find_bar", "choice", "floating", "Find in page as a small floating box or a bar across the page.",
      choices=(("floating", "A floating box"), ("bar", "A bar across the page"))),
    S("download_dir", "text", "",
      "The folder Save page as starts in; empty: your home folder."),
    S("page_languages", "text", "",
      "The languages sites are asked for, such as \"fr-CA, en\"; empty: your desktop's.",
      check=_languages),
    S("clear_on_exit", "list", [],
      "What Steed clears from a profile when it closes.",
      choices=_clear_kinds, page="clear-data"),
    S("search_keywords_off", "list", [],
      "Steed's own search keywords you removed.", choices=_built_in_keywords,
      page="search_keywords"),
    S("search_keywords", "object", {}, "Search keywords of your own (keyword: name and address).",
      page="search_keywords"),
    S("shortcuts", "object", {}, "Keyboard shortcuts you changed.", page="shortcuts"),
    S("site_profiles", "object", {},
      "Sites that always open in a profile of their own (site: profile)."),
    S("layout", "object", {}, "The window's layout: toolbar, tabs, menus and sidebar.",
      page="layout"),
    S("page_style", "object", {},
      "Each profile's colours, fonts and CSS for Steed's pages.", page="style"),
    S("sync_folder", "text", "", "The folder Steed syncs bookmarks and settings through.",
      page="sync", fixed=True),
    S("sync_passwords", "bool", False,
      "Sync passwords too, sealed with your passphrase.", page="sync", fixed=True),
    S("sync_kinds", "list", ["bookmarks", "saved_groups", "reading_list",
                             "search_keywords", "extensions"],
      "What syncs between your computers, each ticked in Sync.",
      choices=_module_choices("browser.settings.sync", "KINDS"), page="sync", fixed=True),
    S("sync_history_days", "int", 30,
      "How many days of history sync, when History is ticked in Sync.",
      low=1, high=365, page="sync"),
)

RECORDS = tuple(
    Setting(key, kind, default, about, record=True)
    for key, kind, default, about in (
        ("window_width", "int", 1200, "The window's width when it last closed."),
        ("settings_pages_opened", "object", {},
         "How often each page was opened from Settings (All pages' Most used)."),
        ("window_height", "int", 800, "The window's height when it last closed."),
        ("tips_seen", "list", [], "One-time tips you have seen."),
        ("welcome_answers", "object", {}, "Your answers to Welcome's questions."),
        ("welcome_completed", "bool", False, "Whether you finished Welcome."),
        ("updates_checked", "float", 0, "When Steed last checked for updates."),
        ("layout_previous", "object", None, "The layout before your last change, for Recover previous layout."),
        ("codec_warning_ignored", "text", "", "The engine version whose codec warning you dismissed."),
        ("agent_mode_before_yolo", "text", "", "The agent mode to go back to when YOLO ends."),
        ("paused_with_agent_features", "list", [], "Watches and automations paused when agent features went off."),
        ("watch_background_asked", "bool", False, "Whether Steed asked, after your first watch, about checking watches while it's closed."),
        ("agents_paused_at_close", "bool", False, "Whether Pause all agents was on when Steed last closed: watches checked while it's closed then ask no agent."),
        ("profile_order", "list", [], "The order your profiles are listed in."),
        ("sync_device", "text", "", "This computer's name for sync."),
        ("new_chat_agent", "text", "", "The agent you last chose for new chats."),
        ("panel_app", "text", "", "The panel app shown last."),
        ("agent_model_extra", "object", {}, "Model names you typed, per agent."),
        ("agent_model_lists", "object", {}, "The models each agent last said it offers."),
    )
)

# fmt: on

BY_KEY = {setting.key: setting for setting in (*SETTINGS, *RECORDS)}

# Settings' own elements for settings whose Settings id isn't their name.
ELEMENTS = {
    "agent_chat_cost_ask": "chat_cost_ask",
    "agent_cost_alert": "day_cost_alert",
    "agent_long_chat_note": "long_chat_note",
    "watch_agent": "quick_jobs",
    "quick_job_effort": "quick_effort",
    "quick_job_local": "quick_jobs",
    "quick_job_fallback": "quick_fallback",
    "agent_pages": "new_chat_agent_pages",
    "agent_pages_most": "new_chat_agent_pages_most",
    "agent_guide_notes": "agent_note_topic",
}
# Steed's pages and dialogs a row may lead to, by what people call them.
PLACES = {
    "memory": "Memory & performance",
    "watches": "Watches",
    "passwords": "Passwords",
    "adblock": "Ad blocking",
    "access": "Agent permissions",
    "agents": "the agent sidebar",
    "style": "Style",
    "layout": "Style → Layout",
    "read-aloud": "Read aloud",
    "dictation": "Dictation",
    "clear-data": "Clear browsing data",
    "search_keywords": "Search keywords",
    "shortcuts": "Keyboard shortcuts",
    "sync": "Sync",
    "extensions": "Manage extensions",
}


# ----- Reading --------------------------------------------------------------


def described(key):
    """The setting or record with this name (never a secret), or None."""
    return None if secret(key) else BY_KEY.get(key)


def choices(setting):
    found = setting.choices() if callable(setting.choices) else setting.choices
    return [tuple(choice) for choice in found]


def default(setting):
    return json.loads(json.dumps(setting.default))


def current(config, setting):
    """The value config.json holds, else the default."""
    value = config.get(setting.key, _UNSET)
    return default(setting) if value is _UNSET else value


_UNSET = object()


def modified(config, setting):
    value = config.get(setting.key, _UNSET)
    return value is not _UNSET and not _same(value, setting.default)


def _same(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    return a == b


def shown(setting, value):
    """A value as people read it: on/off, a choice's label, or itself."""
    if setting.kind == "bool" or (setting.kind != "choice" and isinstance(value, bool)):
        return "on" if value else "off"
    if setting.kind == "choice":
        for option, label in choices(setting):
            if _same(option, value):
                return label
    if setting.kind == "list" and isinstance(value, list):
        return ", ".join(str(item) for item in value) or "(none)"
    if value in ("", None) or value == [] or value == {}:
        return "(none)"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def label(setting):
    """What Settings (or its own page) calls a setting, else ""."""
    if setting.label:
        return setting.label
    place = settings_place(setting)
    if place:
        return place[2]
    from browser.engine import memory_modes

    if setting.key in memory_modes.OPTIMIZATIONS:
        return memory_modes.OPTIMIZATIONS[setting.key]["label"]
    return ""


def settings_place(setting):
    """(section, element, name, heading) of its switch in Settings, or None."""
    from browser.settings.settings_index import settings_index

    element = ELEMENTS.get(setting.key, setting.key)
    for section, heading, found, name, _ in settings_index():
        if found == element:
            return section, element, name, heading
    return None


def link(setting):
    """Where else it is changed: {"label", "kind", "target"}, or None."""
    place = settings_place(setting)
    if place:
        return {
            "label": "Open in Settings",
            "kind": "settings",
            "target": f"{place[0]}:{place[1]}",
            "where": f"Settings → {place[3]} → {place[2]}",
        }
    if setting.page:
        name = PLACES.get(setting.page, setting.page)
        return {
            "label": f"Open {name}" if setting.page == "agents" else f"Open in {name}",
            "kind": "page",
            "target": setting.page,
            "where": name,
        }
    return None


# ----- Checking a value -----------------------------------------------------


def _shown_choices(options):
    return ", ".join(json.dumps(value) for value, _ in options)


def clean(key, value):
    """value checked for the setting key (a list's items trimmed), or
    ValueError with a plain reason."""
    setting = described(key)
    if setting is None:
        raise ValueError(f"{key!s:.80} is not one of Steed's settings.")
    if setting.record:
        raise ValueError(f"{key} is Steed's own record; it isn't changed by hand.")
    if not setting.editable:
        found = link(setting)
        where = found["where"] if found else "its own page"
        raise ValueError(f"{key} is changed in {where}, not here.")
    kind = setting.kind
    if kind == "bool":
        if type(value) is not bool:
            raise ValueError(f"{key} is on or off: true or false.")
    elif kind == "int":
        if type(value) is not int or not setting.low <= value <= setting.high:
            raise ValueError(
                f"{key} is a whole number from {setting.low:g} to {setting.high:g}."
            )
    elif kind == "float":
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or value != value
            or not setting.low <= value <= setting.high
        ):
            raise ValueError(
                f"{key} is a number from {setting.low:g} to {setting.high:g}."
            )
        value = round(float(value), 2)
    elif kind == "choice":
        options = choices(setting)
        if not any(_same(option, value) for option, _ in options):
            raise ValueError(f"{key} is one of: {_shown_choices(options)}.")
    elif kind == "text":
        if not isinstance(value, str):
            raise ValueError(f"{key} is text.")
        value = value.strip()
        if len(value) > setting.most or any(ord(c) < 32 for c in value):
            raise ValueError(
                f"{key} is text on one line, at most {setting.most:,} characters."
            )
    elif kind == "list":
        if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
            raise ValueError(f"{key} is a list of text, one item per line.")
        items = []
        for item in (i.strip() for i in value):
            if item and item not in items:
                items.append(item)
        if len(items) > setting.most:
            raise ValueError(f"{key} holds at most {setting.most:,} items.")
        options = choices(setting)
        for item in items:
            if any(ord(c) < 32 for c in item) or len(item) > TEXT_MOST:
                raise ValueError(f"Each item of {key} is text on one line.")
            if options and not any(item == option for option, _ in options):
                raise ValueError(
                    f"“{item}” is not one of {key}'s items: {_shown_choices(options)}."
                )
        value = items
    if setting.check is not None:
        for part in value if kind == "list" else [value]:
            try:
                setting.check(part)
            except ValueError as error:
                raise ValueError(f"{key}: {error}") from None
    return value


def validate(config, changes):
    """changes checked, each and together (Settings' own rules: a rules
    file for your own rules, a DNS server for secure DNS…); ValueError
    with a plain reason."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Name at least one setting to change.")
    cleaned = {key: clean(key, value) for key, value in changes.items()}
    from browser.settings.settings_dialog import DEFAULTS, SettingsDialog

    if set(cleaned) & set(DEFAULTS):
        after = {k: config.get(k, d) for k, d in DEFAULTS.items()}
        after.update({k: v for k, v in cleaned.items() if k in DEFAULTS})
        for k, d in DEFAULTS.items():
            if type(after[k]) is not type(d):
                after[k] = d  # An odd stored value is not this change's.
        SettingsDialog._validate_values(after)
    return cleaned


# ----- Rows: the page's and the agents' ------------------------------------


def row(config, setting):
    """A setting as steed:config shows it."""
    value = current(config, setting)
    found = {
        "key": setting.key,
        "kind": setting.kind,
        "type": KIND_NAMES[setting.kind],
        "value": _safe(value),
        "default": _safe(default(setting)),
        "shown": shown(setting, value),
        "default_shown": shown(setting, setting.default),
        "modified": modified(config, setting),
        "about": setting.about,
        "label": label(setting),
        "restart": setting.restart,
        "editable": setting.editable,
        "link": link(setting),
    }
    if setting.kind in ("choice", "list") and setting.choices:
        found["choices"] = [list(choice) for choice in choices(setting)]
    if setting.kind in ("int", "float"):
        found["range"] = [setting.low, setting.high]
    if setting.kind == "list":
        found["most"] = setting.most
    if setting.editable:
        try:
            clean(setting.key, value)
        except ValueError as error:
            found["invalid"] = f"{error} Steed uses its default meanwhile."
    return found


def _safe(value):
    """A value with any secret-looking field's value hidden."""
    if isinstance(value, dict):
        return {k: "(hidden)" if secret(str(k)) else _safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe(item) for item in value]
    return value


def rows(config):
    return [row(config, setting) for setting in SETTINGS]


def records(config):
    return [
        {
            "key": setting.key,
            "about": setting.about,
            "value": _safe(current(config, setting)),
            "stored": config.get(setting.key, _UNSET) is not _UNSET,
        }
        for setting in RECORDS
    ]


def left_out(config):
    """How many config.json entries aren't listed: secrets, and ones this
    Steed doesn't use."""
    stored = dict(getattr(config, "_config", {}) or {})
    hidden = sum(1 for key in stored if secret(key))
    unknown = sum(1 for key in stored if not secret(key) and key not in BY_KEY)
    return {"secrets": hidden, "unknown": unknown}


def matches(found, words):
    """Whether a row matches every word typed (its name, what it does, what
    Settings calls it, its choices)."""
    haystack = " ".join(
        [
            found["key"],
            found["key"].replace("_", " "),
            found.get("about", ""),
            found.get("label", ""),
            (found.get("link") or {}).get("where", ""),
            " ".join(str(label) for _, label in found.get("choices", [])),
        ]
    ).casefold()
    return all(word in haystack for word in words.casefold().split())


# ----- Applying ---------------------------------------------------------------


def apply(registry, changes, window=None, *, refresh=True):
    """Save checked changes and apply them as Settings' changes are: the
    engine settings again, then every window (settings_changed); refresh
    False leaves that to the caller."""
    from browser.privacy.ad_blocker import extra_sources

    config = registry.config
    changes = dict(changes)
    before = extra_sources(config)
    styles = getattr(registry, "page_style", None)
    if "dark_mode" in changes and styles is not None:
        # One setting with Style's Theme, as Settings saves it.
        styles.set_dark(changes.pop("dark_mode"))
    if changes:
        config.update(changes)
    if any(key.startswith("adblock_") for key in changes):
        blocker = getattr(registry, "adblock", None)
        if blocker is not None:
            blocker.refresh_settings()
            blocker.refresh_rules()
            if extra_sources(config) != before:
                blocker.lists_changed()
    windows = _windows(registry) if window is None else [window]
    if "bookmarks_bar" in changes and windows:
        if isinstance(changes["bookmarks_bar"], bool):
            windows[0].show_bookmarks_bar(changes["bookmarks_bar"])
        else:
            for each in _windows(registry):
                each._fit_bookmarks_bar()
    if "find_bar" in changes and windows:
        windows[0]._set_find_bar_across(changes["find_bar"] == "bar")
    if refresh:
        for owner in list(getattr(registry, "owners", ()) or ()):
            again = getattr(owner, "refresh_settings", None)
            if again is not None:
                again()
        changed = getattr(registry, "settings_changed", None)
        if changed is not None:
            changed.emit()
    if "agent_features" in changes and windows:
        turned = getattr(windows[0], "agent_features_turned", None)
        if turned is not None:
            from PyQt6.QtCore import QTimer

            on = changes["agent_features"] is True
            QTimer.singleShot(0, lambda: turned(on))


def _windows(registry):
    found = []
    for owner in list(getattr(registry, "owners", ()) or ()):
        window = owner.parent() if hasattr(owner, "parent") else None
        if window is not None and hasattr(window, "show_bookmarks_bar"):
            found.append(window)
    return found
