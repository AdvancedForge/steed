"""Site icons Steed fetches itself, for pages the engine reports none for.

Qt 6.11 never reports an icon again for a page that was ever unloaded (its
lifecycle state Discarded): the empty page under one of Steed's own pages is
let go while that page shows (browser/engine/page_sleep.release_under), and Memory saver
unloads background tabs. A website then opened in such a tab (YouTube typed
into the Settings tab) showed a plain globe in its tab, in History and on New
Tab (everyday and ai reviews, round 13). For those tabs Steed asks the page
which icons it names (ICON_LINKS), and fetches the best one itself: without
cookies, as the profile's browser, within a size limit (fetch).
"""

import re

from PyQt6.QtCore import QObject, QUrl
from PyQt6.QtGui import QIcon, QImage, QPixmap
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

# The icons a page names, as the engine would read them (run in Steed's world).
ICON_LINKS = r"""(() => [...document.querySelectorAll('link[rel][href]')]
  .filter(link => /(^|\s)(icon|apple-touch-icon)(\s|$)/i.test(link.rel))
  .slice(0, 20)
  .map(link => ({href: link.href, rel: link.rel.toLowerCase(),
                 sizes: link.getAttribute('sizes') || '', type: link.type || ''})))()"""

# An icon file larger than this is no site icon.
ICON_LIMIT = 512 * 1024
TIMEOUT_MS = 10000
# Addresses tried for one page, best first.
MOST_TRIED = 4


def _size(sizes):
    """The size an icon link says it is (its largest), "any" as 0."""
    found = [int(n) for n in re.findall(r"(\d+)x\d+", sizes or "", re.IGNORECASE)]
    return max(found) if found else None


def choose(candidates, page_url):
    """The icon addresses to try for a page, best first: its own icons
    nearest 32 pixels (bitmaps before SVG), then touch icons, then the site's
    /favicon.ico, as browsers look for one."""
    page = QUrl(page_url)
    ranked = []
    for index, link in enumerate(candidates if isinstance(candidates, list) else []):
        if not isinstance(link, dict):
            continue
        href = link.get("href")
        url = QUrl(href) if isinstance(href, str) and len(href) < 4096 else QUrl()
        if url.scheme() not in ("http", "https", "data"):
            continue
        rel = str(link.get("rel") or "")
        touch = "apple-touch-icon" in rel
        size = _size(str(link.get("sizes") or ""))
        svg = "svg" in str(link.get("type") or "") or url.path().lower().endswith(
            ".svg"
        )
        distance = abs((size or 32) - 32)
        ranked.append(((touch, svg, distance, index), url.toString()))
    found = [href for _, href in sorted(ranked)]
    if page.scheme() in ("http", "https") and page.host():
        fallback = QUrl(page)
        fallback.setPath("/favicon.ico")
        fallback.setQuery(None)
        fallback.setFragment(None)
        found.append(fallback.toString())
    unique = list(dict.fromkeys(found))
    return unique[:MOST_TRIED]


def decode(data):
    """An icon from an image file's bytes, or a null icon."""
    if not data or len(data) > ICON_LIMIT:
        return QIcon()
    image = QImage.fromData(data)
    if image.isNull() or image.width() < 8 or image.height() < 8:
        return QIcon()
    return QIcon(QPixmap.fromImage(image))


class IconFetcher(QObject):
    """Fetches site icons one address after another until one is an image.
    Remembers what each address gave this session, icon or nothing."""

    def __init__(self, parent=None):
        super().__init__(parent)
        # Its own empty cookie jar: these requests never carry sign-ins.
        self.network = QNetworkAccessManager(self)
        self.known = {}  # address -> QIcon (null: it gave no icon)

    def fetch(self, addresses, user_agent, done):
        """done(icon) with the first address's icon that is one, or a null
        icon when none is."""
        addresses = list(addresses)
        while addresses and addresses[0] in self.known:
            icon = self.known[addresses[0]]
            if not icon.isNull():
                done(QIcon(icon))
                return
            addresses.pop(0)
        if not addresses:
            done(QIcon())
            return
        address = addresses.pop(0)
        if address.startswith("data:"):
            self._answer(address, _data_bytes(address), addresses, user_agent, done)
            return
        request = QNetworkRequest(QUrl(address))
        request.setTransferTimeout(TIMEOUT_MS)
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
        )
        for attribute in (
            QNetworkRequest.Attribute.CookieLoadControlAttribute,
            QNetworkRequest.Attribute.CookieSaveControlAttribute,
        ):
            request.setAttribute(attribute, QNetworkRequest.LoadControl.Manual)
        if user_agent:
            request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, user_agent)
        reply = self.network.get(request)
        reply.downloadProgress.connect(
            lambda received, _total, reply=reply: (
                received > ICON_LIMIT and reply.abort()
            )
        )

        def finished():
            ok = reply.error() == QNetworkReply.NetworkError.NoError
            data = bytes(reply.read(ICON_LIMIT + 1) or b"") if ok else b""
            reply.deleteLater()
            self._answer(address, data, addresses, user_agent, done)

        reply.finished.connect(finished)

    def _answer(self, address, data, rest, user_agent, done):
        icon = decode(data)
        self.known[address] = icon
        if len(self.known) > 500:
            self.known.pop(next(iter(self.known)))
        if not icon.isNull():
            done(QIcon(icon))
        else:
            self.fetch(rest, user_agent, done)


def _data_bytes(address):
    import base64
    from urllib.parse import unquote_to_bytes

    head, _, body = address.partition(",")
    try:
        return (
            base64.b64decode(body)
            if head.endswith(";base64")
            else (unquote_to_bytes(body))
        )
    except ValueError:
        return b""


_FETCHER = None


def fetcher():
    global _FETCHER
    if _FETCHER is None:
        _FETCHER = IconFetcher()
    return _FETCHER
