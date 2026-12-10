"""Chrome extensions: inspect, install (also from the store), run, sync, restart.

Enabling an extension used to crash Qt WebEngine 6.10/6.11 because profiles
were given their storage folder after creation; these tests enable real ones.
The Chrome Web Store is stood in for by a local server.
"""

import io
import json
import struct
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import repo
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.extensions import extension_build as eb
from browser.extensions import extensions as ext
from browser.extensions.extensions import Extensions, crx_zip, inspect, store_id
from browser.window.browser_window import BrowserWindow

STORE_ID = "abcdefghijklmnopabcdefghijklmnop"
MANIFEST = {
    "manifest_version": 3,
    "name": "__MSG_appName__",
    "default_locale": "en",
    "version": "1.0",
    "content_scripts": [{"matches": ["http://127.0.0.1/*"], "js": ["content.js"]}],
    "action": {"default_popup": "popup.html"},
    "permissions": ["storage", "tabs"],
    "icons": {"16": "icon16.png", "48": "icon48.png"},
}
CONTENT = (
    "document.documentElement.dataset.extension = 'ran';"
    "chrome.storage.local.set({seen: 1}).then("
    "() => document.documentElement.dataset.stored = 'yes');"
)


def _png():
    """A 1x1 PNG."""
    import zlib

    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x4f\x7c\xff\xff")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", pixels)
        + chunk(b"IEND", b"")
    )


PNG = _png()


def write_extension(folder: Path, name="Steed Test Extension", **changes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps({**MANIFEST, **changes}))
    (folder / "content.js").write_text(CONTENT)
    (folder / "popup.html").write_text("<title>Test Popup</title><p>popup")
    (folder / "icon48.png").write_bytes(PNG)
    (folder / "icon16.png").write_bytes(PNG)
    (folder / "_locales" / "en").mkdir(parents=True, exist_ok=True)
    (folder / "_locales" / "en" / "messages.json").write_text(
        json.dumps({"appName": {"message": name}})
    )
    return folder


def zipped(folder: Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for path in folder.rglob("*"):
            if path.is_file():
                bundle.write(path, path.relative_to(folder).as_posix())
    return buffer.getvalue()


def crx(folder: Path) -> bytes:
    return b"Cr24" + struct.pack("<II", 3, 4) + b"hdr!" + zipped(folder)


class Pages(BaseHTTPRequestHandler):
    """A page for content scripts, and a stand-in for the store's downloads."""

    store = {}  # id -> .crx bytes
    versions = {}  # id -> the version an update check offers

    def do_GET(self):
        parts = urlsplit(self.path)
        if parts.path == "/update":
            extension_id = parse_qs(parts.query)["id"][0]
            offered = self.versions.get(extension_id)
            check = (
                f'<updatecheck status="ok" version="{offered}" codebase="x"/>'
                if offered
                else '<updatecheck status="noupdate"/>'
            )
            body = (
                '<?xml version="1.0"?><gupdate xmlns="http://www.google.com/update2/'
                f'response" protocol="2.0"><app appid="{extension_id}" status="ok">'
                f"{check}</app></gupdate>"
            ).encode()
        elif parts.path == "/crx":
            body = self.store.get(parse_qs(parts.query)["id"][0])
            if body is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        elif parts.path == "/frames":
            # A same-site frame, a frame of another site holding one of the
            # first site, and an empty frame the page writes into.
            port = self.server.server_port
            body = (
                "<title>Frames</title><p>top"
                "<iframe src='/plain?same'></iframe>"
                f"<iframe src='http://localhost:{port}/nest'></iframe>"
                "<iframe id=blank></iframe><script>document.getElementById('blank')"
                ".contentDocument.body.textContent = 'blank'</script>"
            ).encode()
        elif parts.path == "/nest":
            port = self.server.server_port
            body = (
                f"<title>Nest</title><iframe src='http://127.0.0.1:{port}/plain?deep'>"
                "</iframe>"
            ).encode()
        else:
            body = b"<title>Plain</title><p>page"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class InspectTests(unittest.TestCase):
    def test_the_zip_inside_crx_versions_2_and_3(self):
        archive = b"PK\x03\x04rest"
        three = b"Cr24" + struct.pack("<II", 3, 5) + b"hdr!!" + archive
        two = b"Cr24" + struct.pack("<III", 2, 3, 2) + b"keysg" + archive
        self.assertEqual(crx_zip(three), archive)
        self.assertEqual(crx_zip(two), archive)
        for bad in (b"PK\x03\x04", b"Cr24" + struct.pack("<III", 9, 0, 0)):
            with self.assertRaises(ValueError):
                crx_zip(bad)

    def test_before_adding_it_says_plainly_what_will_not_work(self):
        from PyQt6.QtWidgets import QMessageBox

        from browser.extensions.extension_install import confirm

        application()
        shown = []

        def look(box):
            shown.append((box.informativeText(), [b.text() for b in box.buttons()]))
            return 0

        details = {
            "name": "Vimium",
            "version": "2.4.2",
            "description": "",
            "permissions": ["Read and change everything on all websites"],
            "unsupported": ["search", "cookies"],
            "icon": None,
        }
        with patch.object(QMessageBox, "exec", look):
            confirm(None, details)
            confirm(None, {**details, "unsupported": []})
            confirm(
                None,
                {
                    **details,
                    "name": "uBlock Origin Lite",
                    "unsupported": ["userScripts"],
                },
            )
        text, buttons = shown[0]
        # Only the parts that need them: it read as if all of it won't work.
        self.assertIn(
            "Vimium will install and run. Steed doesn't give extensions your "
            "search engine or cookies yet, so only the parts of it that need "
            "them won't work.",
            text,
        )
        self.assertIn(
            "uBlock Origin Lite will install and run. Steed doesn't give extensions "
            "user scripts yet, so only the parts of it that need them won't work, "
            "such as an ad blocker's own custom filters.",
            shown[2][0],
        )
        # One plain button even then: the note says what won't work.
        self.assertIn("Add extension", buttons)
        self.assertNotIn("doesn't give", shown[1][0])
        self.assertIn("Add extension", shown[1][1])

    def test_store_addresses(self):
        for text in (
            STORE_ID,
            f"https://chromewebstore.google.com/detail/some-name/{STORE_ID}",
            f"https://chromewebstore.google.com/detail/{STORE_ID}?hl=en",
            f"https://chrome.google.com/webstore/detail/x/{STORE_ID}/reviews",
        ):
            self.assertEqual(store_id(text), STORE_ID, text)
        for text in (
            "https://example.com/detail/x/" + STORE_ID,
            "https://chromewebstore.google.com/detail/x/" + "z" * 32,
            "https://chromewebstore.google.com/",
        ):
            self.assertIsNone(store_id(text), text)

    def test_details_from_a_folder_zip_and_crx_before_installing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = write_extension(root / "x")
            (root / "x.zip").write_bytes(zipped(folder))
            (root / "x.crx").write_bytes(crx(folder))
            for path in (folder, root / "x.zip", root / "x.crx"):
                details = inspect(path)
                self.assertEqual(details["name"], "Steed Test Extension")
                self.assertEqual(details["icon"], PNG)
                self.assertEqual(
                    details["permissions"],
                    [
                        "Read and change pages on 127.0.0.1",
                        "See the addresses and titles of your tabs",
                    ],
                )
                self.assertEqual(details["unsupported"], [])
            everything = write_extension(
                root / "y",
                host_permissions=["<all_urls>"],
                permissions=["storage", "contextMenus", "activeTab", "scripting"],
            )
            self.assertEqual(
                inspect(everything)["permissions"][0],
                "Read and change everything on all websites",
            )
            # Page menus and scripts in pages Steed carries out itself.
            self.assertEqual(inspect(everything)["unsupported"], [])
            # Vimium's: what Steed doesn't give extensions, said in words.
            vimium = write_extension(
                root / "vimium",
                permissions=[
                    "tabs", "bookmarks", "history", "storage", "sessions",
                    "notifications", "scripting", "favicon", "webNavigation",
                    "search",
                ],
            )  # fmt: skip
            # Its bookmarks, history, recently closed tabs and searches Steed
            # gives, and says so before adding it.
            self.assertEqual(
                inspect(vimium)["permissions"],
                [
                    "Read and change pages on 127.0.0.1",
                    "See the addresses and titles of your tabs",
                    "Read and change your bookmarks",
                    "Read and change your browsing history",
                    "See and reopen your recently closed tabs",
                    "Show notifications",
                    "Run scripts in pages",
                ],
            )
            self.assertEqual(inspect(vimium)["unsupported"], [])
            missing = inspect(write_extension(root / "id", permissions=["identity"]))
            self.assertEqual(missing["unsupported"], ["identity"])
            self.assertEqual(
                ext.missing_words(missing["unsupported"]), "signing in to Google"
            )
            self.assertEqual(
                ext.missing_words(["search", "cookies", "downloads"]),
                "your search engine, cookies or downloads",
            )
            old = write_extension(root / "old", manifest_version=2)
            with self.assertRaisesRegex(ValueError, "Manifest V2"):
                inspect(old)
            (root / "junk.zip").write_bytes(b"not a zip")
            for bad in (root / "junk.zip", root / "missing", root):
                with self.assertRaises(ValueError):
                    inspect(bad)


def _varint(value):
    out = b""
    while True:
        byte = value & 0x7F
        value >>= 7
        out += bytes([byte | (0x80 if value else 0)])
        if not value:
            return out


def _field(number, data):
    return _varint(number << 3 | 2) + _varint(len(data)) + data


def signed_crx(folder: Path, key: bytes) -> bytes:
    """A .crx whose header carries a key and the id it declares, as the store's."""
    declared = bytes.fromhex(
        "".join("%x" % (ord(c) - ord("a")) for c in eb.extension_id(key))
    )
    header = _field(2, _field(1, key) + _field(2, b"sig")) + _field(
        10000, _field(1, declared)
    )
    return b"Cr24" + struct.pack("<II", 3, len(header)) + header + zipped(folder)


class BuildTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_ids_come_from_keys_and_stay(self):
        key = eb.new_key()
        crx = signed_crx(write_extension(self.root / "x"), key)
        keys, declared = eb.crx_header(crx)
        self.assertIn(key, keys)
        self.assertEqual(declared, eb.extension_id(key))
        for name, expected in (("a", eb.extension_id(key)), ("b", None)):
            folder = self.root / name
            eb.unpack(
                self.root / "x" if name == "b" else _write(self.root, crx), folder
            )
            made = eb.ensure_key(folder, crx if name == "a" else b"")
            if expected:
                self.assertEqual(made, expected)
            # Asking again gives the same id: the key is in the manifest now.
            self.assertEqual(eb.ensure_key(folder), made)
            self.assertRegex(made, "^[a-p]{32}$")
        updated = self.root / "update"
        write_extension(updated)
        eb.keep_key(self.root / "b", updated)
        self.assertEqual(eb.ensure_key(updated), eb.ensure_key(self.root / "b"))

    def test_unsafe_archives_are_refused(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as bundle:
            bundle.writestr("manifest.json", json.dumps(MANIFEST))
            bundle.writestr("../escape.js", "x")
        archive = self.root / "bad.zip"
        archive.write_bytes(buffer.getvalue())
        with self.assertRaisesRegex(ValueError, "unsafe"):
            eb.unpack(archive, self.root / "out")
        self.assertFalse((self.root / "escape.js").exists())

    def test_narrowing_to_sites(self):
        sites = ["example.com", "news.org"]
        self.assertEqual(
            eb.narrow(["<all_urls>"], sites),
            ["*://*.example.com/*", "*://*.news.org/*"],
        )
        self.assertEqual(
            eb.narrow(["https://www.example.com/a/*", "https://other.net/*"], sites),
            ["https://www.example.com/a/*"],
        )
        self.assertEqual(
            eb.narrow(["*://*.example.com/*"], ["sub.example.com"]),
            ["*://*.sub.example.com/*"],
        )
        manifest = eb.limit_to_sites(
            {
                "host_permissions": ["<all_urls>"],
                "permissions": ["storage", "https://*/*"],
                "content_scripts": [
                    {"matches": ["https://other.net/*"], "js": ["a.js"]},
                    {"matches": ["<all_urls>"], "js": ["b.js"]},
                ],
            },
            ["example.com"],
        )
        self.assertEqual(manifest["host_permissions"], ["*://*.example.com/*"])
        self.assertEqual(
            manifest["permissions"], ["storage", "https://*.example.com/*"]
        )
        self.assertEqual([c["js"] for c in manifest["content_scripts"]], [["b.js"]])
        self.assertEqual(eb.clean_site("https://www.Example.com:8080/a"), "example.com")
        self.assertIsNone(eb.clean_site("not a site!"))

    def test_which_pages_an_added_extension_runs_on(self):
        # Pages open before an extension is added need a reload for it: which
        # ones it runs on (Dark Reader left a page white until F5: power, r10).
        covers = eb.covers
        self.assertTrue(covers("<all_urls>", "https://x.org/a?b=1"))
        self.assertFalse(covers("<all_urls>", "steed://newtab/"))
        self.assertTrue(covers("*://*.x.org/*", "https://www.x.org/a"))
        self.assertTrue(covers("*://*.x.org/*", "http://x.org/"))
        self.assertFalse(covers("*://*.x.org/*", "https://notx.org/"))
        self.assertFalse(covers("*://*/*", "file:///tmp/a.html"))
        self.assertTrue(covers("http://127.0.0.1/*", "http://127.0.0.1:8080/p"))
        self.assertTrue(covers("https://x.org/docs/*", "https://x.org/docs/a"))
        self.assertFalse(covers("https://x.org/docs/*", "https://x.org/blog/"))
        self.assertFalse(covers("not a pattern", "https://x.org/"))
        manifest = {
            "content_scripts": [
                {"matches": ["<all_urls>"], "exclude_matches": ["*://*.bank.com/*"]}
            ],
            "host_permissions": ["<all_urls>"],
        }
        self.assertTrue(eb.runs_on(manifest, "https://news.ycombinator.com/"))
        self.assertFalse(eb.runs_on(manifest, "https://www.bank.com/"))
        # None declared: the sites it may use (it registers its own scripts).
        self.assertTrue(eb.runs_on({"host_permissions": ["*://*/*"]}, "https://a.b/"))
        self.assertFalse(eb.runs_on({"permissions": ["storage"]}, "https://a.b/"))

    def test_the_built_copy_runs_the_stand_ins_first(self):
        source = write_extension(self.root / "plain")
        (source / "p.html").write_text("<html><head><title>x</title></head>")
        eb.build(source, self.root / "built")
        built = eb.read_manifest(self.root / "built")
        self.assertEqual(built["background"], {"service_worker": eb.BACKGROUND_NAME})
        self.assertEqual(
            (self.root / "built" / eb.BACKGROUND_NAME).read_text(),
            f'importScripts("/{eb.MESSAGES_NAME}", "/{eb.SHIM_NAME}");\n',
        )
        self.assertEqual(built["content_scripts"][0]["js"][0], eb.SHIM_NAME)
        page = (self.root / "built" / "p.html").read_text()
        self.assertTrue(
            page.startswith(
                f'<html><head><script src="/{eb.MESSAGES_NAME}"></script>'
                f'<script src="/{eb.SHIM_NAME}">'
            )
        )
        self.assertTrue((self.root / "built" / eb.SHIM_NAME).is_file())
        for kind, expected in (
            (
                "module",
                'import "/steed-messages.js";\nimport "/steed-shim.js";\nimport "/bg.js";\n',
            ),
            (
                None,
                'importScripts("/steed-messages.js", "/steed-shim.js", "/bg.js");\n',
            ),
        ):
            folder = write_extension(
                self.root / f"worker-{kind}",
                background={
                    "service_worker": "bg.js",
                    **({"type": kind} if kind else {}),
                },
                content_scripts=[
                    {"matches": ["<all_urls>"], "js": ["m.js"], "world": "MAIN"}
                ],
            )
            eb.build(folder, self.root / f"built-{kind}")
            self.assertEqual(
                (self.root / f"built-{kind}" / eb.BACKGROUND_NAME).read_text(), expected
            )
            built = eb.read_manifest(self.root / f"built-{kind}")
            self.assertEqual(built["content_scripts"][0]["js"], ["m.js"])
        # The source itself is left as it was.
        self.assertNotIn("background", eb.read_manifest(source))


def _write(root, data):
    path = root / "signed.crx"
    path.write_bytes(data)
    return path


class Waiting:
    def wait(self, predicate, seconds=WAIT_SECONDS):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def evaluate(self, page, script):
        result = []
        webengine.run_script(page, script, result.append, world=webengine.PAGE_WORLD)
        self.wait(lambda: result)
        return result[0]


class RestartTests(Waiting, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_extensions_come_back_as_left_and_none_is_fetched_again(self):
        temporary = tempfile.TemporaryDirectory()
        keep_directory(temporary)  # The engine may still be writing there.
        root = Path(temporary.name)
        first = write_extension(root / "first", name="First")
        second = write_extension(root / "second", name="Second")

        def start():
            profile = webengine.stored_profile(
                "restart-test",
                None,
                storage=root / "storage",
                cache=root / "cache",
                keep_session_cookies=False,
            )
            extensions = Extensions()
            fetched = []
            extensions.download = lambda *a, **k: fetched.append(a)
            extensions.attach("p", profile, root)
            return profile, extensions, fetched

        profile, extensions, _ = start()
        extensions.install("p", first)
        extensions.install("p", second, store=STORE_ID, enabled=False)
        self.wait(lambda: len(extensions.installed("p")) == 2)
        states = {e["name"]: e["enabled"] for e in extensions.installed("p")}
        self.assertEqual(states, {"First": True, "Second": False})
        # As Steed's own closing does: the new background finishes starting
        # before its profile goes (cut off, it fails to register).
        self.wait(lambda: not extensions.unsettled(), seconds=ext.SETTLE_LIMIT)
        sip.delete(extensions)
        sip.delete(profile)
        profile, extensions, fetched = start()
        try:
            self.wait(
                lambda: (
                    {e["name"]: e["enabled"] for e in extensions.installed("p")}
                    == {"First": True, "Second": False}
                )
            )
            time.sleep(0.3)
            self.app.processEvents()
            self.assertEqual(fetched, [])
            self.assertEqual(
                ext.synced(root), {STORE_ID: {"name": "Second", "enabled": False}}
            )
        finally:
            sip.delete(extensions)
            sip.delete(profile)


class EngineApiTests(Waiting, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_the_engine_gives_extensions_the_apis_steed_lists(self):
        """When Qt WebEngine changes, ENGINE_APIS (shown to people) must too."""
        temporary = tempfile.TemporaryDirectory()
        keep_directory(temporary)
        root = Path(temporary.name)
        folder = root / "probe"
        folder.mkdir()
        (folder / "manifest.json").write_text(
            json.dumps(
                {
                    "manifest_version": 3,
                    "name": "API probe",
                    "version": "1",
                    "permissions": sorted(ext.API_PERMISSIONS),
                    "action": {"default_popup": "p.html"},
                }
            )
        )
        (folder / "p.html").write_text('<script src="p.js"></script>')
        (folder / "p.js").write_text(
            "document.title = JSON.stringify(Object.keys(chrome).sort());"
        )
        profile = webengine.stored_profile(
            "api-test",
            None,
            storage=root / "storage",
            cache=root / "cache",
            keep_session_cookies=False,
        )
        # Straight through Qt: Steed's build would add its stand-ins.
        manager = profile.extensionManager()
        done = []
        # The info a signal passes is only valid during the call: keep the id.
        manager.installFinished.connect(lambda info: done.append(info.id()))
        page = webengine.Page(profile)
        try:
            manager.installExtension(str(folder))
            self.wait(lambda: done)
            (info,) = [i for i in manager.extensions() if i.id() == done[0]]
            manager.setExtensionEnabled(info, True)
            page.setUrl(info.actionPopupUrl())
            self.wait(lambda: page.title().startswith("["))
            found = set(json.loads(page.title())) & ext.API_PERMISSIONS
            self.assertEqual(found, ext.ENGINE_APIS)
        finally:
            sip.delete(page)
            sip.delete(profile)


class WindowBase(Waiting, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.root = Path(self.directory.name)
        self.home = patch("pathlib.Path.home", return_value=self.root)
        self.home.start()
        self.store = patch.object(
            ext, "STORE_DOWNLOAD", self.url + "crx?id={id}&v={version}"
        )
        self.store.start()
        self.updates = patch.object(
            ext, "STORE_UPDATE", self.url + "update?id={id}&v={current}&p={version}"
        )
        self.updates.start()
        Pages.versions = {}
        self.confirm = patch(
            "browser.extensions.extension_install.confirm", return_value=True
        )
        self.asked = self.confirm.start()
        Pages.store = {}
        self.window = BrowserWindow()
        self.window.show()
        self.name = self.window.profile_manager.current_profile_name
        self.extensions = self.window.profile_manager.registry.extensions

    def tearDown(self):
        # As when you close Steed: an extension still starting (one just
        # installed or updated) is waited for, and the window closes by itself
        # once it has. Ending at once cut its background off halfway ("Service
        # worker registration failed", "importScripts … steed-messages.js
        # failed to load") and left the window running into the next test.
        self.window.close()
        self.wait(
            lambda: sip.isdeleted(self.window) or not self.window.isVisible(),
            seconds=ext.SETTLE_LIMIT,
        )
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.confirm.stop()
        self.updates.stop()
        self.store.stop()
        self.home.stop()

    def marker(self, tab):
        return self.evaluate(
            tab.page(),
            "document.documentElement.dataset.extension + ' '"
            " + document.documentElement.dataset.stored",
        )


class WindowTests(WindowBase):
    def test_install_from_a_zip_run_open_the_popup_and_switch_off(self):
        from browser.extensions.extensions_dialog import ExtensionsDialog

        archive = self.root / "test.zip"
        archive.write_bytes(zipped(write_extension(self.root / "source")))
        dialog = ExtensionsDialog(self.window)
        try:
            self.asked.return_value = False
            dialog.install(archive)
            self.assertEqual(dialog.status.text(), "Not added.")
            self.asked.return_value = True
            dialog.install(self.root / "missing-folder")
            self.assertIn("Choose", dialog.status.text())
            dialog.install(archive)
            self.wait(lambda: dialog.entries and dialog.entries[0]["enabled"])
            self.assertIn("(on)", dialog.list.item(0).text())
            self.assertFalse(dialog.list.item(0).icon().isNull())
            self.assertIn("titles of your tabs", dialog.about.text())
            self.assertIn("a file on this computer", dialog.about.text())
            tab = self.window._new_tab(url=self.url, return_tab=True)
            self.wait(lambda: tab.title() == "Plain" and not tab.page().isLoading())
            self.wait(lambda: self.marker(tab) == "ran yes")
            self.assertTrue(self.window.address_bar.extensions_btn.isVisible())
            self.window._show_extensions_menu()
            menu = self.window.extensions_popup_menu
            labels = [a.text() for a in menu.actions()]
            self.assertIn("Steed Test Extension", labels)
            self.assertIn("Browse Chrome Web Store", labels)
            from browser.extensions.extension_popup import ExtensionPopup

            # As a click does: the action fires, then the menu closes.
            next(a for a in menu.actions() if a.text() == labels[0]).trigger()
            menu.close()
            self.wait(lambda: self.window.findChildren(ExtensionPopup))
            (popup,) = self.window.findChildren(ExtensionPopup)
            self.wait(lambda: popup.isVisible() and popup.page.title() == "Test Popup")
            popup.close()
            dialog.toggle()
            self.assertIn("(off)", dialog.list.item(0).text())
            self.assertEqual(self.extensions.popups(self.name), [])
            tab.page().triggerAction(webengine.QWebEnginePage.WebAction.Reload)
            self.wait(lambda: not tab.page().isLoading())
            time.sleep(0.3)
            self.assertEqual(self.marker(tab), "undefined undefined")
            # Remove asks first, as Chrome does (it went at once: round 21).
            from browser.surfaces.prompts import MessageBox

            with patch.object(MessageBox, "confirm", return_value=False) as asked:
                dialog.remove()
            self.assertEqual(asked.call_args.args[1], "Remove Steed Test Extension?")
            self.assertEqual(
                asked.call_args.args[2], "It goes from your Global profile."
            )
            self.assertTrue(dialog.entries)
            with patch.object(MessageBox, "confirm", return_value=True):
                dialog.remove()
            self.wait(lambda: dialog.entries == [])
            self.assertFalse(self.extensions.available("search"))
        finally:
            dialog.deleteLater()

    def test_closing_waits_for_a_starting_background(self):
        archive = self.root / "test.zip"
        archive.write_bytes(zipped(write_extension(self.root / "source")))
        settled = []
        self.extensions.settled.connect(lambda: settled.append(True))
        qt_id = self.extensions.install(self.name, archive)
        self.wait(lambda: self.extensions.installed(self.name))
        # Watched from its install until its background worker is active.
        self.wait(lambda: self.extensions.unsettled() or settled)
        self.wait(lambda: settled)
        self.assertEqual(self.extensions.unsettled(), [])
        self.assertEqual(self.extensions.settling, {})
        # Closing while one is still starting waits, then closes by itself.
        self.extensions.watch_start(self.name, qt_id)
        self.assertEqual(self.extensions.unsettled(), ["Steed Test Extension"])
        self.assertFalse(self.window.close())
        self.assertTrue(self.window.isVisible())
        self.assertIn("Finishing setting up", self.window.status_bar.currentMessage())
        self.wait(lambda: not self.window.isVisible())
        self.assertTrue(self.window._closing)

    def test_the_store_bar_says_add_to_steed_works_whatever_the_store_says(self):
        # The store's page said "Switch to Chrome?" and "Item currently
        # unavailable", yet adding uBlock Origin Lite worked (power, round
        # 11): the bar says Add to Steed works all the same.
        page = QUrl(f"https://chromewebstore.google.com/detail/test/{STORE_ID}")
        bar = self.window.store_bar
        bar.update_for(page)
        text = bar.label.text()
        self.assertIn("Add to Steed works here", text)
        self.assertIn("“Item currently unavailable”", text)
        self.assertIn("“Switch to Chrome?”", text)
        self.assertTrue(bar.add.isVisibleTo(bar))

    def test_the_store_bar_offers_it_again_after_cancel_or_a_failed_download(self):
        Pages.store = {STORE_ID: crx(write_extension(self.root / "store"))}
        page = QUrl(f"https://chromewebstore.google.com/detail/test/{STORE_ID}")
        bar = self.window.store_bar
        bar.update_for(page)
        offer = bar.label.text()
        self.asked.return_value = False  # Cancel in the Add Extension box.
        bar.add.click()
        self.assertEqual(bar.label.text(), "Downloading…")
        self.wait(lambda: self.asked.called)
        # Not "Downloading…" for ever: the offer again, to add it later.
        self.wait(lambda: bar.add.isEnabled())
        self.assertEqual(bar.label.text(), offer)
        self.assertTrue(bar.add.isVisibleTo(bar))
        self.assertIsNone(self.extensions.from_store(self.name, STORE_ID))
        # A download that fails says so.
        Pages.store = {}
        bar.add.click()
        self.wait(lambda: bar.add.isEnabled())
        self.assertIn("Not added:", bar.label.text())

    def test_after_adding_the_bar_offers_to_reload_the_tabs_it_runs_on(self):
        # Dark Reader added from the store left the open pages as they were
        # until each was reloaded by hand (power, round 10).
        Pages.store = {STORE_ID: crx(write_extension(self.root / "store"))}
        tab = self.window._new_tab(url=self.url, return_tab=True)
        other = self.window._new_tab(url="about:blank", return_tab=True)
        self.wait(lambda: tab.title() == "Plain" and not tab.page().isLoading())
        page = QUrl(f"https://chromewebstore.google.com/detail/test/{STORE_ID}")
        bar = self.window.store_bar
        bar.update_for(page)
        self.assertFalse(bar.reload.isVisibleTo(bar))
        bar.add.click()
        self.wait(lambda: "is added" in bar.label.text())
        self.assertEqual(bar.stale, [tab])  # Not the blank one.
        self.assertTrue(bar.reload.isVisibleTo(bar))
        self.assertEqual(bar.reload.text(), "Reload 1 tab")
        self.assertIn("need a reload", bar.label.text())
        self.assertNotEqual(self.marker(tab), "ran yes")
        bar.reload.click()
        self.wait(lambda: self.marker(tab) == "ran yes")
        self.assertFalse(bar.reload.isVisibleTo(bar))
        self.assertNotIn("need a reload", bar.label.text())
        self.assertIn(other, self.window.tabs)

    def test_the_reload_offer_names_its_tabs_and_asks_about_busy_ones(self):
        # Power review, round 13: "Reload 6 Tabs" reloaded every tab at once,
        # YouTube mid-video included. The bar names the tabs it runs on, and
        # one playing media or holding text you typed is asked about first.
        Pages.store = {STORE_ID: crx(write_extension(self.root / "store"))}
        tabs = {}
        for name in ("Quiet page", "Video page", "Reply page"):
            tab = self.window._new_tab(url=self.url + "?" + name[0], return_tab=True)
            self.wait(
                lambda tab=tab: tab.title() == "Plain" and not tab.page().isLoading()
            )
            self.evaluate(tab.page(), f"document.title = {name!r}; 1")
            self.wait(lambda tab=tab, name=name: tab.title() == name)
            tabs[name] = tab
        quiet, video, reply = tabs.values()
        self.evaluate(
            reply.page(),
            "const f = document.createElement('textarea'); document.body.append(f);"
            " f.value = 'half a reply'; 1",
        )
        page = QUrl(f"https://chromewebstore.google.com/detail/test/{STORE_ID}")
        bar = self.window.store_bar
        bar.update_for(page)
        bar.add.click()
        self.wait(lambda: "is added" in bar.label.text())
        self.assertEqual(bar.reload.text(), "Reload 3 tabs")
        self.assertIn("“Quiet page”, “Video page” and “Reply page”", bar.label.text())
        self.assertEqual(
            bar.reload.toolTip().splitlines(),
            ["Quiet page", "Video page", "Reply page"],
        )
        with (
            patch(
                "browser.extensions.extension_install.ask_busy", return_value="others"
            ) as asked,
            patch.object(video.page(), "recentlyAudible", return_value=True),
        ):
            bar.reload.click()
            self.wait(lambda: asked.called)
            self.wait(lambda: self.marker(quiet) == "ran yes")
        self.assertEqual(asked.call_args[0][1], {video: "playing", reply: "typed"})
        self.assertEqual(asked.call_args[0][2], 1)  # The other one, the quiet one.
        # Those two left as they were: what plays plays on, the draft stays.
        self.assertNotEqual(self.marker(video), "ran yes")
        self.assertEqual(
            self.evaluate(reply.page(), "document.querySelector('textarea').value"),
            "half a reply",
        )
        self.assertIn(
            "“Video page” and “Reply page” left",
            self.window.status_bar.currentMessage(),
        )
        self.assertFalse(bar.reload.isVisibleTo(bar))
        # Without a busy tab, nothing is asked.
        from browser.extensions.extension_install import check_busy

        found = []
        check_busy([quiet], found.append)
        self.wait(lambda: found)
        self.assertEqual(found, [{}])

    def test_the_reload_offer_does_not_come_back_once_closed_or_its_tab_is(self):
        # "Reload 1 Tab" came back on the store page reopened with
        # Ctrl+Shift+T (power review, r11): the offer belongs to the tab the
        # extension was added in, until it is acted on or closed.
        Pages.store = {STORE_ID: crx(write_extension(self.root / "store"))}
        page = QUrl(f"https://chromewebstore.google.com/detail/test/{STORE_ID}")
        tab = self.window._new_tab(url=self.url, return_tab=True)
        self.wait(lambda: tab.title() == "Plain" and not tab.page().isLoading())
        store = self.window._new_tab(url="about:blank", return_tab=True)
        bar = self.window.store_bar
        with patch.object(store, "url", return_value=page):
            bar.update_for(page)
            bar.add.click()
            self.wait(lambda: "is added" in bar.label.text())
            self.assertEqual(bar.reload.text(), "Reload 1 tab")
            # Another tab and back: still offered on the tab it was added in.
            self.window._switch_tab(self.window.tabs.index(tab))
            self.assertTrue(bar.isHidden())
            self.window._switch_tab(self.window.tabs.index(store))
            self.assertTrue(bar.reload.isVisibleTo(bar))
            # That tab closed and reopened (Ctrl+Shift+T): the page again,
            # without the offer.
            self.window._close_tab(self.window.tabs.index(store))
        self.window._restore_closed_tab()
        again = self.window.tabs[self.window.current_tab_index]
        self.assertIsNot(again, store)
        with patch.object(again, "url", return_value=page):
            bar.update_for(page)
            self.assertFalse(bar.isHidden())
            self.assertFalse(bar.reload.isVisibleTo(bar))
            self.assertNotIn("need a reload", bar.label.text())
        self.assertEqual(bar.stale, [])

    def test_closing_the_store_bar_ends_its_reload_offer(self):
        Pages.store = {STORE_ID: crx(write_extension(self.root / "store"))}
        page = QUrl(f"https://chromewebstore.google.com/detail/test/{STORE_ID}")
        tab = self.window._new_tab(url=self.url, return_tab=True)
        self.wait(lambda: tab.title() == "Plain" and not tab.page().isLoading())
        self.window._new_tab(url="about:blank", return_tab=True)
        bar = self.window.store_bar
        bar.update_for(page)
        bar.add.click()
        self.wait(lambda: "is added" in bar.label.text())
        self.assertTrue(bar.reload.isVisibleTo(bar))
        bar.close_button.click()
        self.assertTrue(bar.isHidden())
        bar.update_for(QUrl("https://example.com/"))
        bar.update_for(page)
        self.assertFalse(bar.isHidden())
        self.assertFalse(bar.reload.isVisibleTo(bar))

    def test_adding_ends_when_the_extension_is_added(self):
        # "Adding Vimium…" stayed on screen after the store bar said it was
        # added (power, round 12): the message ends with the install.
        Pages.store = {STORE_ID: crx(write_extension(self.root / "store"))}
        page = QUrl(f"https://chromewebstore.google.com/detail/test/{STORE_ID}")
        bar = self.window.store_bar
        bar.update_for(page)
        seen = []
        self.window.status_bar.messageChanged.connect(seen.append)
        bar.add.click()
        self.wait(lambda: "is added" in bar.label.text())
        # Said once it is in, after "Adding …" (other messages, such as a
        # page's loading, may come between).
        self.wait(lambda: "Steed Test Extension is added." in seen)
        self.assertLess(
            seen.index("Adding Steed Test Extension…"),
            seen.index("Steed Test Extension is added."),
        )
        self.assertEqual(self.window.extension_installer.adding, {})

    def test_added_from_a_file_it_says_which_tabs_need_a_reload(self):
        archive = self.root / "test.zip"
        archive.write_bytes(zipped(write_extension(self.root / "source")))
        tab = self.window._new_tab(url=self.url, return_tab=True)
        self.wait(lambda: tab.title() == "Plain" and not tab.page().isLoading())
        seen = []
        self.window.status_bar.messageChanged.connect(seen.append)
        self.assertTrue(self.window.extension_installer.add_path(archive))
        self.wait(lambda: any("Reload the 1 tab" in m for m in seen))
        self.assertEqual(self.window.extension_installer.adding, {})

    def test_add_from_the_store_page_bar_and_follow_sync(self):
        from browser.settings import sync

        Pages.store = {STORE_ID: crx(write_extension(self.root / "store"))}
        page = QUrl(f"https://chromewebstore.google.com/detail/test/{STORE_ID}")
        bar = self.window.store_bar
        bar.update_for(page)
        self.assertFalse(bar.isHidden())
        self.assertTrue(bar.add.isVisibleTo(bar))
        bar.update_for(QUrl("https://example.com/"))
        self.assertTrue(bar.isHidden())
        bar.update_for(page)
        bar.add.click()
        self.wait(lambda: self.extensions.from_store(self.name, STORE_ID))
        self.asked.assert_called_once()
        self.assertEqual(self.asked.call_args[0][1]["name"], "Steed Test Extension")
        self.wait(lambda: "is added" in bar.label.text())
        self.assertFalse(bar.add.isVisibleTo(bar))
        # Added, it offers its button for the toolbar (a reviewer installed
        # uBlock Origin Lite and saw no button anywhere but the puzzle menu).
        self.assertTrue(bar.pin.isVisibleTo(bar))
        self.assertIn("Pin its button to the toolbar", bar.label.text())
        bar.pin.click()
        self.wait(lambda: len(self.window.address_bar.extension_pins) == 1)
        self.assertFalse(bar.pin.isVisibleTo(bar))
        self.assertIn("Its button is on the toolbar", bar.label.text())
        self.assertFalse(self.window.extension_installer.add_store(STORE_ID))
        # An id the store does not have (page loads may replace the message).
        seen = []
        self.window.status_bar.messageChanged.connect(seen.append)
        self.assertTrue(self.window.extension_installer.add_store("p" * 32))
        self.wait(lambda: any("no such" in message for message in seen))
        # Sync switches it off, then removes it, as another computer did.
        folder = self.extensions.folder(self.name)
        ext.set_synced(folder, {STORE_ID: {"name": "x", "enabled": False}})
        self.extensions.reconcile(self.name)
        self.assertFalse(self.extensions.from_store(self.name, STORE_ID)["enabled"])
        ext.set_synced(folder, {})
        self.extensions.reconcile(self.name)
        self.wait(lambda: self.extensions.installed(self.name) == [])
        # ...and installs one another computer added, without asking.
        self.asked.reset_mock()
        collections = sync.profile_collections(
            self.window.profile_manager.registry, self.name, folder
        )
        collections["extensions"].write({STORE_ID: {"name": "x", "enabled": True}})
        self.wait(lambda: self.extensions.from_store(self.name, STORE_ID))
        self.asked.assert_not_called()
        self.assertEqual(
            collections["extensions"].read(),
            {STORE_ID: {"name": "Steed Test Extension", "enabled": True}},
        )


SHIM_BACKGROUND = """
chrome.contextMenus.create({ id: "x", title: "x" });
chrome.action.setBadgeText({ text: "1" });
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message !== "hello") return;
  (async () => {
    await chrome.storage.sync.set({ a: 1 });
    const synced = await chrome.storage.sync.get("a");
    const local = await chrome.storage.local.get(null);
    let listed = false;
    for (let i = 0; i < 40 && !listed; i++) {
      listed = (await chrome.tabs.query({})).some((tab) => tab.id === sender.tab.id);
      if (!listed) await wait(50);
    }
    const pong = await chrome.tabs.sendMessage(sender.tab.id, "ping");
    // Vimium's link hints go to the frames getAllFrames names.
    const frames = await chrome.webNavigation.getAllFrames({ tabId: sender.tab.id });
    respond({
      frame: sender.frameId,
      frames: frames.map((frame) => frame.frameId),
      // As in Chrome, no history without asking for it.
      history: typeof chrome.history,
      sync: synced.a,
      leaked: Object.keys(local),
      listed,
      pong,
      allowed: await chrome.permissions.contains({ permissions: ["storage"] }),
      refused: await chrome.permissions.contains({ permissions: ["history"] }),
    });
  })();
  return true;
});
"""
SHIM_CONTENT = """
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message === "ping") respond("pong");
});
chrome.runtime.sendMessage("hello").then((reply) => {
  // Chrome gives content scripts chrome.extension too (Vimium reads it).
  reply.incognito = chrome.extension.inIncognitoContext;
  document.documentElement.dataset.shim = JSON.stringify(reply);
});
"""
SHIM_POPUP = """
chrome.tabs.query({}).then((tabs) => {
  document.title = "tabs:" + tabs.length + " " + tabs.map((tab) => tab.url).join(" ");
});
chrome.storage.local.get("seen").then((items) => {
  document.documentElement.dataset.seen = String(items.seen);
});
"""


class NewProfileTests(WindowBase):
    def test_a_new_profile_can_start_with_this_windows_extensions(self):
        # Extensions are per profile and nothing said so when one was made:
        # Dark Reader added in Global was missing from a new Work (power, r10).
        archive = self.root / "test.zip"
        archive.write_bytes(zipped(write_extension(self.root / "source")))
        qt_id = self.extensions.install(self.name, archive)
        self.wait(lambda: self.extensions.installed(self.name))
        self.extensions.set_pinned(self.name, qt_id, True)
        self.window._open_settings("profile")
        dialog = self.window.settings_dialog
        self.wait(lambda: dialog.surface.ready)
        self.assertEqual(dialog.state["extensions"], ["Steed Test Extension"])
        row = "document.getElementById('new-profile-extensions-row')"
        self.wait(lambda: self.evaluate(dialog.surface.page, f"!{row}.hidden"))
        # Brought in, as New profile in a new window does (round 21).
        said = self.evaluate(dialog.surface.page, row + ".textContent")
        self.assertIn("Bring in this window's extensions too", said)
        self.assertIn("each runs there as its own copy", said)
        manager = self.window.profile_manager
        for name, wanted in (("Work", True), ("Bare", False)):
            self.evaluate(
                dialog.surface.page,
                f"document.getElementById('new-profile-name').value = '{name}';"
                " document.getElementById('new-profile-extensions').checked = "
                f"{'true' if wanted else 'false'};"
                " document.getElementById('create-profile').click(); true",
            )
            self.wait(lambda n=name: n in manager.list_profiles())
            self.wait(lambda: self.window._child_windows)
            child = self.window._child_windows.pop()
            if wanted:
                self.wait(lambda n=name: self.extensions.listed(n))
                (entry,) = self.extensions.listed(name)
                self.assertEqual(entry["id"], qt_id)  # The same extension,
                self.assertEqual(entry["from"], self.name)  # brought in:
                self.assertEqual(self.extensions.installed(name), [])  # no copy.
                self.assertTrue(entry["enabled"])
                self.assertEqual(self.extensions.state(name)["pinned"], [qt_id])
                # Whose, by name ("its" read as the new profile's: round 21).
                self.assertIn("bringing in Global's extension", dialog.state["notice"])
            else:
                time.sleep(0.3)
                self.app.processEvents()
                self.assertEqual(self.extensions.listed(name), [])
                self.assertNotIn("extension", dialog.state["notice"])
            child.close()
            self.wait(lambda c=child: sip.isdeleted(c) or not c.isVisible())
        # Profile → New Profile in New Window (Ctrl+Alt+N), which asks
        # nothing, brings them in (round 21: copies came listed as its own).
        from browser.extensions import extensions_from
        from browser.window import browser_window

        with patch.object(
            browser_window.QInputDialog, "getText", return_value=("Quick", True)
        ):
            self.window._new_profile_window()
        child = self.window._child_windows.pop()
        try:
            # Said at once (its first page's loading message follows).
            said = child.status_bar.currentMessage()
            self.assertIn("Quick brings in Global's extensions", said)
            self.assertIn("Steed Test Extension", said)
            self.assertEqual(
                extensions_from.chosen(self.window.config, "Quick"),
                [(self.name, qt_id)],
            )
            self.wait(lambda: self.extensions.listed("Quick"))
            (entry,) = self.extensions.listed("Quick")
            self.assertEqual(entry["from"], self.name)
            self.assertEqual(self.extensions.installed("Quick"), [])
        finally:
            child.close()
            self.wait(lambda: sip.isdeleted(child) or not child.isVisible())


class PromptTests(WindowBase):
    def test_the_permission_prompt_has_steeds_look(self):
        # An unstyled grey system box among Steed's own pages (power, r9).
        from browser.surfaces.html_dialog import HtmlPresentation

        confirm = self.confirm.temp_original
        shown = []

        def present(dialog, **options):
            shown.append((dialog, options))
            return 0

        details = {
            "name": "Dark Reader",
            "version": "4.9",
            "description": "Dark mode for every website.",
            "permissions": ["Read and change everything on all websites"],
            "unsupported": [],
            "icon": None,
        }
        from PyQt6.QtWidgets import QMessageBox

        # A system box would open (and wait) here instead: it fails at once.
        with (
            patch.object(self.window, "_present_dialog", present),
            patch.object(QMessageBox, "exec", lambda box: 0),
        ):
            self.assertFalse(confirm(self.window, details))
        self.assertTrue(shown, "the prompt was not one of Steed's dialogs")
        dialog, options = shown[0]
        self.assertIsInstance(dialog, HtmlPresentation)
        self.assertTrue(options["force_html"])
        self.assertEqual(dialog.text(), "Add Dark Reader?")
        self.assertIn("Version 4.9.", dialog.informativeText())
        self.assertIn("Read and change everything", dialog.informativeText())
        add = next(b for b in dialog.buttons() if b.text() == "Add extension")
        self.assertTrue(add.property("primary"))

    def test_the_add_dialog_shows_a_crisp_icon_and_permissions_first(self):
        # uBlock Origin Lite's dialog showed its icon blown up across the
        # dialog, blurry, with what it can do below the fold and a vague
        # "Add Anyway" (power, round 11): a small crisp icon, what it can do
        # first, and one plain button.
        from PyQt6.QtCore import QBuffer, QIODevice
        from PyQt6.QtGui import QColor, QImage

        from browser.surfaces.html_dialog import HtmlDialog

        confirm = self.confirm.temp_original
        image = QImage(128, 128, QImage.Format.Format_ARGB32)
        image.fill(QColor("#800000"))
        data = QBuffer()
        data.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(data, "PNG")
        details = {
            "name": "uBlock Origin Lite",
            "version": "2026.1127.1828",
            "description": "An efficient content blocker.",
            "permissions": ["Read and change everything on all websites"],
            "unsupported": ["userScripts"],
            "icon": bytes(data.data()),
        }
        shown = []
        from PyQt6.QtWidgets import QMessageBox

        with (
            patch.object(
                self.window, "_present_dialog", lambda d, **_: shown.append(d) or 0
            ),
            patch.object(QMessageBox, "exec", lambda box: 0),
        ):
            confirm(self.window, details)
        box = shown[0]
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.text(), "Add uBlock Origin Lite?")
        text = box.informativeText()
        self.assertTrue(text.startswith("It can:\n• Read and change everything"), text)
        self.assertLess(text.index("It can:"), text.index("An efficient"))
        self.assertIn("Version 2026.1127.1828", text)
        names = [b.text() for b in box.buttons()]
        self.assertIn("Add extension", names)
        self.assertNotIn("Add Anyway", names)
        # Steed's dialog shows the icon at 48 pixels, drawn at twice that.
        host = HtmlDialog(box, self.window)
        self.addCleanup(host.dispose)

        def images(nodes):
            for node in nodes:
                if node.get("kind") == "image":
                    yield node
                yield from images(node.get("children", []))

        icon = next(images(host.children(box.layout())))
        self.assertEqual(icon["size"], 48)
        drawn = QImage()
        import base64

        drawn.loadFromData(base64.b64decode(icon["value"].split(",", 1)[1]))
        self.assertGreaterEqual(drawn.width(), 96)


class ProfileHintTests(WindowBase):
    def test_where_extensions_are_added_and_listed_says_each_profile_has_its_own(
        self,
    ):
        # Dark Reader added in Work was missing from Global, with no word
        # that extensions are per profile (power, round 9).
        from PyQt6.QtWidgets import QLabel, QMenu, QMessageBox

        from browser.extensions.extensions_dialog import ExtensionsDialog
        from browser.newtab.start_pages import profile_title

        title = profile_title(self.name)
        shown = []
        details = {
            "name": "Dark Reader",
            "version": "4.9",
            "description": "",
            "permissions": [],
            "unsupported": [],
            "icon": None,
        }
        with (
            patch.object(
                self.window, "_present_dialog", lambda d, **_: shown.append(d) or 0
            ),
            patch.object(QMessageBox, "exec", lambda box: 0),
        ):
            self.confirm.temp_original(self.window, details)
        # Which profile, and that the others can bring it in (round 21).
        self.assertIn(
            f"It goes in your {title} profile; your other profiles can bring it in.",
            shown[0].informativeText(),
        )
        page = ExtensionsDialog(self.window)
        self.addCleanup(page.deleteLater)
        said = " ".join(label.text() for label in page.findChildren(QLabel))
        self.assertIn(
            f"Extensions in your {title} profile: its own, and any it brings in "
            "from your other profiles.",
            said,
        )
        self.assertIn(f"No extensions in {title} yet", page.list.item(0).text())
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        self.window._fill_extensions_menu(menu)
        self.assertIn(
            f"No extensions in {title}: each profile has its own",
            [action.text() for action in menu.actions()],
        )
        # Which profile Global is, when you point at it ("Global" puzzled
        # people: everyday, round 11).
        self.assertEqual(self.name, "global")
        empty = next(a for a in menu.actions() if a.text().startswith("No extensions"))
        self.assertIn("the profile Steed comes with", empty.statusTip())


class StandInTests(WindowBase):
    """The stand-ins for missing Chrome APIs, the toolbar, sites and updates."""

    def add(self, folder):
        self.extensions.install(self.name, folder)
        self.wait(lambda: self.extensions.installed(self.name))
        return self.extensions.installed(self.name)[0]

    def open(self, url):
        tab = self.window._new_tab(url=url, return_tab=True)
        self.wait(lambda: not tab.page().isLoading() and tab.url().toString() == url)
        return tab

    def test_tabs_messages_storage_sync_and_permissions(self):
        folder = write_extension(
            self.root / "shim",
            background={"service_worker": "bg.js"},
            content_scripts=[{"matches": ["http://127.0.0.1/*"], "js": ["c.js"]}],
            action={"default_popup": "p.html"},
        )
        (folder / "bg.js").write_text(SHIM_BACKGROUND)
        (folder / "c.js").write_text(SHIM_CONTENT)
        (folder / "p.html").write_text('<script src="p.js"></script>')
        (folder / "p.js").write_text(SHIM_POPUP)
        entry = self.add(folder)
        tab = self.open(self.url)
        found = []

        def answered():
            found[:] = [
                self.evaluate(tab.page(), "document.documentElement.dataset.shim || ''")
            ]
            return found[0]

        self.wait(answered)
        self.assertEqual(
            json.loads(found[0]),
            {
                "frame": 0,
                "frames": [0],
                "history": "undefined",
                "incognito": False,
                "sync": 1,
                "leaked": [],
                "listed": True,
                "pong": "pong",
                "allowed": True,
                "refused": False,
            },
        )
        popup = self.window.open_extension_popup(entry)
        self.wait(lambda: popup.page.title().startswith("tabs:"))
        self.assertIn(self.url, popup.page.title())
        popup.close()

    def test_a_popup_finds_its_tab_without_content_scripts(self):
        # uBlock Origin Lite has no content script of its own: its popup asks
        # for the active tab, and found none, so it stayed empty.
        folder = write_extension(
            self.root / "no-content",
            background={"service_worker": "bg.js"},
            action={"default_popup": "p.html"},
        )
        manifest = json.loads((folder / "manifest.json").read_text())
        del manifest["content_scripts"]
        (folder / "manifest.json").write_text(json.dumps(manifest))
        (folder / "bg.js").write_text("chrome.action.onClicked.addListener(() => {});")
        (folder / "p.html").write_text('<script src="p.js"></script>')
        (folder / "p.js").write_text(
            "chrome.tabs.query({active: true, currentWindow: true}).then((tabs) => {"
            " document.title = 'active:' + (tabs[0] ? tabs[0].url + ' '"
            " + tabs[0].title : 'none'); });"
        )
        entry = self.add(folder)
        self.wait(lambda: not self.extensions.unsettled())
        tab = self.open(self.url)
        self.wait(lambda: tab.title())
        popup = self.window.open_extension_popup(entry)
        self.wait(lambda: popup.page.title().startswith("active:"))
        self.assertEqual(popup.page.title(), f"active:{self.url} {tab.title()}")
        popup.close()

    def test_a_popup_shows_its_own_words(self):
        # Qt's chrome.i18n.getMessage answers "" in extension pages, so
        # uBlock Origin Lite's popup showed "_" for every label.
        folder = write_extension(
            self.root / "words",
            background={"service_worker": "bg.js"},
            action={"default_popup": "p.html"},
        )
        (folder / "bg.js").write_text("")
        (folder / "p.html").write_text('<script src="p.js"></script>')
        (folder / "p.js").write_text(
            "document.title = 'words:' + chrome.i18n.getMessage('appName')"
            " + '|' + chrome.i18n.getMessage('missing');"
        )
        entry = self.add(folder)
        self.wait(lambda: not self.extensions.unsettled())
        self.open(self.url)
        popup = self.window.open_extension_popup(entry)
        self.wait(lambda: popup.page.title().startswith("words:"))
        self.assertEqual(popup.page.title(), "words:Steed Test Extension|")
        popup.close()

    def test_a_popup_takes_its_pages_size(self):
        folder = write_extension(
            self.root / "small",
            background={"service_worker": "bg.js"},
            action={"default_popup": "p.html"},
        )
        (folder / "bg.js").write_text("")
        (folder / "p.html").write_text(
            '<title>Small</title><body style="margin: 0; width: 200px">'
            '<div style="height: 150px">A small popup</div>'
        )
        entry = self.add(folder)
        self.wait(lambda: not self.extensions.unsettled())
        popup = self.window.open_extension_popup(entry)
        right = popup.x() + popup.width()
        # Not a big grey box around it: the page's own size, still hanging
        # from the button's right edge.
        self.wait(lambda: popup.view.width() == 200 and popup.view.height() == 150)
        self.assertEqual(popup.x() + popup.width(), right)
        popup.close()

    def test_site_access_narrows_and_keeps_the_extensions_data(self):
        folder = write_extension(
            self.root / "sites",
            content_scripts=[{"matches": ["<all_urls>"], "js": ["content.js"]}],
            action={"default_popup": "p.html"},
        )
        (folder / "p.html").write_text('<script src="p.js"></script>')
        (folder / "p.js").write_text(SHIM_POPUP)
        entry = self.add(folder)
        tab = self.open(self.url)
        self.wait(lambda: self.marker(tab) == "ran yes")
        port = self.server.server_port
        self.extensions.set_sites(self.name, entry["id"], ["localhost"])
        self.wait(
            lambda: (
                self.extensions.installed(self.name)
                and self.extensions.installed(self.name)[0]["sites"] == ["localhost"]
                and self.extensions.installed(self.name)[0]["enabled"]
            )
        )
        (entry,) = self.extensions.installed(self.name)
        self.assertEqual(entry["id"], self.extensions.installed(self.name)[0]["id"])
        blocked = self.open(self.url)
        time.sleep(0.5)
        self.assertEqual(self.marker(blocked), "undefined undefined")
        allowed = self.open(f"http://localhost:{port}/")
        self.wait(lambda: self.marker(allowed) == "ran yes")
        # chrome.storage from before the change is still there.
        popup = self.window.open_extension_popup(entry)
        self.wait(
            lambda: (
                self.evaluate(popup.page, "document.documentElement.dataset.seen || ''")
                == "1"
            )
        )
        popup.close()
        self.extensions.set_sites(self.name, entry["id"], None)
        self.wait(
            lambda: (
                self.extensions.installed(self.name)
                and self.extensions.installed(self.name)[0]["sites"] is None
            )
        )

    def test_pinned_buttons_open_their_popup(self):
        from browser.extensions.extension_popup import ExtensionPopup

        entry = self.add(write_extension(self.root / "pin"))
        bar = self.window.address_bar
        self.assertEqual(bar.extension_pins, [])
        self.window._show_extensions_menu()
        menu = self.window.extensions_popup_menu
        pins = next(a for a in menu.actions() if a.text() == "Pin to toolbar").menu()
        pins.actions()[0].setChecked(True)
        menu.close()
        self.wait(lambda: len(bar.extension_pins) == 1)
        self.assertEqual(
            bar.extension_pins[0].toolTip(), entry["name"] + " (Alt+Shift+1)"
        )
        self.assertFalse(bar.extension_pins[0].icon().isNull())
        bar.extension_pins[0].click()
        self.wait(lambda: self.window.findChildren(ExtensionPopup))
        (popup,) = self.window.findChildren(ExtensionPopup)
        self.wait(lambda: popup.page.title() == "Test Popup")
        popup.close()
        self.extensions.set_pinned(self.name, entry["id"], False)
        self.wait(lambda: bar.extension_pins == [])

    def test_updates_keep_the_id_and_wait_when_asking_for_more(self):
        Pages.store = {STORE_ID: crx(write_extension(self.root / "v1"))}
        self.window.extension_installer.add_store(STORE_ID)
        self.wait(lambda: self.extensions.from_store(self.name, STORE_ID))
        first = self.extensions.from_store(self.name, STORE_ID)
        tab = self.open(self.url)
        self.wait(lambda: self.marker(tab) == "ran yes")
        summaries = []
        self.extensions.updates_checked.connect(lambda n, s: summaries.append(s))
        self.extensions.check_updates(self.name)
        self.wait(lambda: summaries)
        self.assertEqual(summaries[-1], "Your extensions are up to date.")

        def version():
            """The installed copy's version, once it is installed and on."""
            entry = self.extensions.from_store(self.name, STORE_ID)
            if not entry or not entry["enabled"]:
                return None
            try:
                return inspect(entry["path"])["version"]
            except ValueError:
                return None  # The old copy, mid-swap: its files are gone.

        v2 = write_extension(
            self.root / "v2", version="2.0", action={"default_popup": "p.html"}
        )
        (v2 / "p.html").write_text('<script src="p.js"></script>')
        (v2 / "p.js").write_text(SHIM_POPUP)
        Pages.store = {STORE_ID: crx(v2)}
        Pages.versions = {STORE_ID: "2.0"}
        self.extensions.check_updates(self.name)
        self.wait(lambda: len(summaries) == 2)
        self.assertIn("Updating 1", summaries[-1])
        self.wait(lambda: version() == "2.0")
        second = self.extensions.from_store(self.name, STORE_ID)
        self.assertEqual(second["id"], first["id"])
        self.assertTrue(second["enabled"])
        self.asked.assert_called_once()  # Only when it was first added.
        # The new version runs: its content script, and its background answers
        # the popup; chrome.storage written by version 1 is still there.
        after = self.open(self.url)
        self.wait(lambda: self.marker(after) == "ran yes")
        popup = self.window.open_extension_popup(second)
        self.wait(lambda: popup.page.title().startswith("tabs:"))
        self.wait(
            lambda: (
                self.evaluate(popup.page, "document.documentElement.dataset.seen || ''")
                == "1"
            )
        )
        popup.close()

        more = write_extension(
            self.root / "v3", version="3.0", permissions=["storage", "tabs", "history"]
        )
        Pages.store = {STORE_ID: crx(more)}
        Pages.versions = {STORE_ID: "3.0"}
        self.extensions.check_updates(self.name)
        self.wait(
            lambda: (self.extensions.from_store(self.name, STORE_ID) or {}).get(
                "update"
            )
        )
        self.assertEqual(version(), "2.0")
        self.assertEqual(
            self.extensions.from_store(self.name, STORE_ID)["update"], "3.0"
        )
        self.extensions.apply_update(self.name, STORE_ID)
        self.wait(lambda: version() == "3.0")
        third = self.extensions.from_store(self.name, STORE_ID)
        self.assertEqual(third["id"], first["id"])
        self.assertEqual(third["update"], "")
        self.assertFalse(self.extensions.waiting_update(self.name, STORE_ID))


BRIDGE_BACKGROUND = """
chrome.contextMenus.removeAll(() => {
  chrome.contextMenus.create({ id: "page", title: "Page item", contexts: ["page"] });
  chrome.contextMenus.create({ id: "sel", title: "Look up %s", contexts: ["selection"] });
});
chrome.action.setBadgeText({ text: "7" });
chrome.action.setBadgeBackgroundColor({ color: [0, 128, 0, 255] });
const mark = (tabId, label) =>
  chrome.scripting.executeScript({
    target: { tabId },
    func: (text) => {
      document.documentElement.dataset.mark = text;
      return document.title;
    },
    args: [label],
  });
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const [done] = await mark(tab.id, "menu:" + info.menuItemId + ":" + (info.selectionText || ""));
  // The page is marked before the answer comes back and is stored; the
  // delay makes that order certain, so the test must wait for the write.
  await new Promise((resolve) => setTimeout(resolve, 300));
  await chrome.storage.local.set({ title: done.result });
});
chrome.action.onClicked.addListener((tab) => mark(tab.id, "action"));
chrome.commands.onCommand.addListener((name, tab) => mark(tab.id, "command:" + name));
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const target = { tabId: sender.tab.id };
  const steps = {
    css: () => chrome.scripting.insertCSS({ target, css: "body { outline: 3px solid red; }" }).then(() => "ok"),
    uncss: () => chrome.scripting.removeCSS({ target, css: "body { outline: 3px solid red; }" }).then(() => "ok"),
    async: () =>
      chrome.scripting
        .executeScript({ target, func: async () => { await new Promise((r) => setTimeout(r, 100)); return 41 + 1; } })
        .then((results) => results[0].result),
    title: () => chrome.storage.local.get("title").then((items) => items.title),
    world: () =>
      chrome.scripting
        .executeScript({
          target,
          func: async () => {
            const reply = await chrome.runtime.sendMessage("worldping");
            await chrome.storage.local.set({ fromWorld: chrome.runtime.id });
            const kept = await chrome.storage.local.get("fromWorld");
            return {
              reply,
              kept: kept.fromWorld,
              url: chrome.runtime.getURL("/x.html"),
              name: chrome.runtime.getManifest().name,
            };
          },
        })
        .then((results) => ({ ...results[0].result, tab: sender.tab.id })),
    listen: () =>
      chrome.scripting
        .executeScript({
          target,
          func: () => {
            chrome.runtime.onMessage.addListener((message, from, respond) => {
              if (message === "toworld") respond("world heard " + from.id.length);
            });
            return true;
          },
        })
        .then(() => chrome.tabs.sendMessage(sender.tab.id, "toworld")),
    register: () =>
      chrome.scripting
        .registerContentScripts([{ id: "reg", matches: ["http://127.0.0.1/*"], js: ["reg.js"], runAt: "document_end" }])
        .then(() => chrome.scripting.getRegisteredContentScripts())
        .then((scripts) => scripts.map((script) => script.id)),
  };
  if (message === "worldping") {
    respond({ tab: sender.tab && sender.tab.id, url: sender.url, frame: sender.frameId });
    return;
  }
  if (!steps[message]) return;
  steps[message]().then(respond, (error) => respond("error: " + error.message));
  return true;
});
"""
BRIDGE_CONTENT = """
window.addEventListener("message", (event) => {
  if (!event.data || !event.data.ask) return;
  chrome.runtime.sendMessage(event.data.ask).then((reply) => {
    document.documentElement.dataset["got" + event.data.ask] = JSON.stringify(reply);
  });
});
"""


GAPS_BACKGROUND = """
chrome.webNavigation.onCompleted.addListener((details) => {
  chrome.storage.local.set({ completed: details.url, completedTab: details.tabId });
});
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const steps = {
    open: () => chrome.tabs.create({ url: "page.html", active: false }).then(() => "opened"),
    options: () => chrome.runtime.openOptionsPage().then(() => "options"),
    bad: () =>
      chrome.tabs.create({ url: "file:///etc/hostname" }).then(
        () => "opened",
        (error) => "refused: " + error.message,
      ),
    fail: () => {
      setTimeout(() => { throw new Error("boom from the background"); }, 0);
      return Promise.resolve("thrown");
    },
    nav: () => chrome.storage.local.get(["completed", "completedTab"]),
    close: () => chrome.tabs.remove(sender.tab.id).then(() => "closed"),
  };
  if (!steps[message]) return;
  steps[message]().then(respond, (error) => respond("error: " + error.message));
  return true;
});
"""


class FakeMenuRequest:
    """What a right-click hit, as QWebEngineContextMenuRequest tells it."""

    from PyQt6.QtWebEngineCore import QWebEngineContextMenuRequest

    MediaType = QWebEngineContextMenuRequest.MediaType

    def __init__(self, selection=""):
        self.selection = selection

    def linkUrl(self):
        return QUrl()

    def mediaUrl(self):
        return QUrl()

    def selectedText(self):
        return self.selection

    def mediaType(self):
        return self.MediaType.MediaTypeNone

    def isContentEditable(self):
        return False


class BridgeTests(WindowBase):
    """Menus, badges, scripting and shortcuts, through the bridge page."""

    def test_menus_badges_scripting_and_shortcuts(self):
        from PyQt6.QtWidgets import QMenu

        folder = write_extension(
            self.root / "bridge",
            permissions=["storage", "contextMenus", "scripting"],
            host_permissions=["<all_urls>"],
            background={"service_worker": "bg.js"},
            content_scripts=[{"matches": ["http://127.0.0.1/*"], "js": ["c.js"]}],
            action={"default_title": "Bridge"},
            commands={"say": {"suggested_key": {"default": "Alt+Shift+Y"}}},
        )
        (folder / "bg.js").write_text(BRIDGE_BACKGROUND)
        (folder / "c.js").write_text(BRIDGE_CONTENT)
        (folder / "reg.js").write_text(
            "document.documentElement.dataset.registered = 'yes';"
        )
        self.extensions.install(self.name, folder)
        self.wait(lambda: self.extensions.installed(self.name))
        (entry,) = self.extensions.installed(self.name)
        bridges = self.extensions.bridges
        tab = self.window._new_tab(url=self.url, return_tab=True)
        self.wait(lambda: not tab.page().isLoading() and tab.title() == "Plain")
        self.wait(lambda: bridges.tab_id(self.name, entry["id"], tab) is not None)
        self.wait(lambda: len(bridges.menus(self.name, entry["id"])) == 2)

        def data(key):
            return self.evaluate(
                tab.page(), f"document.documentElement.dataset.{key} || ''"
            )

        def ask(step):
            webengine.run_script(
                tab.page(),
                f"window.postMessage({{ask: '{step}'}}, '*')",
                world=webengine.PAGE_WORLD,
            )
            self.wait(lambda: data("got" + step))
            return json.loads(data("got" + step))

        # Page menu: the page item; with a selection, the selection item.
        menu = QMenu()
        self.window._add_extension_menu_items(menu, tab, FakeMenuRequest())
        labels = [a.text() for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(labels, ["Page item"])
        next(a for a in menu.actions() if a.text() == "Page item").trigger()
        self.wait(lambda: data("mark") == "menu:page:")

        def stored_title():
            # Asked again until written: the extension stores the title after
            # its script has marked the page, so a first answer can be empty.
            webengine.run_script(
                tab.page(),
                "delete document.documentElement.dataset.gottitle",
                world=webengine.PAGE_WORLD,
            )
            return ask("title")

        self.wait(lambda: stored_title() == "Plain")
        menu = QMenu()
        self.window._add_extension_menu_items(menu, tab, FakeMenuRequest("steed"))
        (item,) = [a for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(item.text(), "Look up steed")
        item.trigger()
        self.wait(lambda: data("mark") == "menu:sel:steed")

        # The badge, on its pinned button; a click without a popup reaches it.
        self.extensions.set_pinned(self.name, entry["id"], True)
        self.wait(lambda: bridges.badge(self.name, entry["id"], tab).get("text") == "7")
        self.assertEqual(
            bridges.badge(self.name, entry["id"], tab)["color"], "rgba(0, 128, 0, 1)"
        )
        self.wait(lambda: len(self.window.address_bar.extension_pins) == 1)
        self.window.address_bar.extension_pins[0].click()
        self.wait(lambda: data("mark") == "action")

        # Its own shortcut and Alt+Shift+1 for the first pinned button.
        keys = {s.key().toString(): s for s in self.window._extension_shortcuts}
        self.assertIn("Alt+Shift+1", keys)
        keys["Alt+Shift+Y"].activated.emit()
        self.wait(lambda: data("mark") == "command:say")

        # Styles in and out; an async function's value; registered scripts.
        self.assertEqual(ask("css"), "ok")
        outline = "getComputedStyle(document.body).outlineStyle"
        self.wait(lambda: self.evaluate(tab.page(), outline) == "solid")
        self.assertEqual(ask("uncss"), "ok")
        self.wait(lambda: self.evaluate(tab.page(), outline) == "none")
        self.assertEqual(ask("async"), 42)
        # Injected scripts have a chrome object reaching the extension.
        world = ask("world")
        self.assertEqual(world["reply"]["tab"], world["tab"])
        self.assertEqual(world["reply"]["url"], self.url)
        self.assertEqual(world["reply"]["frame"], 0)
        self.assertEqual(world["kept"], entry["id"])
        self.assertEqual(world["url"], f"chrome-extension://{entry['id']}/x.html")
        # As in Chrome, getManifest() gives the manifest as written.
        self.assertEqual(world["name"], "__MSG_appName__")
        # ...and receives tabs.sendMessage, ahead of the content script, which
        # has no listener for it.
        self.assertEqual(ask("listen"), "world heard 32")
        # The page cannot pose as the extension's world without its token.
        asked = dict(bridges.world_asks)
        webengine.run_script(
            tab.page(),
            "console.debug('\\u0001steedworld ' + JSON.stringify({extension: "
            f"'{entry['id']}', token: 'guess', ask: 1, kind: 'message', "
            "message: 'worldping'}))",
            world=webengine.PAGE_WORLD,
        )
        time.sleep(0.2)
        self.app.processEvents()
        self.assertEqual(bridges.world_asks, asked)
        self.assertEqual(ask("register"), ["reg"])
        tab.page().triggerAction(webengine.QWebEnginePage.WebAction.Reload)
        self.wait(lambda: data("registered") == "yes")


FIXTURES = repo.FIXTURES / "extensions"


def all_frames(page):
    """The page's frames, the top one first."""
    return webengine.frames(page)


class FrameTests(WindowBase):
    """Content scripts in frames (all_frames, match_about_blank) reach the
    extension with their tab and frame, and it reaches them: Vimium's link
    hints in iframes."""

    def frame_data(self, frame, key):
        result = []
        frame.runJavaScript(
            f"document.documentElement.dataset.{key} || ''",
            webengine.PAGE_WORLD,
            result.append,
        )
        self.wait(lambda: result)
        return result[0]

    def test_frames_know_their_tab_and_are_reached(self):
        self.extensions.install(self.name, FIXTURES / "frames")
        self.wait(lambda: self.extensions.installed(self.name))
        url = self.url + "frames"
        tab = self.window._new_tab(url=url, return_tab=True)
        self.wait(lambda: not tab.page().isLoading() and tab.title() == "Frames")
        self.wait(lambda: len(all_frames(tab.page())) == 5)
        frames = all_frames(tab.page())
        # Each frame (another site's, one inside it, an empty one) asked the
        # background where it is: its tab is the top frame's.
        where = {}
        for frame in frames:
            self.wait(lambda frame=frame: self.frame_data(frame, "where"))
            where[frame.url().toString() or "about:blank"] = json.loads(
                self.frame_data(frame, "where")
            )
        top = where.pop(url)
        self.assertEqual(top["frame"], 0)
        self.assertIsInstance(top["tab"], int)
        self.assertEqual(
            sorted(where),
            sorted(
                [
                    "about:blank",
                    self.url + "plain?same",
                    f"http://localhost:{self.server.server_port}/nest",
                    self.url + "plain?deep",
                ]
            ),
        )
        for found in where.values():
            self.assertEqual(found["tab"], top["tab"])
            self.assertGreater(found["frame"], 0)
        # The tab's frames, each reached by its own id; the one inside the
        # other site's frame names that frame as its parent.
        webengine.run_script(
            tab.page(),
            "window.postMessage({ask: 'frames'}, '*')",
            world=webengine.PAGE_WORLD,
        )
        self.wait(lambda: self.frame_data(frames[0], "frames"))
        listed = json.loads(self.frame_data(frames[0], "frames"))
        ids = {found["frame"]: address for address, found in where.items()}
        self.assertEqual(sorted(listed), sorted(["0", *map(str, ids)]))
        self.assertEqual(listed["0"]["said"], url)
        nest = where[f"http://localhost:{self.server.server_port}/nest"]["frame"]
        for frame_id, address in ids.items():
            answer = listed[str(frame_id)]
            self.assertEqual(answer["said"], address)
            self.assertEqual(answer["parent"], nest if address.endswith("?deep") else 0)
        # A message without a frame id reaches every frame.
        for frame in frames:
            self.wait(lambda frame=frame: self.frame_data(frame, "marked") == "yes")

    def test_navigation_events_for_frames(self):
        """webNavigation's events for each frame the extension's content
        scripts run in, in Chrome's order, with the ids its frame list and
        messages use and the frame above it as parent."""
        self.extensions.install(self.name, FIXTURES / "frames")
        self.wait(lambda: self.extensions.installed(self.name))
        url = self.url + "frames"
        tab = self.window._new_tab(url=url, return_tab=True)
        self.wait(lambda: not tab.page().isLoading() and tab.title() == "Frames")
        self.wait(lambda: len(all_frames(tab.page())) == 5)
        frames = all_frames(tab.page())
        where = {}
        for frame in frames:
            self.wait(lambda frame=frame: self.frame_data(frame, "where"))
            where[frame.url().toString() or "about:blank"] = json.loads(
                self.frame_data(frame, "where")
            )
        top = where.pop(url)
        nest = where[f"http://localhost:{self.server.server_port}/nest"]["frame"]
        stages = [
            "onBeforeNavigate",
            "onCommitted",
            "onDOMContentLoaded",
            "onCompleted",
        ]

        def heard():
            webengine.run_script(
                tab.page(),
                "delete document.documentElement.dataset.heard;"
                " window.postMessage({ask: 'heard'}, '*')",
                world=webengine.PAGE_WORLD,
            )
            self.wait(lambda: self.frame_data(frames[0], "heard"))
            return json.loads(self.frame_data(frames[0], "heard"))

        self.wait(lambda: len(heard()) >= len(stages) * len(where))
        events = heard()
        for address, found in where.items():
            mine = [e for e in events if e["frameId"] == found["frame"]]
            self.assertEqual([e["event"] for e in mine], stages, address)
            for event in mine:
                self.assertEqual(event["tabId"], top["tab"], address)
                self.assertEqual(event["url"], address)
                self.assertEqual(
                    event["parentFrameId"], nest if address.endswith("?deep") else 0
                )
                self.assertEqual(event["frameType"], "sub_frame")
            self.assertEqual(mine[1]["transitionType"], "auto_subframe")

    def test_scripts_it_injects_reach_frames(self):
        self.extensions.install(self.name, FIXTURES / "frames")
        self.wait(lambda: self.extensions.installed(self.name))
        url = self.url + "frames"
        tab = self.window._new_tab(url=url, return_tab=True)
        self.wait(lambda: not tab.page().isLoading() and tab.title() == "Frames")
        self.wait(lambda: len(all_frames(tab.page())) == 5)
        frames = all_frames(tab.page())
        for frame in frames:
            self.wait(lambda frame=frame: self.frame_data(frame, "where"))
        ids = {
            frame.url().toString() or "about:blank": json.loads(
                self.frame_data(frame, "where")
            )["frame"]
            for frame in frames
        }
        webengine.run_script(
            tab.page(),
            "window.postMessage({ask: 'inject'}, '*')",
            world=webengine.PAGE_WORLD,
        )
        self.wait(lambda: self.frame_data(frames[0], "inject"))
        done = json.loads(self.frame_data(frames[0], "inject"))
        self.assertNotIn("error", done)
        # In every frame (allFrames), each result with its frame's id.
        self.assertEqual(
            sorted((r["frameId"], r["result"]) for r in done["every"]),
            sorted((frame_id, address) for address, frame_id in ids.items()),
        )
        # In one frame (frameIds).
        self.assertEqual(
            [r["frameId"] for r in done["one"]], [ids[self.url + "plain?deep"]]
        )
        deep = next(f for f in frames if f.url().toString().endswith("?deep"))
        self.assertEqual(self.frame_data(deep, "registered"), "yes")
        self.assertEqual(self.frame_data(frames[0], "registered"), "")
        outline = "getComputedStyle(document.querySelector('p') || document.body)"
        for frame in frames:
            found = []
            frame.runJavaScript(
                f"document.querySelector('p') ? {outline}.outlineStyle : 'solid'",
                webengine.PAGE_WORLD,
                found.append,
            )
            self.wait(lambda found=found: found)
            self.assertEqual(found[0], "solid", frame.url().toString())
        # Registered scripts run in every frame once the page loads again,
        # the empty frame too (matchOriginAsFallback).
        tab.page().triggerAction(webengine.QWebEnginePage.WebAction.Reload)
        self.wait(lambda: not tab.page().isLoading())
        self.wait(lambda: len(all_frames(tab.page())) == 5)
        for frame in all_frames(tab.page()):
            self.wait(lambda frame=frame: self.frame_data(frame, "registered") == "yes")


class DataTests(WindowBase):
    """Bookmarks, history and recently closed tabs: Steed's own, for an
    extension asking for them, never another profile's or incognito's."""

    def call(self, page, expression):
        """Await an expression in the extension's page: {value} or {error}."""
        self.evaluate(
            page,
            "window.__done = ''; (async () => { try { window.__done ="
            f" JSON.stringify({{value: await ({expression})}}); }} catch (e) {{"
            " window.__done = JSON.stringify({error: String(e && e.message)}); }"
            " })(); 1",
        )
        self.wait(lambda: self.evaluate(page, "window.__done"))
        return json.loads(self.evaluate(page, "window.__done"))

    def value(self, page, expression):
        found = self.call(page, expression)
        self.assertNotIn("error", found, expression)
        return found.get("value")

    def heard(self, page, *names):
        """Events heard by the page and by the background since last asked,
        once all those named came."""
        found = {"page": [], "background": []}

        def came():
            found["page"] += self.value(page, "window.heard.splice(0)")
            found["background"] += self.value(
                page, "chrome.runtime.sendMessage('heard')"
            )
            return all(
                any(event[0] == name for event in found[side])
                for name in names
                for side in found
            )

        self.wait(came)
        return found["background"]

    def test_bookmarks_history_and_closed_tabs(self):
        registry = self.window.profile_manager.registry
        pages = registry.start_pages
        pages.add_bookmark(self.name, "https://example.com/a", "Alpha", folder="Work")
        pages.add_bookmark(self.name, "https://example.org/", "Org")
        self.extensions.install(self.name, FIXTURES / "data")
        self.wait(lambda: self.extensions.installed(self.name))
        (entry,) = self.extensions.installed(self.name)
        page_url = f"chrome-extension://{entry['id']}/page.html"
        tab = self.window._new_tab(url=page_url, return_tab=True)
        self.wait(lambda: not tab.page().isLoading() and tab.title() == "Data")
        page = tab.page()

        # Steed's list as Chrome's tree: everything on the Bookmarks bar.
        (root,) = self.value(page, "chrome.bookmarks.getTree()")
        bar, other = root["children"]
        self.assertEqual((bar["id"], bar["title"]), ("1", "Bookmarks bar"))
        self.assertEqual((other["id"], other["children"]), ("2", []))
        work, org = bar["children"]
        self.assertEqual((work["title"], org["title"]), ("Work", "Org"))
        self.assertEqual(
            [(b["title"], b["url"]) for b in work["children"]],
            [("Alpha", "https://example.com/a")],
        )
        found = self.value(page, "chrome.bookmarks.search('example')")
        self.assertEqual(len(found), 2)
        found = self.value(
            page, "chrome.bookmarks.search({url: 'https://example.org/'})"
        )
        self.assertEqual([b["title"] for b in found], ["Org"])

        # A tab manager saves tabs into a folder of its own: kept by Steed.
        folder = self.value(
            page, "chrome.bookmarks.create({parentId: '1', title: 'Saved tabs'})"
        )
        made = self.value(
            page,
            f"chrome.bookmarks.create({{parentId: '{folder['id']}', title: 'Steed',"
            " url: 'https://steed.example/'})",
        )
        self.assertEqual(made["parentId"], folder["id"])

        def saved(url):
            return next(
                (b for b in pages.state(self.name)["bookmarks"] if b["url"] == url),
                None,
            )

        self.assertEqual(saved("https://steed.example/")["folder"], "Saved tabs")
        events = self.heard(page, "bookmarks.onCreated")
        self.assertIn(["bookmarks.onCreated", made["id"], made], events)
        self.value(
            page, f"chrome.bookmarks.update('{made['id']}', {{title: 'Steed browser'}})"
        )
        self.assertEqual(saved("https://steed.example/")["title"], "Steed browser")
        moved = self.value(
            page, f"chrome.bookmarks.move('{made['id']}', {{parentId: '1', index: 0}})"
        )
        self.assertEqual((moved["parentId"], moved["index"]), ("1", 0))
        self.assertEqual(pages.state(self.name)["bookmarks"][0]["url"], moved["url"])
        self.assertEqual(saved("https://steed.example/")["folder"], "")
        events = self.heard(page, "bookmarks.onChanged", "bookmarks.onMoved")
        # The folder emptied by the move went with it, as Steed keeps no
        # empty folders.
        self.assertIn("bookmarks.onRemoved", [e[0] for e in events])

        # Added in Steed's own window: the extension hears it.
        pages.add_bookmark(self.name, "https://example.net/", "Net", folder="Work")
        events = self.heard(page, "bookmarks.onCreated")
        self.assertEqual(events[0][2]["title"], "Net")
        self.assertEqual(events[0][2]["parentId"], work["id"])
        self.value(page, f"chrome.bookmarks.remove('{made['id']}')")
        self.assertIsNone(saved("https://steed.example/"))
        self.value(page, f"chrome.bookmarks.removeTree('{work['id']}')")
        self.assertEqual(
            [b["url"] for b in pages.state(self.name)["bookmarks"]],
            ["https://example.org/"],
        )
        self.heard(page, "bookmarks.onRemoved")
        # What Steed would not keep, and its fixed folders, are refused.
        refused = self.call(
            page, "chrome.bookmarks.create({url: 'javascript:alert(1)', title: 'x'})"
        )
        self.assertIn("web addresses", refused["error"])
        self.assertIn("root", self.call(page, "chrome.bookmarks.remove('1')")["error"])

        # Another profile's bookmarks and incognito's are not its own.
        pages.add_bookmark("other", "https://other.example/", "Other profile")
        pages.add_bookmark("search", "https://private.example/", "Incognito")
        time.sleep(0.3)
        self.assertEqual(self.heard(page), [])
        (root,) = self.value(page, "chrome.bookmarks.getTree()")
        self.assertEqual(
            [b["url"] for b in root["children"][0]["children"]],
            ["https://example.org/"],
        )

        # History: Steed's, with its events.
        history = registry.get_history(self.name)
        history.record("https://example.com/history", "History one")
        events = self.heard(page, "history.onVisited")
        self.assertEqual(events[-1][1]["url"], "https://example.com/history")
        found = self.value(page, "chrome.history.search({text: 'history one'})")
        self.assertEqual(
            [(h["url"], h["visitCount"]) for h in found],
            [("https://example.com/history", 1)],
        )
        self.value(page, "chrome.history.addUrl({url: 'https://example.com/added'})")
        self.assertIn("https://example.com/added", [e.url for e in history.entries()])
        self.value(
            page, "chrome.history.deleteUrl({url: 'https://example.com/history'})"
        )
        events = self.heard(page, "history.onVisitRemoved")
        self.assertIn(
            [
                "history.onVisitRemoved",
                {"allHistory": False, "urls": ["https://example.com/history"]},
            ],
            events,
        )
        registry.get_history("other").record("https://other.example/", "Elsewhere")
        found = self.value(page, "chrome.history.search({text: ''})")
        self.assertEqual([h["url"] for h in found], ["https://example.com/added"])
        self.value(page, "chrome.history.deleteAll()")
        self.assertEqual(history.entries(), [])
        events = self.heard(page, "history.onVisitRemoved")
        self.assertIn(
            ["history.onVisitRemoved", {"allHistory": True, "urls": []}], events
        )

        # Recently closed tabs: one closed here comes back.
        web = self.window._new_tab(url=self.url, return_tab=True)
        self.wait(lambda: not web.page().isLoading() and web.title() == "Plain")
        self.window._close_tab(self.window.tabs.index(web))
        self.heard(page, "sessions.onChanged")
        (closed,) = self.value(page, "chrome.sessions.getRecentlyClosed()")
        self.assertEqual(
            (closed["tab"]["url"], closed["tab"]["title"]), (self.url, "Plain")
        )
        self.value(page, f"chrome.sessions.restore('{closed['tab']['sessionId']}')")
        self.wait(lambda: any(t.url().toString() == self.url for t in self.window.tabs))
        self.assertEqual(self.value(page, "chrome.sessions.getRecentlyClosed()"), [])

    def test_search_with_the_profiles_search_engine(self):
        """chrome.search.query searches with the profile's search engine, in a
        new tab or the one shown, for an extension asking for it; others have
        no chrome.search, as in Chrome."""
        self.window.config.set("search_engine", self.url + "find?q=")
        for folder, permissions in (
            (self.root / "searching", ["search"]),
            (self.root / "plain", ["storage"]),
        ):
            write_extension(
                folder,
                folder.name,
                permissions=permissions,
                background={"service_worker": "bg.js"},
            )
            (folder / "bg.js").write_text("// Searches are made here.")
            (folder / "page.html").write_text(f"<title>{folder.name}</title>")
            self.extensions.install(self.name, folder)
        self.wait(lambda: len(self.extensions.installed(self.name)) == 2)
        bridges = self.extensions.bridges
        pages = {}
        for entry in self.extensions.installed(self.name):
            self.wait(lambda entry=entry: (self.name, entry["id"]) in bridges.pages)
            url = f"chrome-extension://{entry['id']}/page.html"
            tab = self.window._new_tab(url=url, return_tab=True)
            self.wait(lambda tab=tab: not tab.page().isLoading() and tab.title())
            pages[tab.title()] = tab
        self.assertEqual(
            self.evaluate(pages["plain"].page(), "typeof chrome.search"), "undefined"
        )
        tab = pages["searching"]
        page = tab.page()
        found = QUrl(self.url + "find?q=steed%20tabs%20%26%20more").toString()
        self.value(
            page,
            "chrome.search.query({text: 'steed tabs & more', disposition: 'NEW_TAB'})",
        )
        self.wait(lambda: any(t.url().toString() == found for t in self.window.tabs))
        self.assertIn(tab, self.window.tabs)
        # Chrome's answers to what it can't do.
        self.assertEqual(
            self.call(page, "chrome.search.query({text: ' '})"),
            {"error": "Empty text parameter."},
        )
        self.assertEqual(
            self.call(
                page,
                "chrome.search.query({text: 'x', tabId: 7, disposition: 'NEW_TAB'})",
            ),
            {"error": "Cannot set both 'disposition' and 'tabId'."},
        )
        # By default in the tab the window shows: this page's.
        self.window._switch_tab(self.window.tabs.index(tab))
        self.evaluate(page, "chrome.search.query({text: 'here'}); 1")
        self.wait(lambda: tab.url() == QUrl(self.url + "find?q=here"))

    def test_only_for_extensions_asking(self):
        """Without the permission it has none of them, and Steed refuses."""
        self.extensions.install(self.name, FIXTURES / "frames")
        self.wait(lambda: self.extensions.installed(self.name))
        (entry,) = self.extensions.installed(self.name)
        bridges = self.extensions.bridges
        self.wait(lambda: (self.name, entry["id"]) in bridges.pages)
        answers = []
        with patch.object(bridges, "_answer", lambda *a, **k: answers.append((a, k))):
            for api, method in (
                ("bookmarks", "getTree"),
                ("history", "search"),
                ("sessions", "getRecentlyClosed"),
            ):
                bridges._received(
                    (self.name, entry["id"]),
                    {"type": "data", "ask": 1, "api": api, "method": method},
                )
            bridges._received(
                ("search", entry["id"]),
                {"type": "data", "ask": 2, "api": "bookmarks", "method": "getTree"},
            )
            bridges._received(
                (self.name, entry["id"]), {"type": "search", "ask": 3, "text": "x"}
            )
        self.assertEqual(len(answers), 5)
        for _args, keywords in answers:
            self.assertIn("error", keywords)


class GapTests(WindowBase):
    """Tabs the background opens or closes, options, errors, navigation."""

    def test_background_tabs_options_errors_and_navigation(self):
        folder = write_extension(
            self.root / "gaps",
            permissions=["storage", "webNavigation"],
            background={"service_worker": "bg.js"},
            content_scripts=[{"matches": ["http://127.0.0.1/*"], "js": ["c.js"]}],
            options_ui={"page": "opt.html"},
        )
        (folder / "bg.js").write_text(GAPS_BACKGROUND)
        (folder / "c.js").write_text(BRIDGE_CONTENT)
        (folder / "page.html").write_text("<title>Extension Page</title>")
        (folder / "opt.html").write_text("<title>Extension Options</title>")
        self.extensions.install(self.name, folder)
        self.wait(lambda: self.extensions.installed(self.name))
        (entry,) = self.extensions.installed(self.name)
        self.assertEqual(entry["options"], f"chrome-extension://{entry['id']}/opt.html")
        bridges = self.extensions.bridges
        tab = self.window._new_tab(url=self.url, return_tab=True)
        self.wait(lambda: not tab.page().isLoading() and tab.title() == "Plain")
        self.wait(lambda: bridges.tab_id(self.name, entry["id"], tab) is not None)

        def data(key):
            return self.evaluate(
                tab.page(), f"document.documentElement.dataset.{key} || ''"
            )

        def ask(step):
            webengine.run_script(
                tab.page(),
                f"window.postMessage({{ask: '{step}'}}, '*')",
                world=webengine.PAGE_WORLD,
            )
            self.wait(lambda: data("got" + step))
            return json.loads(data("got" + step))

        def tab_at(path):
            url = f"chrome-extension://{entry['id']}/{path}"
            return next(
                (t for t in self.window.tabs if t.url().toString() == url), None
            )

        # Its navigation events: this page finished loading.
        self.wait(lambda: ask("nav").get("completed") == self.url)
        self.assertEqual(
            ask("nav")["completedTab"], bridges.tab_id(self.name, entry["id"], tab)
        )
        # Opened in the background: the current tab stays.
        self.assertEqual(ask("open"), "opened")
        self.wait(lambda: tab_at("page.html"))
        self.assertIs(self.window.tabs[self.window.current_tab_index], tab)
        self.assertEqual(ask("options"), "options")
        self.wait(lambda: tab_at("opt.html"))
        self.assertTrue(ask("bad").startswith("refused: Steed opens only"))
        # Its errors are kept for Manage Extensions.
        self.assertEqual(ask("fail"), "thrown")
        self.wait(
            lambda: any(
                "boom from the background" in e["message"]
                for e in bridges.recent_errors(self.name, entry["id"])
            )
        )
        from browser.extensions.extensions_dialog import ExtensionsDialog

        dialog = ExtensionsDialog(self.window)
        try:
            self.assertTrue(dialog.buttons["Options"].isEnabled())
            self.assertTrue(dialog.buttons["Errors…"].text().startswith("Errors ("))
        finally:
            dialog.deleteLater()
        # And it can close the tab it runs in.
        webengine.run_script(
            tab.page(),
            "window.postMessage({ask: 'close'}, '*')",
            world=webengine.PAGE_WORLD,
        )
        self.wait(lambda: tab not in self.window.tabs)


if __name__ == "__main__":
    unittest.main()
