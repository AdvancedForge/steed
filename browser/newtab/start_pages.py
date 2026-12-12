"""Profile-local start-page data and a maintained, script-free HTML scheme."""

import base64
import re
import time
from copy import deepcopy
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import urlencode
from uuid import uuid4

from PyQt6.QtCore import QBuffer, QIODevice, QObject, QUrl, pyqtSignal

from browser import paths, webengine
from browser.agents.gateway.command_broker import require_owner_thread
from browser.bookmarks.bookmark_format import (
    MAX_BOOKMARKS,
    bookmark_name,
    export_bookmarks,
    parse_bookmarks,
)
from browser.config import agent_features
from browser.i18n import N_, fill, html_attributes, tr, tr_attr, tr_html
from browser.incognito import PRIVATE_NAME, is_private
from browser.look.page_style import BROWSER_COLOURS, BROWSER_COLOURS_LABEL, ROOT_CSS
from browser.newtab.page_api import PageApi, api_endpoint
from browser.utils import load_json, save_json

# The choice controls every Steed page shares (docs/design-system.md#choices).
CONTROLS_CSS = ROOT_CSS.with_name("controls.css")
NEW_TAB = "steed:newtab"
WELCOME = "steed:welcome"
MODULES = ("search", "image", "bookmarks", "recent", "history", "news")
DEFAULT_SETTINGS = {
    "modules": ["search", "bookmarks", "recent"],
    "image": "",
    "feed": "",
    "minimal": False,
    # "simple": the name and a search box over a background; "classic": the
    # sections above.
    "layout": "simple",
    # "photo" (changes now and then), "color" or "image" (your own).
    "background": "photo",
    "color": "",
    "photo_every": "6h",
    # Where photos come from (newtab_photo.SOURCES), the folder for "folder",
    # and "color" or "grayscale".
    "photo_source": "online",
    "photo_folder": "",
    "photo_style": "color",
    # The browser's toolbar and tabs take their colour from the background.
    "match_theme": True,
    # Customize inside the ☰ menu instead of its own gear button.
    "gear_in_menu": False,
    # A few errands to start with your assistant, under the search box.
    "errands": True,
    # Your most visited sites under the search box (or a line saying they
    # will appear there), and the ones you removed from it.
    "top_sites": True,
    # Whether New Tab has asked about top sites, or you chose since: those
    # saved before November 30, 2026 (when they were off by default) were
    # kept off without anyone choosing it, so New Tab offers them once.
    "top_sites_offered": False,
    "hidden_sites": [],
    # Sites pinned to the top sites, first and in this order, whatever your
    # history says ([site, address] each; Firefox's Pin).
    "pinned_sites": [],
    # "Search or enter a web address" in the search box (More options hides it).
    "search_hint": True,
    # What stands above the search box: "name" (Steed's, as always),
    # "clock", "greeting" or "words" (hero_text, your own; none: nothing).
    "hero": "name",
    "hero_text": "",
}
HEROES = ("name", "clock", "greeting", "words")
MAX_HERO_TEXT = 40
MAX_HIDDEN_SITES = 200
MAX_PINNED_SITES = 8  # As many as New Tab shows top sites.
# Incognito's New Tab: its own dark purple, not a profile's photo.
INCOGNITO_SETTINGS = {**DEFAULT_SETTINGS, "background": "color", "color": "#1d1630"}
# The private profile's New Tab: its own deep teal (browser/look/page_style.py).
PRIVATE_SETTINGS = {**DEFAULT_SETTINGS, "background": "color", "color": "#0f1d21"}
LAYOUTS = ("simple", "classic")
BACKGROUNDS = ("photo", "color", "image")
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_HTML_BYTES = 256 * 1024
WORKSPACES = (
    "settings",
    "agents",
    "style",
    "memory",
    "features",
    "userscripts",
    "access",
    "apps",
    "cookies",
    "downloads",
    "bookmarks",
    "history",
    "library",
    "connections",
    "tasks",
    "activity",
    "panels",
    "passwords",
    "layout",
    "everything",
    "newtab-settings",
    "tab-groups",
    "permissions",
    "agent-setup",
    "adblock",
    "services",
    "watches",
    "pages",
    "automations",
    "skills",
    "packs",
    "config",
)


# Pages that are a part of another: steed:layout is Style's Layout, and
# steed:everything Settings → Everything (Settings says "every Steed page is
# under Everything": typed, it was Chromium's ERR_FAILED, power review, r10).
FOLDED = {"layout": ("style", "layout"), "everything": ("settings", "everything")}


# Each page by the names people see where its address says otherwise (its
# tab's title, Settings → All pages): typed, steed:approvals opens Approvals
# (steed:tasks); it was "There is no steed:approvals page" (design, round
# 18). Lowercase, with dashes for spaces and "and" for "&".
ALIASES = {
    "agent-permissions": "access",
    "agent-activity": "activity",
    "ad-blocking": "adblock",
    "connect-an-agent": "agent-setup",
    "panel-apps": "apps",
    "every-setting": "config",
    "every-setting-by-name": "config",
    "app-connections": "connections",
    "engine-and-features": "features",
    "files": "library",
    "file-library": "library",
    "agent-files": "library",
    "memory-and-performance": "memory",
    "start-pages": "newtab-settings",
    "customize-start-pages": "newtab-settings",
    "your-pages": "pages",
    "agent-dashboards": "panels",
    "website-permissions": "permissions",
    "add-a-service": "services",
    "approvals": "tasks",
    "user-scripts": "userscripts",
}


def workspace_name(text):
    """Resolve maintained workspaces separately from authored start pages."""
    if not isinstance(text, str):
        return None
    for name in (*WORKSPACES, *ALIASES):
        if text in ("steed:" + name, "steed://" + name, "steed://" + name + "/"):
            name = ALIASES.get(name, name)
            return FOLDED.get(name, (name,))[0]
    return None


def workspace_section(text):
    """The part of a page an address opens at: "layout" for steed:layout
    (Style's Layout section), else None."""
    for name, (_, section) in FOLDED.items():
        if text in ("steed:" + name, "steed://" + name, "steed://" + name + "/"):
            return section
    return None


def profile_title(name):
    """A profile's name as people read it: Steed's own is Global; incognito's
    and the private profile's say what they are."""
    return {
        "global": "Global",
        "search": "Incognito",
        PRIVATE_NAME: "Private profile",
    }.get(name, name)


# What Global is, in the same words wherever people meet it (the profile
# button, Settings → Profile, Style, New Tab): "Global profile" went
# unexplained (round 8; both design reviews, 2026-12-02). Global is the
# profile Steed comes with, whichever profile it starts with.
GLOBAL_EXPLAINED = N_("Global is the profile Steed comes with.")
# What profiles are, where they first appear (the profile button, Settings →
# Profile): "Global" and "Global (this window)" went unexplained.
PROFILES_KEEP = N_("Each profile keeps its own sign-ins, history and tabs.")
PROFILES_EXPLAINED = PROFILES_KEEP + " " + GLOBAL_EXPLAINED


def profiles_explained():
    """PROFILES_EXPLAINED in the language Steed is shown in."""
    return tr(PROFILES_KEEP) + " " + tr(GLOBAL_EXPLAINED)


# Which profiles a setting is for, in the same words wherever it is said:
# "this profile only" or "every profile" (Settings' Colours said "this
# profile's windows" over a footer saying "every profile").
SCOPE_THIS = N_("This profile only")
SCOPE_EVERY = N_("Every profile")


def profile_named(profile):
    """A profile as a scope names it: "Global, the one Steed comes with",
    "Work", or incognito."""
    if profile == "global":
        return "Global, the one Steed comes with"
    if profile == PRIVATE_NAME:
        return "the private profile"
    return "incognito" if profile == "search" else profile_title(profile)


def look(settings):
    """The settings New Tab is drawn with: on Classic, a Background image
    section (with an image chosen) is the background, as Your image is."""
    if (
        settings["layout"] == "classic"
        and "image" in settings["modules"]
        and settings["image"]
    ):
        return {**settings, "background": "image"}
    return settings


def profile_note(profile, profiles):
    """What New Tab says about its profile, and its tooltip: nothing while
    there is only one profile to mean; "Profile: Work" once there are more."""
    if profile == "search":
        return tr("Incognito"), ""
    if profile == PRIVATE_NAME:
        return tr("Private profile"), ""
    if profiles < 2:
        return "", ""
    name = profile_title(profile)
    return (
        fill(tr("Profile: {name}"), name=name),
        fill(
            tr(
                "This window uses {profile}: its own bookmarks, history, sign-ins "
                "and New Tab. Switch with the profile button in the toolbar."
            ),
            profile=profile_named(profile),
        ),
    )


MAX_YOUR_PAGES = 30
MISSING_PAGE_CSS = (
    "body{margin:0;background:var(--bg);color:var(--ink);"
    "font:calc(16px * var(--text-scale))/1.5 system-ui,sans-serif}"
    "main{max-width:560px;margin:18vh auto;padding:0 24px}"
    "h1{font-size:calc(26px * var(--text-scale));line-height:1.25;margin:0 0 12px}p{color:var(--muted)}"
    ".button{display:inline-block;margin-top:8px;padding:9px 16px;border-radius:999px;"
    "background:var(--accent);color:var(--on-accent);text-decoration:none;"
    "font-weight:600}.button:hover{background:var(--accent-hover)}"
)


class Recently:
    """Profiles marked a moment ago. New Tab's Customize panel stays open on
    every render for a few seconds after a change, not only the next one: a
    change can render the page twice in quick succession."""

    def __init__(self, seconds=4.0):
        self.seconds = seconds
        self.marked = {}

    def add(self, profile):
        self.marked[profile] = time.monotonic()

    def discard(self, profile):
        self.marked.pop(profile, None)

    def __contains__(self, profile):
        when = self.marked.get(profile)
        return when is not None and time.monotonic() - when < self.seconds


# Your pages start out looking like Steed's (light and dark); their own
# styles override this.
YOUR_PAGE_BASE = (
    "body{margin:0;background:var(--bg);color:var(--ink);"
    "font:16px/1.5 system-ui,sans-serif}a{color:var(--accent)}"
)
YOUR_PAGE_NAME = re.compile(r"[a-z][a-z0-9-]{0,31}")
# Names Steed's own pages (and their helpers) keep; steed:extensions is
# Manage Extensions.
RESERVED_NAMES = frozenset({"newtab", "welcome", "action", "extensions", *WORKSPACES})


def clean_page_name(value):
    """A name for your own steed:<name> page, or ValueError."""
    name = str(value or "").strip().lower().removeprefix("steed:").strip("/")
    if not YOUR_PAGE_NAME.fullmatch(name) or name.startswith("app-"):
        raise ValueError(
            "Name it with lowercase letters, digits and dashes, starting with a "
            "letter (up to 32), e.g. dashboard."
        )
    if name in RESERVED_NAMES:
        raise ValueError(
            f"steed:{name} is one of Steed's own pages; choose another name."
        )
    return name


def clean_allowed(value):
    from browser.agents.access.access_levels import PAGE_CAPABILITIES

    items = value if isinstance(value, list) else []
    return sorted({c for c in items if c in PAGE_CAPABILITIES})


def clean_your_page(item):
    """A stored page of yours, or ValueError."""
    if not isinstance(item, dict):
        raise ValueError("Invalid page")
    title = " ".join(str(item.get("title", "")).split())[:80]
    return {
        "name": clean_page_name(item.get("name")),
        "title": title or str(item.get("name", "")),
        "html": clean_html(item.get("html", "")),
    }


def your_page_name(url):
    """The name of your own page for steed://<name>/, or None."""
    if (
        url.scheme() == "steed"
        and YOUR_PAGE_NAME.fullmatch(url.host() or "")
        and url.host() not in RESERVED_NAMES
        and not url.host().startswith("app-")
        and url.path() in ("", "/")
        and not url.userInfo()
        and url.port() == -1
    ):
        return url.host()
    return None


CUSTOM_EXAMPLE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>My New Tab</title>
<style>body { font: 18px system-ui; max-width: 680px; margin: 15vh auto;
padding: 24px; background: #f5f4f0; color: #24332f; }
input, button { font: inherit; padding: 12px; border-radius: 8px; }
input { width: 65%; } </style></head><body><h1>My space.</h1>
<form action="https://duckduckgo.com/" method="get">
<label for="q">Search</label><p><input id="q" name="q" autofocus>
<button>Go</button></p></form></body></html>"""


def register_scheme():
    """Register before QApplication; host syntax keeps distinct page origins.
    Custom start pages call their own steed://newtab/api/… with fetch()."""
    webengine.register_scheme(b"steed")


register_scheme()


def internal_url(text):
    aliases = {
        NEW_TAB: "steed://newtab/",
        WELCOME: "steed://welcome/",
        "steed::newtab": "steed://newtab/",
        "steed::welcome": "steed://welcome/",
    }
    aliases.update({"steed:" + name: "steed://" + name + "/" for name in WORKSPACES})
    aliases.update(
        {"steed:" + name: "steed://" + page + "/" for name, page in ALIASES.items()}
    )
    if text in aliases:
        return QUrl(aliases[text])
    # steed:welcome#tour: the same page, at a place in it.
    base, mark, fragment = (
        text.partition("#") if isinstance(text, str) else ("", "", "")
    )
    if mark and base in aliases and re.fullmatch(r"[\w-]{1,40}", fragment):
        url = QUrl(aliases[base])
        url.setFragment(fragment)
        return url
    # The same, written out (steed://welcome/#agent), as tabs save it.
    if mark and re.fullmatch(r"[\w-]{1,40}", fragment):
        bare = internal_url(base) if base.startswith("steed://") else None
        if bare is not None and not bare.hasFragment():
            bare.setFragment(fragment)
            return bare
    if isinstance(text, str) and text.startswith("steed:") and "//" not in text:
        # steed:<name> for a page of yours.
        name = text.removeprefix("steed:").split("#")[0]
        if YOUR_PAGE_NAME.fullmatch(name) and name not in RESERVED_NAMES:
            return QUrl("steed://" + text.removeprefix("steed:"))
    url = QUrl(text)
    return (
        url
        if page_name(url) is not None
        or workspace_name(url.toString())
        or your_page_name(url) is not None
        else None
    )


MAX_APPS = 12
APP_HOST = re.compile(r"app-([a-f0-9]{12})")


def app_id(url):
    """The panel app id for steed://app-<id>/, or None."""
    match = APP_HOST.fullmatch(url.host()) if url.scheme() == "steed" else None
    if (
        match
        and url.path() in ("", "/")
        and not url.userInfo()
        and url.port() == -1
        and not url.hasQuery()
        and not url.hasFragment()
    ):
        return match.group(1)
    return None


def clean_app(item):
    """A stored panel app, or ValueError."""
    if not isinstance(item, dict):
        raise ValueError("Invalid app")
    identity, name = item.get("id"), " ".join(str(item.get("name", "")).split())
    if not isinstance(identity, str) or not re.fullmatch(r"[a-f0-9]{12}", identity):
        raise ValueError("Invalid app")
    if not 1 <= len(name) <= 60 or not name.isprintable():
        raise ValueError("Give the app a name of 1 to 60 characters.")
    return {"id": identity, "name": name, "html": clean_html(item.get("html", ""))}


def action_page(url):
    """The start page a link was clicked on. Welcome moves between its steps
    with #look, #bring and #agent, so the #fragment does not matter here."""
    return page_name(url.adjusted(QUrl.UrlFormattingOption.RemoveFragment))


def page_name(url):
    if (
        url.scheme() == "steed"
        and url.host() in ("newtab", "welcome")
        and url.path() in ("", "/")
        and not url.userInfo()
        and url.port() == -1
        and not url.hasQuery()
        and not url.hasFragment()
    ):
        return url.host()
    return None


def display_url(url):
    bare = QUrl(url)
    bare.setFragment(None)  # The Welcome tour's steps are #fragments.
    name = page_name(bare) or your_page_name(url)
    if name is None:
        return url.toString()
    fragment = (
        "#" + url.fragment()
        if url.hasFragment() and name not in ("newtab", "welcome")
        else ""
    )
    return "steed:" + name + fragment


def web_url(text):
    if not isinstance(text, str) or len(text) > 4096:
        raise ValueError("Use a web address of at most 4096 characters")
    url = QUrl(text.strip())
    if (
        not url.isValid()
        or url.scheme() not in ("https", "http")
        or not url.host()
        or url.userInfo()
    ):
        raise ValueError("Use an HTTP or HTTPS address without embedded credentials")
    return url.toString()


def clean_settings(value):
    if not isinstance(value, dict):
        raise ValueError("Invalid new-tab settings")
    modules = value.get("modules", DEFAULT_SETTINGS["modules"])
    if (
        not isinstance(modules, list)
        or len(modules) > len(MODULES)
        or any(m not in MODULES for m in modules)
        or len(set(modules)) != len(modules)
    ):
        raise ValueError("Choose each supported section at most once")
    image = value.get("image", "")
    if not isinstance(image, str) or len(image) > (MAX_IMAGE_BYTES * 4 // 3 + 100):
        raise ValueError("Choose an image of at most 2 MB after resizing")
    if image and not re.fullmatch(r"data:image/png;base64,[A-Za-z0-9+/]+=*", image):
        raise ValueError("Choose a local image using the image picker")
    feed = value.get("feed", "")
    feed = web_url(feed) if feed else ""
    minimal = value.get("minimal", False)
    if type(minimal) is not bool:
        raise ValueError("Choose an explicit minimal-page preference")
    from browser.newtab.newtab_photo import PERIODS

    layout = value.get("layout", DEFAULT_SETTINGS["layout"])
    background = value.get("background", DEFAULT_SETTINGS["background"])
    color = value.get("color", "")
    every = value.get("photo_every", DEFAULT_SETTINGS["photo_every"])
    match_theme = value.get("match_theme", True)
    if type(match_theme) is not bool:
        raise ValueError("Choose whether the browser matches the background")
    from browser.newtab.newtab_photo import SOURCES, STYLES

    source = value.get("photo_source", "online")
    folder = value.get("photo_folder", "")
    style = value.get("photo_style", "color")
    if source not in SOURCES or style not in STYLES:
        raise ValueError("Choose where photos come from and how they look")
    if (
        not isinstance(folder, str)
        or len(folder) > 4096
        or "\x00" in folder
        or (folder and not Path(folder).is_absolute())
    ):
        raise ValueError("Choose a folder of photos")
    gear_in_menu = value.get("gear_in_menu", False)
    if type(gear_in_menu) is not bool:
        raise ValueError("Choose where New Tab's settings button goes")
    errands = value.get("errands", True)
    if type(errands) is not bool:
        raise ValueError("Choose whether New Tab shows errands")
    top_sites = value.get("top_sites", True)
    if type(top_sites) is not bool:
        raise ValueError("Choose whether New Tab shows your top sites")
    top_sites_offered = value.get("top_sites_offered", False)
    if type(top_sites_offered) is not bool:
        raise ValueError("Choose whether New Tab has offered your top sites")
    search_hint = value.get("search_hint", True)
    if type(search_hint) is not bool:
        raise ValueError("Choose whether New Tab's search box shows its hint")
    hero = value.get("hero", "name")
    if hero not in HEROES:
        raise ValueError("Choose Steed's name, the time, a greeting or your words")
    hero_text = clean_hero_text(value.get("hero_text", ""))
    hidden_sites = value.get("hidden_sites", [])
    if (
        not isinstance(hidden_sites, list)
        or len(hidden_sites) > MAX_HIDDEN_SITES
        or not all(isinstance(site, str) and site_host(site) for site in hidden_sites)
    ):
        raise ValueError("Choose the sites to leave out of top sites")
    pinned_sites = value.get("pinned_sites", [])
    if (
        not isinstance(pinned_sites, list)
        or len(pinned_sites) > MAX_PINNED_SITES
        or not all(
            isinstance(pin, list)
            and len(pin) == 2
            and all(isinstance(part, str) for part in pin)
            and site_host(pin[0])
            for pin in pinned_sites
        )
    ):
        raise ValueError("Choose the sites to pin to New Tab")
    pinned = {}
    for site, address in pinned_sites:
        pinned.setdefault(site_host(site), web_url(address))
    if layout not in LAYOUTS or background not in BACKGROUNDS or every not in PERIODS:
        raise ValueError("Choose a layout, background and photo schedule Steed offers")
    if not isinstance(color, str) or (
        color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color)
    ):
        raise ValueError("Choose a colour like #336699")
    return {
        "modules": list(modules),
        "image": image,
        "feed": feed,
        "minimal": minimal,
        "layout": layout,
        "background": background,
        "color": color.lower(),
        "photo_every": every,
        "match_theme": match_theme,
        "gear_in_menu": gear_in_menu,
        "errands": errands,
        "top_sites": top_sites,
        "top_sites_offered": top_sites_offered,
        "hidden_sites": list(dict.fromkeys(site_host(site) for site in hidden_sites)),
        "pinned_sites": [[site, address] for site, address in pinned.items()],
        "search_hint": search_hint,
        "hero": hero,
        "hero_text": hero_text,
        "photo_source": source,
        "photo_folder": folder,
        "photo_style": style,
    }


def clean_hero_text(value):
    """Your words above New Tab's search box: one line of plain text."""
    if not isinstance(value, str) or re.search(r"[\x00-\x1f\x7f]", value):
        raise ValueError("Write your words as one line of plain text")
    value = " ".join(value.split())
    if len(value) > MAX_HERO_TEXT:
        raise ValueError(f"Keep your words to {MAX_HERO_TEXT} characters")
    return value


def image_data(path):
    """Decode a bounded local image and copy a resized PNG, never a file URL."""
    from PyQt6.QtCore import QSize, Qt
    from PyQt6.QtGui import QImageReader

    path = Path(path)
    if not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Choose an image file of at most 8 MB")
    reader = QImageReader(str(path))
    size = reader.size()
    if size.isEmpty() or size.width() * size.height() > 32_000_000:
        raise ValueError("Choose an image of at most 32 megapixels")
    reader.setAutoTransform(True)
    if size.width() > 1600 or size.height() > 900:
        reader.setScaledSize(
            size.scaled(QSize(1600, 900), Qt.AspectRatioMode.KeepAspectRatio)
        )
    image = reader.read()
    if image.isNull():
        raise ValueError("This image could not be opened")
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG") or buffer.size() > MAX_IMAGE_BYTES:
        raise ValueError("Choose a smaller image")
    return "data:image/png;base64," + base64.b64encode(bytes(buffer.data())).decode(
        "ascii"
    )


class StartPages(QObject):
    changed = pyqtSignal(str)
    news_changed = pyqtSignal(str)
    # A top site's icon became known: profile, site, PNG data URL.
    site_icon_found = pyqtSignal(str, str, str)

    def __init__(self, registry):
        super().__init__(registry)
        self.registry = registry
        self._states = {}
        from browser.newtab.news_feed import NewsFeeds

        self.news = NewsFeeds(self)
        self.news.changed.connect(self.news_changed.emit)
        from browser.newtab.newtab_photo import NewTabPhotos

        self.photos = NewTabPhotos(registry.config.config_dir / "newtab", self)
        # Profiles whose customize panel stays open on the next render.
        self.keep_open = Recently()
        self.keep_more = Recently()  # …with More options open too.
        # Where New Tab pages sit in the window, and its size (x, y, width,
        # height): with glass the picture fills the window (render_simple).
        self.canvas = None
        # Profiles that asked for a new photo now (their new tabs show it).
        self.photo_wanted = set()
        self._image_tints = {}
        # Sites' icons for top sites' tiles, by profile (PNG data URLs), as
        # tabs showed them; kept beside start_page.json. (Asking the engine's
        # own icon store, requestIconForPageURL, ends Steed: Qt 6.11.)
        self.site_icons = {}
        self._icons_to_save = set()
        self._icons_timer = None
        self._icon_history = {}  # How many pages history had, by profile.

    def icons(self, profile):
        """The site icons known for a profile's top sites: {site: data URL}."""
        if profile not in self.site_icons:
            path = self.path(profile)
            raw = load_json(path.with_name("site_icons.json"), {}) if path else {}
            self.site_icons[profile] = {
                site: data
                for site, data in (raw.items() if isinstance(raw, dict) else ())
                if isinstance(site, str)
                and site == site_host(site)
                and isinstance(data, str)
                and data.startswith("data:image/png;base64,")
                and len(data) <= MAX_ICON_BYTES
            }
            if path is not None:
                # Sites left out of history (cleared) lose their icons too.
                history = self.registry.get_history(profile)
                history.changed.connect(lambda: self._prune_icons(profile))
                self._prune_icons(profile)
        return self.site_icons[profile]

    def _prune_icons(self, profile):
        """Forget the icons of sites no longer in history (cleared), once
        pages were removed from it."""
        entries = self.registry.get_history(profile).entries()
        before = self._icon_history.get(profile)
        self._icon_history[profile] = len(entries)
        icons = self.site_icons.get(profile)
        if not icons or (before is not None and len(entries) >= before):
            return  # Only pages added since: nothing to forget.
        visited = {site_host(entry.url) for entry in entries}
        gone = [site for site in icons if site not in visited]
        for site in gone:
            del icons[site]
        if gone:
            self._icons_to_save.add(profile)
            self.save_icons()

    def remember_icon(self, profile, url, data):
        """A page of a site showed this icon (a PNG data URL)."""
        site = site_host(url) if isinstance(url, str) else ""
        if (
            is_private(profile)
            or self.path(profile) is None
            or not site
            or not isinstance(data, str)
            or not data.startswith("data:image/png;base64,")
            or len(data) > MAX_ICON_BYTES
        ):
            return
        icons = self.icons(profile)
        if icons.get(site) == data:
            return
        icons.pop(site, None)
        icons[site] = data
        while len(icons) > MAX_SITE_ICONS:
            icons.pop(next(iter(icons)))
        self._icons_to_save.add(profile)
        if self._icons_timer is None:
            from PyQt6.QtCore import QTimer

            self._icons_timer = QTimer(self)
            self._icons_timer.setSingleShot(True)
            self._icons_timer.setInterval(2000)
            self._icons_timer.timeout.connect(self.save_icons)
        self._icons_timer.start()
        self.site_icon_found.emit(profile, site, data)

    def save_icons(self):
        """Write the site icons that changed (a few seconds after, at most
        once per burst of page loads)."""
        for profile in list(self._icons_to_save):
            self._icons_to_save.discard(profile)
            path = self.path(profile)
            if path is not None and path.parent.exists():
                try:
                    save_json(path.with_name("site_icons.json"), self.icons(profile))
                except OSError:
                    pass

    def path(self, profile):
        if is_private(profile):
            return None  # Kept in memory only.
        directory = (
            self.registry.config.config_dir / "global_profile"
            if profile == "global"
            else self.registry.config.profiles_dir / profile
        )
        return directory / "start_page.json"

    def profile_key(self, profile, *, create=False):
        if profile == "global":
            return self.registry._permission_identity(
                self.registry.config.config_dir / "global_profile", create=create
            )
        if is_private(profile):
            raise ValueError("Choose a normal display profile")
        return self.registry.approval_profile_key("existing:" + profile, create=create)

    def state(self, profile):
        require_owner_thread(self)
        if profile not in self._states:
            path = self.path(profile)
            raw = load_json(path, {}) if path is not None else {}
            raw = raw if isinstance(raw, dict) else {}
            defaults = (
                PRIVATE_SETTINGS
                if profile == PRIVATE_NAME
                else INCOGNITO_SETTINGS
                if is_private(profile)
                else DEFAULT_SETTINGS
            )
            try:
                settings = clean_settings(raw.get("settings", defaults))
            except ValueError:
                settings = deepcopy(defaults)
            bookmarks, seen = [], set()
            items = raw.get("bookmarks", [])
            for item in items[:MAX_BOOKMARKS] if isinstance(items, list) else []:
                try:
                    url = web_url(item["url"])
                    title = bookmark_name(" ".join(item["title"].split())[:200])
                    identity = item["id"]
                    if (
                        not title
                        or not isinstance(identity, str)
                        or not re.fullmatch(r"[a-f0-9]{32}", identity)
                        or identity in seen
                    ):
                        continue
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                try:
                    folder = bookmark_name(item.get("folder", ""), optional=True)
                except ValueError:
                    folder = ""
                bookmarks.append(
                    {"id": identity, "url": url, "title": title, "folder": folder}
                )
                seen.add(identity)
            html = raw.get("html", "")
            try:
                html = clean_html(html)
            except ValueError:
                html = ""
            welcome_html = raw.get("welcome_html", "")
            try:
                welcome_html = clean_html(welcome_html)
            except ValueError:
                welcome_html = ""
            apps = []
            for item in (
                raw.get("apps", [])[:MAX_APPS]
                if isinstance(raw.get("apps"), list)
                else []
            ):
                try:
                    app = clean_app(item)
                except ValueError:
                    continue
                if all(other["id"] != app["id"] for other in apps):
                    apps.append(app)
            yours = []
            for item in (
                raw.get("pages", [])[:MAX_YOUR_PAGES]
                if isinstance(raw.get("pages"), list)
                else []
            ):
                try:
                    page = clean_your_page(item)
                except ValueError:
                    continue
                # What you allowed this page (Steed's own record of it; a page's
                # content, as packs and agents see it, never carries this).
                page["allowed"] = clean_allowed(item.get("allowed"))
                if all(other["name"] != page["name"] for other in yours):
                    yours.append(page)
            self._states[profile] = {
                "version": 1,
                "settings": settings,
                "bookmarks": bookmarks,
                "html": html,
                "welcome_html": welcome_html,
                "apps": apps,
                "pages": yours,
            }
        return deepcopy(self._states[profile])

    def _commit(self, profile, state):
        path = self.path(profile)
        if path is not None:
            save_json(path, state)
        self._states[profile] = deepcopy(state)
        self.changed.emit(profile)

    def configure(
        self, profile, settings, html=None, *, page="newtab", welcome_html=None
    ):
        state = self.state(profile)
        before = state["settings"]
        state["settings"] = clean_settings(settings)
        if "top_sites_offered" not in settings:
            state["settings"]["top_sites_offered"] = before.get(
                "top_sites_offered", False
            )
        if state["settings"]["top_sites"] != before.get("top_sites"):
            # Turned on or off: your choice, so New Tab never asks.
            state["settings"]["top_sites_offered"] = True
        if html is not None:
            if page not in ("newtab", "welcome"):
                raise ValueError("Choose New Tab or Welcome")
            state["html" if page == "newtab" else "welcome_html"] = clean_html(html)
        if welcome_html is not None:
            state["welcome_html"] = clean_html(welcome_html)
        self.news.forget(profile)
        self._commit(profile, state)

    def save_app(self, profile, name, html, identity=None):
        """Add a panel app, or replace one by id; returns its id."""
        if is_private(profile):
            raise ValueError(
                "Incognito and private profile windows have no panel apps."
            )
        state = self.state(profile)
        apps = state["apps"]
        if identity is None:
            if len(apps) >= MAX_APPS:
                raise ValueError(f"Keep at most {MAX_APPS} panel apps.")
            identity = uuid4().hex[:12]
            apps.append(clean_app({"id": identity, "name": name, "html": html}))
        else:
            index = next((i for i, a in enumerate(apps) if a["id"] == identity), None)
            if index is None:
                raise ValueError("That app no longer exists.")
            apps[index] = clean_app({"id": identity, "name": name, "html": html})
        self._commit(profile, state)
        return identity

    def remove_app(self, profile, identity):
        state = self.state(profile)
        state["apps"] = [a for a in state["apps"] if a["id"] != identity]
        self._commit(profile, state)

    def app(self, profile, identity):
        return next(
            (a for a in self.state(profile).get("apps", []) if a["id"] == identity),
            None,
        )

    def your_pages(self, profile):
        """Your own steed:<name> pages: [{name, title, html}]."""
        return [dict(p) for p in self.state(profile).get("pages", [])]

    def your_page(self, profile, name):
        return next(
            (
                dict(p)
                for p in self.state(profile).get("pages", [])
                if p["name"] == name
            ),
            None,
        )

    def save_your_page(self, profile, name, title, html, *, replacing=None):
        """Add a page of yours, or replace one (by its old name); its name."""
        if is_private(profile):
            raise ValueError(
                "Incognito and private profile windows have no pages of their own."
            )
        page = clean_your_page({"name": name, "title": title, "html": html})
        state = self.state(profile)
        # Editing a page keeps what you allowed it; a new name starts with none.
        old = next((p for p in state["pages"] if p["name"] == replacing), None)
        page["allowed"] = (
            list(old.get("allowed", [])) if old and old["name"] == page["name"] else []
        )
        pages = [p for p in state["pages"] if p["name"] != replacing]
        if page["name"] in ALIASES and page["name"] != replacing:
            # A page of yours by one of these names would never open (one
            # kept from before stays, though).
            raise ValueError(
                f"steed:{page['name']} is one of Steed's own pages; choose another name."
            )
        if any(p["name"] == page["name"] for p in pages):
            raise ValueError(
                f"steed:{page['name']} exists already; choose another name."
            )
        if len(pages) >= MAX_YOUR_PAGES:
            raise ValueError(f"Keep at most {MAX_YOUR_PAGES} pages.")
        index = next(
            (i for i, p in enumerate(state["pages"]) if p["name"] == replacing),
            len(pages),
        )
        pages.insert(index, page)
        state["pages"] = pages
        self._commit(profile, state)
        return page["name"]

    def page_allowed(self, profile, name):
        """Capabilities you allowed this page of yours (Steed's page API)."""
        page = self.your_page(profile, name)
        return set(page.get("allowed", [])) if page else set()

    def allow_page(self, profile, name, capability):
        state = self.state(profile)
        for page in state["pages"]:
            if page["name"] == name:
                page["allowed"] = clean_allowed([*page.get("allowed", []), capability])
                self._commit(profile, state)
                return True
        return False

    def disallow_page(self, profile, name):
        """Take back everything you allowed this page."""
        state = self.state(profile)
        for page in state["pages"]:
            if page["name"] == name and page.get("allowed"):
                page["allowed"] = []
                self._commit(profile, state)
                return True
        return False

    def remove_your_page(self, profile, name):
        state = self.state(profile)
        state["pages"] = [p for p in state["pages"] if p["name"] != name]
        self._commit(profile, state)

    def render_yours(self, profile, name):
        page = self.your_page(profile, name)
        if page is None:
            raise ValueError("Unknown page")
        styles = self.registry.page_style
        root_css = ROOT_CSS.read_text(encoding="utf-8") + styles.css(profile)
        return (
            '<!doctype html><html data-theme="'
            + ("dark" if styles.dark(profile) else "light")
            + '"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;; script-src &apos;unsafe-inline&apos;; connect-src &apos;self&apos;; img-src data: blob: https:; form-action http: https:; base-uri &apos;none&apos;; object-src &apos;none&apos;">'
            + "<title>"
            + escape(page["title"])
            + "</title><style>"
            + root_css
            + YOUR_PAGE_BASE
            + "</style></head>"
            + page["html"]
        ).encode()

    def render_missing(self, profile, name):
        """Steed's own page for a steed:name that isn't one (a page of yours
        since removed, a mistyped name), in Steed's colours, light or dark,
        pointing to Settings → All pages, where every Steed page is listed:
        not Chromium's white "This site can't be reached" (power review,
        round 10)."""
        styles = self.registry.page_style
        root_css = ROOT_CSS.read_text(encoding="utf-8") + styles.css(profile)
        return (
            f'<!doctype html><html {html_attributes()} data-theme="'
            + ("dark" if styles.dark(profile) else "light")
            + '"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;; base-uri &apos;none&apos;; object-src &apos;none&apos;; form-action &apos;none&apos;">'
            + "<title>No such page</title><style>"
            + root_css
            + MISSING_PAGE_CSS
            + "</style></head><body><main><h1>There is no steed:"
            + escape(name)
            + " page</h1><p>Steed's own pages are all listed in Settings, under"
            + " All pages, and the pages you made under Your pages.</p><p>"
            + '<a class="button" href="steed://everything/">Open Settings → '
            + "All pages</a></p></main></body></html>"
        ).encode()

    def render_app(self, profile, identity):
        app = self.app(profile, identity)
        if app is None:
            raise ValueError("Unknown app")
        styles = self.registry.page_style
        root_css = ROOT_CSS.read_text(encoding="utf-8") + styles.css(profile)
        return (
            '<!doctype html><html data-theme="'
            + ("dark" if styles.dark(profile) else "light")
            + '"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;; script-src &apos;unsafe-inline&apos;; connect-src &apos;self&apos;; img-src data: blob:; form-action http: https:; base-uri &apos;none&apos;; object-src &apos;none&apos;">'
            + "<style>"
            + root_css
            + "</style></head>"
            + app["html"]
        ).encode()

    def add_bookmark(self, profile, url, title, *, folder=None):
        state = self.state(profile)
        url, title = web_url(url), bookmark_name(title)
        folder = bookmark_name(folder, optional=True) if folder is not None else None
        existing = next((b for b in state["bookmarks"] if b["url"] == url), None)
        if existing:
            existing["title"] = title
            if folder is not None:
                existing["folder"] = folder
        else:
            if len(state["bookmarks"]) >= MAX_BOOKMARKS:
                raise ValueError("Remove a bookmark before adding more (limit 2,000)")
            state["bookmarks"].append(
                {"id": uuid4().hex, "url": url, "title": title, "folder": folder or ""}
            )
        self._commit(profile, state)

    def update_bookmark(self, profile, identity, url, title, folder):
        state = self.state(profile)
        url, title = web_url(url), bookmark_name(title)
        folder = bookmark_name(folder, optional=True)
        existing = next((b for b in state["bookmarks"] if b["id"] == identity), None)
        if existing is None:
            raise ValueError("This bookmark no longer exists")
        if any(b["url"] == url and b["id"] != identity for b in state["bookmarks"]):
            raise ValueError(
                "That address is already bookmarked; edit its existing entry"
            )
        existing.update(url=url, title=title, folder=folder)
        self._commit(profile, state)

    def replace_bookmarks(self, profile, bookmarks):
        """Used by sync: the whole list, keeping ids and order by address."""
        state = self.state(profile)
        wanted = {}
        for item in bookmarks:
            try:
                url = web_url(item["url"])
                title = bookmark_name(" ".join(str(item["title"]).split())[:200])
                folder = bookmark_name(item.get("folder", ""), optional=True)
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if title:
                wanted.setdefault(url, {"url": url, "title": title, "folder": folder})
        kept = [
            {**bookmark, **wanted.pop(bookmark["url"])}
            for bookmark in state["bookmarks"]
            if bookmark["url"] in wanted
        ]
        kept += [{"id": uuid4().hex, **item} for item in wanted.values()]
        state["bookmarks"] = kept[:MAX_BOOKMARKS]
        self._commit(profile, state)

    def set_bookmarks(self, profile, bookmarks):
        """The whole list in this order, ids kept: extensions' changes
        (browser/extensions/extension_data). Refuses what Steed would not keep."""
        state = self.state(profile)
        kept, ids, urls = [], set(), set()
        for item in bookmarks:
            identity = item.get("id") if isinstance(item, dict) else None
            if (
                not isinstance(identity, str)
                or not re.fullmatch(r"[a-f0-9]{32}", identity)
                or identity in ids
            ):
                raise ValueError("Invalid bookmark id")
            url = web_url(item.get("url"))
            if url in urls:
                raise ValueError("That address is already bookmarked")
            title = bookmark_name(" ".join(str(item.get("title") or url).split())[:200])
            folder = bookmark_name(item.get("folder") or "", optional=True)
            kept.append({"id": identity, "url": url, "title": title, "folder": folder})
            ids.add(identity)
            urls.add(url)
        if len(kept) > MAX_BOOKMARKS:
            raise ValueError(
                f"Remove a bookmark before adding more (limit {MAX_BOOKMARKS:,})"
            )
        state["bookmarks"] = kept
        self._commit(profile, state)

    def import_bookmarks(self, profile, content):
        entries, skipped = parse_bookmarks(content, web_url)
        result = self.import_entries(profile, entries)
        return {**result, "skipped": result["skipped"] + skipped}

    def import_entries(self, profile, entries):
        """Add {url, title, folder} bookmarks; existing addresses are skipped."""
        skipped = 0
        valid = []
        for entry in entries:
            try:
                url = web_url(entry["url"])
                title = bookmark_name(
                    " ".join(str(entry.get("title") or url).split())[:200]
                )
                folder = bookmark_name(
                    " ".join(str(entry.get("folder") or "").split())[:200],
                    optional=True,
                )
            except (ValueError, KeyError, TypeError):
                skipped += 1
                continue
            valid.append({"url": url, "title": title, "folder": folder or ""})
        entries = valid
        state = self.state(profile)
        seen = {b["url"] for b in state["bookmarks"]}
        added, duplicates = 0, 0
        for entry in entries:
            if entry["url"] in seen:
                duplicates += 1
                continue
            if len(state["bookmarks"]) >= MAX_BOOKMARKS:
                raise ValueError("Import would exceed the 2,000-bookmark profile limit")
            state["bookmarks"].append(dict(entry, id=uuid4().hex))
            seen.add(entry["url"])
            added += 1
        if added:
            self._commit(profile, state)
        return {"added": added, "duplicates": duplicates, "skipped": skipped}

    def export_bookmarks(self, profile):
        return export_bookmarks(self.state(profile)["bookmarks"])

    def remove_bookmark(self, profile, identity):
        state = self.state(profile)
        state["bookmarks"] = [b for b in state["bookmarks"] if b["id"] != identity]
        self._commit(profile, state)

    def forget(self, profile):
        self._states.pop(profile, None)
        self.news.forget(profile)

    def render(self, profile, name, engine=None):
        """engine: the engine profile the page is for (an incognito window's
        sections are its own closed tabs and history)."""
        state = self.state(profile)
        styles = self.registry.page_style
        root_css = ROOT_CSS.read_text(encoding="utf-8") + styles.css(profile)
        custom_html = state["html" if name == "newtab" else "welcome_html"]
        if custom_html:
            # A first policy cannot be loosened by policies in user-authored HTML.
            return (
                '<!doctype html><html data-theme="'
                + ("dark" if styles.dark(profile) else "light")
                + '"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;; script-src &apos;unsafe-inline&apos;; connect-src &apos;self&apos;; img-src data: blob:; form-action http: https:; base-uri &apos;none&apos;; object-src &apos;none&apos;">'
                + "<style>"
                + root_css
                + "</style></head>"
                + custom_html
            ).encode()
        private = is_private(profile)
        profile_label, profile_help = profile_note(
            profile, len(self.registry.profile_names())
        )
        if name == "welcome" and profile == "global":
            profile_label = ""  # A new person has one profile; no need to name it.
        if name == "newtab":
            # Classic is the same page with your sections under the search
            # box: one look for both layouts.
            classic = state["settings"]["layout"] == "classic"
            return self.render_simple(
                profile,
                state["settings"],
                # Your own CSS comes after the photo's colours (live_parts).
                ROOT_CSS.read_text(encoding="utf-8") + styles.css(profile, own=False),
                sections=self.sections(profile, state, engine) if classic else None,
            )
        from browser.look import personality
        from browser.newtab.welcome_questions import answers

        dark = styles.dark(profile)
        look = styles.get(profile)
        colors = {**styles.base_palette(profile, dark), **styles.own_colors(profile)}
        body = welcome_steps(
            state["settings"]["background"],
            look["glass"],
            installed_assistants(),
            answers(self.registry.config),
            agents=agent_features(self.registry.config),
            look=personality.named(look.get("personality") or {}),
            looks=welcome_look_styles(colors, dark),
        )
        css = (paths.ASSETS / "start_page.css").read_text(encoding="utf-8")
        css += root_css + PAGES_CSS + ONBOARD_CSS
        theme = "dark" if styles.dark(profile) else "light"
        private_note = (
            " · " + tr("Until Steed quits; nothing is saved")
            if profile == PRIVATE_NAME
            else " · " + tr("Temporary; nothing is saved")
            if private
            else ""
        )
        if private:
            profile_help = ""  # Said in full beside it.
        template = Template(
            (paths.ASSETS / "start_page.html").read_text(encoding="utf-8")
        )
        from browser.look.lumen import contrast, level

        return (
            template.substitute(
                theme=theme,
                effects=level(self.registry.config),
                contrast=contrast(self.registry.config),
                title=escape(tr("Welcome to Steed")),
                css=css,
                body=body,
                # The ☰ menu is the toolbar's, one for every page.
                menu="",
                profile=escape(profile_label + private_note),
                profile_help=escape(profile_help),
                body_class="onboarding",
            )
            # In the language Steed is shown in, and its direction.
            .replace('<html lang="en"', f"<html {html_attributes()}", 1)
            .encode()
        )

    def sections(self, profile, state, engine=None):
        """Classic New Tab's sections, in your order, as cards."""
        cards = []
        for module in state["settings"]["modules"]:
            if module == "bookmarks":
                cards.append(
                    section(
                        tr_html("Bookmarks"),
                        [(b["title"], b["url"]) for b in state["bookmarks"][:24]],
                        tr("Save a page with Ctrl+D."),
                        card_button("bookmark", tr_attr("Add a bookmark"), "add")
                        + card_button(
                            "bookmarks", tr_attr("Manage all bookmarks"), "more"
                        ),
                    )
                )
            elif module == "recent":
                entries = self.registry.closed_tabs_of(profile, engine).entries(
                    profile
                )[:10]
                cards.append(
                    section(
                        tr_html("Recently closed"),
                        [
                            (
                                c.state.title or c.state.url,
                                "steed://action/reopen?"
                                + urlencode({"id": c.state.tab_id}),
                            )
                            for c in entries
                        ],
                        tr("Tabs you close will appear here during this session."),
                    )
                )
            elif module == "history":
                entries = self.registry.get_history(profile, engine).entries()[:10]
                cards.append(
                    section(
                        tr_html("Recent visits"),
                        [(e.title, e.url) for e in entries],
                        tr("Your recent visits will appear here."),
                    )
                )
            elif module == "news":
                cards.append(self.news_section(profile))
            # "search" is the box under the name; "image", the background.
        return "".join(cards)

    def render_simple(self, profile, settings, root_css, sections=None):
        """The name, an empty search box, and a background: a photo that
        changes now and then, a colour, or your own image. sections: Classic's
        cards, under the search box."""
        styles = self.registry.page_style
        dark = styles.dark(profile)
        agents = agent_features(self.registry.config)
        private = is_private(profile)
        glass = styles.get(profile)["glass"]
        classic = sections is not None
        from browser.look.lumen import contrast, level

        css = (
            SIMPLE_CSS
            + root_css
            # Steed's shared choice controls (the panel's segmented ones).
            + CONTROLS_CSS.read_text(encoding="utf-8")
            + (GLASS_CSS if glass else "")
            + LUMEN_CSS
            + (SECTIONS_CSS if classic else "")
        )
        label, help_text = profile_note(profile, len(self.registry.profile_names()))
        note = (
            f'<p class="profile-note" title="{escape(help_text)}">{escape(label)}</p>'
            if label and not private
            else ""
        )
        live, credit, scrim = self.live_parts(profile, settings)
        panel = customize_panel(
            settings,
            open_=profile in self.keep_open,
            glass=glass,
            photo=self.photos.current(),
            more_open=profile in self.keep_more,
        )
        return (
            Template(SIMPLE_PAGE)
            .substitute(
                panel=panel,
                note=note,
                main="simple with-sections" if classic else "simple",
                wordmark="" if classic and settings["minimal"] else hero_html(settings),
                search=""
                if classic and "search" not in settings["modules"]
                # The box says what it is for (More options can hide that);
                # incognito's always does.
                else Template(SEARCH_FORM).substitute(
                    placeholder=' placeholder="'
                    + tr_attr("Search or enter a web address")
                    + '"'
                    if private or settings["search_hint"]
                    else "",
                    label=tr_html("Search or enter a web address"),
                ),
                sections=f'<div class="sections">{sections}</div>' if sections else "",
                theme="dark" if dark else "light",
                title=tr_html("New tab"),
                effects=level(self.registry.config),
                contrast=contrast(self.registry.config),
                css=css,
                live=live,
                scrim=" ".join(
                    name for name, on in (("scrim", scrim), ("glass", glass)) if on
                ),
                svg=REFRACT_SVG if glass else "",
                # Incognito says what it means under the search box (it has
                # no errands: agents are not available there).
                errands=incognito_note(profile)
                if private
                else errand_links(settings, private, agents and self.assistant_ready())
                + self._top_sites(profile, settings, private),
                credit=credit,
            )
            # In the language Steed is shown in, and its direction.
            .replace('<html lang="en"', f"<html {html_attributes()}", 1)
            .encode()
        )

    def _top_sites(self, profile, settings, private):
        """New Tab's top sites, with the icons known; off and never offered
        (saved before they were on by default), the offer to show them."""
        if not private and not settings.get("top_sites"):
            return "" if settings.get("top_sites_offered") else top_sites_offer()
        if private:
            return ""
        entries = self.registry.get_history(profile).entries()
        return top_sites_row(settings, entries, private, self.icons(profile))

    def live_parts(self, profile, settings=None):
        """What changes on an open New Tab without reloading it: the picture,
        its credit, and the colours taken from it. (css, credit HTML, scrim)"""
        settings = look(settings or self.state(profile)["settings"])
        styles = self.registry.page_style
        dark = styles.dark(profile)
        glass = styles.get(profile)["glass"]
        css, credit, scrim = self._background(settings, dark)
        if glass and self.canvas and settings["background"] != "color":
            # The picture fills the whole window: the bars show their part of
            # it (frosted), so the page shows it from where it sits.
            x, y, width, height = (int(value) for value in self.canvas)
            css += (
                f"body::before {{ left: -{x}px; top: -{y}px; width: {width}px;"
                f" height: {height}px; right: auto; bottom: auto; }}"
            )
        tint = self.theme_tint(profile)
        if tint:  # The page's highlights match the browser's.
            from browser.look.chrome_style import tint_colors

            toolbar, accent = tint_colors(tint, dark)
            # Browser colours the user fixed in Style win here too.
            chosen = styles.get(profile)["chrome"]
            toolbar = chosen.get("toolbar", toolbar)
            accent = chosen.get("accent", accent)
            # After the theme's own palette, so they win; your own CSS,
            # after them, still has the last word.
            from browser.look.contrast import text_on

            css += f":root {{ --accent: {accent}; --on-accent: {text_on(accent)}; }}"
            if dark:  # The search box and panel in the browser's colour too.
                css += (
                    f":root {{ --surface: {toolbar};"
                    f" --border: {accent}66;"
                    f" --soft: color-mix(in srgb, {accent} 28%, {toolbar}); }}"
                )
        from browser.look.page_style import with_own_css

        return css + with_own_css(styles.get(profile)["css"]), credit, scrim

    def assistant_ready(self) -> bool:
        """An assistant is set up: a model, a coding agent installed here, an
        ACP agent or a chatbot website (without starting the agent service)."""
        from browser.agents.providers.agent_once import helper_choices

        config = self.registry.config
        return bool(
            helper_choices(config)
            or config.get("acp_agents")
            or config.get("website_chats")
        )

    def theme_tint(self, profile) -> str | None:
        """The colour the browser takes from this profile's new tab background
        (a photo or your own image), or None."""
        try:
            settings = look(self.state(profile)["settings"])
        except (ValueError, OSError):
            return None
        if not settings["match_theme"]:
            return None
        from PyQt6.QtGui import QImage

        from browser.newtab.newtab_photo import theme_color

        if settings["background"] == "photo":
            photo = self.photos.current()
            if photo is None:
                return None
            return photo["color"] or theme_color(QImage(str(photo["path"])))
        if settings["background"] == "image" and settings["image"]:
            return self._image_tint(settings["image"])
        return None

    def background_image(self, profile):
        """(key, QImage) of the picture behind this profile's new tab (the
        photo or your own image) when the browser follows it, or None."""
        try:
            settings = look(self.state(profile)["settings"])
        except (ValueError, OSError):
            return None
        if not settings["match_theme"]:
            return None
        from PyQt6.QtGui import QImage

        if settings["background"] == "photo":
            photo = self.photos.current()
            if photo is None:
                return None
            image = QImage(str(photo["path"]))
            key = f"photo:{photo['fetched']}"
        elif settings["background"] == "image" and settings["image"]:
            import base64
            import hashlib

            data = base64.b64decode(settings["image"].split(",", 1)[1])
            image, key = QImage.fromData(data), hashlib.sha1(data).hexdigest()
        else:
            return None
        return None if image.isNull() else (key, image)

    def set_from_page(self, profile, params):
        """A choice made in the new tab's customize panel (checked here)."""
        from browser.newtab.newtab_photo import PERIODS, SOURCES, STYLES

        allowed = {
            "background": BACKGROUNDS,
            "layout": LAYOUTS,
            "photo_every": tuple(PERIODS),
            "match_theme": ("1", "0"),
            "gear_in_menu": ("1", "0"),
            "errands": ("1", "0"),
            "top_sites": ("1", "0"),
            "search_hint": ("1", "0"),
            "hero": HEROES,
            "photo_source": SOURCES,
            "photo_style": STYLES,
        }
        changes = {}
        for key, value in params:
            if key == "color" and (
                not value or re.fullmatch(r"#[0-9a-fA-F]{6}", value)
            ):
                changes["color"] = value
            elif key in allowed and value in allowed[key]:
                changes[key] = value == "1" if key in BOOLEAN_CHOICES else value
            elif key == "hero_text":  # The panel's own words.
                changes[key] = clean_hero_text(value)
            else:
                raise ValueError("Not a choice the panel offers")
        if not changes:
            raise ValueError("Nothing chosen")
        current = self.state(profile)["settings"]
        if changes.get("photo_source") == "folder" and not current["photo_folder"]:
            raise ValueError("Choose a folder of photos first")
        settings = {**self.state(profile)["settings"], **changes}
        self.keep_open.add(profile)
        if set(changes) & MORE_OPTIONS:
            self.keep_more.add(profile)
        self.configure(profile, settings)
        if changes.get("background") == "photo":
            # Chosen (on Welcome, say): the photo is on its way before the
            # first New Tab asks for it.
            self.refresh_photo(settings)

    def answer_top_sites_offer(self, profile, show):
        """New Tab's offer answered: top sites on (show) or left off, and
        never offered again."""
        settings = self.state(profile)["settings"]
        self.configure(
            profile,
            {**settings, "top_sites": bool(show) or settings["top_sites"]}
            | {"top_sites_offered": True},
        )

    def hide_site(self, profile, site):
        """Leave a site out of New Tab's top sites (its history stays), pinned
        or not."""
        site = site_host(site) if isinstance(site, str) else ""
        if not site:
            raise ValueError("Not a site")
        settings = self.state(profile)["settings"]
        hidden = [s for s in settings["hidden_sites"] if s != site] + [site]
        pinned = [p for p in settings.get("pinned_sites", []) if p[0] != site]
        self.configure(
            profile,
            {
                **settings,
                "hidden_sites": hidden[-MAX_HIDDEN_SITES:],
                "pinned_sites": pinned,
            },
        )

    def pin_site(self, profile, site, address):
        """Keep a site's tile on New Tab, after those pinned before it and
        ahead of the most visited (everyday review, r11: tiles were only
        recent history, with no way to keep one)."""
        site = site_host(site) if isinstance(site, str) else ""
        if not site:
            raise ValueError("Not a site")
        address = web_url(address)
        settings = self.state(profile)["settings"]
        pinned = [p for p in settings.get("pinned_sites", []) if p[0] != site]
        if len(pinned) >= MAX_PINNED_SITES:
            raise ValueError(f"New Tab keeps at most {MAX_PINNED_SITES} pinned sites")
        hidden = [s for s in settings["hidden_sites"] if s != site]
        self.configure(
            profile,
            {
                **settings,
                "pinned_sites": [*pinned, [site, address]],
                "hidden_sites": hidden,
            },
        )

    def unpin_site(self, profile, site):
        """A pinned site goes back to taking its place by your visits."""
        site = site_host(site) if isinstance(site, str) else ""
        settings = self.state(profile)["settings"]
        pinned = [p for p in settings.get("pinned_sites", []) if p[0] != site]
        self.configure(profile, {**settings, "pinned_sites": pinned})

    def _background(self, settings, dark):
        """(CSS, photo credit HTML, whether light text needs a scrim)."""
        import base64

        choice = settings["background"]
        if choice == "image" and settings["image"]:
            return (
                f'body {{ --newtab-image: url("{settings["image"]}");'
                f"{self._underneath(image=settings['image'])} }}",
                "",
                True,
            )
        if choice == "photo":
            self.refresh_photo(settings)
            photo = self.photos.current()
            if photo is not None:
                try:
                    data = base64.b64encode(photo["path"].read_bytes()).decode("ascii")
                except OSError:
                    data = ""
                if data:
                    author = escape(photo["author"] or "Unsplash")
                    credit = (
                        ""  # Your own photos need no credit.
                        if photo["source"] != "online"
                        else f'<a class="credit" href="{escape(photo["page"])}">'
                        f"Photo: {author} · {escape(photo.get('provider') or 'Unsplash')}</a>"
                        if photo["page"]
                        else f'<span class="credit">Photo: {author}</span>'
                    )
                    return (
                        f'body {{ --newtab-image: url("data:image/jpeg;base64,{data}");'
                        f"{self._underneath(photo=photo)} }}",
                        credit,
                        True,
                    )
            # Until a photo arrives (or offline): the Photo choice's own
            # look, never Colour's pale wash, which read as the wrong choice.
            return (PHOTO_PLACEHOLDER, "", True)
        color = settings["color"]
        if color:
            return (f"body {{ --newtab-color: {color}; }}", "", _is_dark(color))
        return (FALLBACK_GRADIENT_DARK if dark else FALLBACK_GRADIENT, "", False)

    def _underneath(self, photo=None, image=None):
        """ " --newtab-color: #…;": the picture's own colour, shown until the
        picture has drawn (it was the page's grey, a flash before every New
        Tab); "" when unknown."""
        from PyQt6.QtGui import QImage

        from browser.newtab.newtab_photo import theme_color

        tone = None
        if photo is not None:
            tone = photo.get("color") or theme_color(QImage(str(photo["path"])))
        elif image:
            tone = self._image_tint(image)
        if not isinstance(tone, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", tone):
            return ""
        return f" --newtab-color: {tone};"

    def _image_tint(self, image):
        """Your own image's colour (theme_color), kept for the last image."""
        if image not in self._image_tints:
            import base64

            from PyQt6.QtGui import QImage

            from browser.newtab.newtab_photo import theme_color

            data = base64.b64decode(image.split(",", 1)[1])
            self._image_tints = {image: theme_color(QImage.fromData(data))}
        return self._image_tints[image]

    def refresh_photo(self, settings, now=False):
        """A new photo when one is due, from the source these settings choose."""
        self.photos.refresh(
            settings["photo_every"],
            now=now,
            source=settings["photo_source"],
            folder=settings["photo_folder"],
            style=settings["photo_style"],
        )

    def news_section(self, profile):
        feed = self.state(profile)["settings"]["feed"]
        items, status = self.news.snapshot(profile, feed)
        return section(
            tr_html("News"),
            items,
            status,
            card_button("refresh-news", tr_attr("Refresh the news"), "refresh"),
            identifier="news",
        )


SWATCHES = (
    "#1f3a5f", "#2f5d50", "#5b3a6b", "#7a2e2e", "#8a6d1f",
    "#dfe8f5", "#e6f2e8", "#f4e6ef", "#f6ead8", "#ececec",
)  # fmt: skip


# Choices kept under "More options" (it stays open after one of them).
MORE_OPTIONS = {
    "photo_source",
    "photo_style",
    "photo_every",
    "match_theme",
    "layout",
    "gear_in_menu",
    "errands",
    "search_hint",
}
# The panel's on/off choices ("1" or "0").
BOOLEAN_CHOICES = ("match_theme", "gear_in_menu", "errands", "top_sites", "search_hint")


# The ways to bring an assistant, as in Agents → Add an Assistant.
ASSISTANT_CARDS = (
    ("local", N_("On this computer"), N_("A local model: private, free, offline.")),
    ("key", N_("With your API key"), N_("OpenAI, Anthropic, Gemini, OpenRouter…")),
    (
        "coding",
        N_("A coding agent"),
        N_("Codex, Claude Code or another on this computer."),
    ),
    (
        "website",
        N_("A chatbot website"),
        N_("ChatGPT, Claude or Gemini in the sidebar."),
    ),
    ("cloud", N_("A cloud agent"), N_("claude.ai or ChatGPT through a private link.")),
)


# Coding agents Welcome can connect at once, by the names it finds them by.
READY_AGENTS = {"Codex": "codex", "Claude Code": "claude"}


def assistant_cards(ready=()):
    """Links into each setup; ready names what is already on this computer,
    each first as a card that connects it at once (a chat in the sidebar,
    and Welcome done)."""
    connect = "".join(
        f'<a class="answer connect" href="steed://action/welcome-agent?name={key}">'
        + welcome_art("agent.connect")
        + f'<span class="answer-label">{escape(fill(tr("Connect {name}"), name=name))}'
        "</span>"
        f'<span class="answer-caption">{escape(tr("On this computer, ready now"))}'
        "</span></a>"
        for name, key in READY_AGENTS.items()
        if name in ready
    )
    cards = "".join(
        f'<a class="assistant" href="steed://action/assistant?kind={kind}">'
        f"<strong>{escape(tr(title))}</strong><span>{escape(tr(text))}</span></a>"
        for kind, title, text in ASSISTANT_CARDS
    )
    if not connect:
        return f'<div class="assistants">{cards}</div>'
    return (
        f'<div class="answers two ready">{connect}</div>'
        f'<p class="also">{escape(tr("Or another way:"))}</p>'
        f'<div class="assistants">{cards}</div>'
    )


def installed_assistants():
    import shutil

    return [
        name
        for name, program in (("Codex", "codex"), ("Claude Code", "claude"))
        if shutil.which(program)
    ]


# Welcome's four dots: where you are of the look, a few questions, your
# things and your agent. Each screen belongs to one (data-dot).
WELCOME_DOTS = (
    ("look", N_("Look")),
    ("you", N_("You")),
    ("bring", N_("Your things")),
    ("agent", N_("Agent")),
)
# Line pictures for Welcome's choices (24 px boxes, drawn in the accent).
WELCOME_ART = {
    "ai.daily": "M10 4l1.6 4.4L16 10l-4.4 1.6L10 16l-1.6-4.4L4 10l4.4-1.6z"
    "M18 3v4M16 5h4M18 15v4M16 17h4",
    "ai.sometimes": "M10 4l1.6 4.4L16 10l-4.4 1.6L10 16l-1.6-4.4L4 10l4.4-1.6zM18 15v4M16 17h4",
    "ai.rarely": "M12 7l1.2 3.3 3.3 1.2-3.3 1.2L12 16l-1.2-3.3-3.3-1.2 3.3-1.2z",
    "ai.never": "M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v11a2.5 2.5 0 0 1-2.5 2.5"
    "h-11A2.5 2.5 0 0 1 4 17.5zM4 9h16M7 6.5h.01M9.5 6.5h.01",
    "weight.full": "M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5",
    "weight.balanced": "M12 4l9 5-9 5-9-5zM3 14l9 5 9-5",
    "weight.light": "M20 4C13 4 9 9 9 15v5M9 15c3.5 0 6.5-1.5 8.5-4M9 11c2.5 0 4.5-.8 6-2M4 20l5-5",
    "notify.desktop": "M3 5h18v11H3zM8 20h8M12 16v4M16 8.5h2",
    "notify.steed": "M3 5h18v14H3zM12.5 12.5h6v4h-6z",
    "notify.needs_me": "M6 16v-5a6 6 0 0 1 12 0v5l2 2H4zM10 20.5a2 2 0 0 0 4 0M12 8v3.5M12 13.5h.01",
    "notify.off": "M6 16v-5a6 6 0 0 1 9.5-4.9M18 11v5l2 2H8M10 20.5a2 2 0 0 0 4 0M3 3l18 18",
    "ads.lists": "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM8.5 12l2.5 2.5 4.5-5",
    "ads.starter": "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM12 3v18",
    "ads.off": "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM4 4l16 16",
    "bring.browser": "M3 5h18v14H3zM3 9h18M12 11.5v5M9.5 14l2.5 2.5 2.5-2.5",
    "bring.file": "M6 3h8l4 4v14H6zM14 3v4h4M10 11v6l2-1.5 2 1.5v-6z",
    "agent.connect": "M9 7V3M15 7V3M7 7h10v4a5 5 0 0 1-10 0zM12 16v5",
}


def welcome_art(name):
    """One of Welcome's line pictures, as inline SVG."""
    return (
        '<svg class="art" viewBox="0 0 24 24" aria-hidden="true">'
        f'<path d="{WELCOME_ART[name]}"/></svg>'
    )


# Welcome's looks: Steed's own and Style's four personalities
# (browser/look/personality.py), each with what it does in a few words.
WELCOME_LOOKS = (
    ("own", N_("Steed's own"), N_("Balanced, as Steed comes")),
    ("calm", N_("Calm"), N_("Softer colour, slower motion, more room")),
    ("bold", N_("Bold"), N_("Vivid accent, crisp lines, quick")),
    ("minimal", N_("Minimal"), N_("Quiet and compact")),
    ("rich", N_("Rich"), N_("Vivid and airy, deep glass")),
)
# What every look's card sets, so each draws in its own (not the page's).
LOOK_DEFAULTS = {
    "--radius-control": "10px",
    "--radius-card": "14px",
    "--line-strong": "var(--border)",
}


def welcome_look_styles(colors=None, dark=False):
    """Each look's tokens as an inline style, so its card shows it."""
    from browser.look import personality

    styles = {}
    for name, _, _ in WELCOME_LOOKS:
        axes = personality.MIDDLE if name == "own" else personality.PRESETS[name]
        found = {**LOOK_DEFAULTS, **personality.declarations(*axes, colors, dark)}
        if colors and colors.get("accent") and "--accent" not in found:
            found["--accent"] = colors["accent"]
        styles[name] = "; ".join(f"{key}: {value}" for key, value in found.items())
    return styles


def welcome_preview(background, glass):
    """A small browser drawn in the page's own tokens, beside the look's
    choices: a choice shows the page again in it (and the window takes it
    on), so this changes with it. Its tabs take turns."""
    page = "colour" if background == "color" else "photo"
    return (
        f'<div class="preview{" glass" if glass else ""} {page}" aria-hidden="true">'
        '<div class="mini"><div class="mini-chrome">'
        '<span class="mini-tabs"><i></i><i></i><i></i></span><span class="mini-plus"></span>'
        '</div><div class="mini-bar"><span class="mini-address"></span></div>'
        '<div class="mini-page"><span class="mini-mark">Steed<b>.</b></span>'
        '<span class="mini-search"></span><span class="mini-chips"><i></i><i></i><i></i>'
        "</span></div></div></div>"
    )


def welcome_looks(chosen, styles=None):
    """The look screen's choices: each look a card drawn in its own tokens,
    the chosen one marked; chosen: "own", a preset, or "" (your own mix)."""
    styles = styles or welcome_look_styles()
    return "".join(
        f'<a class="answer look{" on" if name == chosen else ""}"'
        f' aria-pressed="{str(name == chosen).lower()}"'
        f' href="steed://action/welcome-look?personality={name}">'
        f'<span class="look-art" style="{escape(styles[name])}"><i></i><i></i><i></i></span>'
        f'<span class="look-text"><span class="answer-label">{escape(tr(label))}</span>'
        f'<span class="answer-caption">{escape(tr(caption))}</span></span></a>'
        for name, label, caption in WELCOME_LOOKS
    )


def welcome_screens():
    """Welcome's question screens' ids, in order: #you, then one each."""
    from browser.newtab.welcome_questions import QUESTIONS

    return ["you"] + [f"you-{key}" for key, _, _ in QUESTIONS[1:]]


def welcome_questions(given):
    """Welcome's quick questions, one screen each (design reviews: one
    large choice per screen): every answer a card with a picture and what it
    sets in a few words; the whole of what it sets under them once chosen."""
    from html import escape

    from browser.newtab.welcome_questions import CAPTIONS, EFFECTS, QUESTIONS

    screens = welcome_screens()
    parts = []
    for index, (key, question, choices) in enumerate(QUESTIONS):
        chosen = given.get(key)
        options = "".join(
            f'<a class="answer{" on" if value == chosen else ""}"'
            f' aria-pressed="{str(value == chosen).lower()}"'
            f' href="steed://action/welcome-answer?q={key}&amp;a={value}">'
            + welcome_art(f"{key}.{value}")
            + f'<span class="answer-label">{escape(tr(label))}</span>'
            f'<span class="answer-caption">{escape(tr(CAPTIONS[key][value]))}</span></a>'
            for value, label in choices
        )
        back = "#look-new-tab" if index == 0 else "#" + screens[index - 1]
        on = "#" + screens[index + 1] if index + 1 < len(screens) else "#bring"
        # Always there (empty until answered), so answering never moves
        # anything below it.
        said = f'<p class="sets">{escape(tr(EFFECTS[key][chosen][4])) if chosen else ""}</p>'
        parts.append(
            f'<section id="{screens[index]}" class="step question" data-dot="2"'
            f' aria-labelledby="q-{key}">'
            f'<p class="eyebrow">{escape(asked(index + 1, len(QUESTIONS)))}</p>'
            f'<h1 id="q-{key}">{escape(tr(question))}</h1>'
            f'<div class="answers" role="group" aria-labelledby="q-{key}">'
            f"{options}</div>{said}"
            f'<div class="actions"><a class="back" href="{back}">{BACK()}</a>'
            f'<a class="button" href="{on}">{escape(tr("Next"))}</a></div></section>'
        )
    return "".join(parts)


def asked(number, total):
    """Welcome's question screens' line above each question."""
    return fill(
        tr("Question {number} of {total} · answer any, or none"),
        number=number,
        total=total,
    )


def BACK():  # noqa: N802 (a word, as the constants around it)
    """Welcome's Back link (a step back in Welcome, not a page back)."""
    return tr_html("Back", "welcome")


def welcome_steps(
    background, glass, ready=(), given=None, agents=True, look="own", looks=None
):
    """Getting started, one large choice per screen, under four dots: the
    look (a personality, then New Tab's background, beside a live preview), a
    few questions (one each), your things from another browser, your agent
    (or, with agent features off, how to bring them back). look: the chosen
    personality ("own", a preset, "" for your own mix); looks: each one's
    tokens (welcome_look_styles). No script:
    the address's #fragment picks the screen (and survives the page being
    shown again); Steed's own script world slides them (WELCOME_SLIDES).
    Its words are in the language Steed is shown in (tr())."""

    def tile(label, href, kind, on):
        state = " on" if on else ""
        chosen = f'<span class="chosen">{tr_html("Chosen")}</span>' if on else ""
        return (
            f'<a class="tile {kind}{state}" aria-pressed="{str(bool(on)).lower()}"'
            f' href="{href}"><span class="tile-art"></span>'
            f'<span class="tile-label">{escape(label)}{chosen}</span></a>'
        )

    dots = "".join(
        f'<li><a class="pip" href="#{place}" title="{escape(name)}">'
        '<span class="sr-only">'
        + escape(
            fill(
                tr("{name}, step {number} of {total}"),
                name=name,
                number=number,
                total=len(WELCOME_DOTS),
            )
        )
        + "</span></a></li>"
        for number, (place, name) in enumerate(
            (
                (
                    place,
                    tr("Agent (optional)") if place == "agent" and agents else tr(name),
                )
                for place, name in WELCOME_DOTS
            ),
            1,
        )
    )
    style = '<a href="steed://style/">' + tr_html("Style") + "</a>"
    return (
        '<div class="onboard">'
        # First in the page (and beside the dots on every screen): the way
        # past all of it, with Steed's defaults (all three reviewers missed a
        # small "Skip the tour" in the corner).
        '<div class="onboard-top">'
        f'<ol class="progress" aria-label="{tr_html("Getting started")}">'
        + dots
        + "</ol>"
        '<a class="skip" href="steed://action/start" title="'
        + tr_attr(
            "Start browsing now with Steed's defaults. Welcome stays in "
            "Settings → All pages."
        )
        + '">'
        + tr_html("I'll explore myself")
        + "</a></div>"
        '<section id="look" class="step look" data-dot="1">'
        f"<h1>{tr_html('Welcome to Steed.')}</h1>"
        f"<p>{tr_html('Choose a personality; Steed takes it on as you choose.')}</p>"
        '<div class="split"><div><div class="looks" role="group"'
        f' aria-label="{tr_html("Personality")}">'
        + welcome_looks(look, looks)
        + "</div>"
        # Bring your own: every value one by one, in Style.
        + '<p class="byo">'
        + (tr_html("Yours: a mix of your own.") + " " if look == "" else "")
        + fill(tr_html("Every part of it is yours to change in {style}."), style=style)
        + "</p>"
        "</div>" + welcome_preview(background, glass) + "</div>"
        '<div class="actions"><a class="button" href="#look-new-tab">'
        f"{tr_html('Next')}</a></div>"
        "</section>"
        '<section id="look-new-tab" class="step look" data-dot="1">'
        f"<h1>{tr_html('Your New Tab.')}</h1>"
        f"<p>{tr_html('A photo that changes now and then, or a calm colour.')}</p>"
        '<div class="split"><div><div class="tiles">'
        + tile(
            tr("Photo"),
            "steed://action/newtab-set?background=photo",
            "photo",
            background == "photo",
        )
        + tile(
            tr("Colour"),
            "steed://action/newtab-set?background=color",
            "colour",
            background == "color",
        )
        + "</div>"
        # Glass is on or off with either background, so it is a switch.
        + f'<a class="switch{" on" if glass else ""}" role="switch"'
        f' aria-checked="{str(bool(glass)).lower()}"'
        f' href="steed://action/newtab-set?glass={"0" if glass else "1"}">'
        f'<span class="switch-text"><strong>{tr_html("Liquid glass")}</strong>'
        f"<span>{tr_html('See-through bars and panels over the page')}</span></span>"
        '<span class="track"><span class="knob"></span></span>'
        f'<span class="state">{tr_html("On") if glass else tr_html("Off")}</span></a></div>'
        + welcome_preview(background, glass)
        + "</div>"
        f'<div class="actions"><a class="back" href="#look">{BACK()}</a>'
        f'<a class="button" href="#you">{tr_html("Next")}</a></div></section>'
        + welcome_questions(given or {})
        + '<section id="bring" class="step" data-dot="3">'
        f"<h1>{tr_html('Bring your things.')}</h1>"
        "<p>"
        + tr_html("Bookmarks and history from another browser, or a file you exported.")
        + "</p>"
        '<div class="answers two">'
        '<a class="answer" href="steed://action/import">'
        + welcome_art("bring.browser")
        + f'<span class="answer-label">{tr_html("Import from a browser…")}</span>'
        '<span class="answer-caption">'
        + tr_html("Chrome, Firefox and others on this computer")
        + "</span></a>"
        '<a class="answer" href="steed://action/import-file">'
        + welcome_art("bring.file")
        + f'<span class="answer-label">{tr_html("Import a bookmarks file…")}</span>'
        '<span class="answer-caption">'
        + tr_html("Exported from any browser; passwords come from a file too")
        + "</span></a></div>"
        # The agent step is skipped on its own: browsing starts here.
        f'<div class="actions"><a class="back" href="#{welcome_screens()[-1]}">'
        f"{BACK()}</a>"
        '<a class="button secondary" href="steed://action/start">'
        f"{tr_html('Start browsing')}</a>"
        + (
            '<a class="button" href="#agent">'
            f"{tr_html('Next: an assistant (optional)')}</a>"
            if agents
            else f'<a class="button" href="#agent">{tr_html("Next")}</a>'
        )
        + "</div></section>"
        + (
            agent_step() + assistant_cards(ready) + agent_actions() + agent_tour()
            if agents
            else plain_step()
        )
        + "</div>"
    )


def agent_step():
    """Welcome's last step's start: an assistant, or none."""
    return (
        '<section id="agent" class="step" data-dot="4">'
        "<h1>" + tr_html("Bring an assistant, or don't.") + "</h1>"
        "<p>"
        + tr_html("Steed works fully without one, and it asks you before it acts.")
        + "</p>"
        # The whole of what asks first, one click away (one sentence a step).
        f'<details class="more"><summary>{tr_html("What asks first?")}</summary>'
        "<p>"
        + tr_html(
            "At first it asks before it uses your own tabs or sign-ins, presses "
            "a button or sends a form; reading public websites in its own window, "
            "signed in nowhere, doesn't ask. How much it asks first is yours to "
            "choose in "
            "Settings → Agents. Codex and Claude Code can also search the web "
            "with their own tools, outside Steed (Agent permissions turns that "
            "off)."
        )
        + "</p></details>"
    )


def agent_actions():
    """Skipping it is a choice you can see (design review): Set up later
    starts browsing; the Agents menu and the agent panel's Add an assistant
    wait."""
    return (
        f'<div class="actions"><a class="back" href="#bring">{BACK()}</a>'
        '<a class="button secondary" href="#tour">'
        f"{tr_html('What can it do?')}</a>"
        '<a class="button later" href="steed://action/start" title="'
        + tr_attr("Start browsing; the Agents menu connects one whenever you like.")
        + f'">{tr_html("Set up later")}</a></div></section>'
    )


def plain_step():
    """Agent features off (Never, a plain browser): the way back, not
    assistants."""
    return (
        '<section id="agent" class="step" data-dot="4">'
        f"<h1>{tr_html('A plain browser.')}</h1>"
        "<p>"
        + tr_html(
            "Settings → Agents → Agent features brings agents back whenever you like."
        )
        + "</p>"
        f'<div class="actions"><a class="back" href="#bring">{BACK()}</a>'
        '<a class="button" href="steed://action/start">'
        f"{tr_html('Start browsing')}</a>"
        "</div></section>"
    )


# Steed's own script world (the page runs none) slides Welcome's screens:
# forward from the right, back from the left. A screen shown again (an
# answer reloads the page) doesn't move.
WELCOME_SLIDES = """(() => {
  if (window.steedWelcomeSlides) return true;
  window.steedWelcomeSlides = true;
  const order = [...document.querySelectorAll('.onboard .step')].map(step => step.id);
  const place = hash => Math.max(0, order.indexOf(decodeURIComponent(hash).replace(/^#/, '')));
  const toward = (from, to) => {
    document.documentElement.dataset.slide = place(to) < place(from) ? 'back' : 'next';
  };
  // A link (Next, Back, a dot): said before the screen changes.
  let clicked = null;
  document.addEventListener('click', event => {
    const link = event.target.closest && event.target.closest('a[href^="#"]');
    if (link && link.hash !== location.hash) { clicked = link.hash; toward(location.hash, link.hash); }
  }, true);
  // The browser's Back and Forward: said as it changes.
  addEventListener('hashchange', event => {
    if (clicked !== location.hash) toward(new URL(event.oldURL).hash, location.hash);
    clicked = null;
  });
  return true;
})()"""

# Welcome → What can it do? (also Agents → What Can My Assistant Do?): the
# few things worth knowing, each where you find it, in short sentences
# (round 9, ai: "long, packed paragraphs"); the rest is in the Agents menu
# and Settings → Agents.
TOUR = (
    (
        N_("Ask about any page"),
        N_(
            "Right-click → Ask agent ▸ About this page, or type @ in the address "
            "bar: the page in front of you goes with your question."
        ),
    ),
    (
        N_("Hand it errands"),
        N_(
            "Errands are jobs you hand it in one click, like Watch a price. "
            "Right-click → Ask agent ▸ fills in forms and pulls out facts. New "
            "Tab suggests a few too: if you don't see them, turn them on in its "
            "Customize → More options → Suggestions."
        ),
    ),
    (
        N_("It asks you first"),
        N_(
            "A popup asks before it uses your own tabs or sign-ins, presses a "
            "button or sends a form. Reading public websites in its own window "
            "doesn't ask. How much agents ask first (Settings → Agents) changes "
            "that, from Always ask to YOLO (nothing asks). Codex and Claude Code "
            "also search the web with their own tools, outside Steed."
        ),
    ),
    (
        N_("Keep an eye on things"),
        N_(
            "Right-click → Ask agent ▸ Watch this page: it tells you when the page "
            "changes the way you care about."
        ),
    ),
    (
        N_("See what it did"),
        N_(
            "Agents → Agent activity: each day's sites, steps and permissions, and "
            "the cost its app reported."
        ),
    ),
)


def agent_tour():
    """Welcome → What can it do?: TOUR, then the way out (the last step)."""
    return (
        '<section id="tour" class="step" data-dot="4">'
        "<h1>" + tr_html("What your assistant can do.") + "</h1>"
        "<p>"
        + tr_html("Five things worth knowing; the rest waits in the Agents menu.")
        + "</p>"
        '<dl class="tour">'
        + "".join(
            f"<dt>{tr_html(title)}</dt><dd>{tr_html(text)}</dd>" for title, text in TOUR
        )
        + "</dl>"
        # The last step: the way out is here, not a page back.
        + f'<div class="actions"><a class="back" href="#agent">{BACK()}</a>'
        '<a class="button" href="steed://action/start">'
        + tr_html("Start browsing")
        + "</a></div></section>"
    )


# A click elsewhere or Escape closes them, as a popup closes. Steed runs this
# in its own script world once New Tab has loaded (the page has no script).
LIGHT_DISMISS = """(() => {
  if (window.steedLightDismiss) return true;
  window.steedLightDismiss = true;
  const close = inside => {
    for (const menu of document.querySelectorAll(
        "details.customize[open]"))
      if (!inside || !menu.contains(inside)) menu.open = false;
  };
  document.addEventListener("click", event => close(event.target), true);
  document.addEventListener("keydown", event => {
    if (event.key === "Escape") close(null);
    // A segmented control's arrows move along it, Space chooses (as Steed's
    // pages' own controls do).
    const radio = event.target.closest && event.target.closest(
      ".steed-segmented > a[role=radio]");
    if (!radio) return;
    const all = [...radio.parentElement.children];
    const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key];
    if (step) {
      event.preventDefault();
      all[(all.indexOf(radio) + step + all.length) % all.length].focus();
    } else if (event.key === " ") {
      event.preventDefault();
      radio.click();
    }
  });
  // The clock (or greeting) above the search box keeps up with the time,
  // as hero_html writes it.
  const hero = document.querySelector(".wordmark[data-hero]");
  if (hero) {
    const twelve = hero.dataset.hour12 === "1";
    const say = () => {
      const now = new Date(), hour = now.getHours();
      if (hero.dataset.hero === "clock") {
        const minutes = String(now.getMinutes()).padStart(2, "0");
        // "{time} AM" in the language Steed is shown in (hero_html).
        hero.textContent = twelve
          ? (hour < 12 ? hero.dataset.am : hero.dataset.pm)
              .replace("{time}", `${hour % 12 || 12}:${minutes}`)
          : `${String(hour).padStart(2, "0")}:${minutes}`;
      } else {
        // In the language Steed is shown in (hero_html's data-morning…).
        hero.textContent = hour >= 5 && hour < 12 ? hero.dataset.morning
          : hour >= 12 && hour < 18 ? hero.dataset.afternoon : hero.dataset.evening;
      }
    };
    say();
    setInterval(say, 10000);
  }
  return true;
})()"""


def customize_panel(settings, open_=False, glass=False, photo=None, more_open=False):
    """New Tab's one corner button, Customize, and its panel: links to Steed
    actions (the page runs no script). Calm first: the background as three
    tiles, what goes with the one chosen, and glass; everything else under
    More options. With the button hidden (Show settings button), ☰ → Tools
    → Customize New Tab… opens the same panel in place."""
    hidden = settings.get("gear_in_menu", False)
    from urllib.parse import quote

    # Every choice is one segmented control (✓ pills, Shown/Hidden pairs and
    # stacked radios that wrapped were three looks for one thing: design
    # review, 2026-12-02): links, as the page runs no script; the chosen one
    # is checked, and the keyboard reaches the group at it (arrows move in it).
    def segmented(label, key, options, current):
        ident = f"nt-{key}"
        links = []
        for value, text, *href in options:
            on = value == current
            reach = "" if on else ' tabindex="-1"'
            address = (
                href[0]
                if href
                else f"steed://action/newtab-set?{key}={quote(value, safe='')}"
            )
            links.append(
                f'<a role="radio" aria-checked="{str(on).lower()}"{reach}'
                f' href="{address}">{tr_html(text)}</a>'
            )
        return (
            f'<div class="setting"><span class="setting-label" id="{ident}">'
            f"{tr_html(label)}</span>"
            f'<div class="steed-segmented" role="radiogroup" aria-labelledby="{ident}">'
            + "".join(links)
            + "</div></div>"
        )

    shown = (("1", N_("Shown")), ("0", N_("Hidden")))

    def tile(label, href, kind, current):
        on = " on" if current else ""
        return (
            f'<a class="tile {kind}{on}" role="button"'
            f' aria-pressed="{str(bool(current)).lower()}"'
            f' href="{href}"><span class="tile-art"></span><span>{tr_html(label)}</span></a>'
        )

    background = settings["background"]
    parts = [
        '<div class="tiles">',
        tile(
            N_("Photo"),
            "steed://action/newtab-set?background=photo",
            "photo",
            background == "photo",
        ),
        tile(
            N_("Colour"),
            "steed://action/newtab-set?background=color",
            "colour",
            background == "color",
        ),
        tile(
            N_("Your image"),
            "steed://action/newtab-image",
            "image",
            background == "image",
        ),
        "</div>",
    ]
    if background == "photo":
        parts.append(
            '<div class="choices quick">'
            '<a class="pill primary" href="steed://action/newtab-photo">'
            + tr_html("New photo")
            + "</a>"
        )
        if photo is not None:
            saved = photo["favourite"] or photo["source"] == "favourites"
            parts.append(
                '<span class="pill on">♥ ' + tr_html("Saved") + "</span>"
                if saved
                else '<a class="pill" href="steed://action/newtab-favourite">♡ '
                + tr_html("Save")
                + "</a>"
            )
            if photo["source"] == "online":
                parts.append(
                    '<a class="pill" href="steed://action/newtab-block">'
                    + tr_html("Skip this one")
                    + "</a>"
                )
        parts.append("</div>")
    if background == "color":
        parts.append('<div class="swatches">')
        parts.append(
            f'<a class="swatch theme{" on" if not settings["color"] else ""}"'
            ' href="steed://action/newtab-set?color="'
            f' title="{tr_attr("Follow the theme")}"'
            f' aria-label="{tr_attr("Follow the theme")}"></a>'
        )
        for color in SWATCHES:
            on = " on" if settings["color"] == color else ""
            parts.append(
                f'<a class="swatch{on}" style="background:{color}"'
                f' translate="no" title="{color}"'
                f' aria-label="{color}"'
                f' href="steed://action/newtab-set?color={quote(color, safe="")}"></a>'
            )
        parts.append("</div>")
    parts.append('<div class="look">')
    parts.append(
        segmented(
            N_("Liquid glass"),
            "glass",
            (("1", N_("On")), ("0", N_("Off"))),
            "1" if glass else "0",
        )
    )
    top = settings.get("top_sites", True)
    parts.append(segmented(N_("Top sites"), "top_sites", shown, "1" if top else "0"))
    hero = settings.get("hero", "name")
    parts.append(
        segmented(
            N_("Above the search box"),
            "hero",
            (
                ("name", "Steed"),
                ("clock", N_("Clock")),
                ("greeting", N_("Greeting")),
                ("words", N_("Words")),
            ),
            hero,
        )
    )
    if hero == "words":
        # Your own (none: nothing above the box).
        parts.append(
            '<form class="hero-words" action="steed://action/newtab-set" method="get">'
            '<input type="hidden" name="hero" value="words">'
            f'<input name="hero_text" value="{escape(settings.get("hero_text", ""))}"'
            f' maxlength="{MAX_HERO_TEXT}"'
            f' placeholder="{tr_attr("Your words, or none")}"'
            f' aria-label="{tr_attr("Your words above the search box")}"'
            ' autocomplete="off">'
            f'<button class="pill primary" type="submit">{tr_html("Set")}</button></form>'
        )
    parts.append("</div>")

    more = []
    if background == "photo":
        source = settings["photo_source"]
        folder = settings["photo_folder"]
        more.append(
            segmented(
                N_("Photos from"),
                "photo_source",
                (
                    ("online", N_("Online")),
                    ("mine", N_("Yours")),
                    # No folder yet: choosing one comes first.
                    ("folder", N_("Folder"))
                    if folder
                    else ("folder", N_("Folder…"), "steed://action/newtab-folder"),
                    ("favourites", N_("Saved")),
                ),
                source,
            )
        )
        more.append('<div class="choices photo-tools">')
        more.append(
            '<a class="pill" href="steed://action/newtab-add-photos">'
            + tr_html("Add photos…")
            + "</a>"
        )
        if folder:
            more.append(
                '<a class="pill" href="steed://action/newtab-folder">'
                + tr_html("Change folder…")
                + "</a>"
            )
        more.append("</div>")
        if folder and source == "folder":
            more.append(f'<p class="folder">{escape(Path(folder).name)}</p>')
        more.append(
            segmented(
                N_("Photo"),
                "photo_style",
                (("color", N_("Colour")), ("grayscale", N_("Black & white"))),
                settings["photo_style"],
            )
        )
        more.append(
            segmented(
                N_("New photo every"),
                "photo_every",
                (
                    ("new_tab", N_("Tab")),
                    ("hourly", N_("Hour")),
                    ("6h", N_("6 hours")),
                    ("daily", N_("Day")),
                ),
                settings["photo_every"],
            )
        )
    match = settings["match_theme"]
    # In the words Settings → View and Style use for the same setting.
    colours = dict(BROWSER_COLOURS)
    more.append(
        segmented(
            BROWSER_COLOURS_LABEL,
            "match_theme",
            (("1", colours["photo"]), ("0", colours["neutral"])),
            "1" if match else "0",
        )
    )
    errands = settings.get("errands", True)
    more.append(
        # "Errands under the search box" didn't say what they were (design
        # review, 2026-12-02).
        segmented(N_("Suggestions"), "errands", shown, "1" if errands else "0")
    )
    hint = settings.get("search_hint", True)
    more.append(
        segmented(
            N_("Hint in the search box"), "search_hint", shown, "1" if hint else "0"
        )
    )
    more.append(
        segmented(
            N_("Layout"),
            "layout",
            (("simple", N_("Simple")), ("classic", N_("Classic"))),
            settings["layout"],
        )
    )
    more.append(
        # Hidden, Customize is in the ☰ menu ("This button: On its own / In
        # the ☰ menu" didn't say which button: design review, 2026-12-02).
        segmented(
            N_("Show settings button"),
            "gear_in_menu",
            (("0", N_("Shown")), ("1", N_("Hidden"))),
            "1" if hidden else "0",
        )
    )
    more.append(
        '<a class="more" href="steed://action/customize">'
        + tr_html("All New Tab settings…")
        + "</a>"
    )
    parts.append(
        f'<details class="more-options"{" open" if more_open else ""}>'
        "<summary>"
        + tr_html("More options")
        + "</summary>"
        + "".join(more)
        + "</details>"
    )
    # One button (a pencil, named as you point at it): the gear and a second
    # ☰ menu of New Tab's own sat side by side (design review, 2026-12-02).
    summary = (
        f'<summary class="customize-button" title="{tr_attr("Customize New Tab")}"'
        f' aria-label="{tr_attr("Customize New Tab")}">'
        + PENCIL
        + '<span class="customize-label" aria-hidden="true">'
        + tr_html("Customize")
        + "</span></summary>"
    )
    classes = (
        "customize" + (" kept" if open_ else "") + (" hidden-button" if hidden else "")
    )
    return (
        # Kept open after a choice (the page is drawn again): it is already
        # there, so it does not arrive again.
        f'<details class="{classes}"{" open" if open_ else ""}>'
        + summary
        + '<div class="panel">'
        + "".join(parts)
        + "</div></details>"
    )


def _is_dark(color):
    red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.299 * red + 0.587 * green + 0.114 * blue < 140


FALLBACK_GRADIENT = (
    "body { --newtab-color: #eef2f8; --newtab-gradient: radial-gradient(circle at"
    " 20% 15%, #dfe9ff 0, transparent 55%), radial-gradient(circle at 85% 80%,"
    " #f3e3f7 0, transparent 50%); }"
)
# Photo's look until the first photo arrives (Welcome's Photo tile, and the
# customize panel's): dusk colours under light text, like a photo.
PHOTO_PLACEHOLDER = (
    "body { --newtab-color: #1d3557; --newtab-gradient: linear-gradient(160deg,"
    " #f3a66b, #6a4c93 60%, #1d3557); }"
)
FALLBACK_GRADIENT_DARK = (
    "body { --newtab-color: #12151c; --newtab-gradient: radial-gradient(circle at"
    " 20% 15%, #1f2d4d 0, transparent 55%), radial-gradient(circle at 85% 80%,"
    " #3a2342 0, transparent 50%); }"
)
SIMPLE_CSS = """
* { box-sizing: border-box; }
html, body { height: 100%; }
body { margin: 0; color: var(--ink); font: calc(16px * var(--text-scale))/1.5 system-ui, sans-serif; background:
  var(--newtab-gradient, none), var(--newtab-color, var(--bg)); background-size: cover;
  display: flex; flex-direction: column; isolation: isolate; }
body::before { content: ""; position: fixed; inset: 0; z-index: -2;
  background-image: var(--newtab-image, none); background-size: cover; background-position: center; }
body.scrim::after { content: ""; position: fixed; inset: 0; z-index: -1;
  background: linear-gradient(#0000004d, #00000026 40%, #00000066); }
body.scrim { color: #fff; }
/* Light mode keeps New Tab light, with dark text, as the rest of the light
   browser (it stayed dark navy beside a white sidebar: design review), and
   with a light touch: a band of soft light behind the column of words (the
   name, the search box, the sites), fading out to either side and above
   the name, so the photo shows whole around it (a pale scrim over all of
   it washed it almost white: round 14's walk). Its core, 60% white, keeps
   the text 4.5:1 over even a black photo; the corner controls and the
   photo's credit, outside it, have a backing of their own. It follows the
   column when the customize panel makes room. */
body.scrim { --band: 350px; --band-top: max(12px, calc(37vh - 140px)); --band-shift: 0px; }
body.scrim:has(main.with-sections) { --band: 410px; --band-top: 0px; }
:root:not([data-theme=dark]) body.scrim::after {
  background: color-mix(in srgb, var(--sheen) 60%, transparent);
  -webkit-mask-image:
    linear-gradient(90deg, transparent calc(50% + var(--band-shift) - var(--band) - 120px),
      #000 calc(50% + var(--band-shift) - var(--band)), #000 calc(50% + var(--band-shift) + var(--band)),
      transparent calc(50% + var(--band-shift) + var(--band) + 120px)),
    linear-gradient(transparent calc(var(--band-top) - 110px), #000 var(--band-top));
  -webkit-mask-composite: source-in; mask-composite: intersect; }
:root:not([data-theme=dark]) body.scrim { color: var(--ink); }
:root:not([data-theme=dark]) body.scrim :is(.customize-button, .profile-note, .credit) {
  background: color-mix(in srgb, var(--sheen) 78%, transparent); }
:root:not([data-theme=dark]) body.scrim .customize-button:hover { background: color-mix(in srgb, var(--sheen) 92%, transparent); }
:root:not([data-theme=dark]) body.scrim .credit { inset-inline-start: 8px; bottom: 8px; padding: 3px 9px; border-radius: var(--radius-full); opacity: 1; }
.corner { position: fixed; top: 14px; inset-inline-end: 18px; display: flex; gap: 8px; align-items: center; z-index: 5; }
/* One corner button, Customize: a pencil that says its name as you point
   at it, focus it, or open it. */
.customize-button { display: flex; align-items: center; height: 38px; padding: 0 9px; border-radius: var(--radius-full);
  color: inherit; font-size: var(--text-sm); font-weight: var(--weight-label); white-space: nowrap;
  background: color-mix(in srgb, var(--surface) 35%, transparent);
  -webkit-backdrop-filter: blur(var(--glass-blur)); backdrop-filter: blur(var(--glass-blur));
  transition: background-color var(--motion-micro) var(--ease-enter), padding var(--motion-popover) var(--ease-enter); }
.customize-button svg { flex: none; width: 20px; height: 20px; }
.customize-label { display: inline-block; max-width: 0; overflow: hidden; opacity: 0;
  transition: max-width var(--motion-popover) var(--ease-enter), opacity var(--motion-popover) var(--ease-enter),
    margin var(--motion-popover) var(--ease-enter); }
.customize-button:hover, .customize-button:focus-visible, .customize[open] > .customize-button { padding-inline-end: 14px; }
.customize-button:hover .customize-label, .customize-button:focus-visible .customize-label,
.customize[open] > .customize-button .customize-label { max-width: 120px; margin-inline-start: 7px; opacity: 1; }
.customize-button:hover { background: color-mix(in srgb, var(--surface) 70%, transparent); }
.customize-button:focus-visible { outline: var(--focus-ring); outline-offset: var(--focus-offset); }
/* Shown or not (Show settings button), the panel is there for ☰ → Tools →
   Customize New Tab… to open. */
.customize.hidden-button > .customize-button { display: none; }
/* The name, search box and errands sit at the same height whatever comes
   below them, as in Chrome (centred, two rows of top sites lifted them, so
   a click by position missed in another window: power review, round 9). */
main.simple { margin: 0 auto; width: min(640px, 100% - 48px); text-align: center;
  padding: max(32px, calc(37vh - 110px)) 0 48px; }
.wordmark { font-size: clamp(56px, 9vw, 88px); font-weight: 750; letter-spacing: -3px; margin: 0 0 22px;
  line-height: 1; }
body.scrim .wordmark { text-shadow: 0 2px 24px #0006; }
:root:not([data-theme=dark]) body.scrim .wordmark { text-shadow: 0 2px 24px #ffffffb3; }
.search { display: flex; align-items: center; height: 54px; padding: 0 22px; border-radius: 27px;
  background: var(--surface); border: 1px solid var(--border); box-shadow: 0 6px 28px #0000002a; }
.search:focus-within { border-color: var(--accent); }
.search input { flex: 1; min-width: 0; font: inherit; font-size: var(--text-lg); color: var(--ink); background: transparent; border: 0; outline: none; }
.errands { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; margin-top: 16px; }
/* Glass chips, an icon each, that read on a light or a dark photo (flat grey
   pills were about 3:1 on a dark one: design review, 2026-12-02). */
.errands a { display: inline-flex; align-items: center; gap: 7px; height: var(--row-menu); padding-block: 0; padding-inline: 11px 14px;
  border-radius: var(--radius-full); font-size: var(--text-sm); font-weight: var(--weight-label);
  color: var(--text-primary); text-decoration: none; background: var(--glass-fill); border: 1px solid var(--glass-edge);
  -webkit-backdrop-filter: blur(var(--glass-blur)) saturate(var(--glass-saturate));
  backdrop-filter: blur(var(--glass-blur)) saturate(var(--glass-saturate)); box-shadow: var(--elevation-1);
  transition: background-color var(--motion-micro) var(--ease-enter), border-color var(--motion-micro) var(--ease-enter),
    transform var(--motion-micro) var(--ease-enter); }
.errands a:hover { background: color-mix(in srgb, var(--accent-fill) 10%, var(--overlay)); border-color: var(--line-strong);
  transform: translateY(-1px); }
.errands a:focus-visible { outline: var(--focus-ring); outline-offset: var(--focus-offset); }
.errands svg { flex: none; width: 16px; height: 16px; fill: none; stroke: var(--accent-text); stroke-width: 2;
  stroke-linecap: round; stroke-linejoin: round; }
.credit { position: fixed; inset-inline-start: 16px; bottom: 12px; font-size: var(--text-xs); color: inherit; opacity: .8; text-decoration: none; }
/* Incognito: one line, and what is kept behind a disclosure (design reviews:
   five centred lines were an explanation, not a design). */
.incognito-note { margin: 18px auto 0; max-width: 520px; text-align: center; }
.incognito-note .incognito-line { margin: 0; font-size: var(--text-md); font-weight: var(--weight-label); }
.incognito-kept { margin-top: 6px; }
.incognito-kept summary { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; list-style: none;
  font-size: var(--text-sm); font-weight: var(--weight-label); opacity: .8; }
.incognito-kept summary::-webkit-details-marker { display: none; }
.incognito-kept summary::after { content: "›"; transition: transform var(--motion-micro) var(--ease-enter); }
.incognito-kept[open] summary::after { transform: rotate(90deg); }
.incognito-kept summary:hover { opacity: 1; }
.incognito-kept p { margin: 8px 0 0; font-size: var(--text-sm); line-height: 1.5; opacity: .85; }
.credit:hover { opacity: 1; text-decoration: underline; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); }
.customize { position: relative; }
.customize summary { list-style: none; cursor: pointer; }
.customize summary::-webkit-details-marker { display: none; }
.customize[open] > .customize-button { background: var(--surface); color: var(--ink); }
.panel { position: absolute; inset-inline-end: 0; top: calc(100% + 8px); width: var(--customize-width); padding: 14px 16px 16px;
  border: 1px solid var(--border); border-radius: 16px; background: var(--surface); color: var(--ink);
  box-shadow: 0 12px 40px #0003; text-align: start; font-size: calc(14px * var(--text-scale)); }
.panel h2 { font-size: var(--text-xs); font-weight: 700; letter-spacing: .06em; text-transform: uppercase;
  color: var(--muted); margin: 14px 0 8px; } .panel h2:first-child { margin-top: 0; }
.panel h3 { font-size: var(--text-sm); font-weight: 600; margin: 12px 0 6px; color: var(--muted); }
.choices { display: flex; flex-wrap: wrap; gap: 6px; }
.pill { display: inline-block; padding: 5px 11px; border-radius: 999px; border: 1px solid var(--border);
  color: var(--ink); text-decoration: none; font-size: var(--text-sm); }
.pill:hover { background: var(--soft); }
.pill.on { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
.swatches { display: grid; grid-template-columns: repeat(6, 28px); gap: 8px; }
.swatch { width: 28px; height: 28px; border-radius: 50%; border: 1px solid var(--border); }
.swatch.on { outline: 2px solid var(--accent); outline-offset: 2px; }
.swatch.theme { background: linear-gradient(135deg, #dfe9ff, #f3e3f7); }
.more { display: block; margin-top: 14px; font-size: var(--text-sm); color: var(--accent); }
.photo-tools { margin-top: 8px; } .corner > .customize > .panel { max-height: calc(100vh - 80px); overflow-y: auto; }
/* The panel opens beside the page, never over the search box and the chips
   you are tuning: while it is open the page makes room for it (it covered
   them: design review, 2026-12-02). In a narrow window it rises from the
   bottom instead, and the page moves up. */
:root { --customize-width: 340px; }
/* Under the corner's right edge, whatever buttons sit beside it. */
.corner > .customize { position: static; }
body { transition: padding-left var(--motion-panel) var(--ease-enter), padding-right var(--motion-panel) var(--ease-enter); }
body:has(.corner > .customize[open]) { padding-inline-end: calc(var(--customize-width) + 42px);
  --band-shift: calc((var(--customize-width) + 42px) / -2); }
@keyframes customize-in { from { opacity: 0; transform: translateX(calc(12px * var(--inline-sign, 1))); } }
html:not([data-effects=minimal]) .corner > .customize[open]:not(.kept) > .panel {
  animation: customize-in var(--motion-panel) var(--ease-enter); }
@media (max-width: 719px) {
  body:has(.corner > .customize[open]) { padding-inline-end: 0; --band-shift: 0px; }
  body:has(.corner > .customize[open]) main.simple { padding-top: 24px; }
  .corner > .customize > .panel { position: fixed; inset-inline-start: 12px; inset-inline-end: 12px; top: auto; bottom: 12px;
    width: auto; max-height: 50vh; }
} .panel .folder { width: 100%; margin: 2px 0 0; font-size: var(--text-xs); color: var(--muted); overflow-wrap: anywhere; }
/* Which profile, once there are several (top left, opposite the corner). */
.profile-note { position: fixed; top: 18px; inset-inline-start: 20px; margin: 0; padding: 5px 12px; border-radius: 999px; z-index: 5;
  font-size: var(--text-sm); font-weight: 550; background: color-mix(in srgb, var(--surface) 45%, transparent); backdrop-filter: blur(6px); }
/* Your most visited sites: a letter tile each, removable with its ×. */
.top-sites { display: flex; flex-wrap: wrap; justify-content: center; gap: 12px 8px; list-style: none;
  margin: 26px auto 0; padding: 0; max-width: 640px; }
.top-sites li { position: relative; }
.top-sites .site { display: flex; flex-direction: column; align-items: center; gap: 7px; width: 88px;
  color: inherit; text-decoration: none; font-size: calc(12.5px * var(--text-scale)); }
.top-sites .letter { display: grid; place-items: center; width: 52px; height: 52px; border-radius: 16px;
  font-size: calc(21px * var(--text-scale)); font-weight: 700; color: var(--ink); background: color-mix(in srgb, var(--surface) 82%, transparent);
  border: 1px solid color-mix(in srgb, var(--border) 60%, transparent); backdrop-filter: blur(10px);
  box-shadow: 0 10px 26px -16px #000a; transition: transform .3s cubic-bezier(.34, 1.45, .64, 1); }
.top-sites .site:hover .letter, .top-sites .site:focus-visible .letter { transform: translateY(-2px); }
/* A name reads whole ("DuckDuckGo", "Hacker News"): two lines before it is cut. */
.top-sites .name { max-width: 100%; text-align: center; line-height: 1.25; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
body.scrim .top-sites .name { text-shadow: 0 1px 6px #0009; }
/* Dark words in light mode: a soft light around them, never a dark one. */
:root:not([data-theme=dark]) body.scrim .top-sites .name {
  text-shadow: 0 0 6px color-mix(in srgb, var(--sheen) 80%, transparent); }
.top-sites .remove { position: absolute; top: -6px; inset-inline-end: 4px; display: grid; place-items: center; width: 20px; height: 20px;
  border-radius: 50%; font-size: var(--text-sm); line-height: 1; color: var(--ink); background: var(--surface); text-decoration: none;
  box-shadow: 0 2px 6px #0004; opacity: 0; transition: opacity .15s; }
.top-sites li:hover .remove, .top-sites li:focus-within .remove { opacity: 1; }
/* Pin keeps a site's tile, first: on hover, and always shown once pinned. */
.top-sites .pin { position: absolute; top: -6px; inset-inline-start: 4px; display: grid; place-items: center; width: 20px; height: 20px;
  border-radius: 50%; color: var(--ink); background: var(--surface); text-decoration: none;
  box-shadow: 0 2px 6px #0004; opacity: 0; transition: opacity .15s; }
.top-sites .pin svg { width: 12px; height: 12px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linejoin: round; }
.top-sites li.pinned .pin svg { fill: currentColor; }
.top-sites li:hover .pin, .top-sites li:focus-within .pin, .top-sites li.pinned .pin { opacity: 1; }
/* No sites yet: six ghost tiles where they will appear, a gentle shimmer
   passing over them (a lonely line of text said so: design review,
   2026-12-02). Still with less motion. */
.top-sites.ghosts { gap: 12px 8px; cursor: default; }
.ghost-tile { display: flex; flex-direction: column; align-items: center; gap: 11px; width: 88px; }
.ghost-tile > span { position: relative; display: block; overflow: hidden; border: 1px solid var(--glass-edge);
  background: color-mix(in srgb, var(--glass-fill) 55%, transparent);
  -webkit-backdrop-filter: blur(var(--glass-blur)) saturate(var(--glass-saturate));
  backdrop-filter: blur(var(--glass-blur)) saturate(var(--glass-saturate)); }
.ghost-tile .face { width: 52px; height: 52px; border-radius: var(--radius-card); }
.ghost-tile .label { width: 46px; height: 8px; border-radius: var(--radius-full); }
/* The shimmer moves (on the compositor), then rests a while. */
.ghost-tile > span::after { content: ""; position: absolute; inset: 0; transform: translateX(calc(-100% * var(--inline-sign, 1)));
  background: linear-gradient(105deg, transparent 20%, color-mix(in srgb, var(--sheen) 30%, transparent) 50%, transparent 80%); }
@keyframes ghost-shimmer { from { transform: translateX(calc(-100% * var(--inline-sign, 1))); } 55%, to { transform: translateX(calc(100% * var(--inline-sign, 1))); } }
html:not([data-effects=minimal]) .ghost-tile > span::after {
  animation: ghost-shimmer 3.2s var(--ease-enter) calc(var(--i) * 140ms) infinite; }
.top-sites .letter img { width: 28px; height: 28px; border-radius: 6px; }
/* Asked once, where the tiles would be: top sites, off since before they were
   on by default. */
.top-sites-offer { display: flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: 8px 10px;
  width: fit-content; max-width: min(560px, calc(100% - 32px)); margin: 26px auto 0; padding-block: 8px; padding-inline: 16px 10px;
  border-radius: 999px; border: 1px solid color-mix(in srgb, var(--border) 60%, transparent);
  background: color-mix(in srgb, var(--surface) 82%, transparent); backdrop-filter: blur(10px);
  color: var(--ink); font-size: calc(14px * var(--text-scale)); }
.top-sites-offer a { padding: 5px 12px; border-radius: 999px; text-decoration: none; color: var(--ink);
  border: 1px solid var(--border); }
.top-sites-offer a:hover { background: var(--soft); }
.top-sites-offer .offer-yes { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
.top-sites-offer .offer-yes:hover { background: var(--accent); filter: brightness(1.08); }
/* No icon known: its letter on a colour from its name. */
.top-sites .letter.initial { color: hsl(var(--hue) 55% 30%);
  background: color-mix(in srgb, hsl(var(--hue) 70% 62%) 34%, var(--surface));
  border-color: color-mix(in srgb, hsl(var(--hue) 60% 50%) 40%, transparent); }
:root[data-theme="dark"] .top-sites .letter.initial { color: hsl(var(--hue) 80% 84%);
  background: color-mix(in srgb, hsl(var(--hue) 60% 45%) 45%, var(--surface)); }
"""
# Customize's pencil.
PENCIL = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"'
    ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>'
)
GLASS_CSS = """
/* ---- Liquid glass ---- */
body.glass { --glass: #ffffff2e; --glass-low: #ffffff0f; --glass-edge: #ffffff8c; --glass-shine: #ffffffd9;
  --glass-ink: inherit; --glass-panel: #ffffff38; }
body.glass:not(.scrim) { --glass: #ffffff8c; --glass-low: #ffffff40; --glass-edge: #ffffffe6;
  --glass-panel: #ffffffa6; }
:root[data-theme="dark"] body.glass:not(.scrim) { --glass: #ffffff1f; --glass-low: #ffffff0a;
  --glass-edge: #ffffff40; --glass-shine: #ffffff66; --glass-panel: #1e273599; }
body.glass .search, body.glass .panel, body.glass .customize-button {
  color: var(--glass-ink); border: 1px solid var(--glass-edge);
  background: linear-gradient(160deg, var(--glass), var(--glass-low));
  -webkit-backdrop-filter: blur(16px) saturate(190%); backdrop-filter: url(#steed-refract) blur(16px) saturate(190%);
  box-shadow: inset 0 1px 0 var(--glass-shine), inset 0 -1px 1px #ffffff26, inset 0 0 22px #ffffff14,
    0 12px 36px #00000033; }
body.glass .panel { background: var(--glass-panel); color: inherit;
  backdrop-filter: blur(30px) saturate(200%); }
body.glass.scrim .panel { background: #14182466; }
body.glass .panel h2, body.glass .panel h3 { color: inherit; opacity: .75; }
body.glass .search { position: relative; height: 58px; border-radius: 29px; overflow: hidden;
  transition: transform .45s cubic-bezier(.25, 1.6, .45, 1), box-shadow .3s; }
body.glass .search:focus-within { transform: scale(1.015); border-color: var(--glass-shine);
  box-shadow: inset 0 1px 0 var(--glass-shine), inset 0 0 26px #ffffff1f, 0 0 0 4px #ffffff1f, 0 18px 50px #00000040; }
body.glass .search::before { content: ""; position: absolute; inset: 0; pointer-events: none; border-radius: inherit;
  background: radial-gradient(120% 90% at 18% -30%, #ffffff73, transparent 55%),
    linear-gradient(105deg, transparent 38%, #ffffff2e 48%, transparent 58%);
  background-size: 100% 100%, 260% 100%; animation: steed-sheen 9s ease-in-out infinite; }
@keyframes steed-sheen { 0%, 100% { background-position: 0 0, calc(50% + 70% * var(--inline-sign, 1)) 0; } 50% { background-position: 0 0, calc(50% - 70% * var(--inline-sign, 1)) 0; } }
body.glass .search input { color: inherit; position: relative; }
body.glass .search input::placeholder { color: inherit; opacity: .86; }
/* Glass, but smoked in the page's own colour under the gloss, so the hint
   still reads over a white or black photo. */
body.glass .search { background: linear-gradient(160deg, var(--glass), var(--glass-low)),
  color-mix(in srgb, var(--canvas) 78%, transparent); }
body.glass .wordmark { text-shadow: 0 1px 0 #ffffff59, 0 8px 32px #00000040; }
body.glass .pill { border-color: var(--glass-edge); color: inherit; background: var(--glass-low); }
body.glass .pill:hover { background: var(--glass); }
body.glass .pill.on { background: var(--glass-shine); border-color: var(--glass-shine); color: #141824;
  box-shadow: inset 0 1px 0 #fff, 0 2px 8px #0000002e; }
body.glass .more { color: inherit; }
body.glass .customize[open] > .customize-button { background: var(--glass-shine); color: #141824; }
body.glass .top-sites .letter { color: inherit; border-color: var(--glass-edge);
  background: linear-gradient(160deg, var(--glass), var(--glass-low)); box-shadow: inset 0 1px 0 var(--glass-shine), 0 10px 26px -16px #000a; }
body.glass .top-sites .letter.initial { color: #fff; text-shadow: 0 1px 3px #0006;
  background: linear-gradient(160deg, hsl(var(--hue) 70% 58% / .78), hsl(var(--hue) 65% 38% / .62)); }
@media (prefers-reduced-motion: reduce) { body.glass .search::before { animation: none; }
  body.glass .search { transition: none; } }
"""
# Bends what shows through the glass near its edges, like thick glass.
REFRACT_SVG = (
    '<svg width="0" height="0" style="position:absolute" aria-hidden="true">'
    '<filter id="steed-refract" x="0" y="0" width="100%" height="100%">'
    '<feTurbulence type="fractalNoise" baseFrequency="0.004 0.009" numOctaves="2"'
    ' seed="11" result="noise"/><feGaussianBlur in="noise" stdDeviation="3"'
    ' result="soft"/><feDisplacementMap in="SourceGraphic" in2="soft" scale="34"'
    ' xChannelSelector="R" yChannelSelector="G"/></filter></svg>'
)

# Lumen for the New Tab: the name set wide and heavy, a lit capsule to type
# in, one entrance as the page opens, and (Full effects) a slow drift of the
# photo. Pure CSS: the page runs no script.
LUMEN_CSS = """
body { font-family: var(--steed-font, "Mona Sans", system-ui, sans-serif); font-weight: 450; -webkit-font-smoothing: antialiased; }
.wordmark { font-family: var(--steed-display-font, "Mona Sans Expanded", "Mona Sans", system-ui, sans-serif); font-weight: 800; letter-spacing: -.035em; font-size: clamp(64px, 10vw, 112px); }
/* A field is solid: the pill is the page's raised colour, nearly opaque and
   frosted, so its hint reads at 4.5:1 over any photo, white or black (it
   was pale grey on a busy one: design review, 2026-12-02). */
.search { height: 58px; border-radius: 29px; border: 1px solid color-mix(in srgb, #fff 16%, transparent);
  background: color-mix(in srgb, var(--raised) 88%, transparent);
  backdrop-filter: blur(var(--glass-blur)) saturate(var(--glass-saturate));
  box-shadow: inset 0 1px 0 color-mix(in srgb, #fff 22%, transparent), 0 18px 50px -18px #000a;
  transition: box-shadow .4s cubic-bezier(.22, 1, .36, 1), border-color .3s, transform .5s cubic-bezier(.22, 1, .36, 1); }
.search:focus-within { border-color: color-mix(in srgb, var(--accent) 70%, transparent);
  box-shadow: inset 0 1px 0 color-mix(in srgb, #fff 26%, transparent), 0 0 0 4px color-mix(in srgb, var(--accent) 12%, transparent),
    0 0 32px -14px var(--accent), 0 18px 50px -18px #000a; transform: translateY(-1px) scale(1.01); }
.search input { font-weight: 500; }
.search input::placeholder { color: var(--text-secondary); font-weight: 450; }
html:not([data-effects=minimal]) body::before { transition: background-image .9s ease; }
/* Customize: calm first, the rest under More options. */
.tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.panel a.tile { display: flex; flex-direction: column; gap: 6px; align-items: stretch; text-align: center;
  text-decoration: none; color: inherit; font-size: var(--text-sm); font-weight: 500; padding: 0; background: none; }
.panel a.tile:hover { background: none; }
.tile-art { display: block; width: 100%; aspect-ratio: 4 / 3; border-radius: 12px; border: 2px solid transparent;
  background: color-mix(in srgb, var(--surface) 70%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, #fff 12%, transparent);
  transition: border-color .2s, transform .35s cubic-bezier(.34, 1.45, .64, 1); }
.tile:hover .tile-art { transform: translateY(-2px); }
.tile.on .tile-art { border-color: var(--accent); }
.tile.photo .tile-art { background: var(--newtab-image, linear-gradient(160deg, #f3a66b, #6a4c93 60%, #1d3557)) center / cover; }
.tile.colour .tile-art { background: conic-gradient(from 200deg, #1f3a5f, #2f5d50, #8a6d1f, #7a2e2e, #5b3a6b, #1f3a5f); }
.tile.image .tile-art { background: repeating-linear-gradient(135deg, color-mix(in srgb, var(--ink) 10%, transparent) 0 6px, transparent 6px 12px); }
.quick, .look, .swatches { margin-top: 12px; }
/* A choice: its name, then its segmented control (beside it when both fit). */
.panel .setting { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 12px;
  margin-top: 10px; }
.panel .setting-label { font-size: var(--text-sm); font-weight: var(--weight-label); color: var(--text-secondary); }
body.glass .panel .setting-label { color: inherit; opacity: .8; }
.panel .steed-segmented > a { padding: 0 10px; }
/* Under More options, each name over its control: one column to scan. */
.more-options .setting { flex-direction: column; align-items: flex-start; }
/* Over a bright photo the glass panel lets light through: the controls get
   a backing of the page's own colour, and the panel's ink. */
body.glass .panel .steed-segmented { background: color-mix(in srgb, var(--canvas) 45%, transparent); }
body.glass .panel .steed-segmented > a { color: inherit; }
.panel .photo-tools { margin-top: 8px; }
/* Your words above the search box: a field and Set. */
.hero-words { display: flex; gap: 8px; margin-top: 8px; }
.hero-words input { flex: 1; min-width: 0; height: var(--row); padding: 0 10px; border-radius: var(--radius-control);
  border: 1px solid var(--line-strong); background: var(--raised); color: var(--text-primary);
  font: inherit; font-size: var(--text-sm); }
.hero-words input:focus-visible { outline: none; border-color: var(--accent-fill); box-shadow: 0 0 0 3px var(--accent-glow); }
.hero-words button { font: inherit; font-size: var(--text-sm); cursor: pointer; }
/* The time (its digits don't jitter), a greeting or your words: lighter than
   the name, and a greeting or words a size down. */
.wordmark.clock { font-variant-numeric: tabular-nums; letter-spacing: -.02em; }
.wordmark.greeting, .wordmark.words { font-size: clamp(40px, 6vw, 72px); font-weight: var(--weight-display);
  letter-spacing: -.02em; overflow-wrap: anywhere; }
.panel .pill.primary { background: var(--accent); color: var(--on-accent); border-color: transparent; font-weight: 600; }
.more-options { margin-top: 14px; border-top: 1px solid color-mix(in srgb, var(--ink) 12%, transparent); padding-top: 10px; }
/* A button of its own, readable on any photo (grey text on the panel's glass
   all but vanished over a dark one). */
.more-options > summary { cursor: pointer; list-style: none; display: inline-flex; align-items: center;
  padding: 5px 12px; border-radius: 999px; border: 1px solid var(--border); background: var(--surface);
  color: var(--ink); font-size: var(--text-sm); font-weight: 600; }
body.glass .more-options > summary { color: inherit; border-color: var(--glass-edge); background: var(--glass-low); }
.more-options > summary::-webkit-details-marker { display: none; }
.more-options > summary::after { content: "›"; margin-inline-start: 6px; display: inline-block; transition: transform .2s; }
.more-options[open] > summary::after { transform: rotate(90deg); }
.more-options h3 { margin: 12px 0 6px; }
/* Arrivals are quick and never blurred: a blurred name read as a page still
   drawing. */
@keyframes mark-in { from { opacity: 0; transform: translateY(10px) scale(.98); } }
@keyframes field-in { from { opacity: 0; transform: translateY(14px) scaleX(.9); } }
@keyframes fade-in { from { opacity: 0; } }
@keyframes drift { from { transform: scale(1.0) translate3d(0, 0, 0); } to { transform: scale(1.07) translate3d(-1.2%, -.8%, 0); } } /* the photo, unmirrored: both directions */
html[data-effects=full] .wordmark { animation: mark-in .35s cubic-bezier(.22, 1, .36, 1) both; }
html[data-effects=full] .search { animation: field-in .35s .05s cubic-bezier(.22, 1, .36, 1) both; }
html[data-effects=full] .corner, html[data-effects=full] .credit { animation: fade-in .3s .1s both; }
html[data-effects=full] body::before { animation: fade-in .25s both, drift 60s 0.25s ease-in-out infinite alternate; will-change: transform; }
html[data-effects=balanced] .wordmark, html[data-effects=balanced] .search { animation: fade-in .35s both; }
.panel h3, .panel h2 { text-transform: none; letter-spacing: 0; font-weight: 600; }
@media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
"""

# Welcome: one screen at a time (the #fragment chooses; #look first), under
# four dots, sliding sideways between screens (WELCOME_SLIDES). Every value
# from the design tokens (root.css).
ONBOARD_CSS = """
body.onboarding header nav, body.onboarding .browser-menu, body.onboarding footer { display: none; }
.onboard { position: relative; max-width: 860px; margin: 2vh auto 0; padding: 0 24px 40px; --slide: 36px; }
html[data-effects=minimal] .onboard { --slide: 0px; }
/* No sideways jump when a screen is long enough to scroll. */
html:has(body.onboarding) { scrollbar-gutter: stable; }
/* Four dots (Look, You, Your things, Agent) and the way out. */
.onboard-top { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin: 0 0 30px; }
.progress { list-style: none; display: flex; align-items: center; gap: 0; padding: 0; margin-block: 0; margin-inline: -4px 0; }
.progress .pip { display: flex; align-items: center; justify-content: center; min-width: 20px; height: 32px; padding: 0 4px;
  border-radius: var(--radius-full); text-decoration: none; }
.progress .pip::before { content: ""; width: 8px; height: 8px; border-radius: var(--radius-full);
  background: color-mix(in srgb, var(--ink) 22%, transparent);
  transition: width var(--motion-panel) var(--ease-enter), background-color var(--motion-micro) var(--ease-enter); }
.progress .pip:hover::before { background: color-mix(in srgb, var(--ink) 45%, transparent); }
.progress .pip:focus-visible { outline: var(--focus-ring); outline-offset: 0; }
/* Where you are: a longer dot in the accent; the ones behind you, half. */
.onboard:not(:has(.step:target)) .progress li:nth-child(1) .pip::before,
.onboard:has([data-dot="1"]:target) .progress li:nth-child(1) .pip::before,
.onboard:has([data-dot="2"]:target) .progress li:nth-child(2) .pip::before,
.onboard:has([data-dot="3"]:target) .progress li:nth-child(3) .pip::before,
.onboard:has([data-dot="4"]:target) .progress li:nth-child(4) .pip::before { width: 26px; background: var(--accent-fill); }
.onboard:has([data-dot="2"]:target) .progress li:nth-child(-n+1) .pip::before,
.onboard:has([data-dot="3"]:target) .progress li:nth-child(-n+2) .pip::before,
.onboard:has([data-dot="4"]:target) .progress li:nth-child(-n+3) .pip::before {
  background: color-mix(in srgb, var(--accent) 45%, transparent); }
/* A screen opens at the top of the page, not scrolled to its heading. */
.step { display: none; scroll-margin-top: 100vh; }
.step:target, .onboard:not(:has(.step:target)) #look { display: block; }
/* Forward slides in from the line's end (the right; the left right to left),
   back from its start (Steed's script world says which); shown again after
   an answer, a screen stays put. */
@keyframes slide-next { from { opacity: 0; transform: translateX(calc(var(--slide) * var(--inline-sign, 1))); } }
@keyframes slide-back { from { opacity: 0; transform: translateX(calc(var(--slide) * -1 * var(--inline-sign, 1))); } }
html[data-slide=next] .step:target { animation: slide-next var(--motion-panel) var(--ease-enter) both; }
html[data-slide=back] .step:target { animation: slide-back var(--motion-panel) var(--ease-enter) both; }
.step h1 { margin: 0 0 10px; }
.step.question h1 { font-size: var(--text-2xl); line-height: 1.15; }
.step p { font-size: var(--text-lg); max-width: 46ch; color: var(--text-secondary); }
.step .eyebrow { margin: 0 0 8px; font-size: var(--text-xs); font-weight: var(--weight-label); color: var(--text-tertiary); }
.tour { margin: 18px 0 8px; max-width: 52ch; }
.tour dt { font-weight: var(--weight-label); margin-top: 14px; }
.tour dd { margin: 2px 0 0; color: var(--text-secondary); }
/* One large choice: cards with a picture, a name and what it does. */
.step .answers { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 22px 0 6px; }
.step .answers.two { grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); max-width: 560px; }
.step .answer { position: relative; display: flex; flex-direction: column; align-items: flex-start; gap: 4px; min-height: 128px;
  padding: 16px; border-radius: var(--radius-card); text-decoration: none; color: var(--text-primary); background: var(--raised);
  border: 1px solid var(--line-strong); box-shadow: var(--elevation-1);
  transition: border-color var(--motion-micro) var(--ease-enter), transform var(--motion-micro) var(--ease-enter),
    box-shadow var(--motion-micro) var(--ease-enter), background-color var(--motion-micro) var(--ease-enter); }
.step .answer:hover { border-color: color-mix(in srgb, var(--accent) 50%, var(--line-strong)); transform: translateY(-2px); }
.step .answer:focus-visible { outline: var(--focus-ring); outline-offset: var(--focus-offset); }
.step .answer .art { width: 30px; height: 30px; margin-bottom: 10px; fill: none; stroke: var(--accent-text); stroke-width: 1.6;
  stroke-linecap: round; stroke-linejoin: round; }
.step .answer-label { font-size: var(--text-md); font-weight: var(--weight-label); }
.step .answer-caption { font-size: var(--text-sm); line-height: 1.4; color: var(--text-secondary); }
.step .answer.on { border-color: var(--accent-fill); background: color-mix(in srgb, var(--accent) 8%, var(--raised));
  box-shadow: 0 0 0 1px var(--accent-fill), 0 14px 30px -20px var(--accent-fill); }
.step .answer.on::after { content: "✓"; position: absolute; top: 12px; inset-inline-end: 12px; display: grid; place-items: center;
  width: 22px; height: 22px; border-radius: var(--radius-full); background: var(--accent-fill); color: var(--on-accent);
  font-size: var(--text-xs); font-weight: var(--weight-display); }
.step p.sets { font-size: var(--text-sm); line-height: 1.45; color: var(--text-secondary); margin: 10px 0 0;
  max-width: 64ch; min-height: 2.9em; }
.step .tiles { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; margin: 12px 0 8px; max-width: 460px; }
.step .tile { display: flex; flex-direction: column; gap: 8px; text-decoration: none; color: var(--text-primary);
  font-weight: var(--weight-label); font-size: var(--text-sm); }
.step .tile-label { display: flex; align-items: center; gap: 8px; }
.step .chosen { font-size: var(--text-xs); font-weight: var(--weight-label); padding: 2px 9px; border-radius: var(--radius-full);
  background: var(--accent-fill); color: var(--on-accent); }
.step .tile-art { position: relative; display: block; aspect-ratio: 16 / 9; border-radius: var(--radius-card); border: 2px solid transparent;
  background: var(--raised); box-shadow: inset 0 0 0 1px var(--line-subtle);
  transition: border-color var(--motion-micro) var(--ease-enter), transform var(--motion-micro) var(--ease-enter); }
.step .tile:hover .tile-art { transform: translateY(-3px); }
/* The chosen background: a ring in the accent colour and a check. */
.step .tile.on .tile-art { border-color: var(--bg); box-shadow: 0 0 0 3px var(--accent-fill), 0 14px 30px -18px var(--accent-fill); }
.step .tile.on .tile-art::after { content: "✓"; position: absolute; top: 10px; inset-inline-end: 10px; display: grid;
  place-items: center; width: 26px; height: 26px; border-radius: var(--radius-full); background: var(--accent-fill);
  color: var(--on-accent); font-size: var(--text-md); font-weight: var(--weight-display); }
.step .tile:not(.on) .tile-art { opacity: .78; }
.step .tile:not(.on):hover .tile-art { opacity: 1; }
.step .tile.photo .tile-art { background: linear-gradient(160deg, #f3a66b, #6a4c93 60%, #1d3557); }
/* What Colour gives you: New Tab's own soft wash (FALLBACK_GRADIENT). */
.step .tile.colour .tile-art { background: radial-gradient(circle at 20% 15%, #dfe9ff 0, transparent 55%),
  radial-gradient(circle at 85% 80%, #f3e3f7 0, transparent 50%), #eef2f8; }
.step .assistants { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px;
  margin: 18px 0 6px; }
.step .assistant { display: flex; flex-direction: column; gap: 4px; padding: 14px 16px; border-radius: var(--radius-card);
  text-decoration: none; color: var(--text-primary); background: var(--raised); border: 1px solid var(--line-strong);
  transition: border-color var(--motion-micro) var(--ease-enter), transform var(--motion-micro) var(--ease-enter); }
.step .assistant:hover { border-color: var(--accent-fill); transform: translateY(-2px); }
.step .assistant strong { font-size: var(--text-md); }
.step .assistant span { font-size: var(--text-sm); color: var(--text-secondary); }
.step .ready { font-size: var(--text-sm); color: var(--text-secondary); }
.step .answers.ready { margin-top: 18px; }
.step .answer.connect { min-height: 0; border-color: color-mix(in srgb, var(--agent) 40%, var(--line-strong));
  background: color-mix(in srgb, var(--agent) 7%, var(--raised)); }
.step .answer.connect .art { stroke: var(--agent); }
.step .answer.connect:hover { border-color: var(--agent); }
.step p.also { margin: 18px 0 0; font-size: var(--text-sm); font-weight: var(--weight-label); }
.step .actions .button.later { background: var(--raised); color: var(--text-primary); border-color: var(--line-strong); }
.step .actions .button.later:hover { border-color: var(--accent-fill); }
.step details.more { margin: -4px 0 4px; }
.step details.more summary { width: fit-content; cursor: pointer; color: var(--accent-text); font-size: var(--text-sm);
  font-weight: var(--weight-label); }
.step details.more p { margin: 6px 0 0; font-size: var(--text-sm); max-width: 64ch; }
.step .switch { display: flex; align-items: center; gap: 14px; max-width: 460px; margin-top: 18px; padding: 12px 16px;
  border-radius: var(--radius-card); text-decoration: none; color: var(--text-primary); background: var(--raised);
  border: 1px solid var(--line-strong); }
.step .switch-text { display: flex; flex-direction: column; gap: 2px; flex: 1; }
.step .switch-text span { font-size: var(--text-sm); color: var(--text-secondary); }
.step .track { position: relative; width: 44px; height: 26px; border-radius: var(--radius-full); flex: none;
  background: color-mix(in srgb, var(--ink) 18%, transparent); transition: background-color var(--motion-micro) var(--ease-enter); }
.step .knob { position: absolute; top: 3px; inset-inline-start: 3px; width: 20px; height: 20px; border-radius: var(--radius-full);
  background: var(--knob); box-shadow: var(--elevation-1); transition: left var(--motion-popover) var(--ease-enter); }
.step .switch.on .track { background: var(--accent-fill); }
.step .switch.on .knob { inset-inline-start: 21px; }
.step .switch .state { width: 2.2em; font-size: var(--text-sm); font-weight: var(--weight-label); color: var(--text-secondary); }
.step .switch.on .state { color: var(--text-primary); }
/* The look: its choices on the left, a small live browser on the right. */
.step.look .split { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 32px; align-items: start; margin-top: 18px; }
@media (max-width: 760px) { .step.look .split { grid-template-columns: minmax(0, 1fr); } .step .preview { display: none; } }
.looks { display: grid; gap: 6px; }
.step .answer.look { flex-direction: row; align-items: center; gap: 14px; min-height: 0; padding-block: 7px; padding-inline: 10px 44px; }
.step .answer.look .look-text { display: flex; flex-direction: column; gap: 2px; }
.step .answer.look.on::after { top: 50%; transform: translateY(-50%); }
/* Each look drawn in its own tokens: corners, lines and accent. */
.look-art { flex: none; display: grid; grid-template-rows: 7px 7px 1fr; gap: 4px; width: 58px; height: 42px; padding: 6px;
  box-sizing: border-box; border-radius: var(--radius-control); background: var(--canvas); border: 1px solid var(--line-strong); }
.look-art i:nth-child(1) { border-radius: var(--radius-control); background: var(--raised); box-shadow: inset 0 0 0 1px var(--line-strong); }
.look-art i:nth-child(2) { width: 62%; border-radius: var(--radius-full); background: var(--accent); }
.look-art i:nth-child(3) { border-radius: calc(var(--radius-card) / 2); background: color-mix(in srgb, var(--accent) 18%, transparent); }
.step p.byo { margin: 14px 0 0; font-size: var(--text-sm); }
.step p.byo a { color: var(--accent-text); font-weight: var(--weight-label); }
/* The live preview: the page's own tokens, New Tab's background and glass;
   its tabs take turns. */
.step .preview { position: sticky; top: 24px; }
.mini { overflow: hidden; border-radius: var(--radius-card); background: var(--canvas); border: 1px solid var(--line-strong);
  box-shadow: var(--elevation-2); }
.mini-chrome { display: flex; align-items: center; gap: 8px; padding: 8px 10px 0; background: var(--raised); }
.mini-tabs { position: relative; display: flex; gap: 4px; }
.mini-tabs i, .mini-tabs::before { width: 54px; height: 16px; border-radius: calc(var(--radius-control) - 3px) calc(var(--radius-control) - 3px) 0 0; }
.mini-tabs i { background: color-mix(in srgb, var(--ink) 8%, transparent); }
.mini-tabs::before { content: ""; position: absolute; inset-inline-start: 0; top: 0; background: var(--canvas);
  box-shadow: inset 0 2px 0 var(--accent); animation: mini-tabs 7.5s var(--ease-enter) infinite; }
@keyframes mini-tabs { 0%, 28% { transform: none; } 33%, 61% { transform: translateX(calc(58px * var(--inline-sign, 1))); }
  66%, 94% { transform: translateX(calc(116px * var(--inline-sign, 1))); } 100% { transform: none; } }
html[data-effects=minimal] .mini-tabs::before { animation: none; }
.mini-plus { width: 12px; height: 12px; border-radius: var(--radius-full); background: color-mix(in srgb, var(--ink) 12%, transparent); }
.mini-bar { padding: 6px 10px 8px; background: var(--canvas); border-bottom: 1px solid var(--line-subtle); }
.mini-address { display: block; height: 14px; border-radius: var(--radius-control); background: var(--raised);
  box-shadow: inset 0 0 0 1px var(--line-strong); }
.mini-page { display: flex; flex-direction: column; align-items: center; gap: 12px; padding: 34px 18px 38px; }
.preview.photo .mini-page { background: linear-gradient(160deg, #f3a66b, #6a4c93 60%, #1d3557); color: #fff; }
.preview.colour .mini-page { color: var(--ink); background: radial-gradient(circle at 20% 15%, #dfe9ff 0, transparent 55%),
  radial-gradient(circle at 85% 80%, #f3e3f7 0, transparent 50%), #eef2f8; }
:root[data-theme=dark] .preview.colour .mini-page { background: radial-gradient(circle at 20% 15%, #1f2d4d 0, transparent 55%),
  radial-gradient(circle at 85% 80%, #3a2348 0, transparent 50%), #12151c; }
.mini-mark { font-family: var(--font-display); font-weight: var(--weight-display); font-size: var(--text-xl); letter-spacing: -.02em; }
.mini-mark b { color: var(--accent); }
.preview.photo .mini-mark b { color: inherit; }
.mini-search { width: 80%; height: 24px; border-radius: var(--radius-full); background: color-mix(in srgb, var(--raised) 90%, transparent);
  box-shadow: var(--elevation-1), inset 0 0 0 1px var(--line-subtle); }
.mini-chips { display: flex; gap: 6px; }
.mini-chips i { width: 46px; height: 14px; border-radius: var(--radius-full); background: color-mix(in srgb, var(--accent) 22%, transparent); }
.preview.photo .mini-chips i { background: color-mix(in srgb, #fff 28%, transparent); }
/* Liquid glass: the bars let the page through. */
.preview.glass.photo .mini { background: linear-gradient(160deg, #f3a66b, #6a4c93 60%, #1d3557); }
.preview.glass .mini-chrome, .preview.glass .mini-bar { background: color-mix(in srgb, var(--raised) 42%, transparent);
  -webkit-backdrop-filter: blur(12px) saturate(var(--glass-saturate)); backdrop-filter: blur(12px) saturate(var(--glass-saturate)); }
.preview.glass .mini-page { background: transparent; }
.preview.glass.colour .mini { background: radial-gradient(circle at 20% 15%, #dfe9ff 0, transparent 55%), #eef2f8; }
:root[data-theme=dark] .preview.glass.colour .mini { background: radial-gradient(circle at 20% 15%, #1f2d4d 0, transparent 55%), #12151c; }
/* Each screen's way on: Back on the left, the next step on the right, at
   the foot of the window however long the screen, on a band of the page's
   colour (at 1280×800 two reviewers scrolled to find Next, r11). */
.step .actions { display: flex; align-items: center; justify-content: flex-end; gap: 10px; margin-top: 28px; flex-wrap: wrap; }
.step > .actions:last-of-type { position: sticky; bottom: 0; z-index: 2; padding: 16px 0 18px;
  margin-bottom: -18px; background: linear-gradient(to bottom, transparent, var(--bg) 16px); }
.step .actions .back { margin-inline-end: auto; padding: 8px 4px; color: var(--text-secondary); font-size: var(--text-sm);
  font-weight: var(--weight-label); text-decoration: none; }
.step .actions .back:hover { color: var(--text-primary); }
/* Beside the dots, so it is in reach on every screen: a button you see,
   not a small link in the corner. */
.onboard .skip { padding: 6px 14px; border-radius: var(--radius-full); color: var(--text-primary); font-size: var(--text-sm);
  font-weight: var(--weight-label); text-decoration: none; background: var(--raised); border: 1px solid var(--line-strong); }
.onboard .skip:hover { border-color: var(--accent-fill); }
"""

# Lumen for Welcome and the classic start pages: the same type, lit cards
# that answer the pointer with a lift, and capsule buttons.
PAGES_CSS = """
.errands { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0 4px; }
.errands a { padding: 6px 13px; border-radius: 999px; font-size: calc(13.5px * var(--text-scale)); text-decoration: none;
  color: var(--ink); background: var(--surface); border: 1px solid var(--border); }
.errands a:hover { background: var(--soft); }
body { font-family: var(--steed-font, "Mona Sans", system-ui, sans-serif); font-weight: 450; -webkit-font-smoothing: antialiased; }
h1, h2, .brand { font-family: var(--steed-title-font, "Mona Sans SemiExpanded", "Mona Sans", system-ui, sans-serif); font-weight: 700; letter-spacing: -.01em; }
.hero h1 { font-family: var(--steed-display-font, "Mona Sans Expanded", "Mona Sans", system-ui, sans-serif); font-weight: 800; letter-spacing: -.03em;
  font-size: clamp(40px, 6.4vw, 72px); line-height: 1.02; }
.eyebrow { text-transform: none; letter-spacing: 0; }
.card { border-radius: 20px; border-color: color-mix(in srgb, var(--border) 70%, transparent);
  box-shadow: inset 0 1px 0 color-mix(in srgb, #fff 7%, transparent);
  transition: transform .45s cubic-bezier(.22, 1, .36, 1), box-shadow .45s cubic-bezier(.22, 1, .36, 1), border-color .3s; }
.card:hover { transform: translateY(-3px); border-color: color-mix(in srgb, var(--accent) 35%, var(--border));
  box-shadow: inset 0 1px 0 color-mix(in srgb, #fff 10%, transparent), 0 22px 44px -24px color-mix(in srgb, var(--accent) 60%, #000); }
button, .button { border-radius: 999px; transition: transform .3s cubic-bezier(.34, 1.45, .64, 1), background-color .2s; }
button:active, .button:active { transform: scale(.965); }
.search { border-radius: 22px; }
@keyframes rise { from { opacity: 0; transform: translateY(16px); } }
html[data-effects=full] .hero { animation: rise .35s cubic-bezier(.22, 1, .36, 1) both; }
html[data-effects=full] .cards > * { animation: rise .35s cubic-bezier(.22, 1, .36, 1) both; }
html[data-effects=full] .cards > :nth-child(2) { animation-delay: .06s; }
html[data-effects=full] .cards > :nth-child(3) { animation-delay: .12s; }
@media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
"""

SIMPLE_PAGE = (
    '<!doctype html><html lang="en" data-theme="$theme" data-effects="$effects"'
    ' data-contrast="$contrast">'
    '<head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\';'
    " style-src 'unsafe-inline'; img-src data:; form-action steed:; base-uri 'none';"
    " object-src 'none'\">"
    '<title>$title</title><style>$css</style><style id="steed-live">$live</style>'
    '</head><body class="$scrim">$svg'
    '<div class="corner">$panel</div>$note'
    '<main class="$main">$wordmark$search$errands$sections</main>'
    '<span id="steed-credit">$credit</span></body></html>'
)
SEARCH_FORM = (
    '<form class="search" action="steed://action/search" method="get">'
    '<label class="sr-only" for="query">$label</label>'
    '<input id="query" name="q"$placeholder autocomplete="off" maxlength="4096"'
    " autofocus required>"
    "</form>"
)
# Classic's sections: cards under the search box, in the same look.
SECTIONS_CSS = """
html:has(main.with-sections), body:has(main.with-sections) { height: auto; min-height: 100%; }
/* The name, the box and your cards fit a 1280×800 window: the name smaller
   and higher than on the simple page (the cards were cut off at the bottom
   edge under a centred 112 px name: both design reviews, 2026-12-02). */
main.simple.with-sections { margin: 0 auto 64px; width: min(760px, 100% - 48px);
  padding: max(24px, 5vh) 0 0; }
main.with-sections .wordmark { font-size: clamp(48px, 6vw, 72px); margin-bottom: 18px; }
/* One row of sites, as wide as the cards. */
main.with-sections .top-sites { margin-top: 18px; max-width: none; flex-wrap: nowrap; }
/* Each card shows the rows the window has room for (the rest are a click
   away: Manage all, History). */
.card .links li:nth-child(n+7) { display: none; }
@media (min-height: 760px) { .card .links li:nth-child(n+7):nth-child(-n+9) { display: list-item; } }
@media (min-height: 900px) { .card .links li:nth-child(n+7):nth-child(-n+13) { display: list-item; } }
@media (min-height: 1100px) { .card .links li:nth-child(n+7) { display: list-item; } }
/* Too narrow for the photo's credit beside the cards (a sidebar open): it
   goes under them instead of over them. */
@media (max-width: 1240px) {
  body:has(main.with-sections) #steed-credit { display: block; margin: -40px 24px 0; padding-bottom: 14px; text-align: center; }
  body:has(main.with-sections) .credit { position: static; }
}
.sections { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(320px, 100%), 1fr)); gap: 16px;
  margin-top: 24px; text-align: start; }
.sections .card { padding: 18px 20px; border-radius: 20px; color: var(--ink);
  background: color-mix(in srgb, var(--surface) 86%, transparent); border: 1px solid color-mix(in srgb, var(--border) 70%, transparent);
  backdrop-filter: blur(22px) saturate(1.4); box-shadow: 0 18px 50px -24px #0008; }
.section-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 28px; }
.section-head h2 { margin: 0; font-size: var(--text-md); font-weight: 650; letter-spacing: -.01em; }
/* A card's own actions: icon buttons, named on hover (underlined "Add ·
   Manage all" links were squeezed into the header: design review,
   2026-12-02). */
.section-actions { display: flex; gap: 2px; margin-inline-end: -6px; }
.card-button { display: grid; place-items: center; width: 28px; height: 28px; border-radius: var(--radius-control);
  color: var(--text-secondary);
  transition: background-color var(--motion-micro) var(--ease-enter), color var(--motion-micro) var(--ease-enter); }
.card-button:hover { background: var(--accent-soft); color: var(--text-primary); }
.card-button:focus-visible { outline: var(--focus-ring); outline-offset: var(--focus-offset); }
.card-button svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 2;
  stroke-linecap: round; stroke-linejoin: round; }
.card .links { list-style: none; margin: 10px -8px 0; padding: 0; }
.card .links a { display: flex; justify-content: space-between; gap: 12px; padding: 7px 8px; border-radius: 10px;
  color: var(--ink); text-decoration: none; font-size: calc(14px * var(--text-scale)); }
.card .links a span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.card .links a:hover { background: var(--soft); }
.card .arrow { color: var(--muted); flex: none; }
.card p { margin: 10px 0 0; color: var(--muted); font-size: calc(14px * var(--text-scale)); }
body.glass .sections .card { color: inherit; background: var(--glass-panel); border-color: var(--glass-edge);
  backdrop-filter: blur(30px) saturate(200%); box-shadow: inset 0 1px 0 var(--glass-shine), 0 12px 36px #00000033; }
body.glass.scrim .sections .card { background: #14182466; }
body.glass .card .links a, body.glass .card-button { color: inherit; }
body.glass .card p, body.glass .card .arrow { color: inherit; opacity: .8; }
"""


# Why an incognito window has no extensions or profile buttons, and whose
# bookmarks its bar shows: as in Chrome, those of the profile it was opened
# from ("belongs to none of your profiles" beside Work's bookmarks read as a
# leak: power, round 10).
INCOGNITO_WHY = N_(
    "Extensions don't run here, and it uses none of your profiles' history or "
    "sign-ins, so their buttons aren't shown. Its bookmarks bar shows the "
    "bookmarks of the profile you opened it from, and bookmarks you save here "
    "go there."
)


# The same, apart: what it uses, and whose bookmarks (the badge's tooltip
# names that profile, so it says the bookmarks once: the walk after round 20).
INCOGNITO_KEEPS = N_(
    "Extensions don't run here, and it uses none of your profiles' history or "
    "sign-ins, so their buttons aren't shown."
)
PRIVATE_KEEPS = N_(
    "It uses none of your profiles' history or sign-ins, and runs only the "
    "extensions you choose to bring into it."
)
BOOKMARKS_FROM = N_(
    "Its bookmarks bar shows the bookmarks of the profile you opened it from, "
    "and bookmarks you save here go there."
)


def incognito_bookmarks(title):
    """Whose bookmarks an incognito window shows, named (its badge says it)."""
    return fill(
        tr(
            "Bookmarks: {profile}'s, the profile this window was opened from; "
            "Ctrl+D saves there."
        ),
        profile=title,
    )


# The private profile's: what it keeps, and until when.
PRIVATE_WHY = N_(
    "It uses none of your profiles' history or sign-ins, and runs only the "
    "extensions you choose to bring into it. Its bookmarks bar shows the "
    "bookmarks of the profile you opened it from, and bookmarks you save here "
    "go there."
)


# Under incognito's (and the private profile's) search box: one line, and the
# rest when asked.
def incognito_note(profile="search"):
    if profile == PRIVATE_NAME:
        line = tr_html("This private profile lasts until Steed quits.")
        kept = tr_html(
            "Its windows share its sign-ins and site data until you quit Steed or"
            " choose Forget private profile; closing them forgets nothing. Steed"
            " keeps no history of it on disk. Files you download stay where you"
            " save them."
        )
        why = tr_html(PRIVATE_WHY)
    else:
        line = tr_html("Nothing from this window is saved.")
        kept = tr_html(
            "Steed keeps no history of what you open here, and forgets its cookies"
            " and site data when you close this window and those opened from it."
            " Other incognito windows don't share them. Files you download stay"
            " where you save them."
        )
        why = tr_html(INCOGNITO_WHY)
    return (
        '<div class="incognito-note"><p class="incognito-line">'
        + line
        + '</p><details class="incognito-kept"><summary>'
        + tr_html("What’s kept?")
        + "</summary><p>"
        + kept
        + " "
        + why
        + "</p></details></div>"
    )


def twelve_hour():
    """Whether the desktop's clock shows AM and PM (its short time format)."""
    from PyQt6.QtCore import QLocale

    return "a" in QLocale.system().timeFormat(QLocale.FormatType.ShortFormat).lower()


def clock_text(now, twelve):
    """The time as New Tab's clock shows it (Steed's script in the page keeps
    it on time the same way)."""
    hour, minutes = now.tm_hour, f"{now.tm_min:02d}"
    if twelve:
        return fill(
            tr("{time} AM") if hour < 12 else tr("{time} PM"),
            time=f"{hour % 12 or 12}:{minutes}",
        )
    return f"{hour:02d}:{minutes}"


def greeting(now):
    """Good morning (5 to noon), afternoon (to 6) or evening."""
    hour = now.tm_hour
    if 5 <= hour < 12:
        return tr("Good morning")
    return tr("Good afternoon") if 12 <= hour < 18 else tr("Good evening")


def hero_html(settings, now=None):
    """What stands above the search box: Steed's name (as always), the time,
    a greeting, or your own words (none: nothing). The giant name on every
    New Tab was a choice nobody made (design review, 2026-12-02)."""
    choice = settings.get("hero", "name")
    if choice == "words":
        text = settings.get("hero_text", "")
        return f'<h1 class="wordmark words">{escape(text)}</h1>' if text else ""
    if choice in ("clock", "greeting"):
        now = time.localtime() if now is None else now
        twelve = twelve_hour()
        text = clock_text(now, twelve) if choice == "clock" else greeting(now)
        # The page's script keeps the greeting up with the time, in these.
        said = (
            f' data-morning="{tr_attr("Good morning")}"'
            f' data-afternoon="{tr_attr("Good afternoon")}"'
            f' data-evening="{tr_attr("Good evening")}"'
            if choice == "greeting"
            else f' data-am="{tr_attr("{time} AM")}" data-pm="{tr_attr("{time} PM")}"'
        )
        return (
            f'<h1 class="wordmark {choice}" data-hero="{choice}"'
            f' data-hour12="{int(twelve)}"{said}>{escape(text)}</h1>'
        )
    return '<h1 class="wordmark">Steed</h1>'


# One-click starts for your assistant (steed://action/errand?name=…), each
# with its icon (a price tag, tabs, a form).
ERRAND_ICONS = {
    "price": '<path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/>'
    '<circle cx="7.5" cy="7.5" r="1.5"/>',
    "tabs": '<rect x="3" y="8" width="13" height="13" rx="2"/><path d="M8 4h11a2 2 0 0 1 2 2v11"/>',
    "form": '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h4"/>',
}
ERRANDS = (
    ("price", N_("Watch a price")),
    ("tabs", N_("Summarise my tabs")),
    # Round 11 (ai): "from my notes" promised notes Steed has no place for;
    # it asks for your details when you start it.
    ("form", N_("Fill a form for me")),
)


# How many of your most visited sites New Tab shows.
TOP_SITES = 8
# Sites' icons kept for their tiles (per profile), and the largest one.
MAX_SITE_ICONS = 200
MAX_ICON_BYTES = 64 * 1024


def site_host(text):
    """A site as top sites names it: its host, without www. ("" if none)."""
    host = QUrl(text if "//" in text else "https://" + text).host().lower()
    return host.removeprefix("www.") if re.fullmatch(r"[a-z0-9.-]+", host) else ""


def site_name(site):
    """A site's short name for its tile: news.ycombinator.com is ycombinator,
    www.bbc.co.uk is bbc (its full name shows on hover)."""
    labels = site.split(".")
    if re.fullmatch(r"[0-9.]+", site):
        return site  # An address, not a name.
    if len(labels) > 2 and len(labels[-1]) == 2 and len(labels[-2]) <= 3:
        labels = labels[:-1]  # co.uk, com.au…
    return labels[-2] if len(labels) > 1 else site


# A language's or a phone's version of a site (en.wikipedia.org,
# m.youtube.com) is the same site: one tile.
EDITION = re.compile(r"[a-z]{2}|m|mobile")


def site_group(site):
    """The site a host's visits count for: en.wikipedia.org and
    m.wikipedia.org count for wikipedia.org (bbc.co.uk stays itself)."""
    labels = site.split(".")
    while (
        len(labels) > 2
        and EDITION.fullmatch(labels[0])
        and not (len(labels) == 3 and len(labels[-1]) == 2 and len(labels[-2]) <= 3)
    ):
        labels = labels[1:]
    return ".".join(labels)


def top_sites(entries, hidden=(), count=TOP_SITES):
    """Your most visited sites, from history: [(site, address)], the site
    with the most visits to its pages first (the latest visit breaks ties).
    A site's editions are one site (wikipedia.org and en.wikipedia.org were
    two tiles); each opens at the front page of the one you visit most."""
    sites, hosts = {}, {}
    for entry in entries:
        host = site_host(entry.url)
        site = site_group(host) if host else ""
        if not site or site in hidden or host in hidden:
            continue
        visits, latest = sites.get(site, (0, 0.0))
        sites[site] = (visits + entry.visits, max(latest, entry.time))
        known = hosts.setdefault(site, {})
        front = f"{QUrl(entry.url).scheme()}://{QUrl(entry.url).host()}/"
        known[front] = known.get(front, 0) + entry.visits
    ranked = sorted(sites.items(), key=lambda item: (-item[1][0], -item[1][1]))
    return [(site, max(hosts[site], key=hosts[site].get)) for site, _ in ranked[:count]]


def part_of_a_site(site):
    """Whether a host names one part of a larger site (chromewebstore.google.com,
    docs.google.com, news.bbc.co.uk) rather than the site itself."""
    if re.fullmatch(r"[0-9.]+", site):
        return False
    labels = site.split(".")
    if len(labels) > 2 and len(labels[-1]) == 2 and len(labels[-2]) <= 3:
        labels = labels[:-1]  # co.uk, com.au…
    return len(labels) > 2


# What sites put between a page's own title and their name.
TITLE_SEPARATOR = re.compile(r" [-|—–·:] ")


def title_name(pages):
    """The name a site ends its pages' titles with ("… - Chrome Web Store"):
    the commonest short last part after a separator, or ""."""
    counts = {}
    for entry in pages:
        parts = TITLE_SEPARATOR.split((entry.title or "").strip())
        last = parts[-1].strip() if len(parts) > 1 else ""
        if 0 < len(last) <= 24:
            counts[last] = counts.get(last, 0) + max(1, entry.visits)
    return max(counts, key=counts.get) if counts else ""


def site_title(site, entries):
    """A site's name for its tile, as people know it: the site's own way of
    writing it in its pages' titles ("DuckDuckGo", "Wikipedia"), or its front
    page's short title ("Hacker News"), else its short name capitalised. A
    part of a larger site goes by the name its titles give it ("Chrome Web
    Store", not "Google": power review, r11)."""
    short = site_name(site)
    pages = [
        e for e in entries if site_host(e.url) and site_group(site_host(e.url)) == site
    ]
    named = title_name(pages) if part_of_a_site(site) else ""
    if named:
        return named
    wanted = re.compile(rf"(?<![\w]){re.escape(short)}(?![\w])", re.IGNORECASE)
    for entry in sorted(pages, key=lambda e: -e.visits):
        found = wanted.search(entry.title or "")
        if found and not found.group().islower():
            return found.group()
    for entry in pages:
        if QUrl(entry.url).path() in ("", "/"):
            first = re.split(r" [-|—·:] ", (entry.title or "").strip())[0]
            if 0 < len(first) <= 24:
                return first
    return short[:1].upper() + short[1:]


# A pin, for a top site's Pin button (filled once pinned, by CSS).
PIN_ICON = (
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3h6l-1 6 3 3v2h-4v6'
    'l-1 1-1-1v-6H7v-2l3-3z"/></svg>'
)


def site_hue(site):
    """A hue for a site's letter tile, from its name: the same every time."""
    from zlib import crc32

    return crc32(site.encode()) % 360


def top_sites_offer():
    """Where top sites would be, for a profile whose New Tab settings were
    saved while they were off by default: a one-time offer to show them,
    answered by Show them or No thanks (Customize turns them on or off
    later too)."""
    question = tr_html("Show the sites you visit most here?")
    return (
        '<div class="top-sites-offer" role="group" aria-labelledby="top-sites-offer">'
        f'<span id="top-sites-offer">{question}</span>'
        '<a class="offer-yes" href="steed://action/topsites-offer?show=1">'
        f"{tr_html('Show them')}</a>"
        '<a class="offer-no" href="steed://action/topsites-offer?show=0">'
        f"{tr_html('No thanks')}</a></div>"
    )


def top_sites_row(settings, entries, private, icons=None):
    """New Tab's row of your sites: those you pinned first, then your most
    visited, each with a Pin (or Unpin) and a × to remove it on hover, and
    the site's icon when Steed knows it (icons: site to PNG data URL), else
    its first letter."""
    if private or not settings.get("top_sites"):
        return ""
    pinned = [
        (site_host(site), address)
        for site, address in settings.get("pinned_sites", ())
        if site_host(site)
    ][:TOP_SITES]
    hidden = set(settings.get("hidden_sites", ())) | {site for site, _ in pinned}
    found = top_sites(entries, hidden, TOP_SITES - len(pinned))
    if not found and not pinned:
        # Six ghost tiles where they will appear (shimmering, by CSS).
        said = tr_attr("The sites you visit most will appear here.")
        ghosts = "".join(
            f'<span class="ghost-tile" style="--i: {number}"><span class="face">'
            '</span><span class="label"></span></span>'
            for number in range(6)
        )
        return (
            f'<div class="top-sites ghosts" role="img" aria-label="{said}"'
            f' title="{said}">{ghosts}</div>'
        )
    icons = icons or {}

    def face(site, address):
        # Its icon, as the site or the edition it opens showed it; else its
        # first letter on a colour of its own, the same each time (a grey
        # "W" for Wikipedia read as unfinished: design review, 2026-12-02).
        data = icons.get(site) or icons.get(site_host(address), "")
        if isinstance(data, str) and data.startswith("data:image/png;base64,"):
            return f'<span class="letter" aria-hidden="true"><img src="{escape(data, quote=True)}" alt=""></span>'
        return (
            f'<span class="letter initial" style="--hue: {site_hue(site)}"'
            f' aria-hidden="true">{escape(site_name(site)[0].upper())}</span>'
        )

    def tile(site, address, on):
        if on:
            pin = "topsite-unpin?" + urlencode({"site": site})
            said = fill(tr("Unpin {site} from New Tab"), site=site)
        else:
            pin = "topsite-pin?" + urlencode({"site": site, "address": address})
            said = fill(tr("Pin {site} to New Tab"), site=site)
        remove = escape(fill(tr("Remove {site} from top sites"), site=site))
        marked = ' class="pinned"' if on else ""
        return (
            f"<li{marked}>"
            f'<a class="site" href="{escape(address, quote=True)}"'
            f' title="{escape(site)}" data-site="{escape(site, quote=True)}">'
            f"{face(site, address)}"
            f'<span class="name">{escape(site_title(site, entries))}</span></a>'
            f'<a class="pin" href="steed://action/{escape(pin, quote=True)}"'
            f' title="{escape(said)}" aria-label="{escape(said)}"'
            f' aria-pressed="{"true" if on else "false"}">{PIN_ICON}</a>'
            f'<a class="remove" href="steed://action/topsite-remove?{urlencode({"site": site})}"'
            f' title="{remove}"'
            f' aria-label="{remove}">×</a></li>'
        )

    tiles = "".join(tile(site, address, True) for site, address in pinned) + "".join(
        tile(site, address, False) for site, address in found
    )
    return (
        f'<ul class="top-sites" aria-label="{tr_attr("Your top sites")}">{tiles}</ul>'
    )


def errand_links(settings, private, ready=True):
    """The errands under New Tab's search box; none in incognito, and none
    until an assistant is set up (they would only lead to an error)."""
    if private or not ready or not settings.get("errands", True):
        return ""
    return (
        f'<nav class="errands" aria-label="{tr_attr("Ask your assistant")}">'
        + "".join(
            f'<a href="steed://action/errand?name={name}">'
            f'<svg viewBox="0 0 24 24" aria-hidden="true">{ERRAND_ICONS[name]}</svg>'
            f"<span>{tr_html(label)}</span></a>"
            for name, label in ERRANDS
        )
        + "</nav>"
    )


# A card's icon buttons (+, ⋯, ↻).
CARD_ICONS = {
    "add": '<path d="M12 5v14M5 12h14"/>',
    "more": '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/>'
    '<circle cx="19" cy="12" r="1.2"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
}


def card_button(action, label, icon):
    """An icon button in a card's header: a Steed action, named on hover."""
    return (
        f'<a class="card-button" href="steed://action/{action}" title="{label}"'
        f' aria-label="{label}"><svg viewBox="0 0 24 24" aria-hidden="true">'
        f"{CARD_ICONS[icon]}</svg></a>"
    )


def section(title, items, empty, action="", *, identifier=""):
    links = "".join(
        f'<li><a href="{escape(url, quote=True)}"><span>{escape(title)}</span><span class="arrow" aria-hidden="true">↗</span></a></li>'
        for title, url in items
    )
    content = f'<ul class="links">{links}</ul>' if links else f"<p>{escape(empty)}</p>"
    return f'<section class="card" id="{identifier}"><div class="section-head"><h2>{title}</h2><span class="section-actions">{action}</span></div>{content}</section>'


def clean_html(value):
    if (
        not isinstance(value, str)
        or "\x00" in value
        or len(value.encode("utf-8")) > MAX_HTML_BYTES
    ):
        raise ValueError("Use an HTML page of at most 256 KB without null bytes")
    return value


class StartPageHandler(webengine.SchemeHandler):
    def __init__(self, pages, profile_name, parent):
        super().__init__(parent)
        self.pages, self.profile_name = pages, profile_name
        self.api = PageApi(pages, profile_name, self)

    def handle(self, request):
        endpoint = api_endpoint(request.url)
        if endpoint is not None:
            self.api.handle(request, endpoint)
            return
        app = app_id(request.url)
        if app is not None:
            # Panel apps load only directly (never from another page).
            if request.method != b"GET" or not request.initiator.isEmpty():
                request.fail("denied")
                return
            try:
                data = self.pages.render_app(self.profile_name, app)
            except (OSError, ValueError):
                request.fail("failed")
                return
            request.reply(b"text/html", data)
            return
        yours = your_page_name(request.url)
        if yours is not None:
            # Your own page: opened directly, or from another of your pages.
            initiator = request.initiator
            if request.method != b"GET" or (
                not initiator.isEmpty() and initiator.scheme() != "steed"
            ):
                request.fail("denied")
                return
            try:
                if self.pages.your_page(self.profile_name, yours) is None:
                    data = self.pages.render_missing(self.profile_name, yours)
                else:
                    data = self.pages.render_yours(self.profile_name, yours)
            except (OSError, ValueError):
                request.fail("failed")
                return
            request.reply(b"text/html", data)
            return
        # A #fragment picks a place in the page (Welcome's steps); it never
        # changes what is served.
        name = action_page(request.url)
        initiator = request.initiator
        if (
            name is None
            or request.method != b"GET"
            or (not initiator.isEmpty() and action_page(initiator) is None)
        ):
            request.fail("denied")
            return
        try:
            data = self.pages.render(self.profile_name, name, engine=self.parent())
        except (OSError, ValueError):
            request.fail("failed")
            return
        request.reply(b"text/html", data)
