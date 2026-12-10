"""Pure policy and filtering regressions (no browser initialization required)."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtCore import QUrl
from PyQt6.QtNetwork import QNetworkCookie
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineUrlRequestInfo

from browser.config import Config
from browser.downloads.download_manager import DownloadManager
from browser.privacy.ad_blocker import AdBlocker, FilterEngine, FilterInterceptor
from browser.profiles.cookie_sharing import CookieSharing, cookie_key
from browser.profiles.cookie_snapshot import (
    COOLDOWN_MS,
    MAX_COOLDOWN_RETRIES,
    MAX_POLL_ATTEMPTS,
    MAX_TIMEOUT_RETRIES,
    VERIFIED_AGAINST_QT,
    CookieSnapshot,
)
from browser.tabs.tab_manager import ClosedTabHistory, TabState
from browser.utils import load_json, save_json
from browser.webengine import (
    GOOGLE_LOGIN_USER_AGENT,
    SiteCompatibilityInterceptor,
    google_login_user_agent,
)
from browser.window.browser_window import BrowserPage


def cookie(value=b"global", domain=".example.org"):
    result = QNetworkCookie(b"session", value)
    result.setDomain(domain)
    result.setPath("/")
    return result


class CookieSnapshotPolicyTests(unittest.TestCase):
    """Refresh scheduling, which no longer waits on a live engine."""

    def snapshot(self):
        snapshot = CookieSnapshot.__new__(CookieSnapshot)
        snapshot.closed = False
        snapshot.ready = True
        snapshot.pending = False
        snapshot.dirty = False
        snapshot.attempts = 0
        snapshot.request_id = 0
        snapshot.revision = 0
        snapshot.request_revision = 0
        snapshot.retries = 0
        snapshot.cooldowns = 0
        snapshot.timeouts = 0
        snapshot.timed_out = False
        snapshot.retryable_error = False
        snapshot.skipped_partitioned = 0
        snapshot.frontend = Mock()
        snapshot.sleeping = False
        snapshot.idle = Mock()
        snapshot.deferred = Mock()
        snapshot.last_wake = 0
        snapshot.timer = Mock()
        snapshot.loaded = Mock()
        snapshot.failed = Mock()
        return snapshot

    def test_refresh_requested_during_a_pending_run_is_not_dropped(self):
        """Qt reports a cookie overwrite while a run is still in flight.

        Dropping that request loses the update with nothing left to retrigger
        it, which is how an overwritten global cookie stayed stale forever.
        """
        snapshot = self.snapshot()
        snapshot.pending = True
        snapshot.dirty = False
        CookieSnapshot.refresh(snapshot)
        self.assertTrue(snapshot.dirty, "a queued refresh must be recorded")

    def test_stale_result_is_discarded_when_a_change_overtook_it(self):
        snapshot = self.snapshot()
        snapshot.pending = True
        snapshot.dirty = True
        snapshot.revision = 2
        snapshot.request_revision = 1
        with patch.object(
            CookieSnapshot, "refresh", lambda self: setattr(self, "requeued", True)
        ):
            CookieSnapshot.accept_result(snapshot, {"cookies": []})
        self.assertTrue(
            getattr(snapshot, "requeued", False),
            "a result that lost the race must trigger another run",
        )
        self.assertFalse(snapshot.pending, "the run must no longer be pending")

    def test_the_cookie_list_says_what_went_wrong_in_plain_words(self):
        from browser.profiles.cookie_manager import CookieManager

        said = []
        snapshot = self.snapshot()
        snapshot.on_ready(False)
        said.append(snapshot.failed.emit.call_args.args[0])
        snapshot = self.snapshot()
        snapshot.pending, snapshot.timeouts = True, MAX_TIMEOUT_RETRIES
        snapshot.attempts = MAX_POLL_ATTEMPTS
        snapshot.poll()
        said.append(snapshot.failed.emit.call_args.args[0])
        snapshot = self.snapshot()
        snapshot.pending, snapshot.revision = True, 1
        snapshot.retries, snapshot.cooldowns = 3, MAX_COOLDOWN_RETRIES
        snapshot.accept_result({"cookies": []})
        said.append(snapshot.failed.emit.call_args.args[0])
        snapshot = self.snapshot()
        snapshot.pending = True
        snapshot.accept_result({"error": "Protocol error (Storage.getCookies)"})
        said.append(snapshot.failed.emit.call_args.args[0])
        self.assertIn("couldn't read the cookies", said[0])
        self.assertIn("took too long", said[1])
        self.assertIn("kept changing their cookies", said[2])
        self.assertIn("(Protocol error (Storage.getCookies))", said[3])
        # What the list shows: loading, loaded, and a failure as it was said.
        manager = SimpleNamespace(snapshot=self.snapshot(), _update_timer=Mock())
        manager.snapshot.skipped_partitioned = 2
        CookieManager._on_snapshot(manager, [])
        said.append(manager.status)
        CookieManager._on_snapshot_failed(manager, said[1])
        self.assertEqual(manager.status, said[1])
        self.assertIn("Showing every cookie sites have stored.", said[4])
        self.assertIn("2 kept by a site only inside another site", said[4])
        for message in said:
            for jargon in ("inspection", "frontend", "partitioned", "cached"):
                self.assertNotIn(jargon, message.lower())

    def test_target_unavailable_retries_are_bounded(self):
        snapshot = self.snapshot()
        with patch("browser.profiles.cookie_snapshot.QTimer.singleShot") as scheduled:
            for attempt in range(MAX_COOLDOWN_RETRIES + 1):
                snapshot.refresh()
                snapshot.accept_result({"error": "Inspection target unavailable"})
                self.assertEqual(
                    scheduled.call_count, min(attempt + 1, MAX_COOLDOWN_RETRIES)
                )
            self.assertEqual(snapshot.failed.emit.call_count, 1)
            self.assertFalse(snapshot.pending)

    def test_timeouts_retry_then_report_failure(self):
        snapshot = self.snapshot()
        with patch("browser.profiles.cookie_snapshot.QTimer.singleShot") as scheduled:
            snapshot.refresh()
            for attempt in range(MAX_TIMEOUT_RETRIES + 1):
                snapshot.attempts = MAX_POLL_ATTEMPTS
                snapshot.poll()
                self.assertFalse(snapshot.pending)
                if attempt < MAX_TIMEOUT_RETRIES:
                    self.assertEqual(scheduled.call_count, attempt + 1)
                    delay, callback = scheduled.call_args.args
                    self.assertEqual(delay, COOLDOWN_MS)
                    snapshot.failed.emit.assert_not_called()
                    callback()
                    self.assertTrue(snapshot.pending)
                else:
                    self.assertEqual(scheduled.call_count, MAX_TIMEOUT_RETRIES)
                    snapshot.failed.emit.assert_called_once()

    def test_success_resets_recovery_budgets(self):
        snapshot = self.snapshot()
        snapshot.cooldowns = MAX_COOLDOWN_RETRIES
        snapshot.timeouts = MAX_TIMEOUT_RETRIES
        snapshot.retryable_error = True
        snapshot.refresh()
        snapshot.accept_result({"cookies": []})
        self.assertEqual(snapshot.cooldowns, 0)
        self.assertEqual(snapshot.timeouts, 0)
        self.assertFalse(snapshot.retryable_error)
        snapshot.loaded.emit.assert_called_once_with([])

    def test_timeout_callback_does_not_restart_closed_snapshot(self):
        snapshot = self.snapshot()
        snapshot.timed_out = True
        snapshot.timeouts = 1
        snapshot.closed = True
        snapshot._resume_after_cooldown()
        snapshot.frontend.runJavaScript.assert_not_called()

    def test_late_poll_response_cannot_complete_a_new_request(self):
        snapshot = self.snapshot()
        snapshot.refresh()
        old_request = snapshot.request_id
        snapshot.pending = False  # The old inspection timed out.
        snapshot.refresh()
        snapshot.accept_result({"cookies": []}, old_request)
        self.assertTrue(snapshot.pending)
        snapshot.loaded.emit.assert_not_called()
        snapshot.accept_result({"cookies": []}, snapshot.request_id)
        snapshot.loaded.emit.assert_called_once_with([])


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        home.start()
        self.addCleanup(home.stop)
        self.config = Config()

    def test_google_login_compatibility_matches_only_https_account_host(self):
        for url, expected in (
            ("https://accounts.google.com/signin", GOOGLE_LOGIN_USER_AGENT),
            ("https://ACCOUNTS.GOOGLE.COM/", GOOGLE_LOGIN_USER_AGENT),
            ("http://accounts.google.com/", None),
            ("https://accounts.google.com.evil.example/", None),
            ("https://sub.accounts.google.com/", None),
            ("https://accounts.google.com@evil.example/", None),
            ("https://mail.google.com/", None),
            ("https://example.org/?next=https://accounts.google.com/", None),
        ):
            with self.subTest(url=url):
                self.assertEqual(google_login_user_agent(QUrl(url)), expected)

    def test_google_login_compatibility_is_independent_of_adblock_settings(self):
        with patch("browser.privacy.ad_blocker.QNetworkAccessManager"):
            service = AdBlocker(self.config)
        service.engine = Mock()
        service.engine.blocked.return_value = False
        interceptor = FilterInterceptor(service)
        compatibility = SiteCompatibilityInterceptor(self.config)
        info = Mock()
        info.requestUrl.return_value = QUrl("https://accounts.google.com/signin")
        info.requestMethod.return_value = b"GET"
        info.firstPartyUrl.return_value = QUrl("https://accounts.google.com/")
        info.resourceType.return_value = (
            QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
        )
        for enabled, exceptions in (
            (True, []),
            (False, []),
            (True, ["accounts.google.com"]),
        ):
            with self.subTest(enabled=enabled, exceptions=exceptions):
                self.config.update(
                    {"adblock_enabled": enabled, "adblock_exceptions": exceptions}
                )
                info.reset_mock()
                interceptor.interceptRequest(info)
                compatibility.interceptRequest(info)
                info.setHttpHeader.assert_called_once_with(
                    b"User-Agent", GOOGLE_LOGIN_USER_AGENT
                )
        # A settings change must affect the next request without reattaching
        # the interceptor or overriding the profile's global User-Agent.
        self.config.set("google_login_compatibility", False)
        info.reset_mock()
        interceptor.interceptRequest(info)
        compatibility.interceptRequest(info)
        info.setHttpHeader.assert_not_called()

    def test_compiled_lists_give_back_what_compiling_used(self):
        # Compiling EasyList and EasyPrivacy used far more memory than the
        # compiled rules keep, on its thread's heap, which glibc keeps until
        # it is trimmed: 44 MB stayed in Steed's own process for good.
        with patch("browser.privacy.ad_blocker.QNetworkAccessManager"):
            service = AdBlocker(self.config)
        rules = ["||ads.fixture.example^"]
        with patch("browser.engine.memory_trim.schedule") as schedule:
            service.install(FilterEngine(rules), rules)
        schedule.assert_called_once()
        self.assertEqual(service.base_rules, rules)

    def test_google_compatibility_keeps_network_filtering_active(self):
        with patch("browser.privacy.ad_blocker.QNetworkAccessManager"):
            service = AdBlocker(self.config)
        service.engine = Mock()
        service.engine.blocked.return_value = True
        interceptor = FilterInterceptor(service)
        info = Mock()
        info.requestUrl.return_value = QUrl("https://fixture-ads.example/advert.js")
        info.firstPartyUrl.return_value = QUrl("https://example.org/")
        info.resourceType.return_value = (
            QWebEngineUrlRequestInfo.ResourceType.ResourceTypeScript
        )
        interceptor.interceptRequest(info)
        info.setHttpHeader.assert_not_called()
        info.block.assert_called_once_with(True)

    def test_blocked_requests_are_counted_for_the_page_they_were_for(self):
        # The site menu says how many ads and trackers were blocked on this
        # page (round 8, power: no protection indicator).
        with patch("browser.privacy.ad_blocker.QNetworkAccessManager"):
            service = AdBlocker(self.config)
        service.engine = Mock()
        interceptor = FilterInterceptor(service)
        interceptor.blocked.connect(service.note_blocked)

        def request(address, page, kind, blocked):
            service.engine.blocked.return_value = blocked
            info = Mock()
            info.requestUrl.return_value = QUrl(address)
            info.firstPartyUrl.return_value = QUrl(page)
            info.resourceType.return_value = getattr(
                QWebEngineUrlRequestInfo.ResourceType, "ResourceType" + kind
            )
            interceptor.interceptRequest(info)

        page = "https://news.example/story"
        self.assertIsNone(service.blocked_on(QUrl(page)))
        request(page, page, "MainFrame", False)
        self.assertEqual(service.blocked_on(QUrl(page)), 0)
        for address in ("https://ads.example/a.js", "https://track.example/p.gif"):
            request(address, page, "Script", True)
        request("https://news.example/logo.png", page, "Image", False)
        self.assertEqual(service.blocked_on(QUrl(page + "#comments")), 2)
        # Another page counts on its own.
        other = "https://shop.example/"
        request(other, other, "MainFrame", False)
        request("https://ads.example/b.js", other, "Script", True)
        self.assertEqual(service.blocked_on(QUrl(other)), 1)
        self.assertEqual(service.blocked_on(QUrl(page)), 2)
        # A web app's next address on the same site: its latest page's count.
        self.assertEqual(service.blocked_on(QUrl("https://news.example/next")), 2)
        # Loaded again, it counts afresh.
        request(page, page, "MainFrame", False)
        self.assertEqual(service.blocked_on(QUrl(page)), 0)

    def test_the_blocked_count_says_what_was_blocked(self):
        from browser.privacy.adblock_dialog import AdBlockDialog

        with patch("browser.privacy.ad_blocker.QNetworkAccessManager"):
            service = AdBlocker(self.config)
        interceptor = FilterInterceptor(service)
        interceptor.blocked.connect(service.note_blocked)
        page = SimpleNamespace(
            service=service, status=Mock(), update_button=Mock(), lists_note=Mock()
        )

        def shown():
            AdBlockDialog.refresh(page)
            return page.status.setText.call_args.args[0]

        # A bare "0" read as broken: it says why nothing is counted yet.
        self.assertIn("Nothing blocked yet", shown())
        for address, kind in (
            ("https://example.org/", "MainFrame"),
            ("https://example.org/logo.png", "Image"),
            ("https://ads.doubleclick.net/pixel.gif", "Image"),
            ("https://securepubads.g.doubleclick.net/gpt.js", "Script"),
            ("https://www.taboola.com/feed.js", "Script"),
        ):
            info = Mock()
            info.requestUrl.return_value = QUrl(address)
            info.firstPartyUrl.return_value = QUrl("https://example.org/")
            info.resourceType.return_value = getattr(
                QWebEngineUrlRequestInfo.ResourceType, "ResourceType" + kind
            )
            interceptor.interceptRequest(info)
        self.assertEqual(service.count, 3)
        self.assertIn(
            "Blocked since Steed started: 3 requests, most from "
            "ads.doubleclick.net (1), securepubads.g.doubleclick.net (1), "
            "taboola.com (1).",
            shown(),
        )

    def test_a_new_install_blocks_and_says_so_and_what_it_cant(self):
        from browser.privacy.ad_blocker import LIMITS
        from browser.privacy.adblock_dialog import AdBlockDialog

        with patch("browser.privacy.ad_blocker.QNetworkAccessManager"):
            service = AdBlocker(self.config)
        self.assertTrue(service.applies_now())
        self.assertTrue(
            service.engine.blocked(
                "https://securepubads.g.doubleclick.net/tag/js/gpt.js",
                "https://example.org/",
                "script",
            )
        )
        page = SimpleNamespace(
            service=service, status=Mock(), update_button=Mock(), lists_note=Mock()
        )
        AdBlockDialog.refresh(page)
        shown = page.status.setText.call_args.args[0]
        # "Basic blocking only" read as off: it says it's on, with what.
        self.assertTrue(
            shown.startswith("Blocking is on. Using Steed's short starter list")
        )
        self.assertIn("Download EasyList and EasyPrivacy", shown)
        self.config.set("adblock_enabled", False)
        AdBlockDialog.refresh(page)
        self.assertTrue(
            page.status.setText.call_args.args[0].startswith("Blocking is off.")
        )
        # Never implying full coverage: what it can't block, in plain words.
        self.assertIn("YouTube's video ads", LIMITS)
        self.assertNotIn("scriptlet", LIMITS)
        # A site's own pop-up over an article, and an empty ad space, were
        # taken for blocking that did not work: it says those can show too.
        self.assertIn("own pop-ups", LIMITS)
        self.assertIn("keeps empty for an ad", LIMITS)

    def test_downloaded_lists_update_by_themselves_and_the_page_says_so(self):
        # "Download / Update EasyList and EasyPrivacy" read as fetching the
        # lists by hand (everyday review, r11), and they were only fetched by
        # hand. Downloaded lists update by themselves (every 4 days, as they
        # ask; or 1 or 7, or only by hand) and the page says so.
        from browser.privacy.adblock_dialog import AdBlockDialog

        def page_for(service):
            page = SimpleNamespace(
                service=service, status=Mock(), update_button=Mock(), lists_note=Mock()
            )
            AdBlockDialog.refresh(page)
            return page

        with patch("browser.privacy.ad_blocker.QNetworkAccessManager"):
            starter = AdBlocker(self.config)
        # The starter list alone: nothing to keep up to date; the button
        # downloads the full lists.
        self.assertIsNone(starter.lists_updated())
        with patch.object(starter, "update") as update:
            self.assertFalse(starter.update_if_due())
        update.assert_not_called()
        page = page_for(starter)
        page.update_button.setText.assert_called_with(
            "Download EasyList and EasyPrivacy"
        )
        page.lists_note.setVisible.assert_called_with(False)
        cache = self.config.config_dir / "filter_lists.json"
        save_json(cache, ["||fixture^"])

        def immediate_worker(*, target, daemon):
            return Mock(start=target)

        with (
            patch(
                "browser.privacy.ad_blocker.threading.Thread",
                side_effect=immediate_worker,
            ),
            patch("browser.privacy.ad_blocker.QNetworkAccessManager"),
        ):
            service = AdBlocker(self.config)
        self.assertFalse(service.compiling)
        saved = cache.stat().st_mtime
        day = 86400

        def due(after_days):
            with patch.object(service, "update") as update:
                started = service.update_if_due(saved + after_days * day)
            self.assertEqual(update.called, started)
            return started

        self.assertFalse(due(3))
        self.assertTrue(due(5))
        self.config.set("adblock_update_days", 7)
        self.assertFalse(due(5))
        self.assertTrue(due(8))
        self.config.set("adblock_update_days", 0)  # Only when you press it.
        self.assertFalse(due(60))
        self.config.set("adblock_update_days", 4)
        self.config.set("adblock_enabled", False)
        self.assertFalse(due(60))
        self.config.set("adblock_enabled", True)
        page = page_for(service)
        page.update_button.setText.assert_called_with("Update now")
        said = page.lists_note.setText.call_args.args[0]
        self.assertIn("EasyList and EasyPrivacy, updated today", said)
        self.assertIn("They update by themselves every 4 days.", said)
        self.assertIn("updated yesterday", service.lists_summary(saved + day))
        self.config.set("adblock_update_days", 0)
        self.assertIn("when you press Update now", service.lists_summary())

    def test_extra_lists_are_off_by_default_and_only_https(self):
        from browser.privacy.ad_blocker import (
            ANNOYANCES,
            MAX_OWN_LISTS,
            SOURCES,
            UBLOCK,
            extra_sources,
            list_address,
            own_lists,
        )

        # The annoyances list (sites' own pop-ups and promotions, which
        # EasyList leaves alone) comes from easylist.to, beside the others.
        self.assertEqual(
            ANNOYANCES, "https://easylist.to/easylist/fanboy-annoyance.txt"
        )
        # uBlock Origin's lists (video ads) come with the others unless
        # turned off; the annoyances list only when turned on.
        self.assertEqual(extra_sources(self.config), list(UBLOCK))
        self.config.set("adblock_ublock", False)
        self.assertEqual(extra_sources(self.config), [])
        self.config.set("adblock_annoyances", True)
        self.assertEqual(extra_sources(self.config), [ANNOYANCES])
        # Lists of your own: https addresses only, each once, a few at most.
        self.assertEqual(
            list_address(" https://lists.example/mine.txt "),
            "https://lists.example/mine.txt",
        )
        for wrong in (
            "http://lists.example/mine.txt",
            "ftp://lists.example/mine.txt",
            "javascript:alert(1)",
            "https://user:secret@lists.example/mine.txt",
            "https:///mine.txt",
            "lists.example/mine.txt",
            "",
            "https://" + "a" * 3000 + ".example/",
        ):
            with self.subTest(address=wrong):
                self.assertEqual(list_address(wrong), "")
        self.config.set(
            "adblock_lists",
            [
                "https://lists.example/mine.txt",
                "https://lists.example/mine.txt",
                "http://insecure.example/list.txt",
                5,
                ANNOYANCES,
                SOURCES[0],
                UBLOCK[0],
            ]
            + [f"https://lists.example/{n}.txt" for n in range(10)],
        )
        # EasyList, EasyPrivacy and the annoyances list are never yours twice.
        self.assertEqual(
            own_lists(self.config),
            ["https://lists.example/mine.txt"]
            + [f"https://lists.example/{n}.txt" for n in range(MAX_OWN_LISTS - 1)],
        )
        self.assertEqual(
            extra_sources(self.config), [ANNOYANCES, *own_lists(self.config)]
        )
        self.assertEqual(own_lists({"adblock_lists": "https://x.example/a"}), [])

    def test_google_get_redirect_is_deferred_with_target_url(self):
        page = Mock(spec=BrowserPage)
        page.site_compatibility = SiteCompatibilityInterceptor(self.config)
        page.site_compatibility.last_main_method = b"GET"
        target = QUrl("https://accounts.google.com/signin?continue=fixture")
        with patch("browser.window.browser_window.QTimer.singleShot") as timer:
            accepted = BrowserPage.navigation_allowed(page, target, "redirect", True)
        self.assertFalse(accepted)
        with patch("browser.window.browser_window.sip.isdeleted", return_value=False):
            timer.call_args.args[1]()
        page.setUrl.assert_called_once_with(target)

    def test_google_post_redirect_and_subframe_are_not_replayed(self):
        page = Mock(spec=BrowserPage)
        page.site_compatibility = SiteCompatibilityInterceptor(self.config)
        target = QUrl("https://accounts.google.com/signin")
        for method, is_main_frame in ((b"POST", True), (b"GET", False)):
            with self.subTest(method=method, is_main_frame=is_main_frame):
                page.site_compatibility.last_main_method = method
                with patch("browser.window.browser_window.QTimer.singleShot") as timer:
                    accepted = BrowserPage.acceptNavigationRequest(
                        page,
                        target,
                        QWebEnginePage.NavigationType.NavigationTypeRedirect,
                        is_main_frame,
                    )
                self.assertTrue(accepted)
                timer.assert_not_called()

    def test_fast_cached_filter_compilation_is_installed(self):
        rules = ["||fixture-ads.example^"]
        save_json(self.config.config_dir / "filter_lists.json", rules)
        bootstrap, cached = Mock(), Mock()

        def immediate_worker(*, target, daemon):
            return Mock(start=target)

        with (
            patch(
                "browser.privacy.ad_blocker.FilterEngine",
                side_effect=[bootstrap, cached],
            ),
            patch(
                "browser.privacy.ad_blocker.threading.Thread",
                side_effect=immediate_worker,
            ),
            patch("browser.privacy.ad_blocker.QNetworkAccessManager"),
        ):
            service = AdBlocker(self.config)
        self.assertIs(service.engine, cached)
        self.assertFalse(service.compiling)
        self.assertFalse(service.updating)
        self.assertIn("1 rules loaded", service.status)

    def test_your_own_rules_join_the_lists_and_are_never_cached(self):
        from browser.privacy.ad_blocker import own_rules

        save_json(
            self.config.config_dir / "filter_lists.json", ["||listed-ads.example^"]
        )
        self.config.set(
            "adblock_rules",
            ["! a note", "example.org##.cookie-banner", "", "||mine.example^"],
        )

        def immediate_worker(*, target, daemon):
            return Mock(start=target)

        with (
            patch(
                "browser.privacy.ad_blocker.threading.Thread",
                side_effect=immediate_worker,
            ),
            patch("browser.privacy.ad_blocker.QNetworkAccessManager"),
        ):
            service = AdBlocker(self.config)
            self.assertIn("and 2 of your own", service.status)
            engine = service.engine
            for url in ("https://listed-ads.example/a.js", "https://mine.example/b.js"):
                self.assertTrue(engine.blocked(url, "https://example.org", "script"))
            self.assertIn(".cookie-banner", engine.selectors("https://example.org"))
            self.assertEqual(service.base_rules, ["||listed-ads.example^"])
            self.config.set("adblock_rules", ["||other.example^"])
            service.refresh_rules()
            self.assertFalse(
                service.engine.blocked(
                    "https://mine.example/b.js", "https://example.org", "script"
                )
            )
            self.assertTrue(
                service.engine.blocked(
                    "https://other.example/c.js", "https://example.org", "script"
                )
            )
        self.assertEqual(
            own_rules({"adblock_rules": ["x" * 2000, "ok##.a", "ok##.a", 5]}),
            ["ok##.a"],
        )

    def test_fast_cached_filter_failure_keeps_bootstrap_and_allows_update(self):
        save_json(self.config.config_dir / "filter_lists.json", ["||fixture^"])
        bootstrap = Mock()

        def immediate_worker(*, target, daemon):
            return Mock(start=target)

        with (
            patch(
                "browser.privacy.ad_blocker.FilterEngine",
                side_effect=[bootstrap, ValueError("Invalid cached list")],
            ),
            patch(
                "browser.privacy.ad_blocker.threading.Thread",
                side_effect=immediate_worker,
            ),
            patch("browser.privacy.ad_blocker.QNetworkAccessManager"),
        ):
            service = AdBlocker(self.config)
        self.assertIs(service.engine, bootstrap)
        self.assertFalse(service.compiling)
        self.assertFalse(service.updating)
        self.assertEqual(service.status, "Invalid cached list")

    def sharing(self, fresh=True):
        self.config.set("global_cookie_sharing_mode", "on_switch")
        sharing = CookieSharing(self.config, Mock())
        profile = Mock()
        directory = self.config.profiles_dir / "work"
        directory.mkdir()
        sharing.register("work", profile, directory, fresh)
        sharing.enable("work")
        return sharing, profile.cookieStore.return_value

    def test_closed_tabs_are_bounded_and_profile_isolated(self):
        history = ClosedTabHistory(limit=2)
        for index in range(3):
            history.push("work", TabState(str(index), str(index), "Group"), index)
        self.assertIsNone(history.pop("other"))
        self.assertEqual(history.pop("work").index, 2)
        self.assertEqual(history.pop("work").state.url, "1")
        self.assertIsNone(history.pop("work"))

    def test_global_update_preserves_local_login(self):
        sharing, store = self.sharing()
        original = cookie()
        sharing.global_added(original)
        store.setCookie.assert_called_once()
        sharing.target_added("work", original)
        sharing.target_added("work", cookie(b"local"))
        sharing.global_added(cookie(b"new-global"))
        self.assertEqual(store.setCookie.call_count, 1)
        sharing.global_removed(original)
        store.deleteCookie.assert_not_called()

    def test_global_deletion_only_removes_inherited(self):
        sharing, store = self.sharing()
        original = cookie()
        sharing.global_added(original)
        sharing.target_added("work", original)
        sharing.global_removed(original)
        self.assertEqual(store.setCookie.call_count, 2)
        sharing.target_removed("work", original)
        self.assertFalse(sharing.local("work", "example.org"))

    def test_global_deletion_spares_sites_kept_local(self):
        sharing, store = self.sharing()
        original = cookie()
        sharing.global_added(original)
        sharing.target_added("work", original)  # Inherited, unchanged.
        sharing.mark_local("work", "example.org")  # Its site kept separate.
        sharing.global_removed(original)
        # Deleting writes an expired copy; the kept site gets no write at all.
        self.assertEqual(store.setCookie.call_count, 1)
        store.deleteCookie.assert_not_called()
        # Another profile's inherited copy (no local choice) still goes.
        other, other_store = self.sharing_named("home")
        other.global_added(original)
        other.target_added("home", original)
        other.global_removed(original)
        self.assertEqual(other_store.setCookie.call_count, 2)
        expired = other_store.setCookie.call_args[0][0]
        self.assertEqual(expired.expirationDate().toSecsSinceEpoch(), 1)  # Expired.

    def sharing_named(self, name):
        self.config.set("global_cookie_sharing_mode", "on_switch")
        sharing = CookieSharing(self.config, Mock())
        profile = Mock()
        directory = self.config.profiles_dir / name
        directory.mkdir()
        sharing.register(name, profile, directory, True)
        sharing.enable(name)
        return sharing, profile.cookieStore.return_value

    def test_local_deletion_does_not_resurrect(self):
        sharing, store = self.sharing()
        original = cookie()
        sharing.global_added(original)
        sharing.target_added("work", original)
        sharing.protect_deletion("work", [original])
        sharing.target_removed("work", original)
        sharing.reconcile("work")
        self.assertEqual(store.setCookie.call_count, 1)

    def test_migration_does_not_assume_existing_store_empty(self):
        sharing, store = self.sharing(fresh=False)
        sharing.global_added(cookie())
        store.setCookie.assert_not_called()
        sharing.use_global("work", "example.org")
        store.setCookie.assert_called_once()

    def test_sharing_off_copies_only_the_sites_you_chose(self):
        sharing, store = self.sharing()
        self.config.set("global_cookie_sharing_mode", "off")
        sharing.global_added(cookie())
        sharing.global_added(cookie(domain=".other.example"))
        store.setCookie.assert_not_called()
        sharing.use_global("work", "example.org")
        store.setCookie.assert_called_once()

    def test_no_plaintext_cookie_in_journal(self):
        sharing, store = self.sharing()
        sharing.global_added(cookie(b"top-secret-cookie"))
        data = sharing.paths["work"].read_text()
        self.assertNotIn("top-secret-cookie", data)
        self.assertIn("inherited", data)

    def test_unknown_origin_not_guessed(self):
        sharing, store = self.sharing()
        sharing.global_added(cookie(domain=""))
        self.assertEqual(sharing.global_cookies, {})
        store.setCookie.assert_not_called()

    def test_host_only_copy_preserves_scope(self):
        sharing, store = self.sharing()
        sharing.global_added(cookie(domain="example.org"))
        copy, origin = store.setCookie.call_args.args
        self.assertEqual(copy.domain(), "")
        self.assertEqual(origin.host(), "example.org")

    def test_late_inherited_cookie_obeys_global_deletion(self):
        sharing, store = self.sharing()
        original = cookie()
        sharing.global_added(original)
        sharing.global_removed(original)
        sharing.target_added("work", original)
        self.assertEqual(store.setCookie.call_count, 2)
        self.assertIn(cookie_key(original), load_json(sharing.deletions_file))

    def test_clear_all_then_reset_one_site_keeps_other_sites_blocked(self):
        sharing, store = self.sharing()
        sharing.global_added(cookie())
        sharing.global_added(cookie(domain=".other.example"))
        sharing.protect_deletion("work")
        sharing.use_global("work", "example.org")
        self.assertFalse(sharing.local("work", "example.org"))
        self.assertTrue(sharing.local("work", "other.example"))

    def test_inheritance_disabled_does_not_process_startup_tombstones(self):
        sharing, store = self.sharing()
        original = cookie()
        sharing.global_added(original)
        sharing.enabled.clear()
        sharing.global_removed(original)
        sharing.target_added("work", original)
        self.assertEqual(store.setCookie.call_count, 1)
        sharing.enable("work")
        self.assertEqual(store.setCookie.call_count, 2)

    def test_cookie_snapshot_records_build_identity(self):
        """The snapshot path relies on private Chromium internals.

        Record the engine version it was last confirmed against so a Qt upgrade
        review knows exactly what to re-verify.
        """
        self.assertRegex(VERIFIED_AGAINST_QT, r"^\d+\.\d+\.\d+$")

    def test_download_abandoned_prompt_cancels_and_cleans_up(self):
        manager = DownloadManager(self.config, destination_picker=lambda *_: "")
        request = Mock()
        request.page.return_value = None
        request.suggestedFileName.return_value = "abandoned.bin"
        manager.handle(request, "default")
        request.cancel.assert_called_once()
        request.deleteLater.assert_called_once()
        self.assertEqual(manager.records, {})
        self.assertEqual(manager.requests, {})

    def test_download_dialog_failure_still_cancels_request(self):
        picker = Mock(side_effect=RuntimeError("no file dialog"))
        manager = DownloadManager(self.config, destination_picker=picker)
        request = Mock()
        request.page.return_value = None
        request.suggestedFileName.return_value = "boom.bin"
        with self.assertLogs("browser.downloads.download_manager", level="ERROR"):
            manager.handle(request, "default")
        request.cancel.assert_called_once()
        self.assertEqual(manager.records, {})

    def test_download_without_destination_provider_is_declined(self):
        manager = DownloadManager(self.config)
        request = Mock()
        request.page.return_value = None
        request.suggestedFileName.return_value = "file.bin"
        manager.handle(request, "default")
        request.cancel.assert_called_once()
        request.accept.assert_not_called()
        self.assertEqual(manager.records, {})

    def test_download_injected_destination_owns_request_until_completion(self):
        path = self.config.config_dir / "chosen.bin"
        picker = Mock(return_value=str(path))
        manager = DownloadManager(self.config, destination_picker=picker)
        request = Mock()
        request.page.return_value = None
        request.suggestedFileName.return_value = "../../site.bin"
        request.url.return_value = QUrl("https://example.org/site.bin")
        request.receivedBytes.return_value = 4
        request.totalBytes.return_value = 4
        request.state.return_value = SimpleNamespace(name="DownloadCompleted")
        request.isPaused.return_value = False
        manager.handle(request, "work")
        picker.assert_called_once_with("site.bin", None)
        request.setDownloadDirectory.assert_called_once_with(str(path.parent))
        request.setDownloadFileName.assert_called_once_with("chosen.bin")
        request.accept.assert_called_once()
        request.cancel.assert_not_called()
        record = next(iter(manager.records.values()))
        self.assertEqual(record.state, "DownloadCompleted")
        self.assertEqual(record.path, str(path))
        self.assertEqual(load_json(manager.history_file)[0]["received"], 4)

    def test_closed_sharing_does_not_enable_new_profiles(self):
        config = self.config
        config.update(
            {
                "global_cookie_sharing_mode": "all_profiles",
                "global_cookie_sharing_apply_on_startup": True,
            }
        )
        sharing = CookieSharing(config, Mock())
        sharing.register("work", Mock(), config.profiles_dir / "work", fresh=True)
        sharing.closed = True
        sharing.enable("work")
        self.assertEqual(sharing.enabled, set(), "a closed registry must not resume")
        self.assertEqual(sharing.states["work"]["inherited"], {})

    def test_cookie_sharing_reconcile_stops_when_closed(self):
        sharing, store = self.sharing()
        sharing.global_added(cookie())
        sharing.closed = True
        sharing.enabled.clear()
        before = store.setCookie.call_count
        sharing.reconcile("work")
        sharing.use_global("work", "example.org")
        sharing.enable("work")
        self.assertEqual(store.setCookie.call_count, before)
        self.assertEqual(sharing.enabled, set())

    def test_download_restart_marks_unfinished_interrupted(self):
        save_json(
            self.config.config_dir / "downloads.json",
            [
                {
                    "download_id": "old",
                    "name": "file",
                    "path": "/tmp/file",
                    "profile": "work",
                }
            ],
        )
        manager = DownloadManager(self.config)
        self.assertEqual(manager.records["old"].state, "Interrupted")
        self.assertFalse(manager.active())

    def test_filter_network_exception_and_cosmetic(self):
        engine = FilterEngine(
            [
                "||ads.example^",
                "@@||ads.example/allowed.js$script",
                "example.org##.advert",
                "##.generic-ad",
            ]
        )
        self.assertTrue(
            engine.blocked(
                "https://ads.example/banner.js", "https://example.org", "script"
            )
        )
        self.assertFalse(
            engine.blocked(
                "https://ads.example/allowed.js", "https://example.org", "script"
            )
        )
        self.assertIn(".advert", engine.selectors("https://example.org"))
        self.assertIn(
            ".generic-ad", engine.selectors("https://example.org", ["generic-ad"])
        )
