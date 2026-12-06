"""Steed's own page for a page that couldn't load: in Steed's colours and
type, light or dark, in place of Chromium's (a white page in a dark window,
its pixel sad file, a blue Reload and "ERR_NAME_NOT_RESOLVED": both design
reviews, 2026-12-02).

The engine still commits its error page at the failed address, so the address
bar keeps what you typed (with a warning sign), Back and Forward work as in
Chrome, and Reload tries again. Once the load has failed, Steed replaces that
page's content from its own script world (BrowserWindow._show_error_page):
what happened in a few words, one line of help, Try again, Search for it and
Ask agent, "Did you mean …" when a site you know is a typo away, an archived
copy, and the error's code under Details. A cover script keeps Chromium's page
from showing meanwhile (cover). Its buttons speak to Steed as console lines
with a token only that script knows (PREFIX), and Steed decides every address
itself: nothing the page says is opened.

Certificate errors keep the engine's decision: Steed doesn't answer Qt's
certificateError, so the engine refuses a certificate it can't trust and
there is no "visit anyway" (Chromium's own page has none in Qt either); the
page says so and offers Go back.
"""

import json
from pathlib import Path
from urllib.parse import quote

from PyQt6.QtCore import QUrl

from browser.i18n import N_, direction, fill, language, tr

# A line from the error page's script to Steed (BrowserPage.console_message).
PREFIX = "\x01steed-error "

# Chromium's network errors by name, and the kind of failure each one is.
KINDS = {
    "ERR_NAME_NOT_RESOLVED": "dns",
    "ERR_NAME_RESOLUTION_FAILED": "dns",
    "ERR_ICANN_NAME_COLLISION": "dns",
    "ERR_CONNECTION_REFUSED": "refused",
    "ERR_CONNECTION_FAILED": "refused",
    "ERR_ADDRESS_UNREACHABLE": "refused",
    "ERR_ADDRESS_INVALID": "refused",
    "ERR_CONNECTION_RESET": "reset",
    "ERR_CONNECTION_CLOSED": "reset",
    "ERR_CONNECTION_ABORTED": "reset",
    "ERR_EMPTY_RESPONSE": "reset",
    "ERR_HTTP2_PROTOCOL_ERROR": "reset",
    "ERR_CONNECTION_TIMED_OUT": "timeout",
    "ERR_TIMED_OUT": "timeout",
    "ERR_INTERNET_DISCONNECTED": "offline",
    "ERR_NETWORK_CHANGED": "offline",
    "ERR_TOO_MANY_REDIRECTS": "redirects",
    "ERR_PROXY_CONNECTION_FAILED": "proxy",
    "ERR_TUNNEL_CONNECTION_FAILED": "proxy",
    "ERR_BLOCKED_BY_CLIENT": "blocked",
    "ERR_BLOCKED_BY_ADMINISTRATOR": "blocked",
}

# What each kind says: its title ({host} is the site) and one line of help.
WORDS = {
    "dns": (
        N_("Can't find {host}"),
        N_("No site answers at this address. Check the spelling."),
    ),
    "refused": (
        N_("{host} refused to connect"),
        N_("The site may be down, or not open to visitors."),
    ),
    "reset": (
        N_("The connection to {host} broke"),
        N_("Usually a passing hiccup: trying again often works."),
    ),
    "timeout": (
        N_("{host} took too long to answer"),
        N_("The site may be busy or down."),
    ),
    "offline": (
        N_("You're offline"),
        N_("Check your Wi-Fi or network cable, then try again."),
    ),
    "certificate": (
        N_("This connection isn't private"),
        N_(
            "{host}'s certificate can't be trusted, so Steed stopped before sending anything."
        ),
    ),
    "redirects": (
        N_("{host} keeps sending you round in circles"),
        N_("Clearing this site's cookies often fixes it."),
    ),
    "proxy": (
        N_("Can't reach the proxy"),
        N_("Check the proxy in your network settings."),
    ),
    "blocked": (N_("{host} was blocked"), N_("A blocking rule stopped this page.")),
    "http": (
        N_("{host} isn't working"),
        N_("It answered with error {code} and nothing to show."),
    ),
    "other": (N_("Can't open {host}"), N_("Something went wrong on the way.")),
}

# Which kinds offer what: a search for the address, an archived copy (the site
# may be gone), the agent, and "Did you mean" (only a name that isn't found).
SEARCHES = frozenset(("dns", "refused", "reset", "timeout", "http", "other"))
ARCHIVES = frozenset(("dns", "refused", "reset", "timeout", "http"))
QUIET = frozenset(("offline",))  # Nothing that needs the network but Try again.

# Sites a first typo is likely near, besides those in your history and
# bookmarks (Chrome keeps a list of its own for lookalike domains).
POPULAR = (
    "google.com",
    "youtube.com",
    "wikipedia.org",
    "en.wikipedia.org",
    "facebook.com",
    "instagram.com",
    "amazon.com",
    "reddit.com",
    "x.com",
    "twitter.com",
    "linkedin.com",
    "netflix.com",
    "github.com",
    "stackoverflow.com",
    "microsoft.com",
    "apple.com",
    "yahoo.com",
    "bing.com",
    "duckduckgo.com",
    "ebay.com",
    "nytimes.com",
    "bbc.com",
    "bbc.co.uk",
    "theguardian.com",
    "cnn.com",
    "twitch.tv",
    "spotify.com",
    "whatsapp.com",
    "openai.com",
    "chatgpt.com",
    "claude.ai",
    "anthropic.com",
    "gmail.com",
    "outlook.com",
    "paypal.com",
    "imdb.com",
    "pinterest.com",
    "tiktok.com",
)

ARCHIVE = "https://web.archive.org/web/"


def kind_of(code: int, name: str) -> str:
    """The kind of failure (WORDS' keys) for the engine's error: its code
    (an HTTP status above 0) and name ("net::ERR_NAME_NOT_RESOLVED")."""
    if code > 0:
        return "http"
    short = error_name(name)
    if short.startswith(("ERR_CERT_", "ERR_SSL_", "ERR_BAD_SSL_")):
        return "certificate"
    return KINDS.get(short, "other")


def error_name(name: str) -> str:
    """ERR_NAME_NOT_RESOLVED, as Details shows it."""
    return (name or "").removeprefix("net::").strip() or "ERR_FAILED"


def site_of(url: QUrl) -> str:
    return url.host().removeprefix("www.") or url.toString()


def distance(a: str, b: str) -> int:
    """Edits between two names: letters added, dropped, changed or swapped."""
    previous2, previous = None, list(range(len(b) + 1))
    for i, letter in enumerate(a, 1):
        row = [i]
        for j, other in enumerate(b, 1):
            cost = 0 if letter == other else 1
            value = min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + cost)
            if (
                previous2 is not None
                and i > 1
                and j > 1
                and letter == b[j - 2]
                and a[i - 2] == other
            ):
                value = min(value, previous2[j - 2] + 1)
            row.append(value)
        previous2, previous = previous, row
    return previous[-1]


def suggest(host: str, known) -> str | None:
    """A site you know a typo away from host ("gogle.com": google.com), the
    first of the closest; None when none is close (one edit in a short name,
    two in a longer one)."""
    host = (host or "").lower().removeprefix("www.")
    if not host:
        return None
    limit = 1 if len(host) <= 8 else 2
    best = None
    for candidate in known:
        name = (candidate or "").lower().removeprefix("www.")
        if not name or name == host or abs(len(name) - len(host)) > limit:
            continue
        found = distance(host, name)
        if found <= limit and (best is None or found < best[0]):
            best = (found, name)
    return best[1] if best else None


def known_hosts(addresses) -> list[str]:
    """Sites to suggest from: those in addresses (your history and bookmarks,
    the most visited first), then the popular ones."""
    counts = {}
    for address in addresses:
        host = QUrl(address).host().lower().removeprefix("www.")
        if host:
            counts[host] = counts.get(host, 0) + 1
    ordered = sorted(counts, key=lambda host: -counts[host])
    return ordered + [host for host in POPULAR if host not in counts]


def with_host(url: QUrl, host: str) -> QUrl:
    changed = QUrl(url)
    changed.setHost(host)
    return changed


def archive_url(url: QUrl) -> QUrl:
    """The Wayback Machine's latest copy of the page."""
    return QUrl(ARCHIVE + url.toString(QUrl.ComponentFormattingOption.FullyEncoded))


def search_url(engine: str, url: QUrl) -> QUrl:
    """A web search for the address's site (what was probably typed)."""
    return QUrl(engine + quote(site_of(url), safe=""))


def describe(url: QUrl, code: int, name: str, *, known=(), agents=True, back=False):
    """What the page shows for a failed load: its kind, title, help, the
    buttons (action, label; the first is the main one), a suggestion, whether
    it offers an archived copy, and the error's code for Details."""
    kind = kind_of(code, name)
    host = site_of(url)
    title, help_text = WORDS[kind]
    actions = []
    if kind == "certificate":
        if back:
            actions.append(("back", tr("Go back")))
        actions.append(("retry", tr("Try again")))
    else:
        actions.append(("retry", tr("Try again")))
        if kind in SEARCHES:
            actions.append(("search", tr("Search for it")))
    if agents and kind not in QUIET:
        actions.append(("ask", tr("Ask agent")))
    return {
        "kind": kind,
        "title": fill(tr(title), host=host, code=code),
        "help": fill(tr(help_text), host=host, code=code),
        "actions": actions,
        "suggestion": suggest(url.host(), known) if kind == "dns" else None,
        "archive": kind in ARCHIVES and url.scheme() in ("http", "https"),
        "code": f"HTTP {code}" if kind == "http" else error_name(name),
        "address": url.toString(),
    }


def ask_text(url: QUrl, code_name: str) -> str:
    """What Ask agent puts in the chat for you to send (a draft)."""
    return fill(
        tr(
            "I can't open {address} ({code}). What's going on, and where else "
            "can I find what I was after?"
        ),
        address=url.toString(),
        code=code_name,
    )


# Drawn line icons, 24 px, in the page's ink (static markup, Steed's own).
ICONS = {
    "dns": '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>'
    '<path d="M9 9.2a2 2 0 1 1 2.6 1.9c-.4.2-.6.5-.6.9v.5"/><path d="M11 15h.01"/>',
    "offline": '<path d="M2 8.8a15 15 0 0 1 4.2-2.6"/><path d="M10.7 5.1A15 15 0 0 1 22 8.8"/>'
    '<path d="M5 12.6a10 10 0 0 1 5.2-2.6"/><path d="M15.8 10.9a10 10 0 0 1 3.2 1.7"/>'
    '<path d="M8.5 16.4a5 5 0 0 1 7 0"/><path d="M12 20h.01"/><path d="m3 3 18 18"/>',
    "certificate": '<path d="M12 3 4.5 6v5.5c0 4.4 3.1 8.4 7.5 9.5 4.4-1.1 7.5-5.1 7.5-9.5V6z"/>'
    '<path d="M12 8v4.5"/><path d="M12 16h.01"/>',
    "site": '<rect x="3" y="4" width="18" height="14" rx="2.5"/><path d="M3 8h18"/>'
    '<path d="m10 11.5 4 4"/><path d="m14 11.5-4 4"/>',
}


def icon(kind: str) -> str:
    return ICONS.get(kind) or ICONS["site"]


ASSETS = Path(__file__).parent / "web"


def script(page: dict, token: str, *, dark: bool, css: str, effects: str) -> str:
    """The script that draws the page (run in Steed's script world over the
    engine's error page)."""
    style = (
        (ASSETS / "root.css").read_text(encoding="utf-8")
        + (ASSETS / "error.css").read_text(encoding="utf-8")
        + css
    )
    data = {
        **page,
        "token": token,
        "dark": dark,
        "style": style,
        "effects": effects,
        "icon": icon(page["kind"]),
        "prefix": PREFIX,
        # The page's own words, in the language Steed is shown in.
        "lang": language(),
        "dir": direction(),
        "words": {
            "suggestion": tr("Did you mean {site}?"),
            "archive": tr("See an archived copy"),
            "details": tr("Details"),
        },
    }
    return (
        (ASSETS / "error.js")
        .read_text(encoding="utf-8")
        .replace("STEED_ERROR_PAGE", json.dumps(data, ensure_ascii=True))
    )


# The script that keeps the engine's own error page from showing while
# Steed's is on its way: the page's background in Steed's colour, and nothing
# else, for at most 2 s (should Steed's page never come, the engine's shows).
COVER = "steed-error-cover"
COVER_SOURCE = """(() => {
  if (location.protocol !== 'chrome-error:') return;
  const add = () => {
    const style = document.createElement('style');
    style.textContent = 'html{background:BACKGROUND!important}'
      + 'body{visibility:hidden;animation:steed-uncover 0s 2s forwards}'
      + '@keyframes steed-uncover{to{visibility:visible}}';
    document.documentElement.append(style);
  };
  if (document.documentElement) add();
  else new MutationObserver((_, watching) => {
    if (document.documentElement) { watching.disconnect(); add(); }
  }).observe(document, {childList: true});
})()"""


def cover(page, background: str) -> None:
    """Give the page the cover script in background (a #rrggbb colour)."""
    from browser import webengine

    scripts = page.scripts()
    for old in scripts.find(COVER):
        scripts.remove(old)
    color = background if _is_color(background) else "#f5f7fb"
    scripts.insert(
        webengine.page_script(
            COVER, COVER_SOURCE.replace("BACKGROUND", color), when="start"
        )
    )


def _is_color(value) -> bool:
    import re

    return (
        isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{3,8}", value) is not None
    )


def parse(message: str):
    """A console line from the page: (token, action), or None."""
    if not message.startswith(PREFIX):
        return None
    try:
        found = json.loads(message[len(PREFIX) :])
    except (ValueError, RecursionError):
        return None
    if (
        not isinstance(found, dict)
        or not isinstance(found.get("token"), str)
        or not isinstance(found.get("action"), str)
    ):
        return None
    return found["token"], found["action"]
