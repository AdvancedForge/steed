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

from browser import webengine
from browser.bookmark_format import (
    MAX_BOOKMARKS,
    bookmark_name,
    export_bookmarks,
    parse_bookmarks,
)
from browser.config import agent_features
from browser.utils import load_json, save_json
from services.command_broker import require_owner_thread
from services.page_api import PageApi, api_endpoint
from services.page_style import BROWSER_COLOURS, BROWSER_COLOURS_LABEL, ROOT_CSS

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


def workspace_name(text):
    """Resolve maintained workspaces separately from authored start pages."""
    if not isinstance(text, str):
        return None
    for name in WORKSPACES:
        if text in ("steed:" + name, "steed://" + name, "steed://" + name + "/"):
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
    """A profile's name as people read it: Steed's own is Global."""
    return {"global": "Global", "search": "Incognito"}.get(name, name)


# What Global is, in the same words wherever people meet it (the profile
# button, Settings → Profile, Style, New Tab): "Global profile" went
# unexplained (round 8; both design reviews, 2026-12-02). Global is the
# profile Steed comes with, whichever profile it starts with.
GLOBAL_EXPLAINED = "Global is the profile Steed comes with."
# What profiles are, where they first appear (the profile button, Settings →
# Profile): "Global" and "Global (this window)" went unexplained.
PROFILES_EXPLAINED = (
    "Each profile keeps its own sign-ins, history and tabs. " + GLOBAL_EXPLAINED
)
# Which profiles a setting is for, in the same words wherever it is said:
# "this profile only" or "every profile" (Settings' Colours said "this
# profile's windows" over a footer saying "every profile").
SCOPE_THIS = "This profile only"
SCOPE_EVERY = "Every profile"


def profile_named(profile):
    """A profile as a scope names it: "Global, the one Steed comes with",
    "Work", or incognito."""
    if profile == "global":
        return "Global, the one Steed comes with"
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
        return "Incognito", ""
    if profiles < 2:
        return "", ""
    name = profile_title(profile)
    return (
        f"Profile: {name}",
        f"This window uses {profile_named(profile)}: its own bookmarks, history, "
        "sign-ins and New Tab. Switch with the profile button in the toolbar.",
    )


MAX_YOUR_PAGES = 30
MISSING_PAGE_CSS = (
    "body{margin:0;background:var(--bg);color:var(--ink);"
    "font:16px/1.5 system-ui,sans-serif}"
    "main{max-width:560px;margin:18vh auto;padding:0 24px}"
    "h1{font-size:26px;line-height:1.25;margin:0 0 12px}p{color:var(--muted)}"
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
    from browser.access_levels import PAGE_CAPABILITIES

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
    from services.newtab_photo import PERIODS

    layout = value.get("layout", DEFAULT_SETTINGS["layout"])
    background = value.get("background", DEFAULT_SETTINGS["background"])
    color = value.get("color", "")
    every = value.get("photo_every", DEFAULT_SETTINGS["photo_every"])
    match_theme = value.get("match_theme", True)
    if type(match_theme) is not bool:
        raise ValueError("Choose whether the browser matches the background")
    from services.newtab_photo import SOURCES, STYLES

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
        from services.news_feed import NewsFeeds

        self.news = NewsFeeds(self)
        self.news.changed.connect(self.news_changed.emit)
        from services.newtab_photo import NewTabPhotos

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
            profile == "search"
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
        if profile == "search":
            return None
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
        if profile == "search":
            raise ValueError("Choose a normal display profile")
        return self.registry.approval_profile_key("existing:" + profile, create=create)

    def state(self, profile):
        require_owner_thread(self)
        if profile not in self._states:
            path = self.path(profile)
            raw = load_json(path, {}) if path is not None else {}
            raw = raw if isinstance(raw, dict) else {}
            defaults = INCOGNITO_SETTINGS if profile == "search" else DEFAULT_SETTINGS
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
        state["settings"] = clean_settings(settings)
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
        if profile == "search":
            raise ValueError("Incognito windows have no panel apps.")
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
        if profile == "search":
            raise ValueError("Incognito windows have no pages of their own.")
        page = clean_your_page({"name": name, "title": title, "html": html})
        state = self.state(profile)
        # Editing a page keeps what you allowed it; a new name starts with none.
        old = next((p for p in state["pages"] if p["name"] == replacing), None)
        page["allowed"] = (
            list(old.get("allowed", [])) if old and old["name"] == page["name"] else []
        )
        pages = [p for p in state["pages"] if p["name"] != replacing]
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
        pointing to Settings → Everything, where every Steed page is listed:
        not Chromium's white "This site can't be reached" (power review,
        round 10)."""
        styles = self.registry.page_style
        root_css = ROOT_CSS.read_text(encoding="utf-8") + styles.css(profile)
        return (
            '<!doctype html><html data-theme="'
            + ("dark" if styles.dark(profile) else "light")
            + '"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;; base-uri &apos;none&apos;; object-src &apos;none&apos;; form-action &apos;none&apos;">'
            + "<title>No such page</title><style>"
            + root_css
            + MISSING_PAGE_CSS
            + "</style></head><body><main><h1>There is no steed:"
            + escape(name)
            + " page</h1><p>Steed's own pages are all listed in Settings, under"
            + " Everything, and the pages you made under Your pages.</p><p>"
            + '<a class="button" href="steed://everything/">Open Settings → '
            + "Everything</a></p></main></body></html>"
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

    def render(self, profile, name):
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
        private = profile == "search"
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
                sections=self.sections(profile, state) if classic else None,
            )
        from services.welcome_questions import answers

        body = welcome_steps(
            state["settings"]["background"],
            styles.get(profile)["glass"],
            installed_assistants(),
            answers(self.registry.config),
            agents=agent_features(self.registry.config),
        )
        css = (
            Path(__file__).resolve().parents[1] / "ui" / "assets" / "start_page.css"
        ).read_text(encoding="utf-8")
        css += root_css + PAGES_CSS + ONBOARD_CSS
        theme = "dark" if styles.dark(profile) else "light"
        private_note = " · Temporary; nothing is saved" if private else ""
        if private:
            profile_help = ""  # Said in full beside it.
        template = Template(
            (
                Path(__file__).resolve().parents[1]
                / "ui"
                / "assets"
                / "start_page.html"
            ).read_text(encoding="utf-8")
        )
        from ui.lumen import level

        return template.substitute(
            theme=theme,
            effects=level(self.registry.config),
            title="Welcome to Steed",
            css=css,
            body=body,
            # The ☰ menu is the toolbar's, one for every page.
            menu="",
            profile=escape(profile_label + private_note),
            profile_help=escape(profile_help),
            body_class="onboarding",
        ).encode()

    def sections(self, profile, state):
        """Classic New Tab's sections, in your order, as cards."""
        cards = []
        for module in state["settings"]["modules"]:
            if module == "bookmarks":
                cards.append(
                    section(
                        "Bookmarks",
                        [(b["title"], b["url"]) for b in state["bookmarks"][:24]],
                        "Save a page with Ctrl+D.",
                        card_button("bookmark", "Add a bookmark", "add")
                        + card_button("bookmarks", "Manage all bookmarks", "more"),
                    )
                )
            elif module == "recent":
                entries = self.registry.closed_tabs.entries(profile)[:10]
                cards.append(
                    section(
                        "Recently closed",
                        [
                            (
                                c.state.title or c.state.url,
                                "steed://action/reopen?"
                                + urlencode({"id": c.state.tab_id}),
                            )
                            for c in entries
                        ],
                        "Tabs you close will appear here during this session.",
                    )
                )
            elif module == "history":
                entries = self.registry.get_history(profile).entries()[:10]
                cards.append(
                    section(
                        "Recent visits",
                        [(e.title, e.url) for e in entries],
                        "Your recent visits will appear here.",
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
        private = profile == "search"
        glass = styles.get(profile)["glass"]
        classic = sections is not None
        from ui.lumen import level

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
                    placeholder=' placeholder="Search or enter a web address"'
                    if private or settings["search_hint"]
                    else ""
                ),
                sections=f'<div class="sections">{sections}</div>' if sections else "",
                theme="dark" if dark else "light",
                effects=level(self.registry.config),
                css=css,
                live=live,
                scrim=" ".join(
                    name for name, on in (("scrim", scrim), ("glass", glass)) if on
                ),
                svg=REFRACT_SVG if glass else "",
                # Incognito says what it means under the search box (it has
                # no errands: agents are not available there).
                errands=INCOGNITO_NOTE
                if private
                else errand_links(settings, private, agents and self.assistant_ready())
                + self._top_sites(profile, settings, private),
                credit=credit,
            )
            .encode()
        )

    def _top_sites(self, profile, settings, private):
        """New Tab's top sites, with the icons known."""
        if private or not settings.get("top_sites"):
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
            from ui.chrome_style import tint_colors

            toolbar, accent = tint_colors(tint, dark)
            # Browser colours the user fixed in Style win here too.
            chosen = styles.get(profile)["chrome"]
            toolbar = chosen.get("toolbar", toolbar)
            accent = chosen.get("accent", accent)
            # After the theme's own palette, so they win; your own CSS,
            # after them, still has the last word.
            from ui.contrast import text_on

            css += f":root {{ --accent: {accent}; --on-accent: {text_on(accent)}; }}"
            if dark:  # The search box and panel in the browser's colour too.
                css += (
                    f":root {{ --surface: {toolbar};"
                    f" --border: {accent}66;"
                    f" --soft: color-mix(in srgb, {accent} 28%, {toolbar}); }}"
                )
        from services.page_style import with_own_css

        return css + with_own_css(styles.get(profile)["css"]), credit, scrim

    def assistant_ready(self) -> bool:
        """An assistant is set up: a model, a coding agent installed here, an
        ACP agent or a chatbot website (without starting the agent service)."""
        from services.agent_once import helper_choices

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

        from services.newtab_photo import theme_color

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
        from services.newtab_photo import PERIODS, SOURCES, STYLES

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

        from services.newtab_photo import theme_color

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

            from services.newtab_photo import theme_color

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
            "News",
            items,
            status,
            card_button("refresh-news", "Refresh the news", "refresh"),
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
    ("local", "On this computer", "A local model: private, free, offline."),
    ("key", "With your API key", "OpenAI, Anthropic, Gemini, OpenRouter…"),
    ("coding", "A coding agent", "Codex, Claude Code or another on this computer."),
    ("website", "A chatbot website", "ChatGPT, Claude or Gemini in the sidebar."),
    ("cloud", "A cloud agent", "claude.ai or ChatGPT through a private link."),
)


def assistant_cards(ready=()):
    """Links into each setup; ready names what is already on this computer."""
    cards = "".join(
        f'<a class="assistant" href="steed://action/assistant?kind={kind}">'
        f"<strong>{escape(title)}</strong><span>{escape(text)}</span></a>"
        for kind, title, text in ASSISTANT_CARDS
    )
    note = (
        f'<p class="ready">Already on this computer: {escape(" and ".join(ready))}. '
        + ("Choose one" if len(ready) > 1 else "Choose it")
        + " in the agent panel.</p>"
        if ready
        else ""
    )
    return f'<div class="assistants">{cards}</div>{note}'


def installed_assistants():
    import shutil

    return [
        name
        for name, program in (("Codex", "codex"), ("Claude Code", "claude"))
        if shutil.which(program)
    ]


def welcome_questions(given):
    """Welcome's quick questions, with what each answer sets."""
    from html import escape

    from services.welcome_questions import EFFECTS, QUESTIONS

    parts = []
    for key, question, choices in QUESTIONS:
        chosen = given.get(key)
        options = "".join(
            f'<a class="answer{" on" if value == chosen else ""}"'
            f' aria-pressed="{str(value == chosen).lower()}"'
            f' href="steed://action/welcome-answer?q={key}&amp;a={value}">'
            f"{escape(label)}</a>"
            for value, label in choices
        )
        # Always there (empty until answered), so answering never moves the
        # questions below it.
        said = (
            f'<p class="sets">{escape(EFFECTS[key][chosen][4]) if chosen else ""}</p>'
        )
        parts.append(
            f'<h2 class="choice">{escape(question)}</h2>'
            f'<div class="answers" role="group" aria-label="{escape(question)}">'
            f"{options}</div>{said}"
        )
    return "".join(parts)


def welcome_steps(background, glass, ready=(), given=None, agents=True):
    """Getting started in four calm steps, one idea each: the look, a few
    questions, your things from another browser, your agent (or, with agent
    features off, how to bring them back). No script: the address's
    #fragment picks the step (and survives the page being shown again)."""

    def tile(label, href, kind, on):
        state = " on" if on else ""
        chosen = '<span class="chosen">Chosen</span>' if on else ""
        return (
            f'<a class="tile {kind}{state}" aria-pressed="{str(bool(on)).lower()}"'
            f' href="{href}"><span class="tile-art"></span>'
            f'<span class="tile-label">{label}{chosen}</span></a>'
        )

    return (
        '<div class="onboard">'
        # First in the page (and beside the step names on every step): the
        # way past all of it, with Steed's defaults (all three reviewers
        # missed a small "Skip the tour" in the corner).
        '<a class="skip" href="steed://action/start" title="Start browsing now with '
        "Steed's defaults. Welcome stays in Settings → Everything.\">"
        "I'll explore myself</a>"
        '<ol class="steps" aria-label="Getting started">'
        '<li><a href="#look">Look</a></li><li><a href="#you">You</a></li>'
        '<li><a href="#bring">Your things</a></li>'
        f'<li><a href="#agent">{"Agent (optional)" if agents else "Agent"}</a></li>'
        "</ol>"
        '<section id="look" class="step"><h1>Welcome to Steed.</h1>'
        "<p>First, how should it look? You can change it any time.</p>"
        '<h2 class="choice">Background</h2>'
        '<div class="tiles">'
        + tile(
            "Photo",
            "steed://action/newtab-set?background=photo",
            "photo",
            background == "photo",
        )
        + tile(
            "Colour",
            "steed://action/newtab-set?background=color",
            "colour",
            background == "color",
        )
        + "</div>"
        # Glass is on or off with either background, so it is a switch.
        + f'<a class="switch{" on" if glass else ""}" role="switch"'
        f' aria-checked="{str(bool(glass)).lower()}"'
        f' href="steed://action/newtab-set?glass={"0" if glass else "1"}">'
        '<span class="switch-text"><strong>Liquid glass</strong>'
        "<span>See-through bars and panels over the page</span></span>"
        '<span class="track"><span class="knob"></span></span>'
        f'<span class="state">{"On" if glass else "Off"}</span></a>'
        + '<div class="actions"><a class="button" href="#you">Next</a></div></section>'
        '<section id="you" class="step"><h1>Four quick questions.</h1>'
        "<p>So Steed starts out the way you like. Answer any, or none; "
        "everything can be changed later in Settings.</p>"
        + welcome_questions(given or {})
        + '<div class="actions"><a class="button" href="#bring">Next</a></div></section>'
        '<section id="bring" class="step"><h1>Bring your things.</h1>'
        "<p>Bookmarks and history from another browser on this computer, or "
        "a bookmarks file you exported from any browser. Passwords come from "
        "a file you export there.</p>"
        '<div class="actions"><a class="button" href="steed://action/import">'
        "Import from a browser…</a>"
        '<a class="button secondary" href="steed://action/import-file">'
        "Import a bookmarks file…</a></div>"
        # The agent step is skipped on its own: browsing starts here.
        '<div class="actions then"><a class="button secondary" '
        'href="steed://action/start">Start browsing</a>'
        + (
            '<a class="later" href="#agent">Next: an assistant (optional)</a>'
            if agents
            else '<a class="later" href="#agent">Next</a>'
        )
        + "</div></section>"
        + (
            AGENT_STEP + assistant_cards(ready) + AGENT_ACTIONS + AGENT_TOUR
            if agents
            else PLAIN_STEP
        )
        + "</div>"
    )


AGENT_STEP = (
    '<section id="agent" class="step"><h1>Bring an assistant, or don\'t.</h1>'
    "<p>Steed works fully without one. If you would like help, any assistant "
    "you like works here and gets the same tools. How much it asks first is "
    "yours to choose in Settings → Agents; at first it asks before it uses "
    "your own tabs or sign-ins, presses a button or sends a form, and reading "
    "public websites in a private window doesn't ask. Codex and Claude Code "
    "can also search the web with their own tools, outside Steed (Agent "
    "permissions turns that off).</p>"
)
AGENT_ACTIONS = (
    '<div class="actions"><a class="button" href="steed://action/start">Start browsing</a>'
    '<a class="button secondary" href="steed://action/agents">Open the agent panel</a>'
    '<a class="button secondary" href="#tour">What can it do?</a></div></section>'
)
# Agent features off (Never, a plain browser): the way back, not assistants.
PLAIN_STEP = (
    '<section id="agent" class="step"><h1>A plain browser.</h1>'
    "<p>Agent features are off: no Agents menu, agent sidebar or errands. "
    "Settings → Agents → Agent features brings them back whenever you like.</p>"
    '<div class="actions"><a class="button" href="steed://action/start">Start browsing</a>'
    "</div></section>"
)

# Welcome → What can it do? (also Agents → What Can My Assistant Do?): the
# few things worth knowing, each where you find it, in short sentences
# (round 9, ai: "long, packed paragraphs"); the rest is in the Agents menu
# and Settings → Agents.
TOUR = (
    (
        "Ask about any page",
        "Right-click → Ask Agent ▸ About This Page, or type @ in the address bar: "
        "the page in front of you goes with your question.",
    ),
    (
        "Hand it errands",
        "Right-click → Ask Agent ▸ fills in forms and pulls out facts. New "
        "Tab suggests a few too: if you don't see them, turn them on in its "
        "Customize → More options → Suggestions.",
    ),
    (
        "It asks you first",
        "A popup asks before it uses your own tabs or sign-ins, presses a "
        "button or sends a form. Reading public websites in a private window "
        "doesn't ask. How much agents ask first (Settings → Agents) changes "
        "that, from Always ask to YOLO (nothing asks). Codex and Claude Code "
        "also search the web with their own tools, outside Steed.",
    ),
    (
        "Keep an eye on things",
        "Right-click → Ask Agent ▸ Watch This Page: it tells you when the page "
        "changes the way you care about.",
    ),
    (
        "See what it did",
        "Agents → Agent Activity: each day's sites, steps and permissions, and "
        "the cost its app reported.",
    ),
)
AGENT_TOUR = (
    '<section id="tour" class="step"><h1>What your assistant can do.</h1>'
    "<p>Five things worth knowing. Everything else waits in the Agents menu.</p>"
    '<dl class="tour">'
    + "".join(f"<dt>{title}</dt><dd>{text}</dd>" for title, text in TOUR)
    + "</dl>"
    # The last step: the way out is here, not a page back.
    '<div class="actions"><a class="button" href="steed://action/start">'
    "Start browsing</a>"
    '<a class="button secondary" href="#agent">Back</a></div></section>'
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
        hero.textContent = twelve
          ? `${hour % 12 || 12}:${minutes} ${hour < 12 ? "AM" : "PM"}`
          : `${String(hour).padStart(2, "0")}:${minutes}`;
      } else {
        hero.textContent = hour >= 5 && hour < 12 ? "Good morning"
          : hour >= 12 && hour < 18 ? "Good afternoon" : "Good evening";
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
                f' href="{address}">{text}</a>'
            )
        return (
            f'<div class="setting"><span class="setting-label" id="{ident}">'
            f"{label}</span>"
            f'<div class="steed-segmented" role="radiogroup" aria-labelledby="{ident}">'
            + "".join(links)
            + "</div></div>"
        )

    shown = (("1", "Shown"), ("0", "Hidden"))

    def tile(label, href, kind, current):
        on = " on" if current else ""
        return (
            f'<a class="tile {kind}{on}" role="button"'
            f' aria-pressed="{str(bool(current)).lower()}"'
            f' href="{href}"><span class="tile-art"></span><span>{label}</span></a>'
        )

    background = settings["background"]
    parts = [
        '<div class="tiles">',
        tile(
            "Photo",
            "steed://action/newtab-set?background=photo",
            "photo",
            background == "photo",
        ),
        tile(
            "Colour",
            "steed://action/newtab-set?background=color",
            "colour",
            background == "color",
        ),
        tile(
            "Your image", "steed://action/newtab-image", "image", background == "image"
        ),
        "</div>",
    ]
    if background == "photo":
        parts.append(
            '<div class="choices quick">'
            '<a class="pill primary" href="steed://action/newtab-photo">New photo</a>'
        )
        if photo is not None:
            saved = photo["favourite"] or photo["source"] == "favourites"
            parts.append(
                '<span class="pill on">♥ Saved</span>'
                if saved
                else '<a class="pill" href="steed://action/newtab-favourite">♡ Save</a>'
            )
            if photo["source"] == "online":
                parts.append(
                    '<a class="pill" href="steed://action/newtab-block">Skip this one</a>'
                )
        parts.append("</div>")
    if background == "color":
        parts.append('<div class="swatches">')
        parts.append(
            f'<a class="swatch theme{" on" if not settings["color"] else ""}"'
            ' href="steed://action/newtab-set?color=" title="Follow the theme"'
            ' aria-label="Follow the theme"></a>'
        )
        for color in SWATCHES:
            on = " on" if settings["color"] == color else ""
            parts.append(
                f'<a class="swatch{on}" style="background:{color}" title="{color}"'
                f' aria-label="{color}"'
                f' href="steed://action/newtab-set?color={quote(color, safe="")}"></a>'
            )
        parts.append("</div>")
    parts.append('<div class="look">')
    parts.append(
        segmented(
            "Liquid glass", "glass", (("1", "On"), ("0", "Off")), "1" if glass else "0"
        )
    )
    top = settings.get("top_sites", True)
    parts.append(segmented("Top sites", "top_sites", shown, "1" if top else "0"))
    hero = settings.get("hero", "name")
    parts.append(
        segmented(
            "Above the search box",
            "hero",
            (
                ("name", "Steed"),
                ("clock", "Clock"),
                ("greeting", "Greeting"),
                ("words", "Words"),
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
            f' maxlength="{MAX_HERO_TEXT}" placeholder="Your words, or none"'
            ' aria-label="Your words above the search box" autocomplete="off">'
            '<button class="pill primary" type="submit">Set</button></form>'
        )
    parts.append("</div>")

    more = []
    if background == "photo":
        source = settings["photo_source"]
        folder = settings["photo_folder"]
        more.append(
            segmented(
                "Photos from",
                "photo_source",
                (
                    ("online", "Online"),
                    ("mine", "Yours"),
                    # No folder yet: choosing one comes first.
                    ("folder", "Folder")
                    if folder
                    else ("folder", "Folder…", "steed://action/newtab-folder"),
                    ("favourites", "Saved"),
                ),
                source,
            )
        )
        more.append('<div class="choices photo-tools">')
        more.append(
            '<a class="pill" href="steed://action/newtab-add-photos">Add photos…</a>'
        )
        if folder:
            more.append(
                '<a class="pill" href="steed://action/newtab-folder">Change folder…</a>'
            )
        more.append("</div>")
        if folder and source == "folder":
            more.append(f'<p class="folder">{escape(Path(folder).name)}</p>')
        more.append(
            segmented(
                "Photo",
                "photo_style",
                (("color", "Colour"), ("grayscale", "Black &amp; white")),
                settings["photo_style"],
            )
        )
        more.append(
            segmented(
                "New photo every",
                "photo_every",
                (
                    ("new_tab", "Tab"),
                    ("hourly", "Hour"),
                    ("6h", "6 hours"),
                    ("daily", "Day"),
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
        segmented("Suggestions", "errands", shown, "1" if errands else "0")
    )
    hint = settings.get("search_hint", True)
    more.append(
        segmented("Hint in the search box", "search_hint", shown, "1" if hint else "0")
    )
    more.append(
        segmented(
            "Layout",
            "layout",
            (("simple", "Simple"), ("classic", "Classic")),
            settings["layout"],
        )
    )
    more.append(
        # Hidden, Customize is in the ☰ menu ("This button: On its own / In
        # the ☰ menu" didn't say which button: design review, 2026-12-02).
        segmented(
            "Show settings button",
            "gear_in_menu",
            (("0", "Shown"), ("1", "Hidden")),
            "1" if hidden else "0",
        )
    )
    more.append(
        '<a class="more" href="steed://action/customize">All New Tab settings…</a>'
    )
    parts.append(
        f'<details class="more-options"{" open" if more_open else ""}>'
        "<summary>More options</summary>" + "".join(more) + "</details>"
    )
    # One button (a pencil, named as you point at it): the gear and a second
    # ☰ menu of New Tab's own sat side by side (design review, 2026-12-02).
    summary = (
        '<summary class="customize-button" title="Customize New Tab"'
        ' aria-label="Customize New Tab">' + PENCIL + '<span class="customize-label"'
        ' aria-hidden="true">Customize</span></summary>'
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
body { margin: 0; color: var(--ink); font: 16px/1.5 system-ui, sans-serif; background:
  var(--newtab-gradient, none), var(--newtab-color, var(--bg)); background-size: cover;
  display: flex; flex-direction: column; isolation: isolate; }
body::before { content: ""; position: fixed; inset: 0; z-index: -2;
  background-image: var(--newtab-image, none); background-size: cover; background-position: center; }
body.scrim::after { content: ""; position: fixed; inset: 0; z-index: -1;
  background: linear-gradient(#0000004d, #00000026 40%, #00000066); }
body.scrim { color: #fff; }
/* Light mode keeps New Tab light: the photo (or a dark colour) under a pale
   scrim with dark text, as the rest of the light browser (it stayed dark
   navy beside a white sidebar: design review). At its thinnest, 62% white
   keeps the text 4.5:1 over even a black photo. */
:root:not([data-theme=dark]) body.scrim::after {
  background: linear-gradient(#ffffffbf, #ffffff9e 40%, #ffffffc7); }
:root:not([data-theme=dark]) body.scrim { color: var(--ink); }
.corner { position: fixed; top: 14px; right: 18px; display: flex; gap: 8px; align-items: center; z-index: 5; }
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
.customize-button:hover, .customize-button:focus-visible, .customize[open] > .customize-button { padding-right: 14px; }
.customize-button:hover .customize-label, .customize-button:focus-visible .customize-label,
.customize[open] > .customize-button .customize-label { max-width: 120px; margin-left: 7px; opacity: 1; }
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
.search input { flex: 1; min-width: 0; font: inherit; font-size: 17px; color: var(--ink); background: transparent; border: 0; outline: none; }
.errands { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; margin-top: 16px; }
/* Glass chips, an icon each, that read on a light or a dark photo (flat grey
   pills were about 3:1 on a dark one: design review, 2026-12-02). */
.errands a { display: inline-flex; align-items: center; gap: 7px; height: var(--row-menu); padding: 0 14px 0 11px;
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
.credit { position: fixed; left: 16px; bottom: 12px; font-size: 12px; color: inherit; opacity: .8; text-decoration: none; }
.incognito-note { margin: 18px auto 0; max-width: 520px; font-size: 14px; line-height: 1.5; opacity: .85; }
.incognito-note strong { display: block; font-size: 16px; }
.credit:hover { opacity: 1; text-decoration: underline; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); }
.customize { position: relative; }
.customize summary { list-style: none; cursor: pointer; }
.customize summary::-webkit-details-marker { display: none; }
.customize[open] > .customize-button { background: var(--surface); color: var(--ink); }
.panel { position: absolute; right: 0; top: calc(100% + 8px); width: var(--customize-width); padding: 14px 16px 16px;
  border: 1px solid var(--border); border-radius: 16px; background: var(--surface); color: var(--ink);
  box-shadow: 0 12px 40px #0003; text-align: left; font-size: 14px; }
.panel h2 { font-size: 12px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase;
  color: var(--muted); margin: 14px 0 8px; } .panel h2:first-child { margin-top: 0; }
.panel h3 { font-size: 13px; font-weight: 600; margin: 12px 0 6px; color: var(--muted); }
.choices { display: flex; flex-wrap: wrap; gap: 6px; }
.pill { display: inline-block; padding: 5px 11px; border-radius: 999px; border: 1px solid var(--border);
  color: var(--ink); text-decoration: none; font-size: 13px; }
.pill:hover { background: var(--soft); }
.pill.on { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
.swatches { display: grid; grid-template-columns: repeat(6, 28px); gap: 8px; }
.swatch { width: 28px; height: 28px; border-radius: 50%; border: 1px solid var(--border); }
.swatch.on { outline: 2px solid var(--accent); outline-offset: 2px; }
.swatch.theme { background: linear-gradient(135deg, #dfe9ff, #f3e3f7); }
.more { display: block; margin-top: 14px; font-size: 13px; color: var(--accent); }
.photo-tools { margin-top: 8px; } .corner > .customize > .panel { max-height: calc(100vh - 80px); overflow-y: auto; }
/* The panel opens beside the page, never over the search box and the chips
   you are tuning: while it is open the page makes room for it (it covered
   them: design review, 2026-12-02). In a narrow window it rises from the
   bottom instead, and the page moves up. */
:root { --customize-width: 340px; }
/* Under the corner's right edge, whatever buttons sit beside it. */
.corner > .customize { position: static; }
body { transition: padding-right var(--motion-panel) var(--ease-enter); }
body:has(.corner > .customize[open]) { padding-right: calc(var(--customize-width) + 42px); }
@keyframes customize-in { from { opacity: 0; transform: translateX(12px); } }
html:not([data-effects=minimal]) .corner > .customize[open]:not(.kept) > .panel {
  animation: customize-in var(--motion-panel) var(--ease-enter); }
@media (max-width: 719px) {
  body:has(.corner > .customize[open]) { padding-right: 0; }
  body:has(.corner > .customize[open]) main.simple { padding-top: 24px; }
  .corner > .customize > .panel { position: fixed; left: 12px; right: 12px; top: auto; bottom: 12px;
    width: auto; max-height: 50vh; }
} .panel .folder { width: 100%; margin: 2px 0 0; font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
/* Which profile, once there are several (top left, opposite the corner). */
.profile-note { position: fixed; top: 18px; left: 20px; margin: 0; padding: 5px 12px; border-radius: 999px; z-index: 5;
  font-size: 13px; font-weight: 550; background: color-mix(in srgb, var(--surface) 45%, transparent); backdrop-filter: blur(6px); }
/* Your most visited sites: a letter tile each, removable with its ×. */
.top-sites { display: flex; flex-wrap: wrap; justify-content: center; gap: 12px 8px; list-style: none;
  margin: 26px auto 0; padding: 0; max-width: 640px; }
.top-sites li { position: relative; }
.top-sites .site { display: flex; flex-direction: column; align-items: center; gap: 7px; width: 88px;
  color: inherit; text-decoration: none; font-size: 12.5px; }
.top-sites .letter { display: grid; place-items: center; width: 52px; height: 52px; border-radius: 16px;
  font-size: 21px; font-weight: 700; color: var(--ink); background: color-mix(in srgb, var(--surface) 82%, transparent);
  border: 1px solid color-mix(in srgb, var(--border) 60%, transparent); backdrop-filter: blur(10px);
  box-shadow: 0 10px 26px -16px #000a; transition: transform .3s cubic-bezier(.34, 1.45, .64, 1); }
.top-sites .site:hover .letter, .top-sites .site:focus-visible .letter { transform: translateY(-2px); }
/* A name reads whole ("DuckDuckGo", "Hacker News"): two lines before it is cut. */
.top-sites .name { max-width: 100%; text-align: center; line-height: 1.25; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
body.scrim .top-sites .name { text-shadow: 0 1px 6px #0009; }
.top-sites .remove { position: absolute; top: -6px; right: 4px; display: grid; place-items: center; width: 20px; height: 20px;
  border-radius: 50%; font-size: 13px; line-height: 1; color: var(--ink); background: var(--surface); text-decoration: none;
  box-shadow: 0 2px 6px #0004; opacity: 0; transition: opacity .15s; }
.top-sites li:hover .remove, .top-sites li:focus-within .remove { opacity: 1; }
/* Pin keeps a site's tile, first: on hover, and always shown once pinned. */
.top-sites .pin { position: absolute; top: -6px; left: 4px; display: grid; place-items: center; width: 20px; height: 20px;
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
.ghost-tile > span::after { content: ""; position: absolute; inset: 0; transform: translateX(-100%);
  background: linear-gradient(105deg, transparent 20%, color-mix(in srgb, var(--sheen) 30%, transparent) 50%, transparent 80%); }
@keyframes ghost-shimmer { from { transform: translateX(-100%); } 55%, to { transform: translateX(100%); } }
html:not([data-effects=minimal]) .ghost-tile > span::after {
  animation: ghost-shimmer 3.2s var(--ease-enter) calc(var(--i) * 140ms) infinite; }
.top-sites .letter img { width: 28px; height: 28px; border-radius: 6px; }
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
@keyframes steed-sheen { 0%, 100% { background-position: 0 0, 120% 0; } 50% { background-position: 0 0, -20% 0; } }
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
  text-decoration: none; color: inherit; font-size: 13px; font-weight: 500; padding: 0; background: none; }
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
  color: var(--ink); font-size: 13px; font-weight: 600; }
body.glass .more-options > summary { color: inherit; border-color: var(--glass-edge); background: var(--glass-low); }
.more-options > summary::-webkit-details-marker { display: none; }
.more-options > summary::after { content: "›"; margin-left: 6px; display: inline-block; transition: transform .2s; }
.more-options[open] > summary::after { transform: rotate(90deg); }
.more-options h3 { margin: 12px 0 6px; }
/* Arrivals are quick and never blurred: a blurred name read as a page still
   drawing. */
@keyframes mark-in { from { opacity: 0; transform: translateY(10px) scale(.98); } }
@keyframes field-in { from { opacity: 0; transform: translateY(14px) scaleX(.9); } }
@keyframes fade-in { from { opacity: 0; } }
@keyframes drift { from { transform: scale(1.0) translate3d(0, 0, 0); } to { transform: scale(1.07) translate3d(-1.2%, -.8%, 0); } }
html[data-effects=full] .wordmark { animation: mark-in .35s cubic-bezier(.22, 1, .36, 1) both; }
html[data-effects=full] .search { animation: field-in .35s .05s cubic-bezier(.22, 1, .36, 1) both; }
html[data-effects=full] .corner, html[data-effects=full] .credit { animation: fade-in .3s .1s both; }
html[data-effects=full] body::before { animation: fade-in .25s both, drift 60s 0.25s ease-in-out infinite alternate; will-change: transform; }
html[data-effects=balanced] .wordmark, html[data-effects=balanced] .search { animation: fade-in .35s both; }
.panel h3, .panel h2 { text-transform: none; letter-spacing: 0; font-weight: 600; }
@media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
"""

# Welcome: one step at a time (the #fragment chooses; #look first).
ONBOARD_CSS = """
body.onboarding header nav, body.onboarding .browser-menu, body.onboarding footer { display: none; }
.onboard { position: relative; max-width: 620px; margin: 3vh auto 0; padding: 0 24px 40px; }
/* No sideways jump when a step is long enough to scroll. */
html:has(body.onboarding) { scrollbar-gutter: stable; }
.steps { list-style: none; display: flex; gap: 8px; padding: 0; margin: 0 0 26px; }
.steps a { display: block; padding: 6px 14px; border-radius: 999px; color: var(--muted); text-decoration: none;
  font-size: 13px; font-weight: 600; border: 1px solid color-mix(in srgb, var(--border) 70%, transparent); }
.onboard:not(:has(.step:target)) .steps li:nth-child(1) a,
.onboard:has(#look:target) .steps li:nth-child(1) a, .onboard:has(#you:target) .steps li:nth-child(2) a,
.onboard:has(#bring:target) .steps li:nth-child(3) a,
.onboard:has(#agent:target) .steps li:nth-child(4) a { color: var(--ink); background: var(--soft); border-color: transparent; }
/* A step opens at the top of the page, not scrolled to its heading. */
.step { display: none; scroll-margin-top: 100vh; }
.step:target, .onboard:not(:has(.step:target)) #look { display: block; }
.step h1 { margin: 0 0 10px; }
.tour { margin: 18px 0 8px; max-width: 52ch; }
.tour dt { font-weight: 650; margin-top: 14px; }
.tour dd { margin: 2px 0 0; color: var(--muted); }
.step p { font-size: 17px; max-width: 46ch; }
.step h2.choice { margin: 20px 0 0; font-size: 14px; color: var(--muted); font-weight: 600; }
.step .tiles { display: grid; grid-template-columns: repeat(2, 1fr); gap: 14px; margin: 12px 0 8px; max-width: 460px; }
.step .tile { display: flex; flex-direction: column; gap: 8px; text-decoration: none; color: var(--ink); font-weight: 600; font-size: 14px; }
.step .tile-label { display: flex; align-items: center; gap: 8px; }
.step .chosen { font-size: 12px; font-weight: 600; padding: 2px 9px; border-radius: 999px;
  background: var(--accent); color: var(--on-accent); }
.step .tile-art { display: block; aspect-ratio: 16 / 9; border-radius: 16px; border: 2px solid transparent;
  background: var(--surface); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--ink) 10%, transparent);
  transition: border-color .2s, transform .35s cubic-bezier(.34, 1.45, .64, 1); }
.step .tile:hover .tile-art { transform: translateY(-3px); }
/* The chosen background: a ring in the accent colour and a check. */
.step .tile .tile-art { position: relative; }
.step .tile.on .tile-art { border-color: var(--bg);
  box-shadow: 0 0 0 3px var(--accent), 0 14px 30px -18px var(--accent); }
.step .tile.on .tile-art::after { content: "✓"; position: absolute; top: 10px; right: 10px; display: grid;
  place-items: center; width: 26px; height: 26px; border-radius: 50%; background: var(--accent); color: var(--on-accent);
  font-size: 15px; font-weight: 800; }
.step .tile:not(.on) .tile-art { opacity: .78; }
.step .tile:not(.on):hover .tile-art { opacity: 1; }
.step .assistants { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px;
  margin: 18px 0 6px; max-width: 620px; }
.step .assistant { display: flex; flex-direction: column; gap: 4px; padding: 14px 16px; border-radius: 16px;
  text-decoration: none; color: var(--ink); background: var(--surface);
  border: 1px solid color-mix(in srgb, var(--border) 70%, transparent); transition: border-color .2s, transform .35s cubic-bezier(.34, 1.45, .64, 1); }
.step .assistant:hover { border-color: var(--accent); transform: translateY(-2px); }
.step .assistant strong { font-size: 14.5px; }
.step .assistant span { font-size: 12.5px; color: var(--muted); }
.step .ready { font-size: 14px; color: var(--muted); }
.step .switch { display: flex; align-items: center; gap: 14px; max-width: 460px; margin-top: 18px; padding: 12px 16px;
  border-radius: 16px; text-decoration: none; color: var(--ink); background: var(--surface);
  border: 1px solid color-mix(in srgb, var(--border) 70%, transparent); }
.step .switch-text { display: flex; flex-direction: column; gap: 2px; flex: 1; }
.step .switch-text span { font-size: 13px; color: var(--muted); }
.step .track { position: relative; width: 44px; height: 26px; border-radius: 999px; flex: none;
  background: color-mix(in srgb, var(--ink) 18%, transparent); transition: background-color .2s; }
.step .knob { position: absolute; top: 3px; left: 3px; width: 20px; height: 20px; border-radius: 50%;
  background: var(--surface); box-shadow: 0 1px 3px #0005; transition: left .3s cubic-bezier(.34, 1.45, .64, 1); }
.step .switch.on .track { background: var(--accent); }
.step .switch.on .knob { left: 21px; }
.step .switch .state { width: 2.2em; font-size: 13px; font-weight: 600; color: var(--muted); }
.step .switch.on .state { color: var(--ink); }
.step .answers { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0 4px; }
.step .answer { padding: 9px 16px; border-radius: 999px; text-decoration: none; color: var(--ink);
  font-size: 14px; font-weight: 600; background: var(--surface);
  border: 1px solid color-mix(in srgb, var(--border) 70%, transparent); transition: border-color .2s, background-color .2s; }
.step .answer:hover { border-color: var(--accent); }
.step .answer.on { background: var(--accent); color: var(--on-accent); border-color: var(--accent); }
.step p.sets { font-size: 13.5px; line-height: 1.45; color: var(--muted); margin: 6px 0 0;
  max-width: 64ch; min-height: 2.9em; }
.step .tile.photo .tile-art { background: linear-gradient(160deg, #f3a66b, #6a4c93 60%, #1d3557); }
/* What Colour gives you: New Tab's own soft wash (FALLBACK_GRADIENT). */
.step .tile.colour .tile-art { background: radial-gradient(circle at 20% 15%, #dfe9ff 0, transparent 55%),
  radial-gradient(circle at 85% 80%, #f3e3f7 0, transparent 50%), #eef2f8; }
.step .tile.glass .tile-art { background: linear-gradient(135deg, color-mix(in srgb, #fff 35%, transparent), color-mix(in srgb, #fff 8%, transparent)),
  linear-gradient(160deg, #577590, #f3722c); }
.step .actions { display: flex; gap: 10px; margin-top: 26px; flex-wrap: wrap; }
/* A step's own way on (Next, Start browsing) stays at the foot of the window
   however long the step, on a band of the page's colour: at 1280×800 two
   reviewers scrolled to find Next (r11). */
.step > .actions:last-of-type { position: sticky; bottom: 0; z-index: 2; padding: 16px 0 18px;
  margin-bottom: -18px; background: linear-gradient(to bottom, transparent, var(--bg) 16px); }
/* Beside the step names, so it is in reach on every step: a button you
   see, not a small link in the corner. */
.onboard .skip { position: absolute; top: 0; right: 24px; padding: 6px 14px; border-radius: 999px;
  color: var(--ink); font-size: 13px; font-weight: 600; text-decoration: none; background: var(--surface);
  border: 1px solid color-mix(in srgb, var(--border) 70%, transparent); }
.onboard .skip:hover { border-color: var(--accent); }
.step .actions.then { align-items: center; margin-top: 14px; }
.step .later { color: var(--muted); font-size: 14px; font-weight: 600; }
.step .later:hover { color: var(--ink); }
@keyframes step-in { from { opacity: 0; transform: translateY(10px); } }
html:not([data-effects=minimal]) .step:target, html:not([data-effects=minimal]) .onboard:not(:has(.step:target)) #look {
  animation: step-in .45s cubic-bezier(.22, 1, .36, 1); }
"""

# Lumen for Welcome and the classic start pages: the same type, lit cards
# that answer the pointer with a lift, and capsule buttons.
PAGES_CSS = """
.errands { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0 4px; }
.errands a { padding: 6px 13px; border-radius: 999px; font-size: 13.5px; text-decoration: none;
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
    '<!doctype html><html lang="en" data-theme="$theme" data-effects="$effects">'
    '<head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\';'
    " style-src 'unsafe-inline'; img-src data:; form-action steed:; base-uri 'none';"
    " object-src 'none'\">"
    '<title>New Tab</title><style>$css</style><style id="steed-live">$live</style>'
    '</head><body class="$scrim">$svg'
    '<div class="corner">$panel</div>$note'
    '<main class="$main">$wordmark$search$errands$sections</main>'
    '<span id="steed-credit">$credit</span></body></html>'
)
SEARCH_FORM = (
    '<form class="search" action="steed://action/search" method="get">'
    '<label class="sr-only" for="query">Search or enter a web address</label>'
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
  margin-top: 24px; text-align: left; }
.sections .card { padding: 18px 20px; border-radius: 20px; color: var(--ink);
  background: color-mix(in srgb, var(--surface) 86%, transparent); border: 1px solid color-mix(in srgb, var(--border) 70%, transparent);
  backdrop-filter: blur(22px) saturate(1.4); box-shadow: 0 18px 50px -24px #0008; }
.section-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 28px; }
.section-head h2 { margin: 0; font-size: 15px; font-weight: 650; letter-spacing: -.01em; }
/* A card's own actions: icon buttons, named on hover (underlined "Add ·
   Manage all" links were squeezed into the header: design review,
   2026-12-02). */
.section-actions { display: flex; gap: 2px; margin-right: -6px; }
.card-button { display: grid; place-items: center; width: 28px; height: 28px; border-radius: var(--radius-control);
  color: var(--text-secondary);
  transition: background-color var(--motion-micro) var(--ease-enter), color var(--motion-micro) var(--ease-enter); }
.card-button:hover { background: var(--accent-soft); color: var(--text-primary); }
.card-button:focus-visible { outline: var(--focus-ring); outline-offset: var(--focus-offset); }
.card-button svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 2;
  stroke-linecap: round; stroke-linejoin: round; }
.card .links { list-style: none; margin: 10px -8px 0; padding: 0; }
.card .links a { display: flex; justify-content: space-between; gap: 12px; padding: 7px 8px; border-radius: 10px;
  color: var(--ink); text-decoration: none; font-size: 14px; }
.card .links a span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.card .links a:hover { background: var(--soft); }
.card .arrow { color: var(--muted); flex: none; }
.card p { margin: 10px 0 0; color: var(--muted); font-size: 14px; }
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
INCOGNITO_WHY = (
    "Extensions don't run here, and it uses none of your profiles' history or "
    "sign-ins, so their buttons aren't shown. Its bookmarks bar shows the "
    "bookmarks of the profile you opened it from, and bookmarks you save here "
    "go there."
)


def incognito_bookmarks(title):
    """Whose bookmarks an incognito window shows, named (its badge says it)."""
    return (
        f"Bookmarks: {title}'s, the profile this window was opened from; "
        "Ctrl+D saves there."
    )


INCOGNITO_NOTE = (
    '<p class="incognito-note"><strong>You’re incognito</strong>'
    "Steed keeps no history of what you open here, and forgets its cookies"
    " and site data when you close your last incognito window. "
    + INCOGNITO_WHY
    + "</p>"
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
        return f"{hour % 12 or 12}:{minutes} {'AM' if hour < 12 else 'PM'}"
    return f"{hour:02d}:{minutes}"


def greeting(now):
    """Good morning (5 to noon), afternoon (to 6) or evening."""
    hour = now.tm_hour
    if 5 <= hour < 12:
        return "Good morning"
    return "Good afternoon" if 12 <= hour < 18 else "Good evening"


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
        return (
            f'<h1 class="wordmark {choice}" data-hero="{choice}"'
            f' data-hour12="{int(twelve)}">{text}</h1>'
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
    ("price", "Watch a price"),
    ("tabs", "Summarise my tabs"),
    # Round 11 (ai): "from my notes" promised notes Steed has no place for;
    # it asks for your details when you start it.
    ("form", "Fill a form for me"),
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
        said = "The sites you visit most will appear here."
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
            said = f"Unpin {site} from New Tab"
        else:
            pin = "topsite-pin?" + urlencode({"site": site, "address": address})
            said = f"Pin {site} to New Tab"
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
            f' title="Remove {escape(site)} from top sites"'
            f' aria-label="Remove {escape(site)} from top sites">×</a></li>'
        )

    tiles = "".join(tile(site, address, True) for site, address in pinned) + "".join(
        tile(site, address, False) for site, address in found
    )
    return f'<ul class="top-sites" aria-label="Your top sites">{tiles}</ul>'


def errand_links(settings, private, ready=True):
    """The errands under New Tab's search box; none in incognito, and none
    until an assistant is set up (they would only lead to an error)."""
    if private or not ready or not settings.get("errands", True):
        return ""
    return (
        '<nav class="errands" aria-label="Ask your assistant">'
        + "".join(
            f'<a href="steed://action/errand?name={name}">'
            f'<svg viewBox="0 0 24 24" aria-hidden="true">{ERRAND_ICONS[name]}</svg>'
            f"<span>{label}</span></a>"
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
            data = self.pages.render(self.profile_name, name)
        except (OSError, ValueError):
            request.fail("failed")
            return
        request.reply(b"text/html", data)
