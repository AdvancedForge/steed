"""Steed's web engine: the one module that talks to Qt WebEngine.

Everything else asks for things in Steed's terms, so another engine means
another version of this module, not changes across the browser. What an
engine provides (tests/engine/test_engine_boundary.py keeps everything else from
reaching past it):

- Page, View and Profile: a page, the widget showing it, and the storage it
  belongs to. Steed's pages subclass Page and decide through Steed's hooks
  (navigation_allowed, new_window, console_message, choose_files and the
  script_alert/confirm/prompt dialogs), with kinds named in words
  ("link", "form", "background_tab"...), never the engine's enums. Their
  everyday methods (url, title, setUrl, load, back, history, zoom, the load
  and title signals) are the common ground of web views and part of the
  interface as they are.
- Request and RequestFilter: every network request a profile or page makes,
  with its address, page, initiator, method and kind, to block, redirect or
  add a header to.
- SchemeHandler and SchemeRequest: Steed's own steed:// pages, and the
  stand-ins ad blocking serves pages for what it blocks.
- Scripts in two worlds (PAGE_WORLD, STEED_WORLD): run_script, page_script.
- Frames, cookies, developer tools, permissions, downloads, saving pages,
  page actions, find, tab sleep states and crash reasons, as functions here.
"""

import functools
import math
import os
import re
import time
import weakref

from PyQt6 import QtWebEngineCore, sip
from PyQt6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QObject,
    QTimer,
    QUrl,
    pyqtSlot,
)
from PyQt6.QtNetwork import QHostAddress, QNetworkCookie, QNetworkCookieJar
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import (
    QWebEngineDownloadRequest,
    QWebEnginePage,
    QWebEnginePermission,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
    QWebEngineUrlRequestInfo,
    QWebEngineUrlRequestInterceptor,
    QWebEngineUrlRequestJob,
    QWebEngineUrlScheme,
    QWebEngineUrlSchemeHandler,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView

from browser import paths
from browser.i18n import N_, tr

Profile = QWebEngineProfile
# The bridge between Steed's own pages and Python (a Qt WebChannel).
Channel = QWebChannel
# Passkey and security-key prompts (browser.passwords.web_auth); None where unavailable.
WebAuthRequest = getattr(QtWebEngineCore, "QWebEngineWebAuthUxRequest", None)

# ---- Pages and views, decided through Steed's hooks ----------------------

_NAV = QWebEnginePage.NavigationType
NAVIGATIONS = {
    _NAV.NavigationTypeLinkClicked: "link",
    _NAV.NavigationTypeTyped: "typed",
    _NAV.NavigationTypeFormSubmitted: "form",
    _NAV.NavigationTypeBackForward: "back_forward",
    _NAV.NavigationTypeReload: "reload",
    _NAV.NavigationTypeRedirect: "redirect",
    _NAV.NavigationTypeOther: "other",
}
# Requests carry their own navigation enum, with "Link" for "LinkClicked".
_REQUEST_NAV = QWebEngineUrlRequestInfo.NavigationType
REQUEST_NAVIGATIONS = {
    _REQUEST_NAV.NavigationTypeLink: "link",
    _REQUEST_NAV.NavigationTypeTyped: "typed",
    _REQUEST_NAV.NavigationTypeFormSubmitted: "form",
    _REQUEST_NAV.NavigationTypeBackForward: "back_forward",
    _REQUEST_NAV.NavigationTypeReload: "reload",
    _REQUEST_NAV.NavigationTypeRedirect: "redirect",
    _REQUEST_NAV.NavigationTypeOther: "other",
}
_WINDOW = QWebEnginePage.WebWindowType
WINDOWS = {
    _WINDOW.WebBrowserWindow: "window",
    _WINDOW.WebBrowserTab: "tab",
    _WINDOW.WebDialog: "dialog",
    _WINDOW.WebBrowserBackgroundTab: "background_tab",
}
_LEVEL = QWebEnginePage.JavaScriptConsoleMessageLevel
CONSOLE_LEVELS = {
    _LEVEL.InfoMessageLevel: "info",
    _LEVEL.WarningMessageLevel: "warning",
    _LEVEL.ErrorMessageLevel: "error",
}


class Page(QWebEnginePage):
    """A web page. Subclasses override the Steed hooks below."""

    # How Steed last answered a cookie banner here (browser.privacy.cookie_banners),
    # and an answer waiting to see that the banner went.
    cookie_banner = None
    cookie_banner_pending = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _track_page(self)

    def acceptNavigationRequest(self, url, kind, main_frame):
        return self.navigation_allowed(url, NAVIGATIONS.get(kind, "other"), main_frame)

    def navigation_allowed(self, url, kind, main_frame) -> bool:
        """kind: link, typed, form, back_forward, reload, redirect or other."""
        return True

    def createWindow(self, kind):
        return self.new_window(WINDOWS.get(kind, "tab"))

    def new_window(self, kind):
        """A page asks for a window, tab, background_tab or dialog: return a
        Page to load it in, or None to refuse. By default its view decides
        (View.new_window): links opened in a new tab or window, popups."""
        view = QWebEngineView.forPage(self)
        if not isinstance(view, View):
            return None
        opened = view.new_window(kind)
        return opened.page() if opened is not None else None

    def javaScriptConsoleMessage(self, level, message, line, source):
        if message.startswith("\x01steedconsent "):
            from browser.privacy import cookie_banners

            cookie_banners.received(self, message)
            return
        self.console_message(CONSOLE_LEVELS.get(level, "info"), message, line, source)

    def cookie_banner_settings(self):
        """(reject, accept or leave; the settings) for cookie banners here."""
        return "leave", None

    def cookie_banner_answered(self, done):
        """Steed answered a cookie banner here: {"tool", "answer"}."""

    def console_message(self, level, message, line, source):
        """level: info, warning or error. By default the engine prints it."""
        engine_level = next(k for k, v in CONSOLE_LEVELS.items() if v == level)
        QWebEnginePage.javaScriptConsoleMessage(
            self, engine_level, message, line, source
        )

    def chooseFiles(self, mode, old_files, accepted_mime_types):
        several = mode == QWebEnginePage.FileSelectionMode.FileSelectOpenMultiple
        return self.choose_files(several, old_files, accepted_mime_types)

    def choose_files(self, several, old_files, accepted_types):
        """Files for an upload field (several: it takes more than one)."""
        mode = QWebEnginePage.FileSelectionMode
        return QWebEnginePage.chooseFiles(
            self,
            mode.FileSelectOpenMultiple if several else mode.FileSelectOpen,
            old_files,
            accepted_types,
        )

    def javaScriptAlert(self, origin, message):
        self.script_alert(origin, message)

    def script_alert(self, origin, message):
        QWebEnginePage.javaScriptAlert(self, origin, message)

    def javaScriptConfirm(self, origin, message):
        return self.script_confirm(origin, message)

    def script_confirm(self, origin, message) -> bool:
        return QWebEnginePage.javaScriptConfirm(self, origin, message)

    def javaScriptPrompt(self, origin, message, default):
        return self.script_prompt(origin, message, default)

    def script_prompt(self, origin, message, default):
        return QWebEnginePage.javaScriptPrompt(self, origin, message, default)


class View(QWebEngineView):
    """The widget showing a page. Subclasses override new_window."""

    def createWindow(self, kind):
        return self.new_window(WINDOWS.get(kind, "tab"))

    def new_window(self, kind):
        """Return a View for the new window, tab, background_tab or dialog."""
        return None

    def focusNextPrevChild(self, next):
        """Tab past the page's last control (or Shift+Tab past its first):
        its window may say where the keyboard goes (focus_leaving: the agent
        sidebar's grip sits between the page and the sidebar), else the
        window's Tab order does."""
        from PyQt6.QtWidgets import QWidget

        route = getattr(QWidget.window(self), "focus_leaving", None)
        handled = route(self, next) if callable(route) else None
        if handled is not None:
            return handled
        return self.default_focus_step(next)

    def default_focus_step(self, next):
        """The window's own Tab step from this page (what Tab past its last
        control does without focus_leaving), for a window that routes the
        keyboard around one of its parts."""
        return QWebEngineView.focusNextPrevChild(self, next)


def is_view(widget) -> bool:
    return isinstance(widget, QWebEngineView)


def is_page(value) -> bool:
    return isinstance(value, QWebEnginePage)


# ---- Network requests ------------------------------------------------------

# Request kinds in the words browser extensions use (declarativeNetRequest).
_RESOURCES = {
    "mainframe": "main_frame",
    "navigationpreloadmainframe": "main_frame",
    "subframe": "sub_frame",
    "navigationpreloadsubframe": "sub_frame",
    "stylesheet": "stylesheet",
    "script": "script",
    "image": "image",
    "favicon": "image",
    "fontresource": "font",
    "object": "object",
    "pluginresource": "object",
    "xhr": "xmlhttprequest",
    "ping": "ping",
    "cspreport": "csp_report",
    "media": "media",
    "websocket": "websocket",
    "worker": "worker",
    "sharedworker": "shared_worker",
    "serviceworker": "service_worker",
    "prefetch": "prefetch",
}


class Request:
    """One network request, in Steed's terms. resource is its kind, as browser
    extensions name them: main_frame, sub_frame, script, stylesheet, image,
    font, object, xmlhttprequest, media, websocket, ping, csp_report, worker,
    shared_worker, service_worker, prefetch or other."""

    __slots__ = ("_info",)

    def __init__(self, info):
        self._info = info

    @property
    def url(self) -> QUrl:
        return self._info.requestUrl()

    @property
    def page(self) -> QUrl:
        """The page the request is for (its first party)."""
        return self._info.firstPartyUrl()

    @property
    def initiator(self) -> QUrl:
        return self._info.initiator()

    @property
    def method(self) -> bytes:
        return bytes(self._info.requestMethod())

    @property
    def resource(self) -> str:
        kind = self._info.resourceType().name.removeprefix("ResourceType").lower()
        return _RESOURCES.get(kind, "other")

    @property
    def navigation(self) -> str:
        return REQUEST_NAVIGATIONS.get(self._info.navigationType(), "other")

    @property
    def main_frame(self) -> bool:
        return (
            self._info.resourceType()
            == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
        )

    def block(self, blocked: bool = True) -> None:
        self._info.block(blocked)

    def redirect(self, url: QUrl) -> None:
        self._info.redirect(url)

    def set_header(self, name: bytes, value: bytes) -> None:
        self._info.setHttpHeader(name, value)


class RequestFilter(QWebEngineUrlRequestInterceptor):
    """Sees every request of the profile or page it is set on (filter())."""

    def interceptRequest(self, info):
        self.filter(Request(info))

    def filter(self, request: Request) -> None:
        """Block, redirect or add headers to a request; anything else lets it go."""


def set_request_filter(target, request_filter) -> None:
    """Filter a profile's (or one page's) requests; None removes it."""
    target.setUrlRequestInterceptor(request_filter)


# ---- Steed's own pages (steed://) ----------------------------------------


def register_scheme(name: bytes) -> None:
    """A secure, local scheme whose host names a page; register before the
    application starts. Its pages may fetch() their own address."""
    if QWebEngineUrlScheme.schemeByName(name).name():
        return
    scheme = QWebEngineUrlScheme(name)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setFlags(
        QWebEngineUrlScheme.Flag.SecureScheme
        | QWebEngineUrlScheme.Flag.LocalScheme
        | QWebEngineUrlScheme.Flag.FetchApiAllowed
    )
    QWebEngineUrlScheme.registerScheme(scheme)


def register_stand_in_scheme(name: bytes) -> None:
    """A scheme web pages' own requests can be sent to instead of the web
    (ad blocking's stand-ins for what it blocks); register before the
    application starts. Unlike steed:, any page may load from it, from
    https pages too, past their Content-Security-Policy, as a redirected
    request goes."""
    if QWebEngineUrlScheme.schemeByName(name).name():
        return
    scheme = QWebEngineUrlScheme(name)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Path)
    scheme.setFlags(
        QWebEngineUrlScheme.Flag.SecureScheme
        | QWebEngineUrlScheme.Flag.CorsEnabled
        | QWebEngineUrlScheme.Flag.ContentSecurityPolicyIgnored
        | QWebEngineUrlScheme.Flag.FetchApiAllowed
    )
    QWebEngineUrlScheme.registerScheme(scheme)


class SchemeRequest:
    """A request for one of Steed's own pages, to answer or refuse."""

    __slots__ = ("_job",)

    def __init__(self, job):
        self._job = job

    @property
    def url(self) -> QUrl:
        return self._job.requestUrl()

    @property
    def method(self) -> bytes:
        return bytes(self._job.requestMethod())

    @property
    def initiator(self) -> QUrl:
        return self._job.initiator()

    @property
    def alive(self) -> bool:
        """False once the page that asked has gone (answer nothing then)."""
        from PyQt6 import sip

        return not sip.isdeleted(self._job)

    def reply(self, mime: bytes, data: bytes, headers=None) -> None:
        """Answer with data; headers (bytes to bytes) go with it."""
        if headers:
            self._job.setAdditionalResponseHeaders(
                {QByteArray(name): QByteArray(value) for name, value in headers.items()}
            )
        buffer = QBuffer(self._job)
        buffer.setData(data)
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self._job.reply(mime, buffer)

    def fail(self, reason: str) -> None:
        """reason: denied, not_found, invalid or failed."""
        fail_request(self._job, reason)


class SchemeHandler(QWebEngineUrlSchemeHandler):
    def requestStarted(self, job):
        self.handle(SchemeRequest(job))

    def handle(self, request: SchemeRequest) -> None:
        request.fail("not_found")


def install_scheme(profile, name: bytes, handler) -> None:
    profile.installUrlSchemeHandler(name, handler)


# ---- Frames, cookies, developer tools, permissions, downloads -----------


def frames(page):
    """Every frame of a page, main frame first."""
    found, pending = [], [page.mainFrame()]
    while pending:
        frame = pending.pop(0)
        found.append(frame)
        pending.extend(frame.children())
    return found


def main_frame(page):
    return page.mainFrame()


def cookie_store(profile):
    return profile.cookieStore()


def _site(host: str) -> str:
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


def _within(host: str, site: str) -> bool:
    return host == site or host.endswith("." + site)


class _SuffixList(QNetworkCookieJar):
    """Qt's public-suffix list, built into Qt and so offline: its cookie jar
    refuses a cookie for a whole public suffix (co.uk, github.io) by it."""


_SUFFIXES = _SuffixList()


@functools.lru_cache(maxsize=4096)
def registrable_domain(host: str) -> str:
    """A host's site, as browsers key cookies and Storage Access grants:
    its registrable domain by the public-suffix list (accounts.google.com is
    google.com, www.bbc.co.uk bbc.co.uk; alice.github.io stays, github.io
    being a suffix). A name the list doesn't know ends in a suffix of one
    label (idp.example is its own); an address, a one-word name or a suffix
    itself is its own site."""
    host = host.lower().rstrip(".")
    labels = host.split(".")
    if len(labels) < 3 or not QHostAddress(host).isNull():
        return host
    url = QUrl(f"https://{host}/")
    for start in range(len(labels) - 2, 0, -1):
        domain = ".".join(labels[start:])
        cookie = QNetworkCookie(b"s", b"1")
        cookie.setDomain("." + domain)
        if _SUFFIXES.validateCookie(cookie, url):
            return domain
    return host


# Every cookie filter Steed installed, kept for the life of the process. The
# engine calls a cookie store's filter on its IO thread; a filter freed while
# it did (replaced with setCookieFilter, or let go with its store) crashed
# Steed in PyObject_CallObject under QWebEngineCookieStorePrivate::
# canAccessCookies (December 2026). So a store gets one filter, installed once
# and never replaced or freed: what it allows changes by swapping its rules, an
# immutable tuple, in one assignment. Qt still frees the store's own hold on
# it with its profile, so a profile with one goes only once the engine has
# stopped asking it (delete_profiles).
COOKIE_FILTERS = []
# delete_profiles: how long a filter must have gone unasked (its renderer
# processes ended), and the longest Steed waits for that.
FILTER_QUIET_S = 0.3
FILTER_WAIT_S = 3.0
# Rules that let every cookie through (no filter installed yet).
ALLOW_ALL = (False, frozenset(), frozenset())


class CookieFilter:
    """One cookie store's third-party cookie filter. rules: (block, sites
    whose pages keep third-party cookies (hosts without www), (frame's site,
    page's site, until) grants whose frames keep theirs until then (each
    site a registrable domain))."""

    __slots__ = ("rules", "asked")

    def __init__(self, rules=ALLOW_ALL):
        self.rules = rules
        self.asked = 0.0  # When the engine last asked (time.monotonic()).

    def __call__(self, request) -> bool:
        self.asked = time.monotonic()
        # One read: the IO thread sees the rules before or after a change,
        # never half of one.
        block, allowed, pairs = self.rules
        if not block or not request.thirdParty:
            return True
        site = _site(request.firstPartyUrl.host())
        if any(_within(site, each) for each in allowed):
            return True
        if not pairs:
            return False
        embedded = _site(request.origin.host())
        return any(
            _within(embedded, e)
            and _within(site, top)
            and time.time() < until
            and registrable_domain(embedded) == e
            and registrable_domain(site) == top
            for e, top, until in pairs
        )


def _until(rest) -> float:
    """A grant's end, if it has one."""
    until = rest[0] if rest else math.inf
    return float(until) if isinstance(until, (int, float)) else math.inf


def block_third_party_cookies(profile, block: bool, allowed=(), pairs=()) -> None:
    """Refuse cookies another site sets or reads inside a page (ads, trackers,
    embeds); the page's own site keeps its cookies, and pages on a site in
    allowed (host names, as the site menu keeps them) keep third-party ones
    too. pairs: (frame's host, page's host, until: time.time() it ends)
    grants whose frame's site keeps its cookies on the page's site only, as
    Chrome's Storage Access grants (each site its registrable domain). Steed's
    own cookie writes (sharing, restoring) are not filtered.

    A profile that never blocked has no filter at all (no Python call per
    cookie); the first time one blocks, its store gets its CookieFilter, and
    from then on only the filter's rules change (see COOKIE_FILTERS)."""
    allowed = frozenset(_site(host) for host in allowed) if block else frozenset()
    pairs = (
        frozenset(
            (registrable_domain(e), registrable_domain(top), _until(rest))
            for e, top, *rest in pairs
        )
        if block
        else frozenset()
    )
    state = (block, allowed, pairs)
    if getattr(profile, "steed_third_party", ALLOW_ALL) == state:
        return
    profile.steed_third_party = state
    profile.setProperty("steed_third_party_blocked", block)
    current = getattr(profile, "steed_cookie_filter", None)
    if current is not None:
        current.rules = state
        return
    if not block:
        return
    current = CookieFilter(state)
    COOKIE_FILTERS.append(current)
    profile.steed_cookie_filter = current
    cookie_store(profile).setCookieFilter(current)


def devtools_of(page):
    """The developer tools page attached to a page, or None."""
    return page.devToolsPage()


def attach_devtools(page, tools) -> None:
    """Attach (or with None, detach) a developer tools page."""
    page.setDevToolsPage(tools)


# The engine's permission request type, for tests and type checks.
Permission = QWebEnginePermission


def on_permission(page, handler) -> None:
    """handler(permission) for each permission request the page makes."""
    page.permissionRequested.connect(handler)


def keep_permission(permission):
    """A copy of a permission request that outlives the signal delivering it."""
    return QWebEnginePermission(permission)


def on_download(profile, handler) -> None:
    """handler(download) for each download the profile starts."""
    profile.downloadRequested.connect(handler)


_SAVE_FORMATS = {
    "single": QWebEngineDownloadRequest.SavePageFormat.SingleHtmlSaveFormat,
    "complete": QWebEngineDownloadRequest.SavePageFormat.CompleteHtmlSaveFormat,
    "mhtml": QWebEngineDownloadRequest.SavePageFormat.MimeHtmlSaveFormat,
}


def save_page(page, path: str, kind: str) -> None:
    """Save a page as "single" HTML, "complete" (with a folder) or "mhtml"."""
    page.save(path, _SAVE_FORMATS[kind])


_ENDED = QWebEnginePage.RenderProcessTerminationStatus
CRASHES = {
    _ENDED.NormalTerminationStatus: "normal",
    _ENDED.AbnormalTerminationStatus: "abnormal",
    _ENDED.CrashedTerminationStatus: "crashed",
    _ENDED.KilledTerminationStatus: "killed",
}


def crash_reason(status) -> str:
    """Why a page's process ended: normal, abnormal, crashed or killed."""
    return CRASHES.get(status, "abnormal")


# The network error a site's edge (Akamai's) answers a browser it turns away
# with: it resets the page's HTTP/2 stream (ERR_HTTP2_PROTOCOL_ERROR).
HTTP2_RESET = -337
# A load given up for another (a new address, Stop): nothing went wrong.
ABORTED = -3
# Akamai's other answer: a 403 page titled Access Denied, with its reference.
# A 403 page that turns the browser away: Akamai's "Access Denied" (with its
# reference), or Reddit's "You've been blocked by network security".
ACCESS_DENIED = r"""(() => {
  const text = document.body?.innerText || "";
  return (document.title.trim() === "Access Denied"
      && /errors\.edgesuite\.net|Reference #\d/.test(text))
    || /been blocked by network security/i.test(text);
})()"""


def on_load_failed(page, callback) -> None:
    """callback(url, code, name, error_page) when a page's own load fails:
    code is the HTTP status the site answered (403…) or a network error
    (negative, such as HTTP2_RESET), name the engine's for it
    ("net::ERR_NAME_NOT_RESOLVED"), and error_page whether the engine shows
    its own error page for it (nothing came from the site)."""
    from PyQt6.QtWebEngineCore import QWebEngineLoadingInfo

    failed = QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus

    def changed(info):
        if info.status() == failed and not info.isDownload():
            callback(
                info.url(), info.errorCode(), info.errorString(), info.isErrorPage()
            )

    page.loadingChanged.connect(changed)


# qutebrowser uses this site-specific workaround for Google sign-in:
# https://github.com/qutebrowser/qutebrowser/issues/5182
# Keep it restricted to the account host; Firefox identification elsewhere can
# cause sites to select features that Chromium does not implement.
GOOGLE_LOGIN_USER_AGENT = (
    b"Mozilla/5.0 (X11; Linux x86_64; rv:149.0) Gecko/20100101 Firefox/149.0"
)


# Chromium and Qt WebEngine add these variables from engine threads when they
# are missing (Chromium's VA-API setup on a worker thread). Adding a variable can
# reallocate the process environment while another engine thread is reading it
# in getenv() (fontconfig startup), which crashes the browser. Defining them
# before Qt starts any thread leaves later writes nothing to add.
ENGINE_ENVIRONMENT = {"LIBVA_MESSAGING_LEVEL": "1", "force_s3tc_enable": "true"}


FONTS = paths.FONTS
UI_FONT = "Mona Sans"


def prepare_engine_environment() -> None:
    """Call before creating QApplication; keeps any value the user set."""
    for name, value in ENGINE_ENVIRONMENT.items():
        os.environ.setdefault(name, value)
    # Steed's typeface for Qt and for pages, without installing it: the
    # system's font setup plus the bundled folder.
    if (FONTS / "fonts.conf").is_file():
        os.environ.setdefault("FONTCONFIG_FILE", str(FONTS / "fonts.conf"))
    # Spell check dictionaries (browser.engine.spellcheck); read when the engine starts.
    from browser.engine import spellcheck

    try:
        spellcheck.folder().mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    os.environ.setdefault("QTWEBENGINE_DICTIONARIES_PATH", str(spellcheck.folder()))


def google_login_user_agent(url: QUrl) -> bytes | None:
    """Return the compatibility header for the HTTPS Google account host."""
    if url.scheme() == "https" and url.host() == "accounts.google.com":
        return GOOGLE_LOGIN_USER_AGENT
    return None


class SiteCompatibilityInterceptor(RequestFilter):
    """Apply account-host compatibility after profile-level ad filtering."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.last_main_method = b""
        self.last_main_url = QUrl()
        # (https address, the http one asked for) of the last HTTPS-first load.
        self.upgraded = None
        # The address of a redirect the page is following: changing it here
        # fails the load in Qt WebEngine (ERR_FAILED), so it goes as it is
        # (pages load such a redirect afresh when it needs changing).
        self.following = None

    @property
    def enabled(self):
        return self.config is not None and bool(
            self.config.get("google_login_compatibility", True)
        )

    def filter(self, request):
        url = request.url
        if request.main_frame:
            self.last_main_method = request.method
            self.last_main_url = url
            following, self.following = self.following, None
            if self.last_main_method == b"GET" and url != following:
                from browser.privacy import privacy

                asked = url.toString()
                target = privacy.navigation(asked, self.config)
                if target != asked:
                    if target.startswith("https:") and asked.startswith("http:"):
                        self.upgraded = (target, asked)
                    request.redirect(QUrl(target))
                    return
        if self.enabled:
            user_agent = google_login_user_agent(url)
            if user_agent is not None:
                request.set_header(b"User-Agent", user_agent)


# Page options by Steed name; set_options(settings, javascript=False, ...).
_WEB = QWebEngineSettings.WebAttribute
_OPTIONS = {
    "javascript": _WEB.JavascriptEnabled,
    "scripts_open_windows": _WEB.JavascriptCanOpenWindows,
    "scripts_use_clipboard": _WEB.JavascriptCanAccessClipboard,
    "scripts_paste": _WEB.JavascriptCanPaste,
    "local_files_read_files": _WEB.LocalContentCanAccessFileUrls,
    "local_files_reach_web": _WEB.LocalContentCanAccessRemoteUrls,
    "insecure_content": _WEB.AllowRunningInsecureContent,
    "screen_capture": _WEB.ScreenCaptureEnabled,
    "dns_prefetch": _WEB.DnsPrefetchEnabled,
    "hyperlink_auditing": _WEB.HyperlinkAuditingEnabled,
    "plugins": _WEB.PluginsEnabled,
    "pdf_viewer": _WEB.PdfViewerEnabled,
    "fullscreen": _WEB.FullScreenSupportEnabled,
    "webgl": _WEB.WebGLEnabled,
    "canvas_acceleration": _WEB.Accelerated2dCanvasEnabled,
    "images": _WEB.AutoLoadImages,
    "media_needs_gesture": _WEB.PlaybackRequiresUserGesture,
    "dark_pages": _WEB.ForceDarkMode,
}
PAGE_OPTIONS = tuple(_OPTIONS)


def set_options(settings, **values: bool) -> None:
    for name, value in values.items():
        settings.setAttribute(_OPTIONS[name], bool(value))


def option(settings, name: str) -> bool:
    return settings.testAttribute(_OPTIONS[name])


def block_unknown_schemes(settings) -> None:
    """Links to schemes with no handler (mailto:, apps) do nothing."""
    settings.setUnknownUrlSchemePolicy(
        QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes
    )


def configure_web_settings(settings: QWebEngineSettings) -> None:
    """Apply the browser's existing media and rendering preferences."""
    set_options(
        settings,
        plugins=True,
        pdf_viewer=True,
        fullscreen=True,
        webgl=True,
        canvas_acceleration=True,
        images=True,
        media_needs_gesture=False,
    )


def page_languages(chosen="") -> str:
    """The languages a profile asks sites for (Accept-Language), the way
    Chrome writes them: "fr-CA,fr;q=0.9,en;q=0.8".

    chosen: your own list ("fr-CA, en"), else your desktop's languages. The
    engine sends no Accept-Language at all unless told: sites then show their
    default language, and bot checks take a browser without one for a script.
    """
    from PyQt6.QtCore import QLocale

    wanted = (
        chosen.replace(";", ",").split(",")
        if isinstance(chosen, str) and chosen.strip()
        else QLocale.system().uiLanguages()
    )
    cleaned = [tag.split(";")[0].strip().replace("_", "-") for tag in wanted]
    known = {tag.lower() for tag in cleaned}

    def scriptless(tag):
        # Qt lists each desktop language with its script too ("en-Latn-CA"
        # beside "en-CA"), which no other browser sends: those go. A script
        # that matters ("sr-Latn-RS" with no "sr-RS") stays.
        parts = tag.split("-")
        if len(parts) > 1 and re.fullmatch(r"[A-Za-z]{4}", parts[1]):
            plain = "-".join(parts[:1] + parts[2:])
            if plain.lower() in known:
                return None
        return tag

    tags = []
    for tag in cleaned:
        if not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", tag):
            continue  # "C", "POSIX" and anything else that isn't a language.
        tag = scriptless(tag)
        if tag is None:
            continue
        # Each language is followed by its base language, as Chrome does.
        for name in (tag, tag.split("-")[0].lower()):
            if name.lower() not in (known.lower() for known in tags):
                tags.append(name)
    tags = tags[:10] or ["en-US", "en"]
    return ",".join(
        tag if index == 0 else f"{tag};q={(10 - index) / 10:.1f}"
        for index, tag in enumerate(tags)
    )


# Profiles. A private profile keeps nothing on disk; a stored one keeps its
# cookies, storage and cache in the given folders. Both ask sites for your
# languages.
def private_profile(parent=None):
    profile = QWebEngineProfile(parent)
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
    profile.setHttpAcceptLanguage(page_languages())
    return profile


class _PageWatch(QObject):
    """A profile's pages, counted as they come and go, and the renderer
    processes they used, from Qt signals delivered to this object's own slots
    (it is a child of the profile, so it goes with it). A Python function
    connected to a page's destroyed() ran after PyQt had let go of it, as the
    page went (a SIGSEGV in test_routines, December 2026): pages get no
    Python function of their own here."""

    def __init__(self, profile):
        super().__init__(profile)
        self.pages = []  # Weak references, to delete those left.
        self.live = 0
        self.gone = 0.0  # When a page of it last went.
        self.renderers = set()

    def watch(self, page):
        self.pages = [
            ref for ref in self.pages if ref() is not None and not sip.isdeleted(ref())
        ]
        self.pages.append(weakref.ref(page))
        self.live += 1
        page.destroyed.connect(self.went)
        page.renderProcessPidChanged.connect(self.renderer)

    def left(self):
        """The pages of the profile still there."""
        found = [ref() for ref in self.pages]
        return [page for page in found if page is not None and not sip.isdeleted(page)]

    @pyqtSlot()
    def went(self):
        self.live -= 1
        self.gone = time.monotonic()

    @pyqtSlot("qint64")
    def renderer(self, pid):
        if pid > 0:
            self.renderers.add(int(pid))


def _default_profile(profile) -> bool:
    """Qt's own default profile, made by Qt (Steed's are made in Python): it
    never gets a cookie filter, and its wrappers come and go, so nothing is
    kept on them."""
    return profile.parent() is None and not sip.ispyowned(profile)


def _track_page(page) -> None:
    """Note a page under its profile, and the renderer processes it used: a
    profile with a cookie filter goes only after them (delete_profiles)."""
    profile = page.profile()
    if profile is None or sip.isdeleted(profile) or _default_profile(profile):
        return
    watch = getattr(profile, "steed_watch", None)
    if watch is None or sip.isdeleted(watch):
        watch = profile.steed_watch = _PageWatch(profile)
    watch.watch(page)


def _renderer_alive(pid) -> bool:
    """Whether a renderer process (Qt WebEngine's, by its command line) runs."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as found:
            return b"--type=renderer" in found.read()
    except OSError:
        return False


def _quiet(profile) -> bool:
    """None of a profile's renderer processes running, and neither a page of
    it gone nor its cookie filter asked in the last FILTER_QUIET_S (what a
    page that went had under way is over): the engine can no longer ask."""
    watch = getattr(profile, "steed_watch", None)
    if watch is not None and not sip.isdeleted(watch):
        if watch.live > 0 or any(map(_renderer_alive, watch.renderers)):
            return False
        last = max(profile.steed_cookie_filter.asked, watch.gone)
    else:
        last = profile.steed_cookie_filter.asked
    return time.monotonic() - last >= FILTER_QUIET_S


def delete_profiles(profiles) -> None:
    """Delete engine profiles (on the Qt thread), their pages first.

    A profile without a cookie filter goes at once: nothing of Python's is
    left for the engine to call. One with a filter allows every cookie, its
    pages still left go (Qt would otherwise free the profile's store, filter
    and all, only as the last of them went, whenever that is), and it goes
    once the engine can no longer ask it (_quiet; events run meanwhile, user
    input aside, at most FILTER_WAIT_S): the IO thread, still asking for a
    page that had just gone, called into the freed store and crashed
    (tests/profiles/test_cookie_filter.py)."""
    from PyQt6.QtCore import QCoreApplication

    waiting = []
    for profile in profiles:
        if profile is None or sip.isdeleted(profile):
            continue
        holder = getattr(profile, "steed_cookie_filter", None)
        if holder is None:
            sip.delete(profile)
            continue
        holder.rules = ALLOW_ALL
        watch = getattr(profile, "steed_watch", None)
        for page in (
            watch.left() if watch is not None and not sip.isdeleted(watch) else []
        ):
            sip.delete(page)
        waiting.append(profile)
    end = time.monotonic() + FILTER_WAIT_S
    while waiting and time.monotonic() < end and not all(map(_quiet, waiting)):
        # The engine's own work (posted events), not Steed's timers: this
        # often runs while a window closes, and a timer of a part of it that
        # had gone ran on a deleted object (test_command_palette).
        QCoreApplication.sendPostedEvents()
        time.sleep(0.01)  # The IO thread has Python meanwhile.
    for profile in waiting:
        if not sip.isdeleted(profile):
            sip.delete(profile)


def delete_profile(profile) -> None:
    """delete_profiles for one."""
    delete_profiles([profile])


# How often delete_profile_later looks whether the engine is done with one.
QUIET_POLL_MS = 50
# delete_profile_later waits for the engine to be calm too: Qt WebEngine's
# profile destructor runs every task the engine has ready, and goes on while
# more come (WebEngineContext::flushMessages), so an incognito window's
# profile deleted while a page in another window flooded the engine (logging
# in a loop) held every window until the flood ended (seconds). Busy: Qt's
# thread at work more than BUSY_SHARE of the time since the last look (such a
# flood keeps it at 40 to 90%; idle, under 5%). Calm: two looks in a row. At
# most BUSY_WAIT_S, then it goes all the same.
BUSY_SHARE = 0.2
BUSY_WAIT_S = 15.0


def delete_profile_later(profile, gone=None) -> None:
    """delete_profiles for one, without holding up Steed's windows: it goes
    once the engine can no longer ask it (or after FILTER_WAIT_S) and the
    engine is calm (or after BUSY_WAIT_S), while events, timers and input go
    on (an incognito window's profile, closing with its window, held every
    window 0.3 s for its renderer to end, and seconds while a page elsewhere
    flooded the engine). gone() is called once it went. The caller must not
    let anything use it meanwhile, and deletes it with delete_profiles if it
    quits first."""
    if profile is None or sip.isdeleted(profile):
        if gone is not None:
            gone()
        return
    holder = getattr(profile, "steed_cookie_filter", None)
    if holder is not None:
        holder.rules = ALLOW_ALL
        watch = getattr(profile, "steed_watch", None)
        for page in (
            watch.left() if watch is not None and not sip.isdeleted(watch) else []
        ):
            sip.delete(page)
    start = time.monotonic()
    end, calm_end = start + FILTER_WAIT_S, start + BUSY_WAIT_S
    # When Steed last looked, Qt's thread's time then, and calm looks in a row.
    looked = [start, time.thread_time(), 0]

    def calm():
        now, spent = time.monotonic(), time.thread_time()
        share = (spent - looked[1]) / max(now - looked[0], 1e-3)
        looked[:] = [now, spent, looked[2] + 1 if share <= BUSY_SHARE else 0]
        return looked[2] >= 2 or now >= calm_end

    def check():
        if not sip.isdeleted(profile):
            settled = calm()
            if not settled or (
                holder is not None and time.monotonic() < end and not _quiet(profile)
            ):
                QTimer.singleShot(QUIET_POLL_MS, check)
                return
            sip.delete(profile)
        if gone is not None:
            gone()

    QTimer.singleShot(QUIET_POLL_MS, check)


# Profiles kept for the life of Steed, or of a browsing profile
# (lasting_profile), by name. Qt WebEngine's profile destructor runs every task
# the engine has ready, and goes on while more are ready
# (WebEngineContext::flushMessages): a profile per Steed page, or per window's
# developer tools, deleted as its window closed, held every other window while
# one of their pages kept the engine busy (1.6 to 2 s with a page logging in a
# loop). A lasting profile is made once and goes at quit, after every window
# and every page on it (release_lasting_profiles, from qt_cleanup), or soon
# after the profile it lasts with.
_LASTING = {}
# What lets one go with the profile it lasts with, by name.
_OWNERS = {}


class _LastsWith(QObject):
    """Lets go of a lasting profile soon after the object it lasts with goes:
    that object's destroyed() reaches this object's own slot (a Python
    function connected to it ran after PyQt had let go: see _PageWatch), and
    the profile goes on the next turn of the event loop, outside the other's
    destructor."""

    def __init__(self, name):
        super().__init__()
        self.name = name

    @pyqtSlot()
    def owner_gone(self):
        QTimer.singleShot(0, self.release)

    @pyqtSlot()
    def release(self):
        if _OWNERS.get(self.name) is self:
            del _OWNERS[self.name]
            release_lasting_profile(self.name)


def lasting_profile(name: str, setup=None, *, owner=None):
    """The private profile kept under name until Steed quits; made, and
    setup(profile) run on it, the first time it is asked for. owner: an
    object it lasts with instead (a browsing profile): it goes soon after
    owner does, or at quit."""
    profile = _LASTING.get(name)
    if profile is None or sip.isdeleted(profile):
        profile = private_profile()
        profile.steed_lasting = name
        if setup is not None:
            setup(profile)
        _LASTING[name] = profile
        if owner is not None:
            _OWNERS[name] = _LastsWith(name)
            owner.destroyed.connect(_OWNERS[name].owner_gone)
    return profile


def _release(profiles) -> None:
    for profile in profiles:
        watch = getattr(profile, "steed_watch", None)
        for page in (
            watch.left() if watch is not None and not sip.isdeleted(watch) else []
        ):
            sip.delete(page)
    delete_profiles(profiles)


def release_lasting_profile(name: str) -> None:
    """Delete one lasting profile now, any page still on it first."""
    profile = _LASTING.pop(name, None)
    if profile is not None and not sip.isdeleted(profile):
        _release([profile])


def release_lasting_profiles() -> None:
    """At quit, once the windows are gone (qt_cleanup): delete the lasting
    profiles, any page still on one first (pages go before their profile)."""
    profiles = [profile for profile in _LASTING.values() if not sip.isdeleted(profile)]
    _LASTING.clear()
    _OWNERS.clear()
    _release(profiles)


class _DataOnly(RequestFilter):
    """Steed's own pages are documents Steed writes (setHtml: a data: URL)
    with every asset inline; nothing else is fetched. There is deliberately
    no localhost server, file access or website cookie jar."""

    def filter(self, request):
        request.block(request.url.scheme() != "data")


def _lock_interface(profile) -> None:
    profile.steed_data_only = _DataOnly(profile)
    set_request_filter(profile, profile.steed_data_only)
    on_download(profile, lambda download: download.cancel())


def interface_profile():
    """The private profile all of Steed's own pages (browser/surfaces/html_surface.py)
    share, in every window: memory only, no request but data:, every
    download cancelled; what each page may do besides is set on the page.
    Made once and kept until Steed quits (lasting_profile), so closing a
    window or a page deletes no profile."""
    return lasting_profile("interface", _lock_interface)


def stored_profile(
    name: str, parent, *, storage, cache, keep_session_cookies: bool, memory=False
):
    """A profile kept in folders: storage (site data) and cache. memory: the
    private profile's (browser/incognito.py), whose folder is in memory and
    whose cookies, cache and permissions are kept in memory only."""
    profile = _built_profile(name, parent, storage, cache, memory)
    if profile is None:
        profile = QWebEngineProfile(name, parent)
        profile.setPersistentStoragePath(str(storage))
        profile.setCachePath(str(cache))
        profile.setHttpCacheType(_cache_type(memory))
        if memory:
            profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
            )
    if not memory:
        set_keep_session_cookies(profile, keep_session_cookies)
    profile.setHttpAcceptLanguage(page_languages())
    return profile


def _cache_type(memory):
    kind = QWebEngineProfile.HttpCacheType
    return kind.MemoryHttpCache if memory else kind.DiskHttpCache


def _built_profile(name, parent, storage, cache, memory=False):
    """A stored profile made with its folders from the start, or None.

    Setting a profile's storage folder after creating it makes Qt WebEngine
    (6.10, 6.11) replace the profile's preferences while Chromium's extension
    code still holds the old ones, so enabling an extension crashes.
    QWebEngineProfileBuilder sets the folders first. PyQt 6.11 exposes the
    builder's methods but not its constructor, so then Qt's own is called.
    """
    try:
        from PyQt6.QtWebEngineCore import QWebEngineProfileBuilder
    except ImportError:
        return None
    try:
        builder = QWebEngineProfileBuilder()
    except TypeError:
        pass  # No constructor in these bindings.
    else:
        return _configure_builder(builder, name, parent, storage, cache, memory)
    import ctypes

    from PyQt6 import sip

    try:
        library = ctypes.CDLL(
            "libQt6WebEngineCore.so.6", mode=os.RTLD_NOLOAD | ctypes.RTLD_GLOBAL
        )
        construct = library._ZN24QWebEngineProfileBuilderC1Ev
        destroy = library._ZN24QWebEngineProfileBuilderD1Ev
    except (OSError, AttributeError):
        return None
    buffer = ctypes.create_string_buffer(64)  # The builder holds one pointer.
    construct(buffer)
    try:
        builder = sip.wrapinstance(ctypes.addressof(buffer), QWebEngineProfileBuilder)
        return _configure_builder(builder, name, parent, storage, cache, memory)
    finally:
        destroy(buffer)


def _configure_builder(builder, name, parent, storage, cache, memory=False):
    builder.setPersistentStoragePath(str(storage))
    builder.setCachePath(str(cache))
    builder.setHttpCacheType(_cache_type(memory))
    if memory:
        builder.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
        )
        policy = getattr(QWebEngineProfile, "PersistentPermissionsPolicy", None)
        if policy is not None:
            builder.setPersistentPermissionsPolicy(policy.StoreInMemory)
    return builder.createProfile(name, parent)


def set_keep_session_cookies(profile, keep: bool) -> None:
    """Keep even session cookies across restarts (applies at the next start).

    Restored tabs need them: otherwise sites relying on session cookies sign
    you out at every restart even though their tabs come back.
    """
    policy = QWebEngineProfile.PersistentCookiesPolicy
    profile.setPersistentCookiesPolicy(
        policy.ForcePersistentCookies if keep else policy.AllowPersistentCookies
    )


def versions() -> dict:
    """Qt WebEngine, the Chromium its features come from, and its security fixes."""
    from PyQt6.QtWebEngineCore import (
        qWebEngineChromiumSecurityPatchVersion,
        qWebEngineChromiumVersion,
        qWebEngineVersion,
    )

    return {
        "qt": qWebEngineVersion(),
        "chromium": qWebEngineChromiumVersion(),
        "security": qWebEngineChromiumSecurityPatchVersion(),
    }


def browser_user_agent(engine_default: str) -> str:
    """The engine's user agent without the "QtWebEngine/x" token.

    Sites see that token as an embedded or unsupported browser, and some then
    distrust or drop sign-ins. Removing only the token keeps the Chrome version
    in step with the client-hint headers the engine sends.
    """
    return re.sub(r" QtWebEngine/[\w.]+", "", engine_default)


def user_agent_mismatch(user_agent: str) -> str:
    """A warning when an override claims a different Chrome than the engine."""
    from PyQt6.QtWebEngineCore import qWebEngineChromiumVersion

    claimed = re.search(r"Chrome/(\d+)", user_agent or "")
    engine = qWebEngineChromiumVersion().split(".")[0]
    if claimed and claimed.group(1) != engine:
        return (
            f"This override claims Chrome {claimed.group(1)}, but Steed's engine is "
            f"Chrome {engine} and reports that version to sites in its other "
            "headers. Sites that compare them (such as Discord and Google) may keep "
            "signing you out. Clear the override unless a site needs it."
        )
    return ""


# Tab lifecycle. A frozen tab keeps its page but runs nothing; an unloaded tab
# keeps only its address and history, and loads again when shown.
ACTIVE, FROZEN, UNLOADED = "active", "frozen", "unloaded"
TAB_STATES = (ACTIVE, FROZEN, UNLOADED)
_LIFECYCLE = QWebEnginePage.LifecycleState
_TO_ENGINE = {
    ACTIVE: _LIFECYCLE.Active,
    FROZEN: _LIFECYCLE.Frozen,
    UNLOADED: _LIFECYCLE.Discarded,
}
_FROM_ENGINE = {engine: name for name, engine in _TO_ENGINE.items()}


def tab_state(page) -> str:
    """ACTIVE, FROZEN or UNLOADED; a missing page counts as active."""
    if page is None:
        return ACTIVE
    return _FROM_ENGINE.get(page.lifecycleState(), ACTIVE)


def lightest_state(page) -> str:
    """The furthest the engine allows this page to sleep right now.

    Pages playing media, holding locks or similar stay ACTIVE or FROZEN.
    """
    return _FROM_ENGINE.get(page.recommendedState(), ACTIVE)


def renderer_pid(page) -> int:
    """The process a page runs in, or 0 while it has none (unloaded, or not
    started yet). Pages of one site may share a process."""
    return page.renderProcessPid() if page is not None else 0


def set_tab_state(page, state: str) -> None:
    page.setLifecycleState(_TO_ENGINE[state])


def on_tab_state(page, callback) -> None:
    """callback(ACTIVE, FROZEN or UNLOADED) whenever the page's state changes."""
    page.lifecycleStateChanged.connect(
        lambda state: callback(_FROM_ENGINE.get(state, ACTIVE))
    )


def wake(page) -> None:
    """Resume a frozen page, or reload an unloaded one."""
    if page is not None and tab_state(page) != ACTIVE:
        set_tab_state(page, ACTIVE)


def deeper(state: str, than: str) -> bool:
    """True when state sleeps more than the other (unloaded > frozen > active)."""
    return TAB_STATES.index(state) > TAB_STATES.index(than)


# Scripts. PAGE_WORLD is the page's own JavaScript. STEED_WORLD shares the
# page's document but not its globals, so the page can neither see nor change
# what Steed's scripts define there.
PAGE_WORLD = QWebEngineScript.ScriptWorldId.MainWorld.value
STEED_WORLD = QWebEngineScript.ScriptWorldId.ApplicationWorld.value
_INJECTION = {
    "start": QWebEngineScript.InjectionPoint.DocumentCreation,
    "ready": QWebEngineScript.InjectionPoint.DocumentReady,
    "loaded": QWebEngineScript.InjectionPoint.Deferred,
}


# A script's answer being given right now (run_script's callback): see
# answering().
_answering = [0]


def answering() -> bool:
    """Whether a script's answer is being given right now. The engine gave it
    from inside one of its own tasks and runs nothing else until it returns:
    a modal dialog that waits for you there can't be one of Steed's HTML
    dialogs, whose page would never load (round 11: Summarise my tabs froze
    the browser on "Close a chat?"). Such a dialog is shown natively."""
    return _answering[0] > 0


def _answer(callback):
    def give(value):
        _answering[0] += 1
        try:
            callback(value)
        finally:
            _answering[0] -= 1

    return give


def run_script(target, source: str, callback=None, *, world: int):
    """Run JavaScript in a page or one of its frames; callback gets the result
    (inside the engine's own task: see answering()).

    The world is required: running Steed's code where the page can reach it, or
    the page's code where it cannot, is a choice to make each time.
    """
    if callback is None:
        target.runJavaScript(source, world)
    else:
        target.runJavaScript(source, world, _answer(callback))


def run_in(target, source: str, *arguments):
    """Run JavaScript in a page or frame: run_in(target, source), with a
    world, a callback, or a world and a callback after it, as the engine's
    own call takes them. Without a world it runs in the page's own."""
    world, callback = PAGE_WORLD, None
    if arguments and callable(arguments[0]):
        callback = arguments[0]
    elif arguments:
        world = arguments[0]
        callback = arguments[1] if len(arguments) > 1 else None
    run_script(target, source, callback, world=world)


def page_script(
    name: str,
    source: str,
    *,
    world: int = STEED_WORLD,
    when: str = "ready",
    frames: bool = False,
):
    """A script every page of a profile runs: at "start", "ready" or "loaded".

    Install it with ``add_profile_script`` or a page's own script collection.
    """
    script = QWebEngineScript()
    script.setName(name)
    script.setSourceCode(source)
    script.setWorldId(world)
    script.setInjectionPoint(_INJECTION[when])
    script.setRunsOnSubFrames(frames)
    return script


def add_profile_script(profile, name: str, source: str, **options) -> None:
    profile.scripts().insert(page_script(name, source, **options))


def remove_profile_script(profile, name: str) -> None:
    """Take a profile's scripts of that name out (pages loaded from now on)."""
    scripts = profile.scripts()
    for script in scripts.find(name):
        scripts.remove(script)


# Page actions by Steed name. find_text keeps search flags here too.
_ACTIONS = {
    "back": QWebEnginePage.WebAction.Back,
    "forward": QWebEnginePage.WebAction.Forward,
    "reload": QWebEnginePage.WebAction.Reload,
    "stop": QWebEnginePage.WebAction.Stop,
    "exit_fullscreen": QWebEnginePage.WebAction.ExitFullScreen,
    "paste": QWebEnginePage.WebAction.Paste,
    "copy": QWebEnginePage.WebAction.Copy,
    "cut": QWebEnginePage.WebAction.Cut,
    "select_all": QWebEnginePage.WebAction.SelectAll,
    "undo": QWebEnginePage.WebAction.Undo,
    "redo": QWebEnginePage.WebAction.Redo,
    "inspect_element": QWebEnginePage.WebAction.InspectElement,
    "download_link": QWebEnginePage.WebAction.DownloadLinkToDisk,
    "download_image": QWebEnginePage.WebAction.DownloadImageToDisk,
    "download_media": QWebEnginePage.WebAction.DownloadMediaToDisk,
    "save_page": QWebEnginePage.WebAction.SavePage,
    "view_source": QWebEnginePage.WebAction.ViewSource,
    "open_link_new_window": QWebEnginePage.WebAction.OpenLinkInNewWindow,
}
# Pages Steed keeps from reaching the web (local_files_reach_web is off). The
# engine also refuses downloads they start, so Steed starts those itself.
LOCAL_SCHEMES = ("file", "steed")


def is_local(url) -> bool:
    return url.scheme() in LOCAL_SCHEMES


PAGE_ACTIONS = tuple(_ACTIONS)
_WEB = QWebEnginePage.WebAction
# The page menu's own items in Chrome's words, by what they do: found by their
# action, never by the engine's English text (a translated Qt WebEngine would
# change it), and shown in the language Steed is shown in.
MENU_NAMES = {
    _WEB.Back: N_("Back"),
    _WEB.Forward: N_("Forward"),
    _WEB.Reload: N_("Reload"),
    _WEB.Stop: N_("Stop"),
    _WEB.Cut: N_("Cut"),
    _WEB.Copy: N_("Copy"),
    _WEB.Paste: N_("Paste"),
    _WEB.Undo: N_("Undo"),
    _WEB.Redo: N_("Redo"),
    _WEB.SelectAll: N_("Select all"),
    _WEB.PasteAndMatchStyle: N_("Paste and match style"),
    _WEB.OpenLinkInThisWindow: N_("Open link"),
    _WEB.OpenLinkInNewWindow: N_("Open link in new window"),
    _WEB.OpenLinkInNewTab: N_("Open link in new tab"),
    _WEB.OpenLinkInNewBackgroundTab: N_("Open link in new background tab"),
    _WEB.CopyLinkToClipboard: N_("Copy link address"),
    _WEB.DownloadLinkToDisk: N_("Save link as…"),
    _WEB.CopyImageToClipboard: N_("Copy image"),
    _WEB.CopyImageUrlToClipboard: N_("Copy image address"),
    _WEB.DownloadImageToDisk: N_("Save image as…"),
    _WEB.CopyMediaUrlToClipboard: N_("Copy media address"),
    _WEB.ToggleMediaControls: N_("Show controls"),
    _WEB.ToggleMediaLoop: N_("Loop"),
    _WEB.ToggleMediaPlayPause: N_("Play or pause"),
    _WEB.ToggleMediaMute: N_("Mute or unmute"),
    _WEB.DownloadMediaToDisk: N_("Save media as…"),
    _WEB.InspectElement: N_("Inspect"),
    _WEB.ExitFullScreen: N_("Exit full screen"),
    _WEB.SavePage: N_("Save page as…"),
    _WEB.ViewSource: N_("View page source"),
}


def trigger(page, action: str) -> None:
    page.triggerAction(_ACTIONS[action])


def menu_action(page, action: str):
    """The engine's own menu entry (a QAction) for an action."""
    return page.action(_ACTIONS[action])


def name_menu_items(menu, page):
    """The engine's items in a page's right-click menu named in Steed's
    language (MENU_NAMES), each found by its action."""
    present = menu.actions()
    for action, name in MENU_NAMES.items():
        item = page.action(action)
        if item is not None and item in present:
            item.setText(tr(name))


def find_text(page, text, *, backward=False, case_sensitive=False, callback=None):
    flags = QWebEnginePage.FindFlag(0)
    if backward:
        flags |= QWebEnginePage.FindFlag.FindBackward
    if case_sensitive:
        flags |= QWebEnginePage.FindFlag.FindCaseSensitively
    if callback is None:
        page.findText(text, flags)
    else:
        page.findText(text, flags, callback)


_HIDDEN_PAGES = weakref.WeakSet()


def background_page(profile, parent):
    """A page nobody sees, in a profile (so its logins apply), for reading a
    site in the background: muted, asking for nothing, opening nothing."""
    page = QWebEnginePage(profile, parent)
    page.setAudioMuted(True)
    page.permissionRequested.connect(lambda permission: permission.deny())
    page.newWindowRequested.connect(lambda request: None)
    page.setLifecycleState(QWebEnginePage.LifecycleState.Active)
    _HIDDEN_PAGES.add(page)
    _track_page(page)
    return page


def hidden_pages():
    """The background pages (watches, automations, routines) still open:
    sites shown in no view."""
    from PyQt6 import sip

    return [page for page in list(_HIDDEN_PAGES) if not sip.isdeleted(page)]


def view_for(page):
    """The widget showing a page, or None (pages can exist without one)."""
    return QWebEngineView.forPage(page) if page is not None else None


def view_around(widget):
    """The web view a widget belongs to (keyboard focus sits in a child of the
    view), or None."""
    while widget is not None:
        if isinstance(widget, QWebEngineView):
            return widget
        widget = widget.parentWidget()
    return None


_FAILURES = {
    "denied": QWebEngineUrlRequestJob.Error.RequestDenied,
    "not_found": QWebEngineUrlRequestJob.Error.UrlNotFound,
    "invalid": QWebEngineUrlRequestJob.Error.UrlInvalid,
    "failed": QWebEngineUrlRequestJob.Error.RequestFailed,
}


def fail_request(job, reason: str) -> None:
    """Answer a steed:// request with "denied", "not_found", "invalid" or "failed"."""
    job.fail(_FAILURES[reason])


# Secure DNS (browser/privacy/secure_dns.py). PyQt6 binds QWebEngineGlobalSettings'
# DnsMode type but not setDnsMode itself, so Steed calls the function in Qt's
# own library with a DnsMode PyQt built (passed by reference on Linux).
_SET_DNS_MODE = "_ZN24QWebEngineGlobalSettings10setDnsModeENS_7DnsModeE"


def _dns_function():
    import ctypes
    import os

    import PyQt6

    library = ctypes.CDLL(
        os.path.join(
            os.path.dirname(PyQt6.__file__), "Qt6", "lib", "libQt6WebEngineCore.so.6"
        )
    )
    function = getattr(library, _SET_DNS_MODE)
    function.restype = ctypes.c_bool
    function.argtypes = [ctypes.c_void_p]
    return function


def set_dns_mode(mode, servers=()):
    """mode: "system", "fallback" (secure, else the system's) or "secure"
    (secure only). False when the engine refused it or has no such call."""
    from PyQt6 import sip
    from PyQt6.QtWebEngineCore import QWebEngineGlobalSettings

    choice = QWebEngineGlobalSettings.DnsMode()
    choice.secureMode = {
        "system": QWebEngineGlobalSettings.SecureDnsMode.SystemOnly,
        "fallback": QWebEngineGlobalSettings.SecureDnsMode.SecureWithFallback,
        "secure": QWebEngineGlobalSettings.SecureDnsMode.SecureOnly,
    }[mode]
    choice.serverTemplates = list(servers)
    try:
        return bool(_dns_function()(sip.unwrapinstance(choice)))
    except (OSError, AttributeError):
        return False
