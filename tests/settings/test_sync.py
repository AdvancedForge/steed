"""Sync through a shared folder: two computers, deletions, conflicts, passwords."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import nacl.pwhash
import nacl.utils
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import application, keep_directory
from surfaces.html_menus_support import HtmlMenuFixture

from browser.bookmarks.reading_list import ReadingList
from browser.passwords import password_vault as pv
from browser.settings import sync

FAST = (
    nacl.pwhash.argon2id.OPSLIMIT_INTERACTIVE,
    nacl.pwhash.argon2id.MEMLIMIT_INTERACTIVE,
)


class Memory:
    """A collection held in a dict, standing in for a profile's bookmarks."""

    def __init__(self, **found):
        self.found = dict(found)
        self.collection = sync.Collection(
            lambda: dict(self.found), self.write, lambda data: data
        )

    def write(self, found):
        self.found = dict(found)


class Computer:
    def __init__(self, folder, device, **found):
        self.folder, self.device = folder, device
        self.items = Memory(**found)

    def sync(self, now):
        return sync.sync_folder(
            self.folder,
            self.device,
            self.device,
            {"profiles": {"global": {"bookmarks": self.items.collection}}},
            now=now,
        )


class FakeKeys:
    def __init__(self):
        self.value = nacl.utils.random(32)

    def key(self, create=True):
        return self.value


class MergeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_additions_changes_and_deletions_reach_the_other_computer(self):
        a = Computer(self.folder, "a" * 32, x="one")
        b = Computer(self.folder, "b" * 32, y="two")
        a.sync(100)
        result = b.sync(101)
        self.assertEqual(b.items.found, {"x": "one", "y": "two"})
        self.assertEqual(result["devices"], ["a" * 32])
        a.sync(102)
        self.assertEqual(a.items.found, {"x": "one", "y": "two"})
        b.items.found.pop("x")
        b.items.found["y"] = "changed"
        b.sync(200)
        a.sync(201)
        self.assertEqual(a.items.found, {"y": "changed"})
        # Re-adding after a deletion wins over the old marker.
        a.items.found["x"] = "back"
        a.sync(300)
        b.sync(301)
        self.assertEqual(b.items.found, {"x": "back", "y": "changed"})

    def test_the_newest_change_wins_a_conflict(self):
        a = Computer(self.folder, "a" * 32, x="one")
        b = Computer(self.folder, "b" * 32)
        a.sync(100)
        b.sync(101)
        a.items.found["x"] = "from a"
        b.items.found["x"] = "from b"
        a.sync(200)
        b.sync(250)
        a.sync(260)
        self.assertEqual(a.items.found, {"x": "from b"})
        self.assertEqual(b.items.found, {"x": "from b"})

    def test_a_first_sync_never_overwrites_newer_changes(self):
        a = Computer(self.folder, "a" * 32, x="new", gone="kept elsewhere")
        a.sync(100)
        a.items.found.pop("gone")
        a.sync(150)
        # A computer joining later with old copies of both items: the newer
        # change wins, and an item it has that another deleted is kept and
        # said (as Chrome's and Firefox's first sync keep your bookmarks).
        c = Computer(self.folder, "c" * 32, x="old", gone="kept elsewhere", z="mine")
        result = c.sync(500)
        self.assertEqual(
            c.items.found, {"x": "new", "gone": "kept elsewhere", "z": "mine"}
        )
        (conflict,) = result["conflicts"]
        self.assertIn("deleted on", conflict["text"])
        a.sync(501)
        self.assertEqual(
            a.items.found, {"x": "new", "gone": "kept elsewhere", "z": "mine"}
        )

    def test_a_deletion_never_silently_beats_a_change_it_did_not_see(self):
        a = Computer(self.folder, "a" * 32, x={"title": "Trip"}, y={"title": "Y"})
        b = Computer(self.folder, "b" * 32)
        a.sync(100)
        b.sync(101)
        # a renames x while b deletes it, neither having seen the other.
        a.items.found["x"] = {"title": "Trip 2027"}
        b.items.found.pop("x")
        a.sync(200)
        result = b.sync(250)
        self.assertEqual(b.items.found["x"], {"title": "Trip 2027"})
        (conflict,) = result["conflicts"]
        self.assertIn("“Trip 2027” was deleted here but changed on a", conflict["text"])
        self.assertEqual(result["removed"], [])
        a.sync(260)
        self.assertEqual(a.items.found["x"], {"title": "Trip 2027"})
        # The other way: b deleted it first, a changed it later.
        b.items.found.pop("y")
        b.sync(300)
        a.items.found["y"] = {"title": "Y changed"}
        result = a.sync(350)
        self.assertEqual(a.items.found["y"], {"title": "Y changed"})
        text = result["conflicts"][0]["text"]
        self.assertIn("“Y changed” was deleted on b", text)
        self.assertIn("but changed here: kept", text)
        b.sync(360)
        self.assertEqual(b.items.found["y"], {"title": "Y changed"})
        # A deletion after seeing the item: it goes, and is said.
        b.items.found.pop("y")
        b.sync(400)
        result = a.sync(450)
        self.assertNotIn("y", a.items.found)
        self.assertEqual(result["conflicts"], [])
        (gone,) = result["removed"]
        self.assertEqual((gone["item"], gone["by"]), ("Y changed", "b" * 32))

    def test_two_changes_to_one_item_are_a_conflict_kept_by_time(self):
        a = Computer(self.folder, "a" * 32, x={"title": "One"})
        b = Computer(self.folder, "b" * 32)
        a.sync(100)
        b.sync(101)
        a.items.found["x"] = {"title": "From a"}
        a.sync(200)
        # a changing it again, unseen by b, is no conflict for a.
        a.items.found["x"] = {"title": "From a again"}
        self.assertEqual(a.sync(210)["conflicts"], [])
        b.items.found["x"] = {"title": "From b"}
        result = b.sync(250)
        self.assertEqual(b.items.found["x"], {"title": "From b"})
        (conflict,) = result["conflicts"]
        self.assertIn("changed here and on a", conflict["text"])
        self.assertIn("kept this computer's", conflict["text"])

    def test_unchanged_sync_does_not_rewrite_and_old_markers_go(self):
        a = Computer(self.folder, "a" * 32, x="one")
        a.sync(100)
        path = self.folder / "steed-sync" / f"device-{'a' * 32}.json"
        before = path.read_text()
        a.sync(200)
        self.assertEqual(path.read_text(), before)
        a.items.found.clear()
        a.sync(300)
        records = json.loads(path.read_text())["profiles"]["global"]["bookmarks"]
        self.assertEqual(records["x"], {"m": 300, "d": None})
        a.sync(300 + sync.TOMBSTONE_SECONDS + 1)
        records = json.loads(path.read_text())["profiles"]["global"]["bookmarks"]
        self.assertEqual(records, {})

    def test_damaged_or_foreign_files_and_a_missing_folder(self):
        a = Computer(self.folder, "a" * 32, x="one")
        (self.folder / "steed-sync").mkdir()
        (self.folder / "steed-sync" / "device-bad.json").write_text("{nope")
        (self.folder / "steed-sync" / "device-odd.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "device": "odd",
                    "profiles": {"global": {"bookmarks": {"x": "not a record"}}},
                }
            )
        )
        a.sync(100)
        self.assertEqual(a.items.found, {"x": "one"})
        with self.assertRaises(OSError):
            Computer(self.folder / "unplugged", "a" * 32).sync(100)


class PasswordTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.folder = self.root / "shared"
        self.folder.mkdir()

    def vault(self, name):
        vault = pv.PasswordVault(self.root / name / "passwords.vault", FakeKeys())
        vault.unlock()
        return vault

    def run_sync(self, device, vault, key, now):
        return sync.sync_folder(
            self.folder,
            device,
            device,
            {"profiles": {"global": {}}, "vaults": {"global": vault}},
            key=key,
            now=now,
        )

    def test_logins_travel_sealed_and_only_with_the_passphrase(self):
        key = sync.passphrase_key(self.folder, "correct horse", *FAST)
        with self.assertRaises(pv.VaultError):
            sync.passphrase_key(self.folder, "wrong horse!", *FAST)
        self.assertEqual(sync.passphrase_key(self.folder, "correct horse"), key)
        with self.assertRaises(pv.VaultError):
            sync.passphrase_key(self.folder, "short")
        a, b = self.vault("a"), self.vault("b")
        a.save("https://example.com/login", "ana", "s3cret-synthetic")
        b.save("https://other.example", "bo", "other-synthetic")
        self.run_sync("a" * 32, a, key, 100)
        self.run_sync("b" * 32, b, key, 101)
        self.run_sync("a" * 32, a, key, 102)
        for vault in (a, b):
            found = {(x.origin, x.username, x.password) for x in vault.logins()}
            self.assertEqual(
                found,
                {
                    ("https://example.com", "ana", "s3cret-synthetic"),
                    ("https://other.example", "bo", "other-synthetic"),
                },
            )
        for path in (self.folder / "steed-sync").iterdir():
            text = path.read_text()
            self.assertNotIn("synthetic", text)
            self.assertNotIn("example.com", text)
        # Ids stay local; deleting reaches the other computer.
        a.delete(next(x.id for x in a.logins() if x.username == "bo"))
        self.run_sync("a" * 32, a, key, 200)
        self.run_sync("b" * 32, b, key, 201)
        self.assertEqual([x.username for x in b.logins()], ["ana"])
        # A locked vault keeps its sealed section until it can be opened.
        b.lock()
        own = self.folder / "steed-sync" / f"device-{'b' * 32}.json"
        sealed = json.loads(own.read_text())["profiles"]["global"]["passwords"]
        self.run_sync("b" * 32, b, key, 300)
        self.assertEqual(
            json.loads(own.read_text())["profiles"]["global"]["passwords"], sealed
        )
        # Without the key, nothing is read or written.
        c = self.vault("c")
        self.run_sync("c" * 32, c, nacl.utils.random(32), 400)
        self.assertEqual(c.logins(), [])


class PasskeySyncTests(PasswordTests):
    def test_passkeys_travel_sealed_and_keep_their_local_use(self):
        from browser.passwords import passkeys

        key = sync.passphrase_key(self.folder, "correct horse", *FAST)
        a, b = self.vault("a"), self.vault("b")
        record, _ = passkeys.register(
            {"challenge": "AQ", "user": {"id": "AQ", "name": "ana-synthetic"}},
            "https://example.com",
            "example.com",
        )
        a.save_passkey(record)
        a.touch_passkey(record["id"])
        self.run_sync("a" * 32, a, key, 100)
        self.run_sync("b" * 32, b, key, 101)
        (copied,) = b.passkeys()
        self.assertEqual(copied["key"], record["key"])
        self.assertEqual(copied["user_name"], "ana-synthetic")
        self.assertEqual(copied["last_used"], 0.0)  # Used on a, not here.
        for path in (self.folder / "steed-sync").iterdir():
            text = path.read_text()
            self.assertNotIn(record["key"], text)
            self.assertNotIn("ana-synthetic", text)
        # Using it here changes nothing to sync; deleting it does.
        own = self.folder / "steed-sync" / f"device-{'b' * 32}.json"
        before = own.read_text()
        b.touch_passkey(record["id"])
        self.run_sync("b" * 32, b, key, 200)
        self.assertEqual(own.read_text(), before)
        b.delete_passkey(record["id"])
        self.run_sync("b" * 32, b, key, 300)
        self.run_sync("a" * 32, a, key, 301)
        self.assertEqual(a.passkeys(), [])


class AutofillSyncTests(PasswordTests):
    # A synthetic test number (it passes the Luhn check; no real card).
    CARD = "4111111111111111"

    def test_addresses_and_cards_travel_sealed_and_keep_local_use(self):
        key = sync.passphrase_key(self.folder, "correct horse", *FAST)
        a, b = self.vault("a"), self.vault("b")
        card = a.save_autofill(
            "cards", {"number": self.CARD, "nickname": "Synthetic travel"}
        )
        a.touch_autofill("cards", card["id"])
        b.save_autofill(
            "addresses",
            {"name": "Bo Synthetic", "street": "9 Mock Way", "postal": "MK1 1MK"},
        )
        self.run_sync("a" * 32, a, key, 100)
        self.run_sync("b" * 32, b, key, 101)
        self.run_sync("a" * 32, a, key, 102)
        for vault in (a, b):
            self.assertEqual(vault.autofill("cards")[0]["number"], self.CARD)
            self.assertEqual(vault.autofill("addresses")[0]["street"], "9 Mock Way")
        self.assertEqual(b.autofill("cards")[0]["last_used"], 0.0)  # Used on a.
        for path in (self.folder / "steed-sync").iterdir():
            text = path.read_text()
            for secret in (self.CARD, "Mock Way", "Synthetic travel"):
                self.assertNotIn(secret, text)
        # A change on one computer reaches the other; so does deleting.
        a.save_autofill("cards", {"number": self.CARD, "nickname": "Renamed"})
        self.run_sync("a" * 32, a, key, 200)
        self.run_sync("b" * 32, b, key, 201)
        self.assertEqual(b.autofill("cards")[0]["nickname"], "Renamed")
        b.delete_autofill("addresses", b.autofill("addresses")[0]["id"])
        self.run_sync("b" * 32, b, key, 300)
        self.run_sync("a" * 32, a, key, 301)
        self.assertEqual(a.autofill("addresses"), [])


class HistoryTests(unittest.TestCase):
    """History travels sealed with the sync passphrase's key, as passwords
    do, and merges by when things happened: the latest visit anywhere
    counts, and a deletion made after a page's last visit reaches the
    others."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.folder = self.root / "shared"
        self.folder.mkdir()
        self.key = sync.passphrase_key(self.folder, "correct horse", *FAST)
        self.histories = []

    def tearDown(self):
        for history in self.histories:
            history.close()

    def history(self, name, *visits):
        """A computer's history: (address, title, time) visits, newest last."""
        from browser.history.browsing_history import BrowsingHistory

        path = self.root / name / "history.json"
        path.parent.mkdir()
        path.write_text(
            json.dumps(
                [
                    {"url": url, "title": title, "time": when, "visits": 1}
                    for url, title, when in reversed(visits)
                ]
            )
        )
        history = BrowsingHistory(path)
        self.histories.append(history)
        return history

    def run_sync(self, device, history, now, key="key", days=30):
        return sync.sync_folder(
            self.folder,
            device,
            device,
            {"profiles": {"global": {}}, "history": {"global": history}},
            key=self.key if key == "key" else key,
            now=now,
            history_days=days,
        )

    @staticmethod
    def pages(history):
        return {e.url: (e.title, e.time) for e in history.entries()}

    def test_history_travels_sealed_and_merges_by_when_it_happened(self):
        day = 24 * 3600
        start = 100 * day
        a = self.history(
            "a",
            ("https://x.example/", "X on a", start + 10),
            ("https://y.example/", "Y", start + 20),
        )
        b = self.history(
            "b",
            ("https://z.example/", "Z", start + 15),
            ("https://x.example/", "X on b", start + 30),
        )
        self.run_sync("a" * 32, a, start + 100)
        self.run_sync("b" * 32, b, start + 101)
        self.run_sync("a" * 32, a, start + 102)
        expected = {
            "https://x.example/": ("X on b", start + 30),  # The latest visit.
            "https://y.example/": ("Y", start + 20),
            "https://z.example/": ("Z", start + 15),
        }
        self.assertEqual(self.pages(a), expected)
        self.assertEqual(self.pages(b), expected)
        # The folder holds nothing readable.
        for path in (self.folder / "steed-sync").iterdir():
            self.assertNotIn("example", path.read_text())
        # Deleted on a after its last visit: it goes from b too.
        a.remove("https://y.example/")
        self.run_sync("a" * 32, a, start + 200)
        self.run_sync("b" * 32, b, start + 201)
        self.assertNotIn("https://y.example/", self.pages(b))
        # Deleted on a, but visited on b since: it stays, and comes back.
        a.remove("https://z.example/")
        self.run_sync("a" * 32, a, start + 300)
        b.merge_synced({"https://z.example/": (start + 350, "Z again")})
        self.run_sync("b" * 32, b, start + 400)
        self.run_sync("a" * 32, a, start + 401)
        self.assertEqual(self.pages(a)["https://z.example/"], ("Z again", start + 350))
        self.assertEqual(self.pages(b)["https://z.example/"], ("Z again", start + 350))
        # Cleared on b: every page goes from a (none was visited since).
        b.clear()
        self.run_sync("b" * 32, b, start + 500)
        self.run_sync("a" * 32, a, start + 501)
        self.assertEqual(self.pages(a), {})

    def test_a_deletion_counts_from_when_you_made_it(self):
        # Dated at the next sync, a deletion made while this computer couldn't
        # sync beat a visit made elsewhere before that sync, and the page
        # went from there too.
        day = 24 * 3600
        start = 100 * day
        a = self.history("a", ("https://x.example/", "X", start + 10))
        b = self.history("b")
        self.run_sync("a" * 32, a, start + 100)
        self.run_sync("b" * 32, b, start + 101)
        self.assertIn("https://x.example/", self.pages(b))
        # Deleted on a, then visited again on b, then a syncs.
        a.remove("https://x.example/")
        b.merge_synced({"https://x.example/": (start + 300, "X again")})
        self.run_sync("b" * 32, b, start + 301)
        result = sync.sync_folder(
            self.folder,
            "a" * 32,
            "a" * 32,
            {
                "profiles": {"global": {}},
                "history": {"global": a},
                "history_deleted": {"global": {"https://x.example/": start + 200}.get},
            },
            key=self.key,
            now=start + 400,
        )
        self.run_sync("b" * 32, b, start + 401)
        # The visit on b came after the deletion: it stays, and comes back.
        for history in (a, b):
            self.assertEqual(
                self.pages(history).get("https://x.example/"),
                ("X again", start + 300),
            )
        # Merged, so the service can let go of its note of the deletion.
        self.assertEqual(result["history_synced"], ["global"])
        # Deleted on a after that visit: it goes from b too.
        a.remove("https://x.example/")
        sync.sync_folder(
            self.folder,
            "a" * 32,
            "a" * 32,
            {
                "profiles": {"global": {}},
                "history": {"global": a},
                "history_deleted": {"global": {"https://x.example/": start + 500}.get},
            },
            key=self.key,
            now=start + 600,
        )
        self.run_sync("b" * 32, b, start + 601)
        self.assertNotIn("https://x.example/", self.pages(b))

    def test_only_recent_pages_travel_and_growing_old_deletes_nothing(self):
        day = 24 * 3600
        now = 400 * day
        a = self.history(
            "a",
            ("https://old.example/", "Old", now - 40 * day),
            ("https://new.example/", "New", now - day),
        )
        b = self.history("b", ("https://there.example/", "There", now - 2 * day))
        self.run_sync("a" * 32, a, now)
        self.run_sync("b" * 32, b, now + 1)
        self.assertEqual(
            set(self.pages(b)), {"https://new.example/", "https://there.example/"}
        )
        # Weeks later "new" is too old to send: b keeps it all the same.
        later = now + 35 * day
        self.run_sync("a" * 32, a, later)
        self.run_sync("b" * 32, b, later + 1)
        self.assertIn("https://new.example/", self.pages(b))
        self.assertIn("https://old.example/", self.pages(a))
        # A longer reach (sync_history_days) sends older pages too.
        self.run_sync("a" * 32, a, later + 2, days=90)
        self.run_sync("b" * 32, b, later + 3, days=90)
        self.assertIn("https://old.example/", self.pages(b))

    def test_without_the_passphrase_nothing_is_read_or_written(self):
        a = self.history("a", ("https://x.example/", "X", 1000.0))
        b = self.history("b")
        self.run_sync("a" * 32, a, 2000, key=None)
        own = self.folder / "steed-sync" / f"device-{'a' * 32}.json"
        self.assertNotIn("history", json.loads(own.read_text())["profiles"]["global"])
        self.run_sync("a" * 32, a, 2001)
        sealed = json.loads(own.read_text())["profiles"]["global"]["history"]
        # A key that isn't the folder's opens nothing.
        self.run_sync("b" * 32, b, 2002, key=nacl.utils.random(32))
        self.assertEqual(self.pages(b), {})
        # Without the key again, what a sent is kept as it was.
        self.run_sync("a" * 32, a, 2003, key=None)
        self.assertEqual(
            json.loads(own.read_text())["profiles"]["global"]["history"], sealed
        )


class DeletionNotesTests(unittest.TestCase):
    """What history sync keeps of a deletion until it carries it: when, and a
    keyed hash of the address, never the address."""

    def test_notes_hold_no_address_and_each_install_hashes_its_own_way(self):
        url = "https://private.example/page?q=secret"
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            notes = [
                sync.DeletionNotes(Path(folder) / sync.DELETIONS_FILE)
                for folder in (one, two)
            ]
            for each in notes:
                each.note("global", [url], 1000.0)
                written = each.path.read_bytes()
                for said in (url, "private.example", "secret"):
                    self.assertNotIn(said.encode(), written)
            keys = [list(each.read()[1]["global"]) for each in notes]
            self.assertNotEqual(keys[0], keys[1])
            # Found again by the address sync sent, and only by it.
            salt, found = notes[0].read()
            find = sync.DeletionNotes.lookups(salt, found)["global"]
            self.assertEqual(find(url), 1000.0)
            self.assertIsNone(find("https://private.example/other"))
            # Carried by a sync, the note goes, and the file with it.
            notes[0].forget(found, ["global"], {"global"})
            self.assertFalse(notes[0].path.exists())
            notes[1].drop()
            self.assertFalse(notes[1].path.exists())


class SyncDialogPageTests(unittest.TestCase):
    """The Sync dialog as Steed shows it (its HTML page), at the size of the
    walk's screen."""

    setUpClass = classmethod(HtmlMenuFixture.setUpClass.__func__)
    tearDownClass = classmethod(HtmlMenuFixture.tearDownClass.__func__)
    setUp = HtmlMenuFixture.setUp
    tearDown = HtmlMenuFixture.tearDown
    wait_for = HtmlMenuFixture.wait_for
    value = HtmlMenuFixture.value
    window = HtmlMenuFixture.window
    ready = HtmlMenuFixture.ready
    present = HtmlMenuFixture.present
    control = HtmlMenuFixture.control
    click = HtmlMenuFixture.click

    def test_ticking_history_shows_what_it_waits_for_without_scrolling(self):
        # Round 19 (walk): the note came below the fold; ticking History
        # showed nothing until you scrolled down to it.
        from browser.settings.sync_dialog import SyncDialog

        window = self.window()
        window.resize(1280, 800)
        service = window.profile_manager.registry.sync
        service.key = sync.SyncKey(keyring=False)
        dialog = SyncDialog(service, window)
        host = self.present(dialog, window)
        self.click(host, dialog.kinds["history"])
        note = (
            "[...document.querySelectorAll('body *')].find(e => !e.children.length"
            " && e.textContent.trim().startsWith('History syncs once'))"
        )
        self.wait_for(
            lambda: self.value(host, f"!!({note}) && !!({note}).offsetParent")
        )
        self.assertEqual(self.value(host, "window.scrollY"), 0)
        self.assertLessEqual(
            self.value(host, f"({note}).getBoundingClientRect().bottom"),
            self.value(host, "window.innerHeight"),
        )
        dialog.reject()


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        root = Path(self.directory.name)
        self.folder = root / "shared"
        self.folder.mkdir()
        self.home = patch("pathlib.Path.home", return_value=root)
        self.home.start()
        from browser.window.browser_window import BrowserWindow

        self.window = BrowserWindow()
        self.registry = self.window.profile_manager.registry
        self.service = self.registry.sync
        self.service.key = sync.SyncKey(keyring=False)

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def test_a_profile_syncs_with_another_computer_through_the_dialog(self):
        from browser.settings.sync_dialog import SyncDialog
        from browser.tabs.tab_manager import TabGroup

        name = self.window.profile_manager.current_profile_name
        pages = self.registry.start_pages
        pages.add_bookmark(name, "https://here.example/", "Here")
        directory = self.window.tab_manager.profile_dir
        ReadingList(directory).add("https://read.example/", "Read me")
        self.window.tab_manager.save_closed_group(
            TabGroup("g" * 32, "Trip"), [{"url": "https://trip.example/", "title": "T"}]
        )
        self.registry.config.set(
            "search_keywords", {"mdn": ["MDN", "https://developer.mozilla.org/?q={q}"]}
        )
        dialog = SyncDialog(self.service, self.window)
        try:
            self.assertFalse(dialog.now.isEnabled())
            dialog.set_folder(str(self.folder))
            self.assertIn("Synced", dialog.status.text())
            self.assertTrue(dialog.now.isEnabled())
            # Another computer adds a bookmark and a keyword and drops the group.
            other = Memory()
            groups = Memory()
            keywords = Memory()
            sync.sync_folder(
                self.folder,
                "f" * 32,
                "laptop",
                {
                    "global": {"search_keywords": keywords.collection},
                    "profiles": {
                        name: {
                            "bookmarks": other.collection,
                            "saved_groups": groups.collection,
                        }
                    },
                },
                now=time.time() + 5,
            )
            self.assertIn("https://here.example/", other.found)
            self.assertIn("mdn", keywords.found)
            self.assertIn("g" * 32, groups.found)
            other.found["https://there.example/"] = {
                "url": "https://there.example/",
                "title": "There",
                "folder": "",
            }
            groups.found.clear()
            keywords.found["wiki"] = ["Wiki", "https://wiki.example/?q={q}"]
            sync.sync_folder(
                self.folder,
                "f" * 32,
                "laptop",
                {
                    "global": {"search_keywords": keywords.collection},
                    "profiles": {
                        name: {
                            "bookmarks": other.collection,
                            "saved_groups": groups.collection,
                        }
                    },
                },
                now=time.time() + 10,
            )
            dialog.sync_now()
            self.assertIn("laptop", dialog.status.text())
            urls = {b["url"] for b in pages.state(name)["bookmarks"]}
            self.assertEqual(urls, {"https://here.example/", "https://there.example/"})
            self.assertEqual(self.window.tab_manager.saved_groups(), [])
            self.assertIn("wiki", self.registry.config.get("search_keywords"))
            self.assertEqual(
                [e["url"] for e in ReadingList(directory).entries()],
                ["https://read.example/"],
            )
            dialog.passphrase.setText("short")
            dialog.sync_passwords()
            self.assertIn("8 characters", dialog.status.text())
            dialog.set_folder("")
            self.assertIsNone(self.service.folder)
            self.assertFalse(self.service.timer.isActive())
        finally:
            dialog.deleteLater()

    def test_history_syncs_sealed_once_ticked_and_given_the_passphrase(self):
        from browser.history.browsing_history import BrowsingHistory
        from browser.settings.sync_dialog import SyncDialog

        name = self.window.profile_manager.current_profile_name
        history = self.registry.get_history(name)
        history.record("https://here.example/", "Here")
        key = sync.passphrase_key(self.folder, "correct horse", *FAST)
        dialog = SyncDialog(self.service, self.window)
        try:
            dialog.set_folder(str(self.folder))
            self.assertTrue(dialog.seal_history.isHidden())
            self.assertFalse(dialog.history_days.isEnabled())
            # Off until ticked; ticked, it waits for the passphrase.
            dialog.kinds["history"].setChecked(True)
            self.assertFalse(dialog.history_wait.isHidden())
            self.assertEqual(
                dialog.history_wait.text(),
                "History syncs once you give the sync passphrase below: it is "
                "sealed with it, as passwords are.",
            )
            self.assertFalse(dialog.seal_history.isHidden())
            self.assertTrue(dialog.history_days.isEnabled())
            dialog.passphrase.setText("correct horse")
            dialog.history_passphrase()
            # Passwords stay as they were; history goes sealed.
            self.assertFalse(self.registry.config.get("sync_passwords", False))
            self.assertTrue(dialog.seal_history.isHidden())
            self.assertTrue(dialog.history_wait.isHidden())
            own = self.folder / "steed-sync" / f"device-{self.service.device()}.json"
            self.assertIsInstance(
                json.loads(own.read_text())["profiles"][name]["history"], str
            )
            self.assertNotIn("here.example", own.read_text())
            # Another computer's visit arrives, and this one's reaches it.
            other = BrowsingHistory(None)
            self.addCleanup(other.close)
            other.merge_synced({"https://there.example/": (time.time() - 60, "There")})
            sync.sync_folder(
                self.folder,
                "f" * 32,
                "laptop",
                {"profiles": {name: {}}, "history": {name: other}},
                key=key,
            )
            self.assertIn("https://here.example/", [e.url for e in other.entries()])
            dialog.sync_now()
            self.assertIn("https://there.example/", [e.url for e in history.entries()])
            # How far back: a choice of its own, kept in the settings.
            dialog.history_days.setCurrentIndex(dialog.history_days.findData(90))
            self.assertEqual(self.registry.config.get("sync_history_days"), 90)
            # Unticked with passwords off: the key goes from this computer.
            dialog.kinds["history"].setChecked(False)
            self.assertIsNone(self.service.key.get())
        finally:
            dialog.deleteLater()

    def test_a_history_deletion_is_noted_when_you_delete_while_history_syncs(self):
        from browser.history.browsing_history import BrowsingHistory

        name = self.window.profile_manager.current_profile_name
        history = self.registry.get_history(name)
        url = "https://here.example/"
        noted = self.registry.config.config_dir / sync.DELETIONS_FILE
        # Not syncing history: nothing is kept of what you delete.
        history.record(url, "Here")
        history.remove(url)
        self.assertFalse(noted.exists())
        key = sync.passphrase_key(self.folder, "correct horse", *FAST)
        self.service.key.store(key)
        self.service.set_folder(self.folder)
        self.service.set_kinds([*sync.DEFAULT_KINDS, "history"])
        now = time.time()
        history.merge_synced({url: (now - 200, "Here")})
        self.service.run()
        # Deleted here 100 s ago...
        self.service.settle.stop()
        with patch("time.time", return_value=now - 100):
            history.remove(url)
        # ...noted with its time, but not what it was: no address, no site...
        written = noted.read_bytes()
        for said in (url, "here.example"):
            self.assertNotIn(said.encode(), written)
        self.assertEqual(
            list(json.loads(written)["profiles"][name].values()), [now - 100]
        )
        # ...and the folder in reach, a sync comes soon to carry it...
        self.assertTrue(self.service.settle.isActive())
        # ...visited again on another computer since...
        other = BrowsingHistory(None)
        self.addCleanup(other.close)
        other.merge_synced({url: (now - 50, "Here again")})
        sync.sync_folder(
            self.folder,
            "f" * 32,
            "laptop",
            {"profiles": {name: {}}, "history": {name: other}},
            key=key,
            now=now - 40,
        )
        # ...so the visit, made after the deletion, comes back here.
        self.service.run()
        self.assertEqual(
            [(e.url, e.title) for e in history.entries()], [(url, "Here again")]
        )
        # Carried by the sync, the note goes.
        self.assertFalse(noted.exists())
        # Unticked, or without a folder, nothing is kept any more.
        history.remove(url)
        self.assertTrue(noted.exists())
        self.service.set_kinds(sync.DEFAULT_KINDS)
        self.assertFalse(noted.exists())
        history.record(url, "Here")
        history.remove(url)
        self.assertFalse(noted.exists())
        self.service.set_kinds([*sync.DEFAULT_KINDS, "history"])
        history.record(url, "Here")
        history.remove(url)
        self.assertTrue(noted.exists())
        self.service.set_folder("")
        self.assertFalse(noted.exists())

    def test_the_history_note_shows_under_its_switch(self):
        # Round 19 (walk): the note said "below" under the passphrase field,
        # and then, moved, it sat below the fold: ticking History showed
        # nothing until you scrolled. It goes right under History's switch,
        # pointing to the folder above and the passphrase below.
        from browser.settings.sync_dialog import SyncDialog

        dialog = SyncDialog(self.service, self.window)
        try:
            layout = dialog.layout()

            def place(widget):
                for index in range(layout.count()):
                    item = layout.itemAt(index)
                    if item.widget() is widget or (
                        item.layout() is not None and item.layout().indexOf(widget) >= 0
                    ):
                        return index
                return -1

            switch = place(dialog.kinds["history"])
            self.assertEqual(place(dialog.history_wait), switch + 1)
            self.assertLess(place(dialog.folder), switch)
            self.assertGreater(place(dialog.passphrase), switch)
            self.assertTrue(dialog.history_wait.isHidden())
            dialog.kinds["history"].setChecked(True)
            self.assertFalse(dialog.history_wait.isHidden())
            self.assertFalse(dialog.passphrase.isEnabled())
            self.assertEqual(
                dialog.history_wait.text(),
                "History syncs once you choose a sync folder above and give the "
                "sync passphrase below: it is sealed with it, as passwords are.",
            )
            dialog.kinds["history"].setChecked(False)
            self.assertTrue(dialog.history_wait.isHidden())
        finally:
            dialog.deleteLater()

    def test_only_what_you_tick_syncs(self):
        from browser.settings.sync_dialog import SyncDialog

        name = self.window.profile_manager.current_profile_name
        pages = self.registry.start_pages
        pages.add_bookmark(name, "https://here.example/", "Here")
        self.registry.config.set(
            "search_keywords", {"mdn": ["MDN", "https://developer.mozilla.org/?q={q}"]}
        )
        there = {"url": "https://there.example/", "title": "There", "folder": ""}
        laptop = Memory(**{"https://there.example/": there})

        def other_computer(now):
            sync.sync_folder(
                self.folder,
                "f" * 32,
                "laptop",
                {"profiles": {name: {"bookmarks": laptop.collection}}},
                now=now,
            )

        dialog = SyncDialog(self.service, self.window)
        try:
            self.assertEqual(
                {k for k, box in dialog.kinds.items() if box.isChecked()},
                set(sync.DEFAULT_KINDS),
            )
            dialog.kinds["bookmarks"].setChecked(False)
            self.assertNotIn("bookmarks", self.registry.config.get("sync_kinds"))
            other_computer(time.time() - 5)
            dialog.set_folder(str(self.folder))
            own = json.loads(
                (
                    self.folder / "steed-sync" / f"device-{self.service.device()}.json"
                ).read_text()
            )
            self.assertNotIn("bookmarks", own["profiles"][name])
            self.assertIn("mdn", own["global"]["search_keywords"])
            urls = {b["url"] for b in pages.state(name)["bookmarks"]}
            self.assertEqual(urls, {"https://here.example/"})
            other_computer(time.time())
            self.assertNotIn("https://here.example/", laptop.found)
            # Ticked again: both ways.
            dialog.kinds["bookmarks"].setChecked(True)
            dialog.sync_now()
            urls = {b["url"] for b in pages.state(name)["bookmarks"]}
            self.assertEqual(urls, {"https://here.example/", "https://there.example/"})
            other_computer(time.time() + 5)
            self.assertIn("https://here.example/", laptop.found)
        finally:
            dialog.deleteLater()

    def test_settings_and_style_sync_once_ticked(self):
        name = self.window.profile_manager.current_profile_name
        config = self.registry.config
        styles = self.registry.page_style
        config.set("sync_kinds", [*sync.DEFAULT_KINDS, "settings", "style"])
        config.set("home_page", "https://home.example/")
        config.set("download_dir", str(self.folder))  # This computer's own.
        styles.save(name, dict(styles.get(name), accent="#aa3300"))
        self.service.set_folder(self.folder)
        self.service.run()
        settings, style = Memory(), Memory()

        def laptop(now):
            sync.sync_folder(
                self.folder,
                "f" * 32,
                "laptop",
                {
                    "global": {"settings": settings.collection},
                    "profiles": {name: {"style": style.collection}},
                },
                now=now,
            )

        laptop(time.time() + 5)
        self.assertEqual(settings.found["home_page"], "https://home.example/")
        self.assertNotIn("download_dir", settings.found)
        self.assertNotIn("tab_freeze_minutes", settings.found)  # Memory: its own.
        self.assertNotIn("sync_folder", settings.found)
        self.assertEqual(style.found["accent"], "#aa3300")
        previews = settings.found["tab_previews"]
        settings.found["tab_previews"] = not previews
        settings.found["reader_font_size"] = 10_000  # Not a value Steed takes.
        style.found["css"] = "body { letter-spacing: 1px; }"
        laptop(time.time() + 10)
        self.service.run()
        self.assertIs(config.get("tab_previews"), not previews)
        self.assertNotEqual(config.get("reader_font_size"), 10_000)
        self.assertEqual(styles.get(name)["css"], "body { letter-spacing: 1px; }")
        self.assertEqual(styles.get(name)["accent"], "#aa3300")
        self.assertEqual(config.get("download_dir"), str(self.folder))

    def test_tabs_from_other_devices(self):
        from PyQt6.QtWidgets import QMenu

        from browser.settings.synced_tabs import fill_menu

        name = self.window.profile_manager.current_profile_name
        config = self.registry.config
        self.window._new_tab(url="https://open.example/here")
        menu = QMenu()
        fill_menu(self.window, menu)
        self.assertIn("Set up Sync", menu.actions()[0].text())
        self.service.set_folder(self.folder)
        fill_menu(self.window, menu)
        self.assertIn("Tick Open tabs", menu.actions()[0].text())
        config.set("sync_kinds", [*sync.DEFAULT_KINDS, "tabs"])
        tabs = {
            name: [
                [
                    {"url": "https://there.example/a", "title": "A there"},
                    {"url": "steed:newtab", "title": "New tab"},
                    {"url": "file:///home/someone/notes.txt", "title": "notes"},
                ]
            ]
        }
        sync.sync_folder(
            self.folder, "f" * 32, "laptop", {"tabs": tabs}, now=time.time()
        )
        self.service.run()
        own = json.loads(
            (
                self.folder / "steed-sync" / f"device-{self.service.device()}.json"
            ).read_text()
        )
        mine = [t["url"] for w in own["tabs"][name] for t in w]
        self.assertIn("https://open.example/here", mine)
        (laptop,) = self.service.other_tabs(name)
        self.assertEqual(laptop["name"], "laptop")
        self.assertEqual(
            laptop["windows"],
            [[{"url": "https://there.example/a", "title": "A there"}]],
        )
        actions = fill_menu(self.window, menu)
        texts = [a.text() for a in menu.actions()]
        self.assertTrue(texts[0].startswith("laptop · as of "))
        self.assertEqual([a.text() for a in actions], ["A there"])
        before = len(self.window.tabs)
        actions[0].trigger()
        self.assertEqual(len(self.window.tabs), before + 1)
        # Unticked: neither sent nor shown.
        config.set("sync_kinds", list(sync.DEFAULT_KINDS))
        self.service.run()
        own = json.loads(
            (
                self.folder / "steed-sync" / f"device-{self.service.device()}.json"
            ).read_text()
        )
        self.assertNotIn("tabs", own)
        self.assertIsNone(self.service.other_tabs(name))
        menu.deleteLater()

    def test_sync_says_when_and_what_it_settled_and_puts_bookmarks_back(self):
        from browser.settings.sync_dialog import SyncDialog

        name = self.window.profile_manager.current_profile_name
        pages = self.registry.start_pages
        pages.add_bookmark(name, "https://keep.example/", "Keep me", folder="Work")
        dialog = SyncDialog(self.service, self.window)
        try:
            self.assertEqual(dialog.events.count(), 1)  # Nothing yet.
            dialog.set_folder(str(self.folder))
            self.assertIn("Last synced today", self.service.last_synced())
            # The laptop, having synced it, deletes the bookmark.
            laptop = Memory()
            sources = {"profiles": {name: {"bookmarks": laptop.collection}}}
            sync.sync_folder(
                self.folder, "f" * 32, "laptop", sources, now=time.time() + 5
            )
            laptop.found.clear()
            sync.sync_folder(
                self.folder, "f" * 32, "laptop", sources, now=time.time() + 10
            )
            dialog.sync_now()
            self.assertEqual(pages.state(name)["bookmarks"], [])
            self.assertIn("to look at below", dialog.status.text())
            text = dialog.events.item(0).text()
            self.assertIn("“Keep me” was deleted on laptop", text)
            dialog.events.setCurrentRow(0)
            self.assertTrue(dialog.put_back_button.isEnabled())
            dialog.put_back()
            (back,) = pages.state(name)["bookmarks"]
            self.assertEqual(
                (back["url"], back["folder"]), ("https://keep.example/", "Work")
            )
            # Put back here, it reaches the laptop again.
            self.service.run()
            sync.sync_folder(
                self.folder, "f" * 32, "laptop", sources, now=time.time() + 15
            )
            self.assertIn("https://keep.example/", laptop.found)
            # Kept after a restart, until cleared.
            state = json.loads(self.service.state_path.read_text())
            self.assertTrue(state["last"])
            dialog.clear_events()
            self.assertEqual(self.service.state()["events"], [])
        finally:
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()
