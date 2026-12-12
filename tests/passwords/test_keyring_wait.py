"""A locked desktop keyring never holds up pages: the vault's key is fetched
on a background thread, and saving or filling waits for it."""

import base64
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import nacl.utils
from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.passwords import password_vault as pv
from browser.passwords.password_service import PasswordService
from passwords.password_assistant_support import Site

KEY = nacl.utils.random(32)


class FakeKeys:
    def key(self, create=True):
        return KEY


def blocking_secret_service(release, key=KEY):
    """A stand-in for the secretstorage module whose keyring is locked: its
    unlock prompt answers only once release is set (as a person typing their
    keyring password would), or gives up after a few seconds."""
    asked = threading.Event()

    class Item:
        def is_locked(self):
            return False

        def get_secret(self):
            return base64.b64encode(key)

    class Collection:
        locked = True

        def is_locked(self):
            return self.locked

        def unlock(self):
            asked.set()
            release.wait(5)
            self.locked = not release.is_set()

        def search_items(self, attributes):
            if self.locked:
                raise RuntimeError("locked")
            return [Item()]

    collection = Collection()
    module = types.ModuleType("secretstorage")
    module.dbus_init = lambda: object()
    module.get_default_collection = lambda connection: collection
    return module, asked


class KeyringWaitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.config = SimpleNamespace(config_dir=root, profiles_dir=root / "profiles")
        self.path = self.config.profiles_dir / "default" / "passwords.vault"
        self.path.parent.mkdir(parents=True)
        # A vault sealed with the keyring's key, from an earlier session.
        vault = pv.PasswordVault(self.path, FakeKeys())
        vault.unlock()
        vault.save("https://example.org", "ada", "pw-one-two-three")
        self.release = threading.Event()
        module, self.asked = blocking_secret_service(self.release)
        self.modules = patch.dict(sys.modules, {"secretstorage": module})
        self.modules.start()

    def tearDown(self):
        self.release.set()
        self.modules.stop()
        self.directory.cleanup()

    def wait(self, predicate, seconds=5):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def test_a_locked_keyring_does_not_hold_up_the_gui_thread(self):
        service = PasswordService(self.config)
        started = time.monotonic()
        vault = service.vault("default")
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertFalse(vault.unlocked)
        self.assertTrue(self.asked.wait(2), "the keyring was never asked")
        self.assertTrue(service.key_pending())
        changed = []
        service.changed.connect(changed.append)
        self.release.set()
        self.wait(lambda: vault.unlocked)
        self.assertEqual(vault.logins("https://example.org")[0].username, "ada")
        self.assertIn("default", changed)
        self.assertFalse(service.key_pending())
        service.close()


class KeyringWindowTests(unittest.TestCase):
    """In a window: pages load while the keyring waits for its unlock
    prompt; the login is filled, and a save goes through, once it answers."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        from browser.window.browser_window import BrowserWindow

        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.release = threading.Event()
        module, self.asked = blocking_secret_service(self.release)
        self.patches = [
            patch("pathlib.Path.home", return_value=Path(self.directory.name)),
            patch.dict(sys.modules, {"secretstorage": module}),
        ]
        for item in self.patches:
            item.start()
        self.window = BrowserWindow()
        self.window.resize(1000, 700)
        self.window.show()
        self.profile = self.window.profile_manager.current_profile_name
        self.service = self.window.profile_manager.registry.passwords
        # This profile's vault from an earlier session, sealed with the key
        # the (locked) keyring holds.
        path = self.service.path(self.profile)
        self.service.forget(self.profile)
        path.parent.mkdir(parents=True, exist_ok=True)
        vault = pv.PasswordVault(path, FakeKeys())
        vault.unlock()
        vault.save(self.origin, "ada", "pw-one-two-three")

    def tearDown(self):
        self.release.set()
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        for item in reversed(self.patches):
            item.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def js(self, tab, code):
        out = []
        tab.page().runJavaScript(code, out.append)
        self.wait(lambda: bool(out))
        return out[0]

    def test_pages_load_while_the_keyring_waits_and_the_login_fills_after(self):
        tab = self.window.tabs[self.window.current_tab_index]
        tab.load(QUrl(self.origin + "/login"))
        self.wait(lambda: tab.title() == "Sign in")
        self.wait(self.asked.is_set)  # Once the page has loaded.
        self.assertTrue(self.service.key_pending())
        self.assertFalse(self.release.is_set())
        self.assertEqual(self.js(tab, "document.getElementById('pass').value"), "")
        self.release.set()
        self.wait(
            lambda: (
                self.js(tab, "document.getElementById('pass').value")
                == "pw-one-two-three"
            )
        )

    def test_saving_waits_for_the_keyring_and_says_so(self):
        tab = self.window.tabs[self.window.current_tab_index]
        tab.load(QUrl(self.origin + "/login"))
        self.wait(lambda: tab.title() == "Sign in")
        assistant = self.window.password_assistant
        assistant.offer = (tab, self.origin, "bob", "pw-five-six-seven", None)
        started = time.monotonic()
        assistant._accept()
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertIn("keyring", self.window.status_bar.currentMessage())
        vault = self.service.vault(self.profile)
        self.assertFalse(vault.unlocked)
        self.release.set()
        self.wait(lambda: vault.unlocked and len(vault.logins(self.origin)) == 2)
        self.assertIn("Password saved", self.window.status_bar.currentMessage())


if __name__ == "__main__":
    unittest.main()
