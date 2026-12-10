"""Native filtering with asynchronous last-known-good list updates."""

import json
import re
import threading
import time
from collections import OrderedDict

import adblock
from PyQt6.QtCore import QCoreApplication, QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from browser import webengine
from browser.extensions import extension_rules
from browser.privacy import adblock_stand_ins, scriptlets
from browser.utils import load_json, save_json

SOURCES = (
    "https://easylist.to/easylist/easylist.txt",
    "https://easylist.to/easylist/easyprivacy.txt",
)
# Optional (config "adblock_annoyances", off by default): Fanboy's Annoyance
# List, from easylist.to beside the others. It hides what EasyList leaves
# alone: sites' own pop-ups and promotions, newsletter boxes, cookie notices
# (it includes the EasyList Cookie List) and social buttons.
ANNOYANCES = "https://easylist.to/easylist/fanboy-annoyance.txt"
# Optional (config "adblock_ublock", on by default): uBlock Origin's own
# lists, downloaded with EasyList and EasyPrivacy (they are meant to go with
# them): its filters, for video ads such as YouTube's and sites that refuse ad
# blockers, their quick fixes (the latest of those) and unbreak (exceptions
# for what the other lists break). Steed trusts them with every scriptlet, as
# uBlock Origin trusts its own lists.
UBLOCK = (
    "https://ublockorigin.github.io/uAssets/filters/filters.txt",
    "https://ublockorigin.github.io/uAssets/filters/quick-fixes.txt",
    "https://ublockorigin.github.io/uAssets/filters/unbreak.txt",
)
# Other lists of your own, by address (config "adblock_lists"): https only.
MAX_OWN_LISTS = 5
MAX_LIST_ADDRESS = 2000
BOOTSTRAP = [
    "||doubleclick.net^",
    "||googlesyndication.com^",
    "||googleadservices.com^",
    "||adservice.google.com^",
    "||amazon-adsystem.com^",
    "||adsrvr.org^",
    "||scorecardresearch.com^",
    "||taboola.com^",
    "||outbrain.com^",
    "||criteo.com^",
    "||criteo.net^",
    "||pubmatic.com^",
    "||rubiconproject.com^",
]


# Downloaded lists update by themselves every this many days (EasyList's and
# EasyPrivacy's own "Expires: 4 days"); config "adblock_update_days" chooses
# 1, 4 or 7, or 0 for only when you press Update now.
UPDATE_DAYS = 4
UPDATE_CHOICES = (
    (4, "Every 4 days, as the lists ask"),
    (1, "Every day"),
    (7, "Every week"),
    (0, "Only when I press Update now"),
)
# How soon after Steed starts, and how often while it runs, they are checked.
FIRST_CHECK_MS = 90_000
CHECK_EVERY_MS = 3 * 60 * 60 * 1000

# Blocking is on from the start, with BOOTSTRAP until the lists are downloaded.
STARTER = (
    "Using Steed's short starter list of ad and tracker networks. Download "
    "EasyList and EasyPrivacy to block most ads and trackers."
)
# What blocking by address and hiding page parts can't do, said plainly.
LIMITS = (
    "Steed blocks requests to the ad and tracker addresses on the lists, hides "
    "the parts of pages they name, and runs the small page scripts uBlock "
    "Origin's lists add for sites that need more, such as YouTube's video ads. "
    "A site that changes faster than those lists can show its ads until they "
    "catch up (they update by themselves, and Update now fetches them at once), "
    "and without them ads a site plays from its own servers still show. So can "
    "a site's own "
    "pop-ups and offers (a sale box over an article, say) and a space a site "
    "keeps empty for an ad: the annoyances list hides many of those pop-ups, "
    "and a rule of your own hides any one."
)


# Your own rules (config "adblock_rules"): the same syntax as the lists,
# "||ads.example^" to block, "example.com##.banner" to hide an element.
MAX_OWN_RULES = 1000
MAX_RULE_LENGTH = 1000


def own_rules(config):
    """Your rules, cleaned: no comments, blanks, or overlong lines."""
    raw = config.get("adblock_rules", []) if config is not None else []
    if not isinstance(raw, list):
        return []
    found = []
    for line in raw:
        line = str(line).strip() if isinstance(line, str) else ""
        if line and not line.startswith(("!", "[")) and len(line) <= MAX_RULE_LENGTH:
            if "\n" not in line and line not in found:
                found.append(line)
    return found[:MAX_OWN_RULES]


def list_address(text):
    """A filter list's address as Steed keeps it, or "" unless it is a plain
    https address (no user name or password)."""
    if not isinstance(text, str) or len(text.strip()) > MAX_LIST_ADDRESS:
        return ""
    url = QUrl(text.strip(), QUrl.ParsingMode.StrictMode)
    if not url.isValid() or url.scheme() != "https" or not url.host() or url.userInfo():
        return ""
    return url.toString()


def own_lists(config):
    """Your other lists' addresses, cleaned: https, each once, none of
    Steed's own, at most MAX_OWN_LISTS."""
    raw = config.get("adblock_lists", []) if config is not None else []
    if not isinstance(raw, list):
        return []
    found = []
    for text in raw:
        address = list_address(text)
        if address and address not in found and address not in steeds_lists():
            found.append(address)
    return found[:MAX_OWN_LISTS]


# How many pages' blocked counts are kept (the latest ones).
PAGES_KEPT = 200


def steeds_lists():
    """The lists Steed offers itself (never one of yours too)."""
    return (*SOURCES, ANNOYANCES, *UBLOCK)


def trusted_list(address) -> bool:
    """Whether a list may use every scriptlet (uBlock Origin's own)."""
    return address in UBLOCK


def extra_sources(config):
    """The lists downloaded beside EasyList and EasyPrivacy: uBlock Origin's
    and the annoyances list when they are on, then yours."""
    if config is None:
        return []
    ublock = config.get("adblock_ublock", True) is True
    annoyances = config.get("adblock_annoyances", False) is True
    return (
        (list(UBLOCK) if ublock else [])
        + ([ANNOYANCES] if annoyances else [])
        + own_lists(config)
    )


# What uBlock Origin's lists ask about the blocker in "!#if" lines: Steed is
# Chromium on a desktop and reads uBlock Origin's syntax; anything else
# (Firefox, phones, uBlock Origin Lite, HTML filtering) it isn't or hasn't.
LIST_ENVIRONMENT = {"env_chromium": True, "ext_ublock": True}


def _holds(condition):
    """An "!#if" condition: names, "!" for not, "&&" and "||"."""
    return any(
        all(
            LIST_ENVIRONMENT.get(name.strip().lstrip("!").strip(), False)
            != name.strip().startswith("!")
            for name in part.split("&&")
        )
        for part in condition.split("||")
    )


def list_rules(payload):
    """A list's rules: no comments, headers or blank lines, nor what its
    "!#if … !#else … !#endif" lines leave for other blockers."""
    rules, skipping = [], []
    for line in payload.splitlines():
        line = line.strip()
        if line.startswith("!#"):
            if line.startswith("!#if "):
                skipping.append(not _holds(line[5:]))
            elif line.startswith("!#else") and skipping:
                skipping[-1] = not skipping[-1]
            elif line.startswith("!#endif") and skipping:
                skipping.pop()
            continue
        if line and not line.startswith(("!", "[")) and not any(skipping):
            rules.append(line)
    return rules


def usable_list(payload):
    """Whether a download looks like a filter list (not a web page, not
    huge, not nearly empty)."""
    return not (
        len(payload) > 10_000_000
        or payload.lstrip().startswith("<")
        or len(payload.splitlines()) < 10
    )


# A $redirect's priority ("redirect=noop.js:5"), which the engine reads as
# part of the name: dropped, so the stand-in is found.
REDIRECT_PRIORITY = re.compile(r"(redirect(?:-rule)?=[^,:$]+):-?\d+")


def _sorted_rules(rules):
    """A list's rules for the engine, and its scriptlet rules apart."""
    plain, scripted = [], []
    for rule in rules:
        if scriptlets.is_rule(rule):
            scripted.append(rule)
        elif "redirect" in rule:
            plain.append(REDIRECT_PRIORITY.sub(r"\1", rule))
        else:
            plain.append(rule)
    return plain, scripted


class FilterEngine:
    """Compile off the request path; serialize access to the Rust binding.
    trusted: rules of lists Steed trusts with every scriptlet."""

    def __init__(self, rules, trusted=()):
        plain, scripted = _sorted_rules(rules)
        trusted_plain, trusted_scripted = _sorted_rules(trusted)
        # The scriptlets lists ask a site's pages to run (##+js), by site.
        self.scriptlets = scriptlets.ScriptletIndex(
            [(scripted, False), (trusted_scripted, True)]
        )
        filters = adblock.FilterSet()
        filters.add_filters(plain + trusted_plain)
        self.engine = adblock.Engine(filters, optimize=True)
        # What $redirect= and $redirect-rule= rules may name instead.
        adblock_stand_ins.add_to(self.engine)
        self.lock = threading.RLock()

    def blocked(self, url, source, resource):
        """False to let a request go, True to block it, or the name of the
        stand-in to serve instead (a $redirect rule's, adblock_stand_ins)."""
        with self.lock:
            result = self.engine.check_network_urls(url, source, resource)
        if not result.matched:
            return False
        return adblock_stand_ins.name_in(result.redirect) or True

    def selectors(self, url, classes=(), ids=()):
        with self.lock:
            resources = self.engine.url_cosmetic_resources(url)
            selectors = list(resources.hide_selectors)
            if not resources.generichide:
                selectors.extend(
                    self.engine.hidden_class_id_selectors(
                        list(classes), list(ids), resources.exceptions
                    )
                )
            return selectors


# The scriptlets of this many sites stay ready in a profile (the latest).
SCRIPTLET_SITES = 64
SCRIPTLET_SCRIPT = "steed-scriptlets "


class FilterInterceptor(webengine.RequestFilter):
    # The blocked request's host, and the page it was for (its first party).
    blocked = pyqtSignal(str, str)

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self.profile = parent
        # Sites whose pages run scriptlets in this profile: host -> the
        # profile script's name ("" when the lists have none for it).
        self.scriptlet_sites: OrderedDict[str, str] = OrderedDict()
        self._scriptlets_for = None

    def filter(self, request):
        # Extensions' network rules (extension_rules) come first, as in Chrome.
        if self.profile is not None and extension_rules.apply(self.profile, request):
            return
        request_url = request.url
        scheme = request_url.scheme()
        if not self.service.applies_now():
            self.forget_scriptlets()  # Blocking is off: pages run without them.
            return
        if scheme not in ("http", "https"):
            return
        if request.main_frame:
            # A page loads: its count starts again (the site menu's figure).
            self.service.page_started(request_url.toString())
        # A site left alone is one whose pages are not filtered, as uBlock
        # Origin's and Firefox's per-site switches do: what its pages load
        # from other hosts too (checked by the request's host alone, the
        # site menu's switch left aboutamazon.com's trackers blocked).
        # Exception match on the host string directly; no QUrl per request.
        page = request.page
        excluded = self.service.host_excluded(
            page.host()
        ) or self.service.host_excluded(request_url.host())
        if request.resource in ("main_frame", "sub_frame"):
            # Before the page (or frame) starts: its site's scriptlets.
            self.prepare_scriptlets(request_url, excluded)
        if excluded:
            return
        source = page.toString()
        # The filter lists' names for two of the kinds.
        resource = {"main_frame": "document", "sub_frame": "subdocument"}.get(
            request.resource, request.resource
        )
        verdict = self.service.engine.blocked(request_url.toString(), source, resource)
        if verdict:
            if isinstance(verdict, str) and not request.main_frame:
                # A stand-in the page can live with (an empty script, a
                # see-through image), as the rule asks.
                request.redirect(adblock_stand_ins.address(verdict))
            else:
                request.block()
            self.blocked.emit(request_url.host(), source)

    def prepare_scriptlets(self, url, excluded=False):
        """Have the profile run the scriptlets the lists give url's site at
        the start of its pages and frames, from this load on. The latest
        SCRIPTLET_SITES sites keep theirs; new lists, or sites to leave alone,
        start afresh."""
        if self.profile is None:
            return
        engine = self.service.engine
        state = (engine, self.service.left_alone())
        if state != self._scriptlets_for:
            self.forget_scriptlets()
            self._scriptlets_for = state
        index = getattr(engine, "scriptlets", None)
        host = url.host(QUrl.ComponentFormattingOption.FullyEncoded).lower()
        if excluded or not isinstance(index, scriptlets.ScriptletIndex) or not host:
            return
        if host in self.scriptlet_sites:
            self.scriptlet_sites.move_to_end(host)
            return
        calls = index.calls_for(host)
        name = SCRIPTLET_SCRIPT + host if calls else ""
        if calls:
            webengine.add_profile_script(
                self.profile,
                name,
                scriptlets.page_source(host, calls, state[1]),
                world=webengine.PAGE_WORLD,
                when="start",
                frames=True,
            )
        self.scriptlet_sites[host] = name
        while len(self.scriptlet_sites) > SCRIPTLET_SITES:
            _, gone = self.scriptlet_sites.popitem(last=False)
            if gone:
                webengine.remove_profile_script(self.profile, gone)

    def forget_scriptlets(self):
        """Pages from now on run no scriptlets until their sites' are found
        again."""
        if not self.scriptlet_sites:
            return
        for name in self.scriptlet_sites.values():
            if name:
                webengine.remove_profile_script(self.profile, name)
        self.scriptlet_sites.clear()
        self._scriptlets_for = None


class AdBlocker(QObject):
    changed = pyqtSignal()
    # New rules are in use: pages already open hide what they now cover.
    installed = pyqtSignal()
    compiled = pyqtSignal(object, object, object)
    compilation_failed = pyqtSignal(str)

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.cache = config.config_dir / "filter_lists.json"
        # The optional lists' rules by address (the annoyances list, yours),
        # kept apart so turning one off drops its rules at once.
        self.extra_cache = config.config_dir / "filter_lists_extra.json"
        self.extra_rules = self._load_extras()
        self._update_pending = False
        self._sources = SOURCES
        self._required = len(SOURCES)
        self._fetched_extras = {}
        self._list_failures = []
        cached = load_json(self.cache, [])
        valid = (
            isinstance(cached, list)
            and cached
            and all(isinstance(r, str) for r in cached)
        )
        self.status = "Cached filter lists loaded" if valid else STARTER
        # A full EasyList compile takes seconds, so it never runs on the GUI
        # thread. Start with the cheap bootstrap rules and swap in the cached
        # list once a worker finishes.
        self.engine = FilterEngine(BOOTSTRAP)
        self.compiling = False
        self._pending_rules = cached if valid else None
        # The lists without your own rules; those are added on each compile.
        self.base_rules = cached if valid else list(BOOTSTRAP)
        self._recompile = False
        self.count = 0
        # Blocked requests this session by site, so the page can show what
        # was blocked, not only how much.
        self.sites: dict[str, int] = {}
        # Blocked requests by the page they were for (its address without
        # #fragment), for the latest pages: the site menu's "blocked here".
        self.pages: OrderedDict[str, int] = OrderedDict()
        self.network = QNetworkAccessManager(self)
        self.replies: list[QNetworkReply] = []
        self.payloads = []
        self.updating = False
        # Request interception must not touch config, JSON, or QUrl per request.
        self._apply_enabled = True
        self._apply_exceptions: tuple[str, ...] = ()
        self._apply_revision = -1
        self._refresh_exceptions()
        self.compiled.connect(self.install)
        self.compilation_failed.connect(self.fail)
        # Downloaded lists (not only the starter list) are kept up to date:
        # checked a little after Steed starts, then every few hours.
        self.has_lists = bool(valid)
        self.update_timer = QTimer(self)
        self.update_timer.setSingleShot(True)
        self.update_timer.timeout.connect(self._scheduled_check)
        if QCoreApplication.instance() is not None:  # Not in a bare script.
            self.update_timer.start(FIRST_CHECK_MS)
        # Initialize state and connect both outcomes before starting a worker:
        # even a tiny cached list can finish before __init__ returns.
        if valid or own_rules(config) or self._extra_now():
            self._compile_async(self.base_rules, self.status)

    def update_days(self):
        """How often the downloaded lists update by themselves, in days (0:
        only when you press Update now)."""
        days = self.config.get("adblock_update_days", UPDATE_DAYS)
        known = [choice for choice, _ in UPDATE_CHOICES]
        return days if type(days) is int and days in known else UPDATE_DAYS

    def lists_updated(self):
        """When EasyList and EasyPrivacy were last downloaded (a time), or
        None while only the starter list is in use."""
        if not self.has_lists:
            return None
        try:
            return self.cache.stat().st_mtime
        except OSError:
            return None

    def update_if_due(self, now=None):
        """Download the lists again when they are older than the chosen
        days; True when an update started."""
        updated = self.lists_updated()
        days = self.update_days()
        if (
            updated is None
            or not days
            or not self.config.get("adblock_enabled", True)
            or self.updating
            or self.compiling
        ):
            return False
        if (now if now is not None else time.time()) - updated < days * 86400:
            return False
        self.update()
        return True

    def _scheduled_check(self):
        self.update_if_due()
        self.update_timer.start(CHECK_EVERY_MS)

    def lists_summary(self, now=None):
        """The lists in use and how they stay up to date, in words."""
        updated = self.lists_updated()
        if updated is None:
            return ""
        from datetime import datetime

        when = datetime.fromtimestamp(updated)
        today = datetime.fromtimestamp(now if now is not None else time.time())
        age = (today.date() - when.date()).days
        said = (
            "today"
            if age <= 0
            else "yesterday"
            if age == 1
            else f"on {when.day} {when:%b}"
        )
        days = self.update_days()
        how = (
            "They update by themselves every day."
            if days == 1
            else f"They update by themselves every {days} days."
            if days
            else "They update when you press Update now."
        )
        return f"EasyList and EasyPrivacy, updated {said}. {how}"

    def _load_extras(self):
        raw = load_json(self.extra_cache, {})
        if not isinstance(raw, dict):
            return {}
        return {
            address: rules
            for address, rules in raw.items()
            if isinstance(address, str)
            and isinstance(rules, list)
            and all(isinstance(rule, str) for rule in rules)
        }

    def _extra_now(self, extras=None, trusted=None):
        """The rules of the optional lists that are on (only those Steed
        trusts with every scriptlet, or only the others)."""
        extras = self.extra_rules if extras is None else extras
        return [
            rule
            for address in extra_sources(self.config)
            if trusted is None or trusted_list(address) == trusted
            for rule in extras.get(address, ())
        ]

    def _compile_async(self, rules, success_status, extras=None):
        """Compile rules (with the optional lists that are on, and your own)
        off the GUI thread and install them via the event loop. rules are
        EasyList and EasyPrivacy; they and extras are what is cached."""
        self.compiling = True
        self.status = "Compiling filter lists..."
        self.changed.emit()
        extras = dict(self.extra_rules if extras is None else extras)
        everything = (
            list(rules)
            + self._extra_now(extras, trusted=False)
            + own_rules(self.config)
        )
        trusted = self._extra_now(extras, trusted=True)

        def compile_rules():
            try:
                engine = FilterEngine(everything, trusted)
            except Exception as error:
                try:
                    self.compilation_failed.emit(str(error))
                except RuntimeError:
                    pass  # Application was closed while compilation ran.
                return
            try:
                self.compiled.emit(engine, rules, extras)
            except RuntimeError:
                pass  # Application was closed while compilation ran.

        threading.Thread(target=compile_rules, daemon=True).start()

    def attach(self, profile):
        adblock_stand_ins.install(profile)
        interceptor = FilterInterceptor(self, profile)
        interceptor.blocked.connect(self.note_blocked)
        profile.adblock_interceptor = interceptor
        webengine.set_request_filter(profile, interceptor)

    def _refresh_exceptions(self, force=False):
        """Recompute the per-request cache from configuration.

        The request path only compares an integer revision, so any direct config
        write still takes effect without re-parsing the exception list.
        """
        revision = getattr(self.config, "revision", 0)
        if not force and revision == self._apply_revision:
            return
        self._apply_revision = revision
        raw = self.config.get("adblock_exceptions", [])
        if isinstance(raw, list):
            sites = {
                site.strip().lower().lstrip(".")
                for site in raw
                if isinstance(site, str)
            }
        else:
            sites = set()
        self._apply_enabled = bool(self.config.get("adblock_enabled", True))
        self._apply_exceptions = tuple(sorted(sites))
        self._apply_revision = revision

    def applies_now(self):
        """Cheap request-path gate; the caller still checks the host.

        Also refreshes the cached exceptions, so interceptRequest can rely on
        _apply_enabled and host_excluded without re-reading configuration.
        """
        self._refresh_exceptions()
        return self._apply_enabled

    def applies(self, url):
        self._refresh_exceptions()
        if not self._apply_enabled:
            return False
        host = QUrl(url).host().lower()
        return bool(host) and not self.host_excluded(host)

    def left_alone(self):
        """The sites left alone (adblock_exceptions), as checked."""
        return self._apply_exceptions

    def host_excluded(self, host):
        """Exception check for an already-known host; avoids building a QUrl."""
        self._refresh_exceptions()
        if not self._apply_enabled or not host:
            return False
        return any(
            host == site or host.endswith("." + site) for site in self._apply_exceptions
        )

    def note_blocked(self, host, page=""):
        from browser.privacy.privacy import site_of

        self.count += 1
        site = site_of(host)
        self.sites[site] = self.sites.get(site, 0) + 1
        if page:
            self._count_page(page, 1)
        self.changed.emit()

    def _count_page(self, page, add):
        key = page.split("#", 1)[0]
        self.pages[key] = self.pages.get(key, 0) + add if add else 0
        self.pages.move_to_end(key)
        while len(self.pages) > PAGES_KEPT:
            self.pages.popitem(last=False)

    def page_started(self, address):
        """A page (main frame) starts loading: what is blocked from now on is
        counted for it afresh."""
        self._count_page(address, 0)

    def blocked_on(self, url):
        """Requests blocked for the page at url (a QUrl) since it loaded; for
        an address a site changed without loading (a web app), the latest
        page of that site loaded; None when Steed saw none."""
        key = url.toString().split("#", 1)[0]
        if key in self.pages:
            return self.pages[key]
        host = url.host()
        for address in reversed(self.pages):
            if QUrl(address).host() == host:
                return self.pages[address]
        return None

    def summary(self):
        """What blocking has done this session, in words."""
        if not self.count:
            return "Nothing blocked yet since Steed started."
        busiest = sorted(self.sites.items(), key=lambda item: -item[1])[:3]
        return (
            f"Blocked since Steed started: {self.count:,} "
            + ("request" if self.count == 1 else "requests")
            + ", most from "
            + ", ".join(f"{site} ({count:,})" for site, count in busiest)
            + "."
        )

    def update(self):
        if self.updating or self.compiling:
            # Asked while busy (Welcome's answer during the first compile,
            # a list turned on during a download): it runs next.
            self._update_pending = True
            return
        self.updating = True
        self.payloads = []
        # EasyList and EasyPrivacy must arrive; an optional list that fails
        # keeps its last copy.
        self._sources = (*SOURCES, *extra_sources(self.config))
        self._required = len(SOURCES)
        self._fetched_extras = {}
        self._list_failures = []
        self.status = "Downloading filter lists..."
        self.changed.emit()
        self.fetch(0)

    def lists_changed(self):
        """The annoyances list or your own lists changed: download a new one
        with the others; drop the rules of one turned off, downloading
        nothing."""
        wanted = extra_sources(self.config)
        gone = [address for address in self.extra_rules if address not in wanted]
        for address in gone:
            del self.extra_rules[address]
        if gone:
            try:
                save_json(self.extra_cache, self.extra_rules)
            except OSError:
                pass  # Rules not cached are only compiled while turned on.
        if any(address not in self.extra_rules for address in wanted):
            self.update()
        else:
            self.refresh_rules()

    def refresh_rules(self):
        """Your own rules changed: compile them with the lists again."""
        if self.compiling or self.updating:
            self._recompile = True
            return
        self._compile_async(self.base_rules, None)

    def refresh_settings(self):
        """Re-read toggles after the settings or ad-blocking dialog changes them."""
        self._refresh_exceptions(force=True)
        self.changed.emit()

    def fetch(self, index):
        if index == len(self._sources):
            self.status = "Compiling filter lists..."
            self.changed.emit()
            rules = [rule for payload in self.payloads for rule in list_rules(payload)]
            self._compile_async(rules, None, self._fetched_extras)
            return
        address = self._sources[index]
        required = index < self._required
        request = QNetworkRequest(QUrl(address))
        request.setTransferTimeout(20_000)
        reply = self.network.get(request)
        self.replies.append(reply)
        reply.downloadProgress.connect(
            lambda received, total: reply.abort() if received > 10_000_000 else None
        )

        def finished():
            if reply in self.replies:
                self.replies.remove(reply)
            failed = reply.error() != QNetworkReply.NetworkError.NoError
            payload = (
                "" if failed else bytes(reply.readAll()).decode("utf-8", "replace")
            )
            reply.deleteLater()
            if not failed and usable_list(payload):
                if required:
                    self.payloads.append(payload)
                else:
                    self._fetched_extras[address] = list_rules(payload)
            elif required:
                self.fail(
                    "Filter download failed; previous rules retained."
                    if failed
                    else "Invalid filter list; previous rules retained."
                )
                return
            else:
                # An optional list keeps its last copy, and the rest go on.
                kept = address in self.extra_rules
                if kept:
                    self._fetched_extras[address] = self.extra_rules[address]
                self._list_failures.append((QUrl(address).host(), kept))
            self.fetch(index + 1)

        reply.finished.connect(finished)

    def install(self, engine, rules, extras=None):
        self.compiling = False
        self._pending_rules = None
        wanted = extra_sources(self.config)
        extras = {
            address: found
            for address, found in (extras or {}).items()
            if address in wanted
        }
        if self.updating:
            # Compiled rules are always written back to the same cache files.
            try:
                save_json(self.cache, rules)
                save_json(self.extra_cache, extras)
            except OSError:
                self.fail("Could not save updated rules; previous rules retained.")
                return
        self.engine = engine
        self.base_rules = rules
        self.extra_rules = extras
        if self.updating:
            self.has_lists = True  # Downloaded: kept up to date from now on.
        # Compiling used far more memory than the compiled rules keep, on its
        # thread's heap, which glibc keeps until it is trimmed (EasyList and
        # EasyPrivacy: 44 MB measured, in Steed's own process for good).
        from browser.engine import memory_trim

        memory_trim.schedule()
        downloaded, self.updating = self.updating, False
        failures, self._list_failures = self._list_failures, []
        own = len(own_rules(self.config))
        mine = f" and {own:,} of your own" if own else ""
        if rules == BOOTSTRAP:
            yours = f", and {own:,} rules of your own." if own else "."
            self.status = STARTER.replace("networks.", "networks" + yours, 1)
        else:
            self.status = (
                f"{len(rules) + len(self._extra_now()):,} rules loaded"
                + mine
                + "."
                # Pages already open were checked against the old rules; what
                # the new ones hide goes from them at once (installed).
                + (
                    " Pages already open hide what they cover now; pages you"
                    " open or reload from now on are blocked with them too."
                    if downloaded
                    else ""
                )
            )
        for host, kept in dict.fromkeys(failures) if downloaded else ():
            self.status += f" Couldn't download the list from {host}; " + (
                "its last copy stays in use." if kept else "it isn't used yet."
            )
        self.changed.emit()
        self.installed.emit()
        self._next()

    def _next(self):
        """What was asked while busy: an update, or your rules again."""
        if self._update_pending:
            self._update_pending = self._recompile = False
            self.update()
        elif self._recompile:
            self._recompile = False
            self.refresh_rules()

    def fail(self, message):
        self.compiling = False
        self._pending_rules = None
        self.updating = False
        self._list_failures = []
        self.status = message
        self.changed.emit()
        self._next()

    def apply_cosmetic(self, tab):
        from PyQt6 import sip

        url = tab.url().toString()
        if not self.applies(url):
            return

        def apply(data):
            if (
                sip.isdeleted(tab)
                or tab.url().toString() != url
                or not isinstance(data, dict)
                or not self.applies(url)
            ):
                return
            styles = []
            for document in data.get("documents", []):
                document_url = document["url"]
                if not self.applies(document_url):
                    continue
                selectors = self.engine.selectors(
                    document_url, document["classes"], document["ids"]
                )
                styles.append(
                    {
                        "path": document["path"],
                        "documentUrl": document["documentUrl"],
                        "css": "\n".join(
                            selector + " {display:none!important;}"
                            for selector in selectors
                        ),
                    }
                )
            script = """(() => {
                for (const entry of STYLES) {
                    try {
                        let doc = document;
                        for (const index of entry.path) {
                            doc = doc.querySelectorAll('iframe,frame')[index]?.contentDocument;
                            if (!doc) break;
                        }
                        // A frame may have navigated since collection. Never
                        // apply the old document's rules to a different page.
                        if (!doc || doc.URL !== entry.documentUrl) continue;
                        let style = doc.getElementById('__custom_browser_adblock');
                        if (!style) {
                            style = doc.createElement('style');
                            style.id = '__custom_browser_adblock';
                            (doc.head || doc.documentElement).appendChild(style);
                        }
                        style.textContent = entry.css;
                    } catch (error) { /* cross-origin or removed frame */ }
                }
            })();""".replace("STYLES", json.dumps(styles))
            webengine.run_script(tab.page(), script, world=webengine.STEED_WORLD)

        # Collect from the main frame and every same-origin subframe so
        # cosmetic rules also apply inside iframes. Cross-origin frames cannot
        # be inspected; that limitation is reported rather than worked around.
        script = """(() => {
            const documents = [];
            const collect = (doc, path, parentUrl) => {
                if (documents.length >= 32 || path.length > 8) return;
                // about:blank/srcdoc inherit their containing page's origin.
                const url = doc.URL.startsWith('about:') ? parentUrl : doc.URL;
                const elements = [...doc.querySelectorAll('[class],[id]')].slice(0, 3000);
                documents.push({path, url, documentUrl:doc.URL,
                    classes:[...new Set(elements.flatMap(e => [...e.classList]))],
                    ids:elements.map(e => e.id).filter(Boolean)});
                [...doc.querySelectorAll('iframe,frame')].forEach((frame, index) => {
                    try {
                        if (frame.contentDocument) collect(frame.contentDocument, [...path, index], url);
                    } catch (error) { /* cross-origin: not inspectable */ }
                });
            };
            collect(document, [], document.URL);
            return {documents};
        })();"""
        webengine.run_script(tab.page(), script, apply, world=webengine.STEED_WORLD)
