"""Cookie inspection only when needed, and settings added in newer versions."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.config import Config
from browser.engine import memory_modes
from browser.window.browser_window import BrowserWindow


class StoredModeTests(unittest.TestCase):
    def config(self, values):
        class Store:
            def __init__(self):
                self.data = dict(values)

            def get(self, key, default=None):
                return self.data.get(key, default)

        return Store()

    def test_a_new_setting_follows_the_mode_the_others_match(self):
        saver = memory_modes.preset("saver")
        old = {k: v for k, v in saver.items() if k != "cookie_inspection"}
        config = self.config(old)
        self.assertEqual(memory_modes.mode(config), "saver")
        self.assertEqual(memory_modes.values(config)["cookie_inspection"], "needed")
        self.assertEqual(memory_modes.mode(self.config({})), "balanced")
        self.assertEqual(
            memory_modes.values(self.config({}))["cookie_inspection"], "always"
        )


class OnDemandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        Config().set("cookie_inspection", "needed")
        self.window = BrowserWindow()
        self.window.show()
        self.registry = self.window.profile_manager.registry
        self.windows = [self.window]

    def tearDown(self):
        for window in reversed(self.windows):
            window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def test_only_a_sharing_profile_starts_inspection(self):
        self.assertEqual(self.window.profile_manager.current_profile_name, "global")
        self.assertEqual(set(self.registry.snapshots), set())
        self.assertEqual(set(self.registry.deferred_inspection), {"global"})
        # Incognito's waits for a window to show it.
        self.assertIsNone(self.incognito_snapshot(self.registry.search_profile))
        self.assertTrue(
            self.window.cookie_manager.status.startswith(
                "Showing cookies as sites set them"
            )
        )
        # A new install shares no sign-ins; this profile shares Global's.
        self.window.config.set("global_cookie_sharing_mode", "on_switch")
        self.window.profile_manager.create_profile("work")
        self.window._switch_to_profile("work")
        self.wait(lambda: {"work", "global"} <= set(self.registry.snapshots))
        self.assertIsNone(self.incognito_snapshot(self.registry.search_profile))
        self.assertIsNotNone(self.window.cookie_manager.snapshot)

    def incognito_snapshot(self, engine):
        return self.registry.snapshot("search", engine)

    def settle(self):
        for _ in range(30):
            self.app.processEvents()
            time.sleep(0.01)

    def test_sharing_off_starts_none_until_a_site_is_shared(self):
        manager = self.window.profile_manager
        self.assertTrue(self.registry.sharing_off())
        manager.create_profile("work")
        self.window._switch_to_profile("work")
        self.settle()
        # Nothing is shared, so no helper runs, and the Memory page says so.
        self.assertEqual(set(self.registry.snapshots), set())
        self.assertEqual(memory_modes.usage([self.window])["inspectors"]["total"], 0)
        self.assertTrue(
            self.window.cookie_manager.status.startswith(
                "Showing cookies as sites set them"
            )
        )
        # A site chosen from the cookie list needs them.
        manager.use_global_cookies("example.org")
        self.wait(lambda: {"work", "global"} <= set(self.registry.snapshots))

    def test_turning_sharing_on_starts_the_shown_profiles_helpers(self):
        manager = self.window.profile_manager
        manager.create_profile("work")
        self.window._switch_to_profile("work")
        self.settle()
        self.assertEqual(set(self.registry.snapshots), set())
        self.window.config.update(
            {
                "global_cookie_sharing_mode": "on_switch",
                "global_cookie_sharing_apply_on_startup": True,
            }
        )
        manager.refresh_settings()
        self.wait(lambda: {"work", "global"} <= set(self.registry.snapshots))

    def test_incognito_needs_none_and_switching_back_starts_the_rest(self):
        self.window._switch_to_profile("search")
        engine = self.window.profile_manager.current_profile
        self.assertIsNone(self.incognito_snapshot(engine))
        memory_modes.set_value(self.window.config, "cookie_inspection", "always")
        self.registry.settings_changed.emit()
        self.wait(
            lambda: (
                "global" in self.registry.snapshots
                and self.incognito_snapshot(engine) is not None
            )
        )
        self.assertEqual(self.registry.deferred_inspection, {})


class WithSteedTests(OnDemandTests):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        Config().set("cookie_inspection", "always")
        self.window = BrowserWindow()
        self.window.show()
        self.registry = self.window.profile_manager.registry
        self.windows = [self.window]

    def test_incognito_is_inspected_only_once_a_window_shows_it(self):
        # With Steed inspected incognito from the start too: a hidden page and
        # a DevTools page (about 80 MB, for good in Performance) for an empty
        # profile that shares no sign-ins and that no window showed.
        self.assertIn("global", self.registry.snapshots)
        waiting = self.registry.search_profile
        self.assertIsNone(self.incognito_snapshot(waiting))
        self.registry.settings_changed.emit()
        self.settle()
        self.assertIsNone(self.incognito_snapshot(waiting))
        # An incognito window's cookie list still reads every cookie.
        self.window._switch_to_profile("search")
        engine = self.window.profile_manager.current_profile
        self.wait(lambda: self.incognito_snapshot(engine) is not None)
        self.assertIs(
            self.window.cookie_manager.snapshot, self.incognito_snapshot(engine)
        )


for _name in [n for n in dir(WithSteedTests) if n.startswith("test_")]:
    if _name != "test_incognito_is_inspected_only_once_a_window_shows_it":
        setattr(WithSteedTests, _name, None)


from window import test_browser  # noqa: E402


class SharingOnDemandTests(test_browser.BrowserTests):
    """Global cookies still reach a sharing profile when inspection starts late."""

    def setUp(self):
        self.on_demand = patch(
            "browser.profiles.profile_manager.ProfileRegistry._inspect_on_demand",
            return_value=True,
        )
        self.on_demand.start()
        super().setUp()

    def tearDown(self):
        super().tearDown()
        self.on_demand.stop()


SHARING_TESTS = (
    "test_native_global_cookies_and_local_override",
    "test_native_host_only_cookie_scope",
    "test_native_global_update_and_logout_delete_inherited_cookie",
)
for _name in [n for n in dir(SharingOnDemandTests) if n.startswith("test_")]:
    if _name not in SHARING_TESTS:
        setattr(SharingOnDemandTests, _name, None)


if __name__ == "__main__":
    unittest.main()
