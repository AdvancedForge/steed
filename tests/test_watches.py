"""Watches: Steed looks at a page in the background, with the profile's
sign-ins, and tells you when it changes in the way you asked about, asking
your agent (a stand-in here) to judge."""

import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import repo
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.agents.providers import agent_once
from browser.watches import watches
from browser.window.browser_window import BrowserWindow

AGENT = [
    sys.executable,
    str(repo.FIXTURES / "fake_watch_agent.py"),
]


class Shop(BaseHTTPRequestHandler):
    price = "59"
    cookie = None
    broken = False
    signed_out = None  # "redirect" or "form" while the session has expired

    def do_GET(self):
        Shop.cookie = self.headers.get("Cookie")
        if Shop.signed_out == "redirect" and self.path == "/kettle":
            self.send_response(302)
            self.send_header("Location", "/account/login?next=/kettle")
            self.end_headers()
            return
        if Shop.signed_out == "form" or self.path.startswith("/account/login"):
            body = b"<title>Sign in</title><form><input name=u><input type=password></form>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if Shop.broken:
            self.send_response(500)
            self.end_headers()
            return
        body = (
            "<title>Kettle</title><h1>Kettle</h1>"
            f"<p id=price>Price: ${Shop.price}</p>"
            f"<p id=time>Updated {time.monotonic()}</p>"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class PartsTests(unittest.TestCase):
    def test_what_changed_and_what_the_agent_said(self):
        self.assertEqual(
            watches.change_summary("Price: $59 today", "Price: $44 today"),
            "“$59” is now “$44”.",
        )
        self.assertEqual(watches.change_summary("a", "a b"), "New: “b”.")
        self.assertEqual(
            watches.verdict_of("hmm\n**NOTIFY: Back in stock.**"), "Back in stock."
        )
        self.assertEqual(watches.verdict_of("QUIET"), "")
        self.assertIsNone(watches.verdict_of("I am not sure"))
        # Quiet, but saying what it found: the price before and now.
        reply = "**QUIET: The price went from $59 to $55.**"
        self.assertEqual(watches.verdict_of(reply), "")
        self.assertEqual(watches.quiet_note(reply), "The price went from $59 to $55.")
        self.assertEqual(watches.quiet_note("QUIET"), "")
        self.assertEqual(watches.clean_text("  a \n\n  b   c "), "a\nb c")

    def test_what_it_found_is_cut_at_a_word_never_mid_word(self):
        # Round 9 (ai): "What it found" stopped at "(menu items like".
        text = (
            "Something changed, but not what you asked about: The visible "
            "lifespan (25 to 30 years) and domestication facts (4000 BCE, "
            "Botai, 3000 BCE) are unchanged; only the page chrome differed "
            "(menu items like Donate and Log in moved)."
        )
        cut = watches.at_word(text, 160)
        self.assertTrue(cut.endswith("…"))
        self.assertLessEqual(len(cut), 160)
        self.assertTrue(text.startswith(cut[:-1]))
        self.assertEqual(text[len(cut) - 1], " ")  # Where a word ends.
        self.assertEqual(watches.at_word("  No   change ", 160), "No change")
        # The agent's sentence is kept whole, and so is what a look found.
        self.assertEqual(watches.quiet_note("QUIET: " + text), text)
        self.assertEqual(watches.verdict_of("NOTIFY: " + text), text)


class WatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Shop)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/kettle"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Shop.price, Shop.broken, Shop.signed_out = "59", False, None
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.settle = patch.object(watches, "SETTLE_MS", 50)
        self.settle.start()
        self.window = BrowserWindow()
        self.service = self.window.profile_manager.registry.watches
        self.fired = []
        self.service.fired.connect(lambda watch, summary: self.fired.append(summary))

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.settle.stop()
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def look(self, watch):
        """Make it due, look, and wait for the look to finish."""
        for item in self.service.watches:
            if item["id"] == watch["id"]:
                item["last_checked"] = 0.0
        self.service.tick()
        self.wait(lambda: self.service.current is None and self.service.judge is None)

    def test_the_agent_decides_whether_a_change_is_news(self):
        watch = self.service.add(
            self.url,
            "global",
            "Kettle",
            "tell me when it's under $50",
            "#price",
            "Price: $59",
            "hourly",
        )
        with patch.object(agent_once, "agent_commands", return_value={"fake": AGENT}):
            Shop.price = "55"  # A change, but not what was asked: quiet.
            self.look(watch)
            self.assertEqual(self.fired, [])
            # The Watches page says what it found, not just that it changed.
            self.assertEqual(
                self.service.list()[0]["last_result"],
                "Something changed, but not what you asked about: “$59” is now “$55”.",
            )
            Shop.price = "44"
            self.look(watch)
        self.assertEqual(self.fired, ["The price dropped to $44."])
        saved = json.loads(self.service.path.read_text())[0]
        self.assertEqual(saved["last_text"], "Price: $44")
        self.assertEqual(saved["last_summary"], "The price dropped to $44.")

    def test_a_look_keeps_what_its_agent_used_for_agent_activity(self):
        # Round 13: a watch's agent used tokens nothing showed; each look
        # keeps what it reported, and Agent activity's row says it with
        # whose plan (not reported here: Codex says that only in a chat).
        from datetime import date

        from browser.agents.providers import agent_activity

        agent_activity._REPORTED.clear()
        fake = [
            sys.executable,
            str(repo.FIXTURES / "fake_json_agent.py"),
            "codex",
            "NOTIFY: The price dropped to $44.",
        ]
        watch = self.service.add(
            self.url, "global", "Kettle", "under $50", "#price", "Price: $59", "hourly"
        )
        with patch.object(agent_once, "agent_commands", return_value={"fake": fake}):
            Shop.price = "44"
            self.look(watch)
        self.assertEqual(self.fired, ["The price dropped to $44."])
        (look,) = self.service.list()[0]["history"][-1:]
        self.assertEqual(look["usage"]["input_tokens"], 14000)
        (row,) = agent_activity.background(None, self.service, date.today())
        self.assertEqual(row["usage"], "14k tokens (plan not reported)")
        # Its looks add up.
        Shop.price = "40"
        with patch.object(agent_once, "agent_commands", return_value={"fake": fake}):
            self.look(watch)
        (row,) = agent_activity.background(None, self.service, date.today())
        self.assertEqual(row["usage"], "28k tokens (plan not reported)")
        agent_activity._REPORTED.clear()

    def test_a_look_cut_short_while_the_agent_judges_keeps_the_change(self):
        # Steed closing (or a check run while it was closed, stopping as
        # Steed starts) while the agent judges: the next look sees the
        # change again, rather than it being kept as seen and never told.
        slow = [sys.executable, "-c", "import time; time.sleep(60)"]
        watch = self.service.add(
            self.url, "global", "Kettle", "under $50", "#price", "Price: $59"
        )
        Shop.price = "44"
        with patch.object(agent_once, "agent_commands", return_value={"fake": slow}):
            for item in self.service.watches:
                item["last_checked"] = 0.0
            self.service.tick()
            self.wait(lambda: self.service.judge is not None)
        self.service.close()
        (saved,) = json.loads(self.service.path.read_text())
        self.assertEqual(saved["id"], watch["id"])
        self.assertEqual(saved["last_text"], "Price: $59")
        self.assertEqual(saved["history"], [])

    def test_without_an_agent_any_change_is_reported_and_noise_is_ignored(self):
        part = self.service.add(
            self.url, "global", "Kettle", "", "#price", "Price: $59"
        )
        with patch.object(agent_once, "agent_commands", return_value={}):
            self.look(part)  # Only the clock on the page changed: nothing.
            self.assertEqual(self.fired, [])
            Shop.price = "61"
            self.look(part)
        self.assertEqual(self.fired, ["“$59” is now “$61”."])

    def test_a_sign_in_page_is_reported_once_and_watching_resumes(self):
        signed = []
        self.service.signed_out.connect(lambda watch: signed.append(watch["title"]))
        watch = self.service.add(self.url, "global", "Kettle", "", "#price", "")
        with patch.object(agent_once, "agent_commands", return_value={}):
            self.look(watch)  # The first look: what the page is like.
            self.assertFalse(self.service.list()[0]["password"])
            for mode in ("redirect", "form", "redirect"):
                Shop.signed_out = mode
                self.look(watch)
            # Told once, never as a change, and never counted as a failure.
            self.assertEqual(signed, ["Kettle"])
            self.assertEqual(self.fired, [])
            stored = self.service.list()[0]
            self.assertTrue(stored["signed_out"])
            self.assertEqual(stored["failures"], 0)
            self.assertEqual(stored["last_text"], "Price: $59")
            # Signed in again: back to watching, and changes count from before.
            Shop.signed_out, Shop.price = None, "45"
            self.look(watch)
        self.assertFalse(self.service.list()[0]["signed_out"])
        self.assertEqual(self.fired, ["“$59” is now “$45”."])

    def test_unreadable_pages_pause_after_five_tries_and_incognito_is_refused(self):
        watch = self.service.add(self.url, "global", "Kettle", "", "#nowhere", "x")
        for _ in range(5):
            self.look(watch)  # The part is gone from the page.
        self.assertTrue(self.service.list()[0]["paused"])
        with self.assertRaises(ValueError):
            self.service.add(self.url, "search", "Kettle")
        with self.assertRaises(ValueError):
            self.service.add("file:///etc/passwd", "global", "Local")
        self.service.remove(watch["id"])
        self.assertEqual(self.service.list(), [])

    def test_watches_survive_a_restart_and_close_with_steed(self):
        self.service.add(self.url, "global", "Kettle", "any change")
        again = watches.WatchService(self.window.profile_manager.registry)
        self.assertEqual([w["title"] for w in again.list()], ["Kettle"])
        again.close()
        self.assertTrue(again.closed)
        self.assertFalse(again.timer.isActive())

    def test_the_page_menu_offers_watching_and_the_page_lists_them(self):
        from PyQt6.QtWidgets import QMenu

        from browser.surfaces.management_pages import controller
        from browser.watches.watch_dialog import WatchDialog

        tab = self.window._new_tab(url=self.url, return_tab=True)
        self.wait(lambda: tab.title() == "Kettle")
        menu = QMenu()
        menu.addAction("Back")
        self.window._add_ask_agent_item(menu, tab, None)
        # Under the page menu's Ask Agent ▸, with the agent's other items.
        agent = next(a.menu() for a in menu.actions() if a.text() == "Ask agent")
        labels = [a.text() for a in agent.actions()]
        self.assertIn("Watch this page…", labels)
        # Pointing at it says what it does.
        watch = next(a for a in agent.actions() if a.text().startswith("Watch this"))
        self.assertIn("tells you when it changes", watch.statusTip())
        with patch.object(agent_once, "agent_commands", return_value={}):
            dialog = WatchDialog(
                self.service, self.url, "global", "Kettle", None, "Price: $59"
            )
            # The example action is a safe one, not shopping on your behalf.
            example = dialog.then.placeholderText()
            self.assertIn("summarise what changed", example)
            self.assertNotIn("cart", example)
            dialog.instruction.setText("when it's back in stock")
            dialog.save()
        page = controller(self.window, "watches")
        self.assertEqual(page.items.rowCount(), 1)
        self.assertEqual(page.items.item(0, 1).text(), "when it's back in stock")
        page.deleteLater()

    def test_the_example_price_is_in_the_pages_currency(self):
        # Round 9 (ai): the Watch form said "e.g. when it's under $50" on a
        # page priced in pounds (£51.77).
        from browser.watches.watch_dialog import WatchDialog

        with patch.object(agent_once, "agent_commands", return_value={}):
            dialog = WatchDialog(
                self.service,
                self.url,
                "global",
                "A Light in the Attic",
                None,
                "A Light in the Attic\n£51.77\nIn stock (22 available)",
            )
        self.assertEqual(
            dialog.instruction.placeholderText(),
            "e.g. when it's under £51 (empty: any change)",
        )
        dialog.deleteLater()
        from browser.watches.watch_dialog import price_example

        for text, example in (
            ("Now €1,299.99", "€1,200"),
            ("¥ 100", "¥90"),
            ("Only $8.99", "$8"),
            ("£0.99 a month", "£0.99"),
        ):
            self.assertIn(f"under {example} ", price_example(text), text)

    def test_the_examples_fit_what_was_selected(self):
        # Round 9 (everyday): Watch This with Agent on a Wikipedia sentence
        # about horses offered "when it's under $50".
        from browser.watches.watch_dialog import WatchDialog

        sentence = (
            "The horse (Equus ferus caballus) is a domesticated, one-toed, "
            "hoofed mammal."
        )
        with patch.object(agent_once, "agent_commands", return_value={}):
            prose = WatchDialog(
                self.service,
                self.url,
                "global",
                "Horse - Wikipedia",
                "#p1",
                sentence,
                selected=sentence,
            )
            page = WatchDialog(
                self.service, self.url, "global", "Horse", None, "Horses live long."
            )
            price = WatchDialog(
                self.service,
                self.url,
                "global",
                "Kettle",
                "#price",
                "Price: $59",
                selected="Price: $59",
            )
        for dialog in (prose, page):
            told = dialog.instruction.placeholderText()
            self.assertNotIn("under", told)
            self.assertNotIn("$", told)
            self.assertIn("(empty: any change)", told)
            self.assertNotIn("offers", dialog.then.placeholderText())
        self.assertIn(
            "number or date in it changes", prose.instruction.placeholderText()
        )
        self.assertIn("under $58", price.instruction.placeholderText())
        self.assertIn("similar offers", price.then.placeholderText())
        for dialog in (prose, page, price):
            dialog.deleteLater()

    def test_making_a_watch_says_where_and_when_steed_looks(self):
        from PyQt6.QtWidgets import QLabel

        from browser.watches.watch_dialog import WatchDialog

        with patch.object(agent_once, "agent_commands", return_value={}):
            dialog = WatchDialog(
                self.service, self.url, "global", "Kettle", None, "Price: $59"
            )
        words = " ".join(label.text() for label in dialog.findChildren(QLabel))
        # On its own, not in your tab (an agent may take the tab elsewhere),
        # with your sign-ins, and not while Steed is closed: said plainly.
        self.assertIn("Steed looks at the page itself, with your sign-ins", words)
        self.assertIn("This tab can go elsewhere or close", words)
        self.assertIn("only while Steed is open", words)
        dialog.deleteLater()

    def test_the_watches_page_shows_a_watchs_buttons_at_once(self):
        from PyQt6.QtWidgets import QLabel, QPushButton

        from browser.surfaces.management_pages import controller

        self.service.add(self.url, "global", "Kettle", "", "#price", "Price: $59")
        self.service.add(self.url, "global", "Kettle 2", "", "#price", "Price: $59")
        page = controller(self.window, "watches")
        # The first watch is chosen: Open, Look now… are there without a
        # click (the page hides buttons that can't do anything yet).
        self.assertEqual(page.items.currentRow(), 0)
        buttons = {b.text(): b for b in page.findChildren(QPushButton)}
        for name in ("Open", "Look now", "Edit…", "Pause", "Remove"):
            self.assertTrue(buttons[name].isEnabled(), name)
        # Choosing another keeps it through a refresh.
        page.items.selectRow(1)
        page.refresh()
        self.assertEqual(page.items.currentRow(), 1)
        # It says plainly that watches use your sign-ins and that nothing
        # is watched while Steed is closed.
        words = " ".join(label.text() for label in page.findChildren(QLabel))
        self.assertIn("with your sign-ins", words)
        self.assertIn("only while Steed is open", words)
        page.deleteLater()

    def test_look_now_shows_progress_and_what_it_found(self):
        from browser.surfaces.management_pages import controller

        watch = self.service.add(
            self.url, "global", "Kettle", "", "#price", "Price: $59"
        )
        self.service.pause(watch["id"])
        page = controller(self.window, "watches")
        status = lambda: page.items.item(0, 5).text()  # noqa: E731
        self.assertEqual(status(), "Paused")
        self.assertEqual(page.items.item(0, 6).text(), "Not yet")
        page.items.selectRow(0)
        self.assertEqual(page.pause_button.text(), "Resume")
        with patch.object(agent_once, "agent_commands", return_value={}):
            # Look now looks even at a paused watch, and says so at once.
            page.check_selected()
            self.assertEqual(page.status.text(), "Looking at Kettle…")
            self.assertEqual(status(), "Looking now…")
            self.wait(lambda: self.service.current is None)
        self.assertEqual(page.items.item(0, 7).text(), "No change")
        self.assertTrue(page.items.item(0, 6).text().startswith("Today "))
        # When, said as the table says it (not "just now" beside "19:36").
        clock = page.items.item(0, 6).text().removeprefix("Today ")
        # What it found is in the table once, not repeated under it.
        self.assertEqual(page.status.text(), f"Looked at Kettle at {clock}.")
        self.assertEqual(page.history.text(), "")
        self.assertEqual(status(), "Paused")
        page.pause_selected()
        self.assertEqual(status(), "On")
        self.assertEqual(page.pause_button.text(), "Pause")
        self.assertIn("on again", page.status.text())
        Shop.price = "61"
        with patch.object(agent_once, "agent_commands", return_value={}):
            page.check_selected()
            self.wait(lambda: self.service.current is None)
        self.assertEqual(page.items.item(0, 7).text(), "“$59” is now “$61”.")
        page.deleteLater()

    def test_the_watches_page_shows_the_price_now_against_yours_and_each_look(self):
        # "No change", but not £51.77 against the £45 asked for, and no
        # history of what each look found.
        from browser.surfaces.management_pages import controller

        watch = self.service.add(
            self.url, "global", "Kettle", "when the price drops below $45"
        )
        page = controller(self.window, "watches")
        self.assertTrue(page.items.isColumnHidden(2))  # Nothing to show yet.
        with patch.object(agent_once, "agent_commands", return_value={}):
            self.look(watch)
            self.look(watch)
        (saved,) = self.service.list()
        self.assertEqual(saved["now"], "$59")
        first, second = saved["history"]
        self.assertEqual(
            (first["found"], first["now"]), ("Noted how the page looks", "$59")
        )
        self.assertEqual(second["now"], "$59")
        self.assertFalse(page.items.isColumnHidden(2))
        self.assertEqual(page.items.horizontalHeaderItem(2).text(), "Now")
        self.assertEqual(page.items.item(0, 2).text(), "$59")
        self.assertEqual(page.items.item(0, 1).text(), "when the price drops below $45")
        # The earlier looks: the last one is in the table (What it found),
        # so it is not said again under it.
        lines = page.history.text().splitlines()
        self.assertEqual(lines[0], "Earlier looks at Kettle:")
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].startswith("Today "))
        self.assertTrue(lines[1].endswith("Noted how the page looks ($59)"))
        # A part you selected shows its text; a look that couldn't read the
        # page keeps no value.
        self.assertEqual(
            watches.now_value({"selector": "#price"}, "Price:  $59\nnow"),
            "Price: $59 now",
        )
        self.assertEqual(watches.now_value({"instruction": "under €30"}, "$59"), "")
        Shop.broken = True
        with patch.object(agent_once, "agent_commands", return_value={}):
            self.look(watch)
        self.assertEqual(self.service.list()[0]["history"][-1]["now"], "")
        page.deleteLater()

    def test_what_it_found_shows_cut_at_a_word_and_whole_on_hover(self):
        from browser.surfaces.management_pages import controller

        watch = self.service.add(self.url, "global", "Horse", "", None, "")
        found = (
            "Something changed, but not what you asked about: The visible "
            "lifespan (25 to 30 years) and domestication facts (4000 BCE, "
            "Botai, 3000 BCE) are unchanged; only the page chrome differed "
            "(menu items like Donate and Log in moved)."
        )
        with patch.object(self.service, "_next"):
            self.service._done(self.service.watches[0], found, read=False)
        (saved,) = self.service.list()
        self.assertEqual(saved["last_result"], found)  # Kept whole.
        page = controller(self.window, "watches")
        page.items.selectRow(0)
        cell = page.items.item(0, 7)
        self.assertTrue(cell.text().endswith("…"))
        self.assertTrue(found.startswith(cell.text()[:-1]))
        self.assertEqual(found[len(cell.text()) - 1], " ")
        self.assertEqual(cell.toolTip(), found)
        # Chosen, the whole of it shows under the table too.
        self.assertIn("What it found: " + found, page.history.text())
        self.assertEqual(watch["id"], saved["id"])
        page.deleteLater()

    def test_now_says_what_a_text_watch_looks_at(self):
        # Round 9 (ai): the Horse watch's Now was empty while the book watch
        # showed its price.
        from browser.surfaces.management_pages import controller

        price = self.service.add(
            self.url, "global", "Kettle", "when the price drops below $45"
        )
        self.service.add(self.url, "global", "Horse", "when the facts change")
        self.service.add(self.url, "global", "Part", "", "#price", "Price: $59")
        page = controller(self.window, "watches")
        rows = lambda: {  # noqa: E731
            page.items.item(r, 0).text(): page.items.item(r, 2).text()
            for r in range(page.items.rowCount())
        }
        self.assertFalse(page.items.isColumnHidden(2))  # The part shows its text.
        self.assertEqual(
            rows(),
            {
                "Kettle": "Not looked yet",
                "Horse": "The whole page",
                "Part": "Price: $59",
            },
        )
        with patch.object(agent_once, "agent_commands", return_value={}):
            self.look(price)
        self.assertEqual(rows()["Kettle"], "$59")
        self.assertEqual(rows()["Horse"], "The whole page")
        self.assertEqual(
            watches.now_shown({"instruction": "under £30", "last_looked": 1.0}),
            "No £ price seen",
        )
        page.deleteLater()

    def test_a_watch_can_be_edited_from_the_watches_page(self):
        from browser.surfaces.management_pages import controller

        self.service.add(self.url, "global", "Kettle", "any change", "#price", "x")
        page = controller(self.window, "watches")
        page.items.selectRow(0)
        with patch.object(agent_once, "agent_commands", return_value={}):
            dialog = page.edit_selected()
        self.assertEqual(dialog.windowTitle(), "Edit watch")
        self.assertEqual(dialog.instruction.text(), "any change")
        dialog.instruction.setText("when it's under $50")
        dialog.every.setCurrentIndex(dialog.every.findData("daily"))
        dialog.then.setText("summarise what changed")
        dialog.save()
        (saved,) = self.service.list()
        self.assertEqual(
            (saved["instruction"], saved["every"], saved["then"]),
            ("when it's under $50", "daily", "summarise what changed"),
        )
        self.assertEqual(saved["selector"], "#price")  # Still the same part.
        self.assertEqual(page.items.item(0, 1).text(), "when it's under $50")
        self.assertEqual(page.items.item(0, 4).text(), "Every day")
        page.deleteLater()

    def test_making_a_watch_says_so_where_you_look(self):
        from browser.watches.watch_dialog import WatchDialog

        self.window.show()
        tab = self.window._new_tab(url=self.url, return_tab=True)
        self.wait(lambda: tab.title() == "Kettle")
        with patch.object(agent_once, "agent_commands", return_value={}):
            self.window.watch_page(tab)
            self.wait(
                lambda: any(
                    isinstance(host.source, WatchDialog)
                    for host in self.window._html_dialogs
                )
            )
            dialog = next(
                host.source
                for host in self.window._html_dialogs
                if isinstance(host.source, WatchDialog)
            )
            dialog.instruction.setText("when it's under $50")
            dialog.save()
        (toast,) = self.window._toasts
        self.assertEqual(toast.title.text(), "Watching Kettle")
        self.assertIn("every hour while it's open", toast.body.text())
        self.assertIn("when it's under $50", toast.body.text())


if __name__ == "__main__":
    unittest.main()
