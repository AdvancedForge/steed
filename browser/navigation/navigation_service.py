"""Qt-thread page controls shared by ordinary tabs and internal task pages."""

from urllib.parse import quote

from PyQt6.QtCore import QObject, QUrl

from browser import webengine
from browser.agents.gateway.command_broker import require_owner_thread

ZOOM_LEVELS = (
    0.25,
    0.33,
    0.5,
    0.67,
    0.75,
    0.9,
    1.0,
    1.1,
    1.25,
    1.5,
    1.75,
    2.0,
    2.5,
    3.0,
    4.0,
    5.0,
)


def local_address(text: str) -> bool:
    """This computer or the local network (a router, a printer, a dev
    server): reached over plain http, as other browsers do."""
    import ipaddress

    host = text.split("/", 1)[0].rsplit("@", 1)[-1]
    if host.startswith("["):
        host = host[1 : host.find("]")] if "]" in host else host[1:]
    else:
        host = host.split(":", 1)[0]
    host = host.lower().rstrip(".")
    if host == "localhost" or host.endswith(
        (".localhost", ".local", ".lan", ".home.arpa")
    ):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


# Addresses typed whole, spaces and all, as Chrome opens them (a typed data:
# address was searched: AI review, round 9).
TYPED_SCHEMES = ("data:", "view-source:")


# Other browsers' settings pages open Steed's Settings with its search ready:
# typed, about:config had turned the tab into a blank about:blank#blocked
# (power review, round 9).
SETTINGS_ADDRESSES = (
    "about:preferences",
    "about:settings",
    "chrome://settings",
    "edge://settings",
    "brave://settings",
)


def settings_address(text) -> bool:
    """Another browser's address for its settings (about:preferences…)."""
    text = (text or "").strip().lower() if isinstance(text, str) else ""
    return any(
        text == address or text.startswith((address + "/", address + "#"))
        for address in SETTINGS_ADDRESSES
    )


def config_address(text) -> bool:
    """about:config (with a filter, as Firefox's takes one): Steed's own
    every-setting page, steed:config (the user's call, round 13)."""
    text = (text or "").strip().lower() if isinstance(text, str) else ""
    return text == "about:config" or text.startswith(
        ("about:config/", "about:config#", "about:config?")
    )


# Addresses for the extensions manager: Steed's, Chrome's and Firefox's.
EXTENSIONS_ADDRESSES = (
    "steed:extensions",
    "steed://extensions",
    "chrome://extensions",
    "edge://extensions",
    "brave://extensions",
    "about:addons",
)


def extensions_address(text) -> bool:
    """An address for the extensions manager (steed:extensions…)."""
    text = (text or "").strip().lower().rstrip("/") if isinstance(text, str) else ""
    return text in EXTENSIONS_ADDRESSES


class NavigationService(QObject):
    """Accept engine pages or views; address parsing belongs only to user browsing."""

    @staticmethod
    def address_url(text: str, search_engine: str) -> QUrl:
        text = (text or "").strip()
        from browser.newtab.start_pages import internal_url

        internal = internal_url(text)
        if internal is not None:
            return internal
        if text.startswith(
            ("http://", "https://", "file://", "about:", "chrome-extension://")
        ) or text.lower().startswith(TYPED_SCHEMES):
            return QUrl(text)
        if " " not in text and ("." in text or text.startswith(("localhost", "["))):
            scheme = "http" if local_address(text) else "https"
            return QUrl(f"{scheme}://{text}")
        return QUrl(f"{search_engine}{quote(text, safe='')}")

    def navigate(self, target, url: QUrl):
        require_owner_thread(self)
        target.setUrl(url)

    def action(self, target, operation: str):
        require_owner_thread(self)
        if operation not in ("back", "forward", "reload", "stop"):
            raise ValueError("Unsupported navigation action")
        method = getattr(target, operation, None)
        if callable(method):
            method()
        else:
            webengine.trigger(target, operation)

    def find(
        self, page, text: str, *, backward=False, case_sensitive=False, callback=None
    ):
        require_owner_thread(self)
        webengine.find_text(
            page,
            text,
            backward=backward,
            case_sensitive=case_sensitive,
            callback=callback,
        )

    def zoom(self, target, direction: int = 0) -> float:
        require_owner_thread(self)
        current = target.zoomFactor()
        if direction > 0:
            factor = next(
                (level for level in ZOOM_LEVELS if level > current + 0.001),
                ZOOM_LEVELS[-1],
            )
        elif direction < 0:
            factor = next(
                (level for level in reversed(ZOOM_LEVELS) if level < current - 0.001),
                ZOOM_LEVELS[0],
            )
        else:
            factor = 1.0
        target.setZoomFactor(factor)
        return target.zoomFactor()
